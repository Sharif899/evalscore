#!/usr/bin/env python3
"""Create the seller's associated token account (ATA) for devnet USDC.

One-time setup. The x402 facilitator's exact scheme on Solana
settles into the seller's ATA for the payment mint; if the ATA does
not exist, settlement fails with
``invalid_exact_svm_recipient_ata_missing`` and the buyer is not
charged. Creating the ATA costs a small SOL rent deposit from the
seller wallet (about 0.002 SOL, reclaimable by closing the ATA).

The script never prints the keypair. It reads the seller keypair
from ``SELLER_KEYPAIR`` or the default devnet wallet path.

Usage:
    python scripts/create_seller_ata.py [--keypair PATH] [--owner ADDRESS]
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import time

import httpx
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.message import MessageV0
from solders.pubkey import Pubkey
from solders.system_program import ID as SYSTEM_PROGRAM_ID
from solders.transaction import VersionedTransaction

DEVNET_RPC = "https://api.devnet.solana.com"
DEVNET_USDC_MINT = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"
TOKEN_PROGRAM_ID = Pubkey.from_string(
    "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
)
ASSOCIATED_TOKEN_PROGRAM_ID = Pubkey.from_string(
    "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"
)


def derive_ata(owner: Pubkey, mint: Pubkey) -> Pubkey:
    address, _ = Pubkey.find_program_address(
        [bytes(owner), bytes(TOKEN_PROGRAM_ID), bytes(mint)],
        ASSOCIATED_TOKEN_PROGRAM_ID,
    )
    return address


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


def rpc(method: str, params: list) -> dict:
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    with httpx.Client(timeout=30.0) as client:
        reply = client.post(DEVNET_RPC, json=payload)
        reply.raise_for_status()
        body = reply.json()
    if body.get("error"):
        raise RuntimeError(f"RPC {method} failed: {body['error']}")
    return body["result"]


def main() -> int:
    parser = argparse.ArgumentParser(description="Create the seller USDC ATA.")
    parser.add_argument(
        "--keypair",
        default=os.environ.get(
            "SELLER_KEYPAIR",
            os.path.expanduser(
                "~/workspace/solana-bootcamp/devnet-wallet.json"
            ),
        ),
    )
    parser.add_argument("--owner", default=None)
    args = parser.parse_args()

    _sanitize_no_proxy_env()

    with open(args.keypair, "r", encoding="utf-8") as handle:
        secret = json.load(handle)
    keypair = Keypair.from_bytes(bytes(secret))
    owner = Pubkey.from_string(args.owner) if args.owner else keypair.pubkey()
    mint = Pubkey.from_string(DEVNET_USDC_MINT)
    ata = derive_ata(owner, mint)
    print(f"owner: {owner}")
    print(f"mint: {mint}")
    print(f"ata: {ata}")

    existing = rpc("getAccountInfo", [str(ata), {"encoding": "base64"}])
    if existing["value"] is not None:
        print("ATA already exists. Nothing to do.")
        return 0

    blockhash = rpc("getLatestBlockhash", [{"commitment": "confirmed"}])["value"][
        "blockhash"
    ]
    instruction = Instruction(
        program_id=ASSOCIATED_TOKEN_PROGRAM_ID,
        accounts=[
            AccountMeta(keypair.pubkey(), is_signer=True, is_writable=True),
            AccountMeta(ata, is_signer=False, is_writable=True),
            AccountMeta(owner, is_signer=False, is_writable=False),
            AccountMeta(mint, is_signer=False, is_writable=False),
            AccountMeta(SYSTEM_PROGRAM_ID, is_signer=False, is_writable=False),
            AccountMeta(TOKEN_PROGRAM_ID, is_signer=False, is_writable=False),
        ],
        data=b"",
    )
    message = MessageV0.try_compile(
        payer=keypair.pubkey(),
        instructions=[instruction],
        address_lookup_table_accounts=[],
        recent_blockhash=Hash.from_string(blockhash),
    )
    tx = VersionedTransaction(message, [keypair])
    raw = base64.b64encode(bytes(tx)).decode("ascii")
    signature = rpc(
        "sendTransaction",
        [raw, {"encoding": "base64", "preflightCommitment": "confirmed"}],
    )
    print(f"signature: {signature}")
    print(
        "explorer: "
        f"https://explorer.solana.com/tx/{signature}?cluster=devnet"
    )
    for _ in range(30):
        statuses = rpc(
            "getSignatureStatuses", [[signature], {"searchTransactionHistory": True}]
        )["value"]
        status = statuses[0] if statuses else None
        if status and status.get("confirmationStatus") in ("confirmed", "finalized"):
            if status.get("err"):
                raise RuntimeError(f"Transaction failed: {status['err']}")
            print(f"confirmed: {status['confirmationStatus']}")
            return 0
        time.sleep(1)
    raise RuntimeError("Timed out waiting for confirmation")


if __name__ == "__main__":
    raise SystemExit(main())
