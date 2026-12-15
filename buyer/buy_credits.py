"""Week 3 Exercise 2 buyer: buy PDA credits through buy_credits.

The buyer signs one transaction holding one instruction. The
Anchor program moves the USDC to the seller treasury by CPI and
adds the credits in the same transaction. The seller does not
sign and does not need to be online. Devnet only.

Usage:
    python -m buyer.buy_credits [--credits 10]
"""

from __future__ import annotations

import argparse
import hashlib
import os
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from solders.instruction import AccountMeta, Instruction
from solders.pubkey import Pubkey
from solders.system_program import ID as SYSTEM_PROGRAM_ID
from solders.transaction import Transaction

from app.config import settings
from app.token2022 import (
    DEVNET_USDC_MINT,
    LEGACY_TOKEN_PROGRAM_ID,
    USDC_DECIMALS,
    associated_token_address,
    explorer_tx,
    latest_blockhash,
    send_and_confirm,
    token_balance,
)
from app.topup import credits_pda, read_balance
from buyer.buy import load_keypair

BUY_CREDITS_DISCRIMINATOR = hashlib.sha256(b"global:buy_credits").digest()[:8]
USDC_BASE_UNITS_PER_CREDIT = 10_000


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--credits", type=int, default=10, help="credits to buy, $0.01 each"
    )
    parser.add_argument(
        "--keypair",
        default=os.path.expanduser(
            "~/workspace/solana-bootcamp/buyer-wallet.json"
        ),
    )
    args = parser.parse_args()
    if not 1 <= args.credits <= 1000:
        parser.error("credits must be between 1 and 1000")

    rpc_url = settings.solana_rpc_url
    program_id = Pubkey.from_string(settings.anchor_program_id)
    seller = Pubkey.from_string(settings.pay_to)
    buyer = load_keypair(args.keypair)
    buyer_usdc = associated_token_address(
        buyer.pubkey(), DEVNET_USDC_MINT, LEGACY_TOKEN_PROGRAM_ID
    )
    treasury_usdc = associated_token_address(
        seller, DEVNET_USDC_MINT, LEGACY_TOKEN_PROGRAM_ID
    )
    pda = credits_pda(buyer.pubkey(), program_id)
    price = args.credits * USDC_BASE_UNITS_PER_CREDIT

    before_usdc = token_balance(rpc_url, buyer_usdc)
    before_treasury = token_balance(rpc_url, treasury_usdc)
    before_credits = read_balance(rpc_url, pda)
    print(f"buyer {buyer.pubkey()}")
    print(f"seller treasury {seller}")
    print(f"credits PDA {pda}")
    print(f"buyer USDC before {(before_usdc or 0) / 10**USDC_DECIMALS:.2f}")
    print(
        f"treasury USDC before {(before_treasury or 0) / 10**USDC_DECIMALS:.2f}"
    )
    print(f"buyer credits before {before_credits}")
    if before_usdc is None or before_usdc < price:
        print("buyer does not hold enough devnet USDC")
        return 1

    instruction = Instruction(
        program_id,
        BUY_CREDITS_DISCRIMINATOR + struct.pack("<Q", args.credits),
        [
            AccountMeta(buyer.pubkey(), is_signer=True, is_writable=True),
            AccountMeta(DEVNET_USDC_MINT, is_signer=False, is_writable=False),
            AccountMeta(buyer_usdc, is_signer=False, is_writable=True),
            AccountMeta(treasury_usdc, is_signer=False, is_writable=True),
            AccountMeta(pda, is_signer=False, is_writable=True),
            AccountMeta(
                LEGACY_TOKEN_PROGRAM_ID, is_signer=False, is_writable=False
            ),
            AccountMeta(SYSTEM_PROGRAM_ID, is_signer=False, is_writable=False),
        ],
    )
    tx = Transaction.new_signed_with_payer(
        [instruction], buyer.pubkey(), [buyer], latest_blockhash(rpc_url)
    )
    signature = send_and_confirm(rpc_url, tx)

    after_usdc = token_balance(rpc_url, buyer_usdc)
    after_treasury = token_balance(rpc_url, treasury_usdc)
    after_credits = read_balance(rpc_url, pda)
    print(
        f"bought {args.credits} credits for "
        f"${price / 10**USDC_DECIMALS:.2f} USDC"
    )
    print(f"buyer USDC after {after_usdc / 10**USDC_DECIMALS:.2f}")
    print(f"treasury USDC after {after_treasury / 10**USDC_DECIMALS:.2f}")
    print(f"buyer credits after {after_credits}")
    print(explorer_tx(signature))
    assert after_usdc == before_usdc - price
    assert after_treasury == (before_treasury or 0) + price
    assert after_credits == (before_credits or 0) + args.credits
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
