"""Week 3 balances and extension decode, read straight from chain.

Prints the credit token mint decoded from raw bytes (our own TLV
decoder), the RPC parsed view for cross checking, and buyer and
seller USDC and credit token balances. Read only, devnet only.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from solders.pubkey import Pubkey

from app.config import settings
from app.token2022 import (
    DEVNET_USDC_MINT,
    LEGACY_TOKEN_PROGRAM_ID,
    account_data,
    associated_token_address,
    decode_mint,
    decode_token_account_extensions,
    explorer_address,
    rpc,
    token_balance,
)

SELLER = Pubkey.from_string("CYrGRQCZZ7HQcq8ioXewD3fXSDRQvoejAiJ7oVEB2jTN")
BUYER = Pubkey.from_string("7BwN4styqm4WZCqmps4UaVPGxqeEpFjCYHyfU9acJxVm")


def main() -> int:
    rpc_url = settings.solana_rpc_url
    week3 = json.loads(
        (Path(__file__).resolve().parent.parent / "week3.json").read_text()
    )
    mint = Pubkey.from_string(week3["mint"])
    print(f"mint {mint}")
    print(explorer_address(mint))
    decoded = decode_mint(account_data(rpc_url, mint))
    print("raw TLV decode:")
    print(json.dumps(decoded, indent=2))
    parsed = rpc(
        rpc_url, "getAccountInfo",
        [str(mint), {"encoding": "jsonParsed", "commitment": "confirmed"}],
    )["value"]["data"]["parsed"]["info"]
    print("rpc parsed extensions:")
    print(json.dumps(parsed.get("extensions", []), indent=2))

    for label, owner in (("buyer", BUYER), ("seller", SELLER)):
        usdc = token_balance(
            rpc_url,
            associated_token_address(owner, DEVNET_USDC_MINT,
                                     LEGACY_TOKEN_PROGRAM_ID),
        )
        credit = token_balance(
            rpc_url, associated_token_address(owner, mint)
        )
        print(f"{label} USDC {(usdc or 0) / 10**6:.2f} "
              f"credit tokens {(credit or 0) / 100:.2f}")
        ata_data = account_data(
            rpc_url, associated_token_address(owner, mint)
        )
        if ata_data is not None:
            print(f"{label} credit account extensions "
                  f"{decode_token_account_extensions(ata_data)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
