"""Offline tests for Week 3 Token 2022 helpers.

The synthetic mint bytes use the exact layout verified against a
real devnet mint (transfer fee config 108 bytes, metadata
pointer 64 bytes, token metadata TLV), so the decoder is tested
against chain truth, not against its own assumptions.
"""

import struct

import pytest
from solders.pubkey import Pubkey

from app.token2022 import (
    TOKEN_2022_PROGRAM_ID,
    associated_token_address,
    decode_mint,
    mint_authority_pda,
    mint_credit_tokens_ix,
    transfer_checked_with_fee_ix,
    transfer_fee,
)

SELLER = Pubkey.from_string("CYrGRQCZZ7HQcq8ioXewD3fXSDRQvoejAiJ7oVEB2jTN")
PROGRAM = Pubkey.from_string("EMmpTo7dpwJ3Jpnqx9wwhT9WoQfgZy47hU19gv3q7rGF")
MINT = Pubkey.from_string("4EC97R6wTZerCHBTrxd9M1tWGB47onjJF1HcfKBUuewc")


def synthetic_mint() -> bytes:
    pda = mint_authority_pda(PROGRAM)
    base = bytearray(165)
    struct.pack_into("<I", base, 0, 1)
    base[4:36] = bytes(pda)
    struct.pack_into("<Q", base, 36, 1000)  # supply 10.00
    base[44] = 2  # decimals
    struct.pack_into("<I", base, 46, 0)  # no freeze authority

    fee_value = (
        bytes(SELLER) + bytes(SELLER)
        + struct.pack("<Q", 1)  # withheld amount
        + struct.pack("<QQH", 1234, 100, 100)
        + struct.pack("<QQH", 1234, 100, 100)
    )
    assert len(fee_value) == 108
    pointer_value = bytes(SELLER) + bytes(MINT)
    assert len(pointer_value) == 64

    def length_prefixed(text: str) -> bytes:
        raw = text.encode()
        return struct.pack("<I", len(raw)) + raw

    metadata_value = (
        bytes(SELLER) + bytes(MINT)
        + length_prefixed("evalscore credit")
        + length_prefixed("EVALC")
        + length_prefixed("https://github.com/Sharif899/evalscore")
        + struct.pack("<I", 0)
    )

    def tlv(ext_type: int, value: bytes) -> bytes:
        return struct.pack("<HH", ext_type, len(value)) + value

    return (
        bytes(base) + bytes([1])
        + tlv(1, fee_value) + tlv(18, pointer_value)
        + tlv(19, metadata_value)
    )


def test_decode_mint_extensions():
    decoded = decode_mint(synthetic_mint())
    assert decoded["mintAuthority"] == str(mint_authority_pda(PROGRAM))
    assert decoded["supply"] == 1000
    assert decoded["decimals"] == 2
    assert decoded["freezeAuthority"] is None
    names = [ext["name"] for ext in decoded["extensions"]]
    assert names == ["transferFeeConfig", "metadataPointer", "tokenMetadata"]
    fee = decoded["extensions"][0]["state"]
    assert fee["transferFeeConfigAuthority"] == str(SELLER)
    assert fee["withheldAmount"] == 1
    assert fee["newerTransferFee"] == {
        "epoch": 1234, "maximumFee": 100, "transferFeeBasisPoints": 100,
    }
    pointer = decoded["extensions"][1]["state"]
    assert pointer["metadataAddress"] == str(MINT)
    metadata = decoded["extensions"][2]["state"]
    assert metadata["name"] == "evalscore credit"
    assert metadata["symbol"] == "EVALC"


def test_decode_mint_rejects_garbage():
    with pytest.raises(ValueError):
        decode_mint(b"\x00" * 10)
    broken = bytearray(synthetic_mint())
    broken[165] = 2  # account type must be 1 for a mint
    with pytest.raises(ValueError):
        decode_mint(bytes(broken))


def test_transfer_fee_rounds_up_and_caps():
    assert transfer_fee(100, 100, 100) == 1       # 1.00 token, 1 percent
    assert transfer_fee(1000, 100, 100) == 10     # 10.00 tokens
    assert transfer_fee(1, 100, 100) == 1         # rounds up, never zero
    assert transfer_fee(1_000_000, 100, 100) == 100  # capped at maximum
    assert transfer_fee(100, 0, 100) == 0
    with pytest.raises(ValueError):
        transfer_fee(-1, 100, 100)


def test_mint_authority_pda_is_stable():
    # Derived live during the Week 3 build; pinning it guards the
    # seed string against accidental edits.
    assert str(mint_authority_pda(PROGRAM)) == (
        "5mBDLB87oZRjkeDXxDWStJE33MvcLA193dGySydzcaJv"
    )


def test_transfer_checked_with_fee_encoding():
    source, destination = Pubkey.new_unique(), Pubkey.new_unique()
    ix = transfer_checked_with_fee_ix(
        source, MINT, destination, SELLER, 100, 2, 1
    )
    assert ix.program_id == TOKEN_2022_PROGRAM_ID
    assert ix.data == bytes([26, 1]) + struct.pack("<Q", 100) + bytes([2]) \
        + struct.pack("<Q", 1)
    assert [meta.pubkey for meta in ix.accounts] == [
        source, MINT, destination, SELLER,
    ]
    assert ix.accounts[-1].is_signer


def test_mint_credit_tokens_ix_accounts():
    destination = associated_token_address(SELLER, MINT)
    ix = mint_credit_tokens_ix(PROGRAM, SELLER, MINT, destination, SELLER, 1000)
    assert ix.program_id == PROGRAM
    assert struct.unpack_from("<Q", ix.data, 8)[0] == 1000
    metas = ix.accounts
    assert metas[0].pubkey == SELLER and metas[0].is_signer
    assert metas[4].pubkey == mint_authority_pda(PROGRAM)
    assert not metas[4].is_signer  # PDA signs only through CPI
    assert metas[5].pubkey == TOKEN_2022_PROGRAM_ID
