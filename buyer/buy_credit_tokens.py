"""Week 3 buy flow: pay devnet USDC, receive credit tokens.

One atomic transaction, signed by buyer and seller:

1. Create the buyer's credit token ATA if needed (seller pays).
2. TransferChecked $0.10 devnet USDC buyer to seller.
3. The Anchor program mints 10.00 credit tokens to the buyer,
   signed by the seller as ADMIN and by the program PDA as mint
   authority through CPI.

Atomic means the buyer cannot pay without receiving tokens and
tokens cannot be minted without the payment in the same
transaction. That is stronger than the Week 2 x402 top up, where
payment settlement and the credit top up are two steps the
seller has to keep consistent. Devnet only.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from solders.pubkey import Pubkey
from solders.transaction import Transaction

from app.config import settings
from app.token2022 import (
    DEVNET_USDC_MINT,
    LEGACY_TOKEN_PROGRAM_ID,
    USDC_DECIMALS,
    associated_token_address,
    create_ata_idempotent_ix,
    explorer_tx,
    latest_blockhash,
    mint_credit_tokens_ix,
    send_and_confirm,
    token_balance,
    transfer_checked_ix,
)
from app.topup import load_seller_keypair
from buyer.buy import load_keypair
import os

PRICE_USDC_UNITS = 100_000  # $0.10
CREDIT_UNITS = 10_00  # 10.00 credit tokens


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--credits", type=int, default=10,
                        help="whole credits to buy, $0.01 each")
    args = parser.parse_args()
    if not 1 <= args.credits <= 100:
        parser.error("credits must be between 1 and 100")

    rpc_url = settings.solana_rpc_url
    week3 = json.loads(
        (Path(__file__).resolve().parent.parent / "week3.json").read_text()
    )
    mint = Pubkey.from_string(week3["mint"])
    program_id = Pubkey.from_string(settings.anchor_program_id)
    seller = load_seller_keypair()
    buyer = load_keypair(os.path.expanduser(
        "~/workspace/solana-bootcamp/buyer-wallet.json"))

    buyer_usdc = associated_token_address(
        buyer.pubkey(), DEVNET_USDC_MINT, LEGACY_TOKEN_PROGRAM_ID
    )
    seller_usdc = associated_token_address(
        seller.pubkey(), DEVNET_USDC_MINT, LEGACY_TOKEN_PROGRAM_ID
    )
    buyer_credit = associated_token_address(buyer.pubkey(), mint)

    price = args.credits * 10_000  # $0.01 in USDC base units
    units = args.credits * 100
    before_usdc = token_balance(rpc_url, buyer_usdc)
    before_credit = token_balance(rpc_url, buyer_credit) or 0
    print(f"buyer USDC before {before_usdc / 10**USDC_DECIMALS:.2f}")
    print(f"buyer credit tokens before {before_credit / 100:.2f}")
    if before_usdc is None or before_usdc < price:
        print("buyer does not hold enough devnet USDC")
        return 1

    tx = Transaction.new_signed_with_payer(
        [
            create_ata_idempotent_ix(seller.pubkey(), buyer.pubkey(), mint),
            transfer_checked_ix(
                buyer_usdc, DEVNET_USDC_MINT, seller_usdc,
                buyer.pubkey(), price, USDC_DECIMALS,
            ),
            mint_credit_tokens_ix(
                program_id, seller.pubkey(), mint,
                buyer_credit, buyer.pubkey(), units,
            ),
        ],
        seller.pubkey(),
        [seller, buyer],
        latest_blockhash(rpc_url),
    )
    signature = send_and_confirm(rpc_url, tx)
    after_usdc = token_balance(rpc_url, buyer_usdc)
    after_credit = token_balance(rpc_url, buyer_credit)
    print(f"bought {args.credits} credits for ${args.credits / 100:.2f} USDC")
    print(f"buyer USDC after {after_usdc / 10**USDC_DECIMALS:.2f}")
    print(f"buyer credit tokens after {after_credit / 100:.2f}")
    print(explorer_tx(signature))
    assert after_usdc == before_usdc - price
    assert after_credit == before_credit + units
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
