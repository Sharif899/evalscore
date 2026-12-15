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
- Week 3 adds a second prepaid instrument on the same route:
  1.00 EVALC (Token 2022) transferred to the seller with
  TransferCheckedWithFee. The buyer signs that transfer, the
  server verifies mint, source, destination, amount and the
  exact 0.01 fee, judges, then submits it. The seller receives
  0.99 and 0.01 is withheld in the seller token account. PDA
  credits and EVALC are bought separately and never converted
  into each other, so accepting both cannot double spend one
  purchase. The same replay store, per owner lock, judge first
  order and balance drop check guard both paths.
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
import contextlib
import fcntl
import base64
import hashlib
import json
import logging
import os
import time
from pathlib import Path

import httpx
from solders.pubkey import Pubkey
from solders.transaction import Transaction

from .config import settings
from .judge import JudgeError, judge_response, verdict_for
from .token2022 import (
    CREDIT_DECIMALS,
    CREDIT_UNITS_PER_EVALUATION,
    TOKEN_2022_PROGRAM_ID,
    TRANSFER_FEE_BASIS_POINTS,
    TRANSFER_FEE_MAXIMUM,
    associated_token_address,
    token_balance,
    transfer_fee,
)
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
            signatures: set[str] = set()
            if self.path.exists():
                # Fail closed: a corrupt store must refuse the
                # evaluation, never start empty and erase the
                # replay history it exists to keep.
                try:
                    stored = json.loads(self.path.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    raise OSError(
                        f"used signature store at {self.path} is unreadable"
                    ) from exc
                if not isinstance(stored, list) or not all(
                    isinstance(item, str) for item in stored
                ):
                    raise OSError(
                        f"used signature store at {self.path} is malformed"
                    )
                signatures = set(stored)
            self._signatures = signatures
        return self._signatures

    def _reload(self) -> set[str]:
        self._signatures = None
        return self._load()

    def _write(self, signatures: set[str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(f".json.tmp.{os.getpid()}")
        with tmp.open("w", encoding="utf-8") as handle:
            handle.write(json.dumps(sorted(signatures), indent=2))
            handle.flush()
            os.fsync(handle.fileno())
        tmp.replace(self.path)
        dir_fd = os.open(self.path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)

    @contextlib.contextmanager
    def _locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.path.with_suffix(".lock")
        with lock_path.open("a+", encoding="utf-8") as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            yield

    def contains(self, signature: str) -> bool:
        with self._locked():
            return signature in self._reload()

    def reserve(self, signature: str) -> bool:
        """Atomically claim a spend signature before judging.

        The claim is taken under an exclusive file lock and the
        store is reloaded from disk inside the lock, so two
        seller processes sharing the data directory cannot both
        judge and serve a score for the same signed spend, and
        the same transaction cannot burn judge quota repeatedly
        by failing after judging. A reserved transaction that
        later fails is not released: the buyer balance is
        unspent unless the spend landed, and the buyer signs a
        fresh transaction for the retry. Returns False when the
        signature was already claimed.
        """
        with self._locked():
            signatures = self._reload()
            if signature in signatures:
                return False
            signatures.add(signature)
            self._write(signatures)
            return True

    def add(self, signature: str) -> None:
        # Same lock and reload as reserve: writing a stale cached
        # set here once erased reservations made by another
        # process, reopening replay for those signatures.
        with self._locked():
            signatures = self._reload()
            if signature in signatures:
                return
            signatures.add(signature)
            self._write(signatures)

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


@contextlib.asynccontextmanager
async def _owner_file_lock(owner: str):
    """Per owner flock, so the owner serialisation also holds
    across seller processes sharing the data directory (for
    example an old and a new process overlapping at restart).
    The asyncio lock alone only serialises inside one process,
    and two processes reading the same pre spend balance could
    both land spends and then reject one as spend_failed after
    its credit was already burned."""
    digest = hashlib.sha256(owner.encode()).hexdigest()[:16]
    lock_dir = used_signatures.path.parent
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock_file = (lock_dir / f"owner-{digest}.lock").open("a+", encoding="utf-8")
    try:
        while True:
            try:
                fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                await asyncio.sleep(0.05)
        yield
    finally:
        fcntl.flock(lock_file, fcntl.LOCK_UN)
        lock_file.close()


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
        "kind": "credits",
        "signature": str(tx.signatures[0]),
        "blockhash": str(message.recent_blockhash),
        "credits_account": str(pda),
    }


def _parse_signed_tx(spend_tx_b64: str, owner_str: str):
    """Parse and signature check a buyer signed transaction."""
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
    if len(tx.message.instructions) != 1:
        raise CreditError(
            400,
            "invalid_spend_tx",
            "spend transaction must hold exactly one instruction",
        )
    if not tx.signatures:
        raise CreditError(400, "invalid_spend_tx", "transaction has no signatures")
    return owner, tx


def verify_token_spend_tx(spend_tx_b64: str, owner_str: str) -> dict:
    """Validate a buyer signed 1.00 EVALC transfer, without network.

    Checks: exactly one Token 2022 TransferCheckedWithFee for
    exactly 1.00 EVALC with the exact expected fee, from the
    owner's EVALC associated token account, for the configured
    EVALC mint, to the seller's EVALC associated token account,
    owner signs, and fee payer is the owner. Any other amount,
    mint, source or destination is refused before judging, so a
    signed transfer to a stranger can never buy a score and a
    smaller transfer can never underpay.
    """
    owner, tx = _parse_signed_tx(spend_tx_b64, owner_str)
    message = tx.message
    instruction = message.instructions[0]
    keys = list(message.account_keys)
    if keys[instruction.program_id_index] != TOKEN_2022_PROGRAM_ID:
        raise CreditError(
            400, "invalid_spend_tx", "instruction is not for Token 2022"
        )
    fee = transfer_fee(
        CREDIT_UNITS_PER_EVALUATION,
        TRANSFER_FEE_BASIS_POINTS,
        TRANSFER_FEE_MAXIMUM,
    )
    expected_data = (
        bytes([26, 1])
        + CREDIT_UNITS_PER_EVALUATION.to_bytes(8, "little")
        + bytes([CREDIT_DECIMALS])
        + fee.to_bytes(8, "little")
    )
    if bytes(instruction.data) != expected_data:
        raise CreditError(
            400,
            "invalid_spend_tx",
            "instruction is not a 1.00 EVALC transfer with the expected fee",
        )
    mint = Pubkey.from_string(settings.credit_token_mint)
    seller = Pubkey.from_string(settings.pay_to)
    source = associated_token_address(owner, mint)
    destination = associated_token_address(seller, mint)
    expected_accounts = [source, mint, destination, owner]
    try:
        expected_indexes = [keys.index(key) for key in expected_accounts]
    except ValueError as exc:
        raise CreditError(
            400,
            "invalid_spend_tx",
            "instruction accounts must be [buyer EVALC account, "
            "EVALC mint, seller EVALC account, owner]",
        ) from exc
    if list(instruction.accounts) != expected_indexes:
        raise CreditError(
            400,
            "invalid_spend_tx",
            "instruction accounts must be [buyer EVALC account, "
            "EVALC mint, seller EVALC account, owner]",
        )
    owner_index = keys.index(owner)
    if not message.is_signer(owner_index):
        raise CreditError(
            400, "invalid_spend_tx", "owner must sign the spend transaction"
        )
    if keys[0] != owner:
        raise CreditError(
            400, "invalid_spend_tx", "fee payer must be the credits owner"
        )
    return {
        "kind": "evalc",
        "signature": str(tx.signatures[0]),
        "blockhash": str(message.recent_blockhash),
        "credit_token_account": str(source),
        "seller_token_account": str(destination),
        "credit_token_mint": str(mint),
        "fee_units": fee,
    }


def verify_any_spend_tx(spend_tx_b64: str, owner_str: str) -> dict:
    """Dispatch on the single instruction's program.

    The Anchor program means a Week 2 PDA credit spend. Token
    2022 means a Week 3 EVALC transfer. Anything else is refused
    by the PDA verifier with its existing error.
    """
    _owner, tx = _parse_signed_tx(spend_tx_b64, owner_str)
    instruction = tx.message.instructions[0]
    keys = list(tx.message.account_keys)
    if keys[instruction.program_id_index] == TOKEN_2022_PROGRAM_ID:
        return verify_token_spend_tx(spend_tx_b64, owner_str)
    return verify_spend_tx(spend_tx_b64, owner_str)


async def _rpc(method: str, params: list) -> object:
    """One JSON-RPC call to the devnet RPC. Raises CreditError(502)."""
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            reply = await client.post(
                settings.solana_rpc_url,
                json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
            )
            reply.raise_for_status()
            result = reply.json()
    except CreditError:
        raise
    except Exception as exc:
        raise CreditError(502, "rpc_error", f"{method} could not be reached") from exc
    if not isinstance(result, dict) or "result" not in result:
        raise CreditError(502, "rpc_error", f"{method} returned a malformed reply")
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
    if not isinstance(value, list) or not value:
        raise CreditError(502, "rpc_error", "getSignatureStatuses returned no status")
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


def _read_token_balance_or_502(
    account: Pubkey, owner: Pubkey
) -> int | None:
    """EVALC base unit balance, or None if the account is missing.

    The account bytes must name the configured EVALC mint and
    this owner, under the Token 2022 program.
    """
    try:
        return token_balance(
            settings.solana_rpc_url,
            account,
            expected_mint=Pubkey.from_string(settings.credit_token_mint),
            expected_owner=owner,
        )
    except Exception as exc:
        raise CreditError(502, "rpc_error", str(exc)) from exc


async def confirmed_token_deltas(
    signature: str,
    buyer_account: Pubkey,
    seller_account: Pubkey,
) -> tuple[int, int] | None:
    """Exact buyer and seller EVALC deltas from the confirmed tx.

    Reads pre and post token balances in the transaction meta, so
    unrelated transfers landing during judging cannot distort the
    check the way two balance reads can. Returns None when the
    meta is unavailable; the caller then falls back to balance
    reads. A confirmed transaction with wrong deltas is a hard
    failure, never a fallback.
    """
    mint = settings.credit_token_mint
    for _attempt in range(5):
        try:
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
        except Exception:
            return None
        if tx_info is None:
            await asyncio.sleep(2)
            continue
        assert isinstance(tx_info, dict)
        meta = tx_info.get("meta") or {}
        if meta.get("err"):
            raise CreditError(
                502,
                "spend_failed",
                f"spend transaction failed on chain: {meta['err']}",
            )
        keys = tx_info["transaction"]["message"]["accountKeys"]

        def _amounts(entries: list) -> dict[str, int]:
            found: dict[str, int] = {}
            for entry in entries or []:
                if entry.get("mint") != mint:
                    continue
                found[keys[entry["accountIndex"]]] = int(
                    entry["uiTokenAmount"]["amount"]
                )
            return found

        pre = _amounts(meta.get("preTokenBalances"))
        post = _amounts(meta.get("postTokenBalances"))
        buyer, seller = str(buyer_account), str(seller_account)
        if buyer not in pre or buyer not in post:
            return None
        if seller not in pre or seller not in post:
            return None
        return post[buyer] - pre[buyer], post[seller] - pre[seller]
    return None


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
    async with lock, _owner_file_lock(owner_str):
        verified = verify_any_spend_tx(spend_tx_b64, owner_str)
        signature = verified["signature"]
        kind = verified["kind"]
        pda = (
            Pubkey.from_string(verified["credits_account"])
            if kind == "credits"
            else None
        )
        token_account = (
            Pubkey.from_string(verified["credit_token_account"])
            if kind == "evalc"
            else None
        )
        seller_token_account = (
            Pubkey.from_string(verified["seller_token_account"])
            if kind == "evalc"
            else None
        )

        try:
            claimed = used_signatures.reserve(signature)
        except OSError as exc:
            raise CreditError(
                502,
                "spend_store_unavailable",
                "could not reserve the spend transaction; retry shortly",
            ) from exc
        if not claimed:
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

        if kind == "credits":
            assert pda is not None
            balance_before = _read_balance_or_502(pda)
            if balance_before is None or balance_before < 1:
                raise CreditError(
                    402,
                    "no_credits",
                    "no prepaid credits on chain; top up at POST /topup "
                    "($0.10 for 10 credits) or pay $0.01 per evaluation at "
                    "POST /evaluate",
                )
            seller_balance_before = None
        else:
            assert token_account is not None
            assert seller_token_account is not None
            balance_before = _read_token_balance_or_502(
                token_account, Pubkey.from_string(owner_str)
            )
            if (
                balance_before is None
                or balance_before < CREDIT_UNITS_PER_EVALUATION
            ):
                raise CreditError(
                    402,
                    "no_credits",
                    "no EVALC credit token balance on chain; buy credit "
                    "tokens or pay $0.01 per evaluation at POST /evaluate",
                )
            seller_balance_before = _read_token_balance_or_502(
                seller_token_account, Pubkey.from_string(settings.pay_to)
            )
            if seller_balance_before is None:
                raise CreditError(
                    502,
                    "token_treasury_missing",
                    "seller EVALC token account does not exist",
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

        if kind == "credits":
            assert pda is not None
            balance_after = _read_balance_or_502(pda)
            if balance_after is None or balance_after != balance_before - 1:
                raise CreditError(
                    502,
                    "spend_failed",
                    f"credits balance did not drop by 1 after the spend "
                    f"(before {balance_before}, after {balance_after})",
                )
        else:
            assert token_account is not None
            assert seller_token_account is not None
            balance_after = _read_token_balance_or_502(
                token_account, Pubkey.from_string(owner_str)
            )
            seller_balance_after = _read_token_balance_or_502(
                seller_token_account, Pubkey.from_string(settings.pay_to)
            )
            expected_seller = (
                seller_balance_before
                + CREDIT_UNITS_PER_EVALUATION
                - verified["fee_units"]
            )
            # Exact deltas from the confirmed transaction meta
            # are the primary proof: buyer minus 1.00, seller plus
            # 0.99 after the withheld fee, immune to unrelated
            # transfers during judging. Balance reads are the
            # fallback when meta is unavailable: buyer drop exact,
            # seller at least (the seller account is shared, so
            # another buyer's spend landing mid evaluation must
            # not fail a spend that already succeeded on chain).
            deltas = await confirmed_token_deltas(
                signature, token_account, seller_token_account
            )
            if deltas is not None:
                expected_deltas = (
                    -CREDIT_UNITS_PER_EVALUATION,
                    CREDIT_UNITS_PER_EVALUATION - verified["fee_units"],
                )
                if deltas != expected_deltas or balance_after is None:
                    raise CreditError(
                        502,
                        "spend_failed",
                        "EVALC deltas in the confirmed transaction "
                        f"were {deltas}, expected {expected_deltas}",
                    )
            elif (
                balance_after is None
                or balance_after
                != balance_before - CREDIT_UNITS_PER_EVALUATION
                or seller_balance_after is None
                or seller_balance_after < expected_seller
            ):
                raise CreditError(
                    502,
                    "spend_failed",
                    "EVALC balances did not move as expected after the "
                    f"spend (buyer before {balance_before}, after "
                    f"{balance_after}; seller before "
                    f"{seller_balance_before}, after {seller_balance_after})",
                )
        try:
            used_signatures.add(signature)
        except OSError:
            # The spend already landed and the score is owed. A
            # store write failure must not withhold it; the signature was
            # already reserved before judging, so replay is
            # still refused.
            logger.exception("could not persist used spend signature")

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
            "paid_with": kind,
            "credits_spent": 1,
            "credits_balance": balance_after if kind == "credits" else None,
            "spend_signature": signature,
            "credits_account": verified.get("credits_account"),
            "credit_token_spent": (
                CREDIT_UNITS_PER_EVALUATION / 100 if kind == "evalc" else None
            ),
            "credit_token_balance": (
                balance_after / 100 if kind == "evalc" else None
            ),
            "credit_token_mint": verified.get("credit_token_mint"),
            "credit_token_account": verified.get("credit_token_account"),
        }
