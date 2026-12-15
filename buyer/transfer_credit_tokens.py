"""Week 3 transfer proof: move credit tokens, fee withheld.

Transfers 1.00 credit token from buyer to seller with
TransferCheckedWithFee. The expected fee (1 percent, so 0.01)
is stated in the instruction; Token 2022 rejects the transfer
if the real fee differs, so a fee change can never surprise the
sender. The seller receives 0.99 and 0.01 is withheld in the
seller token account, collectable by the withdraw withheld
authority (the seller wallet). Devnet only.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from solders.pubkey import Pubkey
from solders.transaction import Transaction

from app.config import settings
from app.token2022 import (
    CREDIT_DECIMALS,
    TRANSFER_FEE_BASIS_POINTS,
    TRANSFER_FEE_MAXIMUM,
    associated_token_address,
    create_ata_idempotent_ix,
    explorer_tx,
    latest_blockhash,
    send_and_confirm,
    token_balance,
    transfer_checked_with_fee_ix,
    transfer_fee,
)
from app.topup import load_seller_keypair
from buyer.buy import load_keypair


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--amount", type=float, default=1.0,
                        help="credit tokens to transfer")
    args = parser.parse_args()
    units = round(args.amount * 100)
    if units <= 0:
        parser.error("amount must be positive")

    rpc_url = settings.solana_rpc_url
    week3 = json.loads(
        (Path(__file__).resolve().parent.parent / "week3.json").read_text()
    )
    mint = Pubkey.from_string(week3["mint"])
    seller = load_seller_keypair()
    buyer = load_keypair(
        os.path.expanduser("~/workspace/solana-bootcamp/buyer-wallet.json")
    )
    buyer_credit = associated_token_address(buyer.pubkey(), mint)
    seller_credit = associated_token_address(seller.pubkey(), mint)
    fee = transfer_fee(units, TRANSFER_FEE_BASIS_POINTS, TRANSFER_FEE_MAXIMUM)

    before_buyer = token_balance(rpc_url, buyer_credit) or 0
    before_seller = token_balance(rpc_url, seller_credit) or 0
    print(f"buyer credit before {before_buyer / 100:.2f}")
    print(f"seller credit before {before_seller / 100:.2f}")
    print(f"transfer {units / 100:.2f}, expected fee {fee / 100:.2f}, "
          f"seller receives {(units - fee) / 100:.2f}")
    if before_buyer < units:
        print("buyer does not hold enough credit tokens; buy first")
        return 1

    tx = Transaction.new_signed_with_payer(
        [
            create_ata_idempotent_ix(buyer.pubkey(), seller.pubkey(), mint),
            transfer_checked_with_fee_ix(
                buyer_credit, mint, seller_credit,
                buyer.pubkey(), units, CREDIT_DECIMALS, fee,
            ),
        ],
        buyer.pubkey(),
        [buyer],
        latest_blockhash(rpc_url),
    )
    signature = send_and_confirm(rpc_url, tx)
    after_buyer = token_balance(rpc_url, buyer_credit)
    after_seller = token_balance(rpc_url, seller_credit)
    print(f"buyer credit after {after_buyer / 100:.2f}")
    print(f"seller credit after {after_seller / 100:.2f}")
    print(explorer_tx(signature))
    assert after_buyer == before_buyer - units
    assert after_seller == before_seller + units - fee
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
