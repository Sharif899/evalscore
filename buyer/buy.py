#!/usr/bin/env python3
"""evalscore buyer: pays $0.01 per evaluation and prints the score.

Loads the buyer keypair from a file (default
``~/workspace/solana-bootcamp/buyer-wallet.json``), builds an x402
client with the Solana exact scheme, and POSTs to /evaluate. The
first call gets a 402; the x402 transport builds and signs the USDC
payment, retries with the payment header, and the seller settles it
on devnet. The settlement transaction signature comes back in the
``X-PAYMENT-RESPONSE`` header and is printed for explorer checks.

Two samples are sent: one grounded response (should score high) and
one with a planted invented fact (should score lower). That proves
the judge is really scoring, not returning constants.

Usage:
    python -m buyer.buy [--url http://127.0.0.1:8000] [--keypair PATH]
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import sys

import httpx
from solders.keypair import Keypair

from x402 import x402Client
from x402.http.clients import wrapHttpxWithPayment
from x402.mechanisms.svm.exact.register import register_exact_svm_client
from x402.mechanisms.svm.signers import KeypairSigner

DEVNET_RPC = "https://api.devnet.solana.com"
DEVNET_USDC_MINT = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"


def _sanitize_no_proxy_env() -> None:
    """Drop bracketed IPv6 entries from NO_PROXY (see app/config.py).

    httpx parses NO_PROXY as URL patterns when a client is built, and
    this VM's bracketed entries (``[::1]`` etc.) make that parse fail
    with ``Invalid port: ':1]'``.
    """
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


async def main() -> int:
    parser = argparse.ArgumentParser(description="Buy evalscore evaluations.")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument(
        "--keypair",
        default=os.path.expanduser(
            "~/workspace/solana-bootcamp/buyer-wallet.json"
        ),
    )
    parser.add_argument("--sample", default=None,
                        help="Run only this sample by name (grounded, planted-hallucination).")
    args = parser.parse_args()

    samples = SAMPLES
    if args.sample:
        samples = [s for s in SAMPLES if s["name"] == args.sample]
        if not samples:
            print(f"unknown sample: {args.sample}")
            return 2

    keypair = load_keypair(args.keypair)
    buyer = str(keypair.pubkey())
    print(f"buyer: {buyer}")

    before = await usdc_balance(buyer)
    print(f"buyer USDC before: {before}")

    client = x402Client()
    register_exact_svm_client(client, KeypairSigner(keypair))
    async with wrapHttpxWithPayment(client) as http:
        for sample in samples:
            body = {
                "response": sample["response"],
                "context": sample["context"],
            }
            reply = await http.post(
                f"{args.url}/evaluate", json=body, timeout=120.0
            )
            print(f"\n--- {sample['name']} ---")
            print(f"status: {reply.status_code}")
            print(f"body: {reply.text}")
            # x402 v2 settles with a PAYMENT-RESPONSE header; the
            # legacy v1 name is X-PAYMENT-RESPONSE. Read v2 first.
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
                print("settlement: (no X-PAYMENT-RESPONSE header)")

    after = await usdc_balance(buyer)
    print(f"\nbuyer USDC after: {after}")
    print(f"buyer USDC spent: {before - after:.6f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
