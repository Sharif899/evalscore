"""On-chain top up: call the evalscore Anchor program's `top_up`.

The seller (ADMIN) signs a `top_up` instruction for the buyer's
credits PDA after the buyer has paid $0.10 for 10 credits through
the x402 paywall. The instruction data is built by hand from the
program IDL: the 8-byte Anchor discriminator for `top_up`, then the
amount as a little-endian u64. Accounts, in IDL order: admin
(signer, writable), credits PDA (writable), owner, system program.

Devnet only. The seller keypair never leaves this machine: it is
loaded from the local keypair file, never from the request.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import struct
import time

import httpx
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.pubkey import Pubkey
from solders.system_program import ID as SYSTEM_PROGRAM_ID
from solders.transaction import Transaction

from .config import settings

logger = logging.getLogger("evalscore.topup")

CREDITS_SEED = b"credits"
# Anchor discriminator for `top_up`: first 8 bytes of
# sha256("global:top_up"). Matches the deployed IDL.
TOP_UP_DISCRIMINATOR = hashlib.sha256(b"global:top_up").digest()[:8]

# Credits account layout: 8 discriminator + 32 owner + 8 balance + 1 bump.
CREDIT_ACCOUNT_LEN = 49
BALANCE_OFFSET = 40


class TopUpError(Exception):
    """The on-chain top up could not be completed."""


def load_seller_keypair() -> Keypair:
    """Load the seller (ADMIN) keypair from the local keypair file."""
    path = os.path.expanduser(settings.seller_keypair_path)
    with open(path, encoding="utf-8") as handle:
        secret = json.load(handle)
    if isinstance(secret, list):
        secret = bytes(secret)
    return Keypair.from_bytes(secret)


def credits_pda(owner: Pubkey, program_id: Pubkey) -> Pubkey:
    """The PDA for a user's credits account: ["credits", owner]."""
    pda, _bump = Pubkey.find_program_address(
        [CREDITS_SEED, bytes(owner)], program_id
    )
    return pda


def read_balance(rpc_url: str, pda: Pubkey) -> int | None:
    """On-chain credit balance of a PDA, or None if it has no account."""
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "getAccountInfo",
        "params": [str(pda), {"encoding": "base64", "commitment": "confirmed"}],
    }
    with httpx.Client(timeout=30.0) as client:
        reply = client.post(rpc_url, json=payload)
        reply.raise_for_status()
        value = reply.json()["result"]["value"]
    if value is None:
        return None
    data = base64.b64decode(value["data"][0])
    if len(data) < CREDIT_ACCOUNT_LEN:
        raise TopUpError(f"credits account has unexpected length {len(data)}")
    return struct.unpack_from("<Q", data, BALANCE_OFFSET)[0]


async def top_up_credits(owner_str: str) -> dict:
    """Top up one user's credits on chain. Returns the result details.

    Sends the `top_up` instruction signed by the seller keypair and
    waits until the transaction is confirmed, then reads the balance
    back from the PDA. Raises TopUpError on any failure so the
    caller can answer 502 and the x402 payment is not settled.
    """
    try:
        owner = Pubkey.from_string(owner_str)
    except Exception as exc:  # invalid base58
        raise TopUpError(f"invalid owner address: {owner_str}") from exc

    program_id = Pubkey.from_string(settings.anchor_program_id)
    seller = load_seller_keypair()
    if str(seller.pubkey()) != settings.pay_to:
        raise TopUpError("seller keypair does not match the pay-to wallet")
    pda = credits_pda(owner, program_id)
    amount = settings.topup_credits

    instruction = Instruction(
        program_id,
        TOP_UP_DISCRIMINATOR + struct.pack("<Q", amount),
        [
            AccountMeta(seller.pubkey(), is_signer=True, is_writable=True),
            AccountMeta(pda, is_signer=False, is_writable=True),
            AccountMeta(owner, is_signer=False, is_writable=False),
            AccountMeta(SYSTEM_PROGRAM_ID, is_signer=False, is_writable=False),
        ],
    )

    async with httpx.AsyncClient(timeout=60.0) as client:
        reply = await client.post(
            settings.solana_rpc_url,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "getLatestBlockhash",
                "params": [{"commitment": "confirmed"}],
            },
        )
        reply.raise_for_status()
        blockhash = Hash.from_string(
            reply.json()["result"]["value"]["blockhash"]
        )

        tx = Transaction.new_signed_with_payer(
            [instruction], seller.pubkey(), [seller], blockhash
        )
        raw = base64.b64encode(bytes(tx)).decode()
        reply = await client.post(
            settings.solana_rpc_url,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "sendTransaction",
                "params": [
                    raw,
                    {"encoding": "base64", "preflightCommitment": "confirmed"},
                ],
            },
        )
        reply.raise_for_status()
        result = reply.json()
        if result.get("error"):
            raise TopUpError(f"sendTransaction failed: {result['error']}")
        signature = result["result"]
        logger.info("top_up sent: %s for %s", signature, owner_str)

        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            reply = await client.post(
                settings.solana_rpc_url,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "getSignatureStatuses",
                    "params": [[signature], {"searchTransactionHistory": False}],
                },
            )
            reply.raise_for_status()
            status = reply.json()["result"]["value"][0]
            if status is not None:
                if status.get("err"):
                    raise TopUpError(
                        f"top_up transaction failed on chain: {status['err']}"
                    )
                if status.get("confirmationStatus") in ("confirmed", "finalized"):
                    break
            await asyncio.sleep(2)
        else:
            raise TopUpError("top_up transaction did not confirm in 60s")

    balance = read_balance(settings.solana_rpc_url, pda)
    if balance is None:
        raise TopUpError("credits account missing after confirmed top_up")
    return {
        "owner": owner_str,
        "credits_account": str(pda),
        "credits_added": amount,
        "balance": balance,
        "signature": signature,
        "explorer_url": (
            f"https://explorer.solana.com/tx/{signature}?cluster=devnet"
        ),
    }
