#!/usr/bin/env python3
"""evalscore top-up buyer: pays $0.10 for 10 credits and proves it.

Loads the buyer keypair from a file (default
``~/workspace/solana-bootcamp/buyer-wallet.json``), reads the buyer's
on-chain credits balance from the PDA, then POSTs to /topup. The
first call gets a 402; the x402 transport builds and signs the USDC
payment, retries with the payment header, and the seller settles it
on devnet only after the on-chain top_up succeeds. The settlement
transaction signature comes back in the ``payment-response`` header.

Usage:
    python -m buyer.topup [--url http://127.0.0.1:8001] [--keypair PATH]
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import struct
import sys

import httpx
from solders.keypair import Keypair
from solders.pubkey import Pubkey

from x402 import x402Client
from x402.http.clients import wrapHttpxWithPayment
from x402.mechanisms.svm.exact.register import register_exact_svm_client
from x402.mechanisms.svm.signers import KeypairSigner

DEVNET_RPC = "https://api.devnet.solana.com"
DEVNET_USDC_MINT = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"
PROGRAM_ID = "EMmpTo7dpwJ3Jpnqx9wwhT9WoQfgZy47hU19gv3q7rGF"


def _sanitize_no_proxy_env() -> None:
    """Drop bracketed IPv6 entries from NO_PROXY (see app/config.py)."""
    for var in ("NO_PROXY", "no_proxy"):
        value = os.environ.get(var)
        if value:
            kept = [part for part in value.split(",") if not part.strip().startswith("[")]
            os.environ[var] = ",".join(kept)


_sanitize_no_proxy_env()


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


async def usdc_balance(owner: str) -> float:
    """Devnet USDC balance of an owner, read straight from the RPC."""
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "getTokenAccountsByOwner",
        "params": [
            owner,
            {"mint": DEVNET_USDC_MINT},
            {"encoding": "jsonParsed"},
        ],
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        reply = await client.post(DEVNET_RPC, json=payload)
        reply.raise_for_status()
        accounts = reply.json()["result"]["value"]
    total = 0.0
    for account in accounts:
        total += float(
            account["account"]["data"]["parsed"]["info"]["tokenAmount"][
                "uiAmount"
            ]
        )
    return total


async def credits_balance(pda: Pubkey) -> int | None:
    """On-chain credits balance of a PDA, or None if it has no account."""
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "getAccountInfo",
        "params": [str(pda), {"encoding": "base64", "commitment": "confirmed"}],
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        reply = await client.post(DEVNET_RPC, json=payload)
        reply.raise_for_status()
        value = reply.json()["result"]["value"]
    if value is None:
        return None
    data = base64.b64decode(value["data"][0])
    return struct.unpack_from("<Q", data, 40)[0]


async def main() -> int:
    parser = argparse.ArgumentParser(description="Buy evalscore credits.")
    parser.add_argument("--url", default="http://127.0.0.1:8001")
    parser.add_argument(
        "--keypair",
        default=os.path.expanduser(
            "~/workspace/solana-bootcamp/buyer-wallet.json"
        ),
    )
    args = parser.parse_args()

    keypair = load_keypair(args.keypair)
    buyer = str(keypair.pubkey())
    pda = credits_pda(keypair.pubkey())
    print(f"buyer: {buyer}")
    print(f"credits PDA: {pda}")

    before_usdc = await usdc_balance(buyer)
    before_credits = await credits_balance(pda)
    print(f"buyer USDC before: {before_usdc}")
    print(f"buyer credits before: {before_credits}")

    client = x402Client()
    register_exact_svm_client(client, KeypairSigner(keypair))
    async with wrapHttpxWithPayment(client) as http:
        reply = await http.post(
            f"{args.url}/topup", json={"owner": buyer}, timeout=120.0
        )
        print(f"\nstatus: {reply.status_code}")
        print(f"body: {reply.text}")
        payment_response = reply.headers.get(
            "payment-response"
        ) or reply.headers.get("x-payment-response")
        if payment_response:
            decoded = json.loads(base64.b64decode(payment_response))
            print(f"settlement: {json.dumps(decoded, indent=2)}")
            tx = decoded.get("transaction") or decoded.get("txHash") or ""
            if tx:
                print(
                    "explorer: "
                    f"https://explorer.solana.com/tx/{tx}?cluster=devnet"
                )
        else:
            print("settlement: (no payment-response header)")

    after_usdc = await usdc_balance(buyer)
    after_credits = await credits_balance(pda)
    print(f"\nbuyer USDC after: {after_usdc}")
    print(f"buyer USDC spent: {before_usdc - after_usdc:.6f}")
    print(f"buyer credits after: {after_credits}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
