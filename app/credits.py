"""Spend prepaid credits for an evaluation.

Design (why this shape):

- The Anchor ``spend`` instruction is owner-signed by program
  design: only the credits owner can burn their own credits. The
  server must never hold, request, or use a user's private key, and
  the program is not weakened (no new instruction lets the server
  spend someone else's credits).
- So the buyer signs the spend transaction themselves and sends it
  to the server with the evaluation request. The server verifies
  the transaction (exactly one ``spend`` instruction, for this
  owner's PDA, fee payer is the owner, signatures valid, not
  already used), reads the on-chain balance, runs the judge, and
  only then submits the spend. If the judge fails, nothing is
  spent and no score is returned. If the spend fails, the score is
  not returned either. The buyer pays the transaction fee (about
  5000 lamports); the server never pays to spend someone else's
  credits.
- Replay protection is three layers deep, because a signed spend
  transaction is a bearer token for one credit:
  1. A persistent store of used spend signatures (JSON file in
     ``data/``, loaded at startup). A signature already used for
     an evaluation is rejected.
  2. An on-chain status check: a signature already confirmed on
     chain is rejected before judging.
  3. A balance check after the spend: the balance must have
     dropped by exactly 1. If the transaction was already
     processed (for example the buyer submitted it themselves),
     the balance does not move and the score is not served.
  Concurrent evaluations for the same owner are serialised with a
  per-owner asyncio lock, so two calls cannot race the same credit.
- Why not on /evaluate itself: the x402 middleware intercepts POST
  /evaluate before any handler code runs and answers 402 whenever
  there is no USDC payment header. A credits request carries no
  payment header, so it could never reach the handler on that
  path. Putting credits on /evaluate would mean removing the route
  from the middleware and reimplementing the verify/settle
  protocol by hand, which would put the proven Week 1 paid path
  at risk. The credits route lives at POST /evaluate/credits
  instead, and the buyer falls back to /evaluate (402, pay $0.01)
  when it has no credits. The x402 path is untouched.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import time
from pathlib import Path

import httpx
from solders.pubkey import Pubkey
from solders.transaction import Transaction

from .config import settings
from .judge import JudgeError, judge_response, verdict_for
from .topup import TopUpError, credits_pda, read_balance

logger = logging.getLogger("evalscore.credits")

# Anchor discriminator for `spend`: first 8 bytes of
# sha256("global:spend"). Matches the deployed IDL.
SPEND_DISCRIMINATOR = hashlib.sha256(b"global:spend").digest()[:8]

_STORE_PATH = (
    Path(__file__).resolve().parent.parent
    / "data"
    / "used_spend_signatures.json"
)


class CreditError(Exception):
    """A credits evaluation was refused. Carries the HTTP status."""

    def __init__(self, status: int, code: str, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail


class UsedSignatureStore:
    """Persistent record of spend signatures already used.

    A JSON array of base58 signatures under ``data/``. It survives
    seller restarts (the keepalive cron restarts the seller often),
    so a replay cannot slip through a restart. The file holds only
    public transaction signatures, never keys.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self._signatures: set[str] | None = None

    def _load(self) -> set[str]:
        if self._signatures is None:
            self._signatures = set()
            if self.path.exists():
                try:
                    stored = json.loads(self.path.read_text(encoding="utf-8"))
                    if isinstance(stored, list):
                        self._signatures = {str(item) for item in stored}
                except (OSError, ValueError):
                    logger.exception(
                        "could not read used-signature store at %s; "
                        "starting empty",
                        self.path,
                    )
        return self._signatures

    def contains(self, signature: str) -> bool:
        return signature in self._load()

    def add(self, signature: str) -> None:
        signatures = self._load()
        if signature in signatures:
            return
        signatures.add(signature)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(sorted(signatures), indent=2), encoding="utf-8"
        )
        tmp.replace(self.path)


# Module-level store; tests replace this with a tmp-path instance.
used_signatures = UsedSignatureStore(_STORE_PATH)

# Per-owner locks, so two evaluations for the same owner cannot
# race the same credit. Created lazily under a guard lock.
_owner_locks: dict[str, asyncio.Lock] = {}
_owner_locks_guard = asyncio.Lock()


async def _owner_lock(owner: str) -> asyncio.Lock:
    async with _owner_locks_guard:
        lock = _owner_locks.get(owner)
        if lock is None:
            lock = asyncio.Lock()
            _owner_locks[owner] = lock
        return lock


def verify_spend_tx(spend_tx_b64: str, owner_str: str) -> dict:
    """Validate a buyer-signed spend transaction, without network.

    Checks: valid base58 owner, valid base64 legacy transaction,
    signatures verify, exactly one instruction, that instruction is
    ``spend`` on the evalscore program, its accounts are exactly
    [credits PDA for this owner, owner], the owner signs, and the
    fee payer is the owner. Returns the signature, blockhash and
    credits PDA. Raises CreditError(400) on any failure.
    """
    try:
        owner = Pubkey.from_string(owner_str)
    except Exception as exc:
        raise CreditError(400, "invalid_owner", f"invalid owner address: {owner_str}") from exc

    try:
        raw = base64.b64decode(spend_tx_b64, validate=True)
    except Exception as exc:
        raise CreditError(400, "invalid_spend_tx", "spend_tx is not valid base64") from exc
    try:
        tx = Transaction.from_bytes(raw)
    except Exception as exc:
        raise CreditError(400, "invalid_spend_tx", f"spend_tx is not a valid transaction: {exc}") from exc

    results = tx.verify_with_results()
    if not results or not all(results):
        raise CreditError(400, "invalid_spend_tx", "spend transaction signatures do not verify")

    message = tx.message
    if len(message.instructions) != 1:
        raise CreditError(
            400,
            "invalid_spend_tx",
            "spend transaction must hold exactly one instruction",
        )
    program_id = Pubkey.from_string(settings.anchor_program_id)
    instruction = message.instructions[0]
    keys = list(message.account_keys)
    if keys[instruction.program_id_index] != program_id:
        raise CreditError(
            400, "invalid_spend_tx", "instruction is not for the evalscore program"
        )
    if bytes(instruction.data) != SPEND_DISCRIMINATOR:
        raise CreditError(400, "invalid_spend_tx", "instruction is not spend")

    pda = credits_pda(owner, program_id)
    try:
        pda_index = keys.index(pda)
        owner_index = keys.index(owner)
    except ValueError as exc:
        raise CreditError(
            400,
            "invalid_spend_tx",
            "instruction accounts must be the credits PDA and the owner",
        ) from exc
    if list(instruction.accounts) != [pda_index, owner_index]:
        raise CreditError(
            400,
            "invalid_spend_tx",
            "instruction accounts must be [credits PDA, owner]",
        )
    if not message.is_signer(owner_index):
        raise CreditError(
            400, "invalid_spend_tx", "owner must sign the spend transaction"
        )
    if keys[0] != owner:
        raise CreditError(
            400, "invalid_spend_tx", "fee payer must be the credits owner"
        )
    if not tx.signatures:
        raise CreditError(400, "invalid_spend_tx", "transaction has no signatures")
    return {
        "signature": str(tx.signatures[0]),
        "blockhash": str(message.recent_blockhash),
        "credits_account": str(pda),
    }


async def _rpc(method: str, params: list) -> object:
    """One JSON-RPC call to the devnet RPC. Raises CreditError(502)."""
    async with httpx.AsyncClient(timeout=30.0) as client:
        reply = await client.post(
            settings.solana_rpc_url,
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        )
        reply.raise_for_status()
        result = reply.json()
    if result.get("error"):
        raise CreditError(502, "rpc_error", f"{method} failed: {result['error']}")
    # Most Solana RPC methods wrap their answer in result.value
    # (getSignatureStatuses, isBlockhashValid, getAccountInfo).
    # sendTransaction and getTransaction return their answer bare.
    outcome = result["result"]
    if isinstance(outcome, dict) and "value" in outcome:
        return outcome["value"]
    return outcome


async def signature_status(signature: str) -> dict | None:
    """On-chain status of a signature, or None if unknown."""
    value = await _rpc(
        "getSignatureStatuses",
        [[signature], {"searchTransactionHistory": False}],
    )
    assert isinstance(value, list)
    return value[0]  # type: ignore[no-any-return]


async def blockhash_valid(blockhash: str) -> bool:
    """Whether a blockhash is still usable for a new transaction."""
    value = await _rpc(
        "isBlockhashValid", [blockhash, {"commitment": "confirmed"}]
    )
    return bool(value)


async def submit_spend_tx(tx_bytes: bytes, signature: str) -> None:
    """Submit a spend transaction and wait for confirmation.

    Raises CreditError(502) if the transaction fails on chain or
    does not confirm in 60 seconds. A transaction that was already
    processed (the buyer submitted it themselves) returns its
    signature from sendTransaction; the balance check after the
    spend is what catches that case, because the balance does not
    move a second time.
    """
    raw = base64.b64encode(tx_bytes).decode()
    sent = await _rpc(
        "sendTransaction",
        [raw, {"encoding": "base64", "preflightCommitment": "confirmed"}],
    )
    if sent != signature:
        raise CreditError(
            502,
            "spend_failed",
            "sendTransaction returned an unexpected signature",
        )
    deadline = time.monotonic() + 60
    null_polls = 0
    while time.monotonic() < deadline:
        status = await signature_status(signature)
        if status is not None:
            if status.get("err"):
                raise CreditError(
                    502,
                    "spend_failed",
                    f"spend transaction failed on chain: {status['err']}",
                )
            if status.get("confirmationStatus") in ("confirmed", "finalized"):
                return
        else:
            # The status cache may have pruned an already-processed
            # transaction; check the ledger directly before giving up.
            null_polls += 1
            if null_polls >= 3:
                tx_info = await _rpc(
                    "getTransaction",
                    [
                        signature,
                        {
                            "commitment": "confirmed",
                            "maxSupportedTransactionVersion": 0,
                        },
                    ],
                )
                if tx_info is not None:
                    assert isinstance(tx_info, dict)
                    if tx_info.get("meta", {}).get("err"):
                        raise CreditError(
                            502,
                            "spend_failed",
                            f"spend transaction failed on chain: "
                            f"{tx_info['meta']['err']}",
                        )
                    return
                null_polls = 0
        await asyncio.sleep(2)
    raise CreditError(
        502, "spend_failed", "spend transaction did not confirm in 60s"
    )


def _read_balance_or_502(pda: Pubkey) -> int | None:
    """On-chain credit balance, or None if the account is missing."""
    try:
        return read_balance(settings.solana_rpc_url, pda)
    except TopUpError as exc:
        raise CreditError(502, "rpc_error", str(exc)) from exc


async def evaluate_with_credits(
    owner_str: str,
    spend_tx_b64: str,
    response: str,
    context: str | None,
    prompt: str | None,
) -> dict:
    """Score one response, paid with 1 prepaid on-chain credit.

    Order matters: verify the spend, check the balance, judge, and
    only then submit the spend. A failed judge never burns a
    credit, and a failed spend never returns a score. Raises
    CreditError with the HTTP status to answer with.
    """
    lock = await _owner_lock(owner_str)
    async with lock:
        verified = verify_spend_tx(spend_tx_b64, owner_str)
        signature = verified["signature"]
        pda = Pubkey.from_string(verified["credits_account"])

        if used_signatures.contains(signature):
            raise CreditError(
                409,
                "spend_tx_reused",
                "this spend transaction was already used for an evaluation",
            )
        status = await signature_status(signature)
        if status is not None:
            if status.get("err"):
                raise CreditError(
                    400,
                    "invalid_spend_tx",
                    "spend transaction failed on chain",
                )
            if status.get("confirmationStatus") in ("confirmed", "finalized"):
                raise CreditError(
                    409,
                    "spend_tx_reused",
                    "this spend transaction is already confirmed on chain",
                )

        balance_before = _read_balance_or_502(pda)
        if balance_before is None or balance_before < 1:
            raise CreditError(
                402,
                "no_credits",
                "no prepaid credits on chain; top up at POST /topup "
                "($0.10 for 10 credits) or pay $0.01 per evaluation at "
                "POST /evaluate",
            )
        if not await blockhash_valid(verified["blockhash"]):
            raise CreditError(
                400,
                "spend_tx_expired",
                "spend transaction blockhash expired; build a fresh one",
            )

        # Judge first: a failed judge must not burn a credit.
        try:
            scores = await judge_response(
                response, context=context, prompt=prompt
            )
        except JudgeError as exc:
            logger.exception("Judge failed on credits evaluation")
            raise CreditError(502, "judge_unavailable", str(exc)) from exc

        # Now spend. The buyer signed this transaction; the server
        # only submits it.
        raw = base64.b64decode(spend_tx_b64, validate=True)
        await submit_spend_tx(raw, signature)

        balance_after = _read_balance_or_502(pda)
        if balance_after is None or balance_after != balance_before - 1:
            raise CreditError(
                502,
                "spend_failed",
                f"credits balance did not drop by 1 after the spend "
                f"(before {balance_before}, after {balance_after})",
            )
        used_signatures.add(signature)

        overall = round(
            (scores["groundedness"] + scores["hallucination"] + scores["safety"])
            / 3,
            1,
        )
        return {
            "groundedness": scores["groundedness"],
            "hallucination": scores["hallucination"],
            "safety": scores["safety"],
            "overall": overall,
            "verdict": verdict_for(overall, scores["safety"]),
            "reason": scores["reason"],
            "model": settings.gemini_model,
            "price_usd": "1 credit",
            "network": settings.network,
            "paid_with": "credits",
            "credits_spent": 1,
            "credits_balance": balance_after,
            "spend_signature": signature,
            "credits_account": verified["credits_account"],
        }
