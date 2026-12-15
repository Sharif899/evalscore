"""Week 3 setup, run once: create the evalscore credit token.

Token 2022 mint, decimals 2, transfer fee extension (1 percent,
maximum 1.00 token) and metadata pointer plus token metadata
(name evalscore credit, symbol EVALC) stored in the mint.

Bootstrap note: initializing token metadata requires the mint
authority to sign, and a PDA cannot sign a client transaction.
So the mint starts with the seller as mint authority, metadata
is initialized, and the last instruction in the same atomic
transaction hands mint authority to the Anchor program PDA
(seeds ["mint_authority"]). After this transaction no wallet can
mint; only the program's mint_credit_tokens instruction can,
and only with the seller signer after payment. The transfer fee
authorities stay with the seller wallet so the fee can be
governed and withheld fees collected. That trust point is
documented in the README.

Writes public facts to week3.json beside the project root.
Devnet only. The mint keypair is generated in memory and never
saved: after creation nothing needs it.
"""

from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.pubkey import Pubkey
from solders.system_program import ID as SYSTEM_PROGRAM_ID
from solders.transaction import Transaction

from app.config import settings
from app.token2022 import (
    CREDIT_DECIMALS,
    TOKEN_2022_PROGRAM_ID,
    TRANSFER_FEE_BASIS_POINTS,
    TRANSFER_FEE_MAXIMUM,
    _coption_pubkey_bytes,
    account_data,
    decode_mint,
    explorer_address,
    explorer_tx,
    latest_blockhash,
    mint_authority_pda,
    rpc,
    send_and_confirm,
)
from app.topup import load_seller_keypair

# 165 padded base + 1 account type + transfer fee TLV (4 + 108)
# + metadata pointer TLV (4 + 64). Verified against a devnet mint
# created with the spl-token CLI with the same extensions.
MINT_SPACE = 346
NAME, SYMBOL, URI = (
    "evalscore credit",
    "EVALC",
    "https://github.com/Sharif899/evalscore",
)
OUT = Path(__file__).resolve().parent.parent / "week3.json"


def rent_exempt(rpc_url: str, space: int) -> int:
    return rpc(rpc_url, "getMinimumBalanceForRentExemption", [space])


def main() -> int:
    rpc_url = settings.solana_rpc_url
    if OUT.exists():
        saved = json.loads(OUT.read_text())
        if account_data(rpc_url, Pubkey.from_string(saved["mint"])) is not None:
            print(f"credit token already exists: {saved['mint']}")
            print(explorer_address(saved["mint"]))
            return 0

    seller = load_seller_keypair()
    program_id = Pubkey.from_string(settings.anchor_program_id)
    pda = mint_authority_pda(program_id)
    mint = Keypair()
    print(f"mint {mint.pubkey()}")
    print(f"mint authority after bootstrap (program PDA) {pda}")

    lamports = rent_exempt(rpc_url, MINT_SPACE)
    # Extra rent for the token metadata TLV the mint grows by
    # when metadata initializes (realloc). Overpaying rent is
    # harmless; underpaying fails the initialization.
    metadata_top_up = rent_exempt(rpc_url, 640) - lamports

    create_account = Instruction(
        SYSTEM_PROGRAM_ID,
        struct.pack("<IQQ", 0, lamports, MINT_SPACE)
        + bytes(TOKEN_2022_PROGRAM_ID),
        [
            AccountMeta(seller.pubkey(), is_signer=True, is_writable=True),
            AccountMeta(mint.pubkey(), is_signer=True, is_writable=True),
        ],
    )
    init_transfer_fee = Instruction(
        TOKEN_2022_PROGRAM_ID,
        bytes([26, 0])
        + _coption_pubkey_bytes(seller.pubkey())
        + _coption_pubkey_bytes(seller.pubkey())
        + struct.pack("<HQ", TRANSFER_FEE_BASIS_POINTS, TRANSFER_FEE_MAXIMUM),
        [AccountMeta(mint.pubkey(), is_signer=False, is_writable=True)],
    )
    # MetadataPointer extension is instruction 39, sub 0, and its
    # authorities are OptionalNonZeroPubkey: raw 32 bytes each,
    # no COption tag. Verified from a spl-token CLI devnet tx.
    init_metadata_pointer = Instruction(
        TOKEN_2022_PROGRAM_ID,
        bytes([39, 0]) + bytes(seller.pubkey()) + bytes(mint.pubkey()),
        [AccountMeta(mint.pubkey(), is_signer=False, is_writable=True)],
    )
    init_mint = Instruction(
        TOKEN_2022_PROGRAM_ID,
        bytes([20, CREDIT_DECIMALS])
        + bytes(seller.pubkey())
        + _coption_pubkey_bytes(None),
        [AccountMeta(mint.pubkey(), is_signer=False, is_writable=True)],
    )
    top_up_rent = Instruction(
        SYSTEM_PROGRAM_ID,
        struct.pack("<IQ", 2, metadata_top_up),
        [
            AccountMeta(seller.pubkey(), is_signer=True, is_writable=True),
            AccountMeta(mint.pubkey(), is_signer=False, is_writable=True),
        ],
    )

    def length_prefixed(text: str) -> bytes:
        raw = text.encode()
        return struct.pack("<I", len(raw)) + raw

    # Token metadata initialize carries an 8 byte discriminator
    # (d2e11ea258b84d8d), verified from a spl-token CLI devnet tx.
    init_metadata = Instruction(
        TOKEN_2022_PROGRAM_ID,
        bytes.fromhex("d2e11ea258b84d8d")
        + length_prefixed(NAME)
        + length_prefixed(SYMBOL)
        + length_prefixed(URI),
        [
            AccountMeta(mint.pubkey(), is_signer=False, is_writable=True),
            AccountMeta(seller.pubkey(), is_signer=True, is_writable=False),
            AccountMeta(mint.pubkey(), is_signer=False, is_writable=False),
            AccountMeta(seller.pubkey(), is_signer=True, is_writable=False),
        ],
    )
    # SetAuthority (6), authority type 0 = MintTokens, to the PDA.
    hand_over_mint_authority = Instruction(
        TOKEN_2022_PROGRAM_ID,
        bytes([6, 0]) + _coption_pubkey_bytes(pda),
        [
            AccountMeta(mint.pubkey(), is_signer=False, is_writable=True),
            AccountMeta(seller.pubkey(), is_signer=True, is_writable=False),
        ],
    )

    tx = Transaction.new_signed_with_payer(
        [
            create_account,
            init_transfer_fee,
            init_metadata_pointer,
            init_mint,
            top_up_rent,
            init_metadata,
            hand_over_mint_authority,
        ],
        seller.pubkey(),
        [seller, mint],
        latest_blockhash(rpc_url),
    )
    signature = send_and_confirm(rpc_url, tx)
    print(f"created {explorer_tx(signature)}")

    data = account_data(rpc_url, mint.pubkey())
    decoded = decode_mint(data)
    assert decoded["mintAuthority"] == str(pda), decoded
    assert decoded["decimals"] == CREDIT_DECIMALS
    names = [ext["name"] for ext in decoded["extensions"]]
    assert names == ["transferFeeConfig", "metadataPointer", "tokenMetadata"], names
    print(json.dumps(decoded, indent=2))

    OUT.write_text(
        json.dumps(
            {
                "mint": str(mint.pubkey()),
                "mintAuthorityPda": str(pda),
                "programId": settings.anchor_program_id,
                "decimals": CREDIT_DECIMALS,
                "transferFeeBasisPoints": TRANSFER_FEE_BASIS_POINTS,
                "transferFeeMaximum": TRANSFER_FEE_MAXIMUM,
                "name": NAME,
                "symbol": SYMBOL,
                "uri": URI,
                "createSignature": signature,
                "explorerMint": explorer_address(mint.pubkey()),
                "explorerCreateTx": explorer_tx(signature),
            },
            indent=2,
        )
        + "\n"
    )
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
