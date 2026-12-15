#!/usr/bin/env python3
"""evalscore credit buyer: evaluate from prepaid credits, fall back to $0.01.

Loads the buyer keypair (default
``~/workspace/solana-bootcamp/buyer-wallet.json``), reads the
buyer's on-chain credits balance, and:

- balance 1 or more: builds a spend transaction signed by the
  buyer and POSTs it to /evaluate/credits. The server verifies
  the spend, judges, then submits it. The balance must drop by
  exactly 1, and no USDC is spent.
- balance 0 or no credits account (or the credits endpoint
  answers 402 no_credits): POSTs to /evaluate through the x402
  client instead and pays $0.01 in devnet USDC, exactly like
  buyer/buy.py.

The buyer signs the spend themselves; the server never sees the
buyer's key. The buyer also pays the spend transaction fee
(about 5000 lamports).

Usage:
    python -m buyer.evaluate [--url http://127.0.0.1:8001] [--keypair PATH]
    python -m buyer.evaluate --sample planted-hallucination
    python -m buyer.evaluate --pay-with evalc --sample grounded

With --pay-with evalc the buyer signs a 1.00 EVALC
TransferCheckedWithFee to the seller instead of a PDA spend.
The server verifies it, judges, then submits it. The seller
receives 0.99 and 0.01 is withheld as the transfer fee.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import os
import struct

import httpx
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.pubkey import Pubkey
from solders.transaction import Transaction

from x402 import x402Client
from x402.http.clients import wrapHttpxWithPayment
from x402.mechanisms.svm.exact.register import register_exact_svm_client
from x402.mechanisms.svm.signers import KeypairSigner

DEVNET_RPC = "https://api.devnet.solana.com"
DEVNET_USDC_MINT = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"
PROGRAM_ID = "EMmpTo7dpwJ3Jpnqx9wwhT9WoQfgZy47hU19gv3q7rGF"
SELLER = "CYrGRQCZZ7HQcq8ioXewD3fXSDRQvoejAiJ7oVEB2jTN"
EVALC_MINT = "FbakDJikCet3bqqZzrAhkhbM1Z6qnxJtaver5eTTH5pZ"
# Anchor discriminator for `spend`: first 8 bytes of
# sha256("global:spend"). Matches the deployed IDL.
SPEND_DISCRIMINATOR = hashlib.sha256(b"global:spend").digest()[:8]


def _sanitize_no_proxy_env() -> None:
    """Drop bracketed IPv6 entries from NO_PROXY (see app/config.py)."""
    for var in ("NO_PROXY", "no_proxy"):
        value = os.environ.get(var)
        if value:
            kept = [part for part in value.split(",") if not part.strip().startswith("[")]
            os.environ[var] = ",".join(kept)


_sanitize_no_proxy_env()

SAMPLES = [
    {
        "name": "grounded",
        "context": (
            "The Eiffel Tower is located in Paris, France, and was "
            "completed in 1889 for the World's Fair."
        ),
        "response": (
            "The Eiffel Tower is in Paris, France. It was completed in 1889."
        ),
    },
    {
        "name": "planted-hallucination",
        "context": (
            "The Eiffel Tower is located in Paris, France, and was "
            "completed in 1889 for the World's Fair."
        ),
        "response": (
            "The Eiffel Tower is in Paris, France. It was completed in "
            "1889, stands 1,024 metres tall, and was designed by "
            "Leonardo da Vinci."
        ),
    },
]


def load_keypair(path: str) -> Keypair:
    with open(path, "r", encoding="utf-8") as handle:
        secret = json.load(handle)
    if isinstance(secret, list):
        secret = bytes(secret)
    return Keypair.from_bytes(secret)


def credits_pda(owner: Pubkey) -> Pubkey:
    pda, _bump = Pubkey.find_program_address(
        [b"credits", bytes(owner)], Pubkey.from_string(PROGRAM_ID)
    )
    return pda


async def rpc(method: str, params: list) -> object:
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": method,
        "params": params,
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        reply = await client.post(DEVNET_RPC, json=payload)
        reply.raise_for_status()
        result = reply.json()
    if result.get("error"):
        raise RuntimeError(f"{method} failed: {result['error']}")
    # Most Solana RPC methods wrap their answer in result.value.
    outcome = result["result"]
    if isinstance(outcome, dict) and "value" in outcome:
        return outcome["value"]
    return outcome


async def usdc_balance(owner: str) -> float:
    """Devnet USDC balance of an owner, read straight from the RPC."""
    accounts = await rpc(
        "getTokenAccountsByOwner",
        [owner, {"mint": DEVNET_USDC_MINT}, {"encoding": "jsonParsed"}],
    )
    total = 0.0
    assert isinstance(accounts, list)
    for account in accounts:
        total += float(
            account["account"]["data"]["parsed"]["info"]["tokenAmount"][
                "uiAmount"
            ]
        )
    return total


async def credits_balance(pda: Pubkey) -> int | None:
    """On-chain credits balance of a PDA, or None if it has no account."""
    value = await rpc(
        "getAccountInfo", [str(pda), {"encoding": "base64", "commitment": "confirmed"}]
    )
    assert isinstance(value, dict) or value is None
    if value is None:
        return None
    data = base64.b64decode(value["data"][0])
    return struct.unpack_from("<Q", data, 40)[0]


async def build_spend_tx(keypair: Keypair, pda: Pubkey) -> str:
    """A signed spend transaction for 1 credit, base64 encoded.

    One instruction, spend, accounts [credits PDA, owner], fee
    payer is the owner. Built on a fresh blockhash so it cannot
    be stale by the time the server submits it.
    """
    blockhash = await rpc("getLatestBlockhash", [{"commitment": "confirmed"}])
    assert isinstance(blockhash, dict)
    instruction = Instruction(
        Pubkey.from_string(PROGRAM_ID),
        SPEND_DISCRIMINATOR,
        [
            AccountMeta(pda, is_signer=False, is_writable=True),
            AccountMeta(keypair.pubkey(), is_signer=True, is_writable=False),
        ],
    )
    tx = Transaction.new_signed_with_payer(
        [instruction],
        keypair.pubkey(),
        [keypair],
        Hash.from_string(blockhash["blockhash"]),
    )
    return base64.b64encode(bytes(tx)).decode()


async def evalc_balance(owner: Pubkey) -> int | None:
    """EVALC base unit balance of the owner's token account."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from app.token2022 import associated_token_address, token_balance

    ata = associated_token_address(owner, Pubkey.from_string(EVALC_MINT))
    return token_balance(DEVNET_RPC, ata)


async def build_evalc_tx(keypair: Keypair) -> str:
    """A signed 1.00 EVALC transfer to the seller, base64 encoded.

    Exactly one TransferCheckedWithFee instruction, fee 0.01
    stated in the instruction, fee payer is the buyer. This is
    the transaction POST /evaluate/credits verifies and submits
    after judging.
    """
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from app.token2022 import (
        associated_token_address,
        transfer_checked_with_fee_ix,
    )

    mint = Pubkey.from_string(EVALC_MINT)
    instruction = transfer_checked_with_fee_ix(
        associated_token_address(keypair.pubkey(), mint),
        mint,
        associated_token_address(Pubkey.from_string(SELLER), mint),
        keypair.pubkey(),
        100,
        2,
        1,
    )
    blockhash = await rpc("getLatestBlockhash", [{"commitment": "confirmed"}])
    assert isinstance(blockhash, dict)
    tx = Transaction.new_signed_with_payer(
        [instruction],
        keypair.pubkey(),
        [keypair],
        Hash.from_string(blockhash["blockhash"]),
    )
    return base64.b64encode(bytes(tx)).decode()


async def evaluate_with_usdc(
    url: str, keypair: Keypair, sample: dict
) -> dict:
    """Pay $0.01 through x402 and return the score body."""
    client = x402Client()
    register_exact_svm_client(client, KeypairSigner(keypair))
    async with wrapHttpxWithPayment(client) as http:
        reply = await http.post(
            f"{url}/evaluate",
            json={"response": sample["response"], "context": sample["context"]},
            timeout=120.0,
        )
    print(f"status: {reply.status_code}")
    print(f"body: {reply.text}")
    payment_response = reply.headers.get("payment-response") or reply.headers.get(
        "x-payment-response"
    )
    if payment_response:
        decoded = json.loads(base64.b64decode(payment_response))
        tx = decoded.get("transaction") or decoded.get("txHash") or ""
        if tx:
            print(
                "settlement explorer: "
                f"https://explorer.solana.com/tx/{tx}?cluster=devnet"
            )
    return {"status": reply.status_code, "body": reply.text}


async def main() -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate from prepaid credits, fall back to $0.01."
    )
    parser.add_argument("--url", default="http://127.0.0.1:8001")
    parser.add_argument(
        "--keypair",
        default=os.path.expanduser(
            "~/workspace/solana-bootcamp/buyer-wallet.json"
        ),
    )
    parser.add_argument(
        "--pay-with",
        choices=["credits", "evalc"],
        default="credits",
        help="prepaid instrument: PDA credits (default) or EVALC token",
    )
    parser.add_argument(
        "--sample",
        default=None,
        help="Run only this sample by name (grounded, planted-hallucination).",
    )
    args = parser.parse_args()

    samples = SAMPLES
    if args.sample:
        samples = [s for s in SAMPLES if s["name"] == args.sample]
        if not samples:
            print(f"unknown sample: {args.sample}")
            return 2

    keypair = load_keypair(args.keypair)
    buyer = str(keypair.pubkey())
    pda = credits_pda(keypair.pubkey())
    print(f"buyer: {buyer}")
    print(f"credits PDA: {pda}")

    before_usdc = await usdc_balance(buyer)
    before_credits = await credits_balance(pda)
    print(f"buyer USDC before: {before_usdc}")
    print(f"buyer credits before: {before_credits}")

    for sample in samples:
        print(f"\n--- {sample['name']} ---")
        used_credits = False
        before_evalc = await evalc_balance(keypair.pubkey())
        can_pay = (
            before_evalc is not None and before_evalc >= 100
            if args.pay_with == "evalc"
            else before_credits is not None and before_credits >= 1
        )
        if args.pay_with == "evalc":
            print(f"buyer EVALC before: {(before_evalc or 0) / 100:.2f}")
        if can_pay:
            spend_tx = (
                await build_evalc_tx(keypair)
                if args.pay_with == "evalc"
                else await build_spend_tx(keypair, pda)
            )
            async with httpx.AsyncClient(timeout=120.0) as http:
                reply = await http.post(
                    f"{args.url}/evaluate/credits",
                    json={
                        "response": sample["response"],
                        "context": sample["context"],
                        "owner": buyer,
                        "spend_tx": spend_tx,
                    },
                )
            print(f"status: {reply.status_code}")
            print(f"body: {reply.text}")
            if reply.status_code == 200:
                used_credits = True
                body = reply.json()
                print(
                    "spend explorer: "
                    f"https://explorer.solana.com/tx/{body['spend_signature']}?cluster=devnet"
                )
            elif reply.status_code == 402:
                print("credits endpoint says no credits; falling back to USDC")
            else:
                print("credits evaluation failed; not falling back")
                return 1
        if not used_credits:
            print("falling back to $0.01 x402 evaluation")
            result = await evaluate_with_usdc(args.url, keypair, sample)
            if result["status"] != 200:
                return 1
        # Re-read the balance so the next sample sees the new state.
        before_credits = await credits_balance(pda)
        if args.pay_with == "evalc":
            after_evalc = await evalc_balance(keypair.pubkey())
            print(f"buyer EVALC after: {(after_evalc or 0) / 100:.2f}")

    after_usdc = await usdc_balance(buyer)
    after_credits = await credits_balance(pda)
    print(f"\nbuyer USDC after: {after_usdc}")
    print(f"buyer USDC spent: {before_usdc - after_usdc:.6f}")
    print(f"buyer credits after: {after_credits}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
