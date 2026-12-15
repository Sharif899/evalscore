"""Week 3: the evalscore credit token on Token 2022.

One evaluation costs 1.00 credit token. The token has two
decimals, a transfer fee extension (1 percent, maximum fee
1.00 token, so spending a credit through a transfer withholds
0.01) and a metadata pointer extension pointing at the mint
itself, with token metadata (name, symbol, uri) stored in the
mint account.

The mint authority is the Anchor program's PDA
(seeds ["mint_authority"]), never a wallet. Tokens are minted
only by the program's `mint_credit_tokens` instruction, which
requires the seller (ADMIN) signer, and in the buy flow that
instruction sits in the same atomic transaction as the buyer's
USDC payment. The transfer fee authorities are the seller
wallet, so the fee can be governed and withheld fees collected;
that is a deliberate, documented trust point, unlike minting.

This module is pure helpers plus thin RPC reads: extension TLV
decoding from raw mint bytes, fee maths, associated token
account derivation and instruction builders. Devnet only.
"""

from __future__ import annotations

import base64
import hashlib
import os
import struct

# Same egress proxy fix as app/config.py: bracketed IPv6 entries
# in NO_PROXY break httpx client construction on this machine.
for _var in ("NO_PROXY", "no_proxy"):
    _value = os.environ.get(_var)
    if _value:
        os.environ[_var] = ",".join(
            part for part in _value.split(",")
            if not part.strip().startswith("[")
        )

import httpx
from solders.instruction import AccountMeta, Instruction
from solders.pubkey import Pubkey
from solders.system_program import ID as SYSTEM_PROGRAM_ID

TOKEN_2022_PROGRAM_ID = Pubkey.from_string(
    "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
)
LEGACY_TOKEN_PROGRAM_ID = Pubkey.from_string(
    "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
)
ATA_PROGRAM_ID = Pubkey.from_string(
    "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"
)
DEVNET_USDC_MINT = Pubkey.from_string(
    "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"
)
USDC_DECIMALS = 6
CREDIT_DECIMALS = 2
CREDIT_UNITS_PER_EVALUATION = 100
TRANSFER_FEE_BASIS_POINTS = 100  # 1 percent
TRANSFER_FEE_MAXIMUM = 100  # 1.00 token, in base units

# Extension type ids in the mint TLV area (spl-token-2022
# ExtensionType). Only the ones this project creates or reads
# are named; unknown ids are reported by number, never guessed.
EXTENSION_NAMES = {
    1: "transferFeeConfig",
    2: "transferFeeAmount",
    3: "mintCloseAuthority",
    6: "defaultAccountState",
    7: "immutableOwner",
    9: "nonTransferable",
    10: "interestBearingConfig",
    12: "permanentDelegate",
    13: "nonTransferableAccount",
    14: "transferHook",
    18: "metadataPointer",
    19: "tokenMetadata",
    20: "groupPointer",
    21: "tokenGroup",
}


def mint_authority_pda(program_id: Pubkey) -> Pubkey:
    """The program PDA that is the credit token mint authority."""
    pda, _bump = Pubkey.find_program_address([b"mint_authority"], program_id)
    return pda


def associated_token_address(
    owner: Pubkey, mint: Pubkey, token_program: Pubkey = TOKEN_2022_PROGRAM_ID
) -> Pubkey:
    """Associated token account for (owner, mint, token program)."""
    address, _bump = Pubkey.find_program_address(
        [bytes(owner), bytes(token_program), bytes(mint)], ATA_PROGRAM_ID
    )
    return address


def transfer_fee(amount: int, basis_points: int, maximum_fee: int) -> int:
    """Token 2022 transfer fee: ceil(amount * bps / 10000), capped.

    The on-chain program rounds the fee up, so a nonzero fee on
    a tiny transfer is at least one base unit. With two decimals
    a 1.00 token transfer at 100 bps withholds exactly 0.01.
    """
    if amount < 0 or basis_points < 0 or maximum_fee < 0:
        raise ValueError("fee inputs must not be negative")
    fee = -(-amount * basis_points // 10_000)  # ceil division
    return min(fee, maximum_fee)


def _optional_nonzero_pubkey(data: bytes, offset: int) -> str | None:
    """OptionalNonZeroPubkey: 32 bytes, all zero means none."""
    raw = data[offset : offset + 32]
    if raw == bytes(32):
        return None
    return str(Pubkey.from_bytes(raw))


def _decode_transfer_fee_config(value: bytes) -> dict:
    """TransferFeeConfig TLV value (108 bytes, verified on devnet).

    Layout: config authority and withdraw withheld authority as
    OptionalNonZeroPubkey (32 each), withheld amount u64 (8),
    then the older and newer fee schedules, each epoch u64,
    maximum fee u64 and basis points u16 (18 each).
    """
    if len(value) < 108:
        raise ValueError(f"transferFeeConfig too short: {len(value)}")

    def schedule(offset: int) -> dict:
        epoch, maximum_fee = struct.unpack_from("<QQ", value, offset)
        basis_points = struct.unpack_from("<H", value, offset + 16)[0]
        return {
            "epoch": epoch,
            "maximumFee": maximum_fee,
            "transferFeeBasisPoints": basis_points,
        }

    return {
        "transferFeeConfigAuthority": _optional_nonzero_pubkey(value, 0),
        "withdrawWithheldAuthority": _optional_nonzero_pubkey(value, 32),
        "withheldAmount": struct.unpack_from("<Q", value, 64)[0],
        "olderTransferFee": schedule(72),
        "newerTransferFee": schedule(90),
    }


def _decode_metadata_pointer(value: bytes) -> dict:
    """MetadataPointer TLV value (64 bytes): authority and
    metadata address, each an OptionalNonZeroPubkey."""
    if len(value) < 64:
        raise ValueError(f"metadataPointer too short: {len(value)}")
    return {
        "authority": _optional_nonzero_pubkey(value, 0),
        "metadataAddress": _optional_nonzero_pubkey(value, 32),
    }


def _decode_token_metadata(value: bytes) -> dict:
    """TokenMetadata TLV value: update authority (32), mint (32),
    then length-prefixed name, symbol, uri and additional pairs."""
    if len(value) < 64:
        raise ValueError(f"tokenMetadata too short: {len(value)}")
    update_authority = str(Pubkey.from_bytes(value[0:32]))
    mint = str(Pubkey.from_bytes(value[32:64]))
    offset = 64

    def read_string() -> str:
        nonlocal offset
        length = struct.unpack_from("<I", value, offset)[0]
        offset += 4
        text = value[offset : offset + length].decode("utf-8")
        offset += length
        return text

    name, symbol, uri = read_string(), read_string(), read_string()
    additional = []
    if offset + 4 <= len(value):
        count = struct.unpack_from("<I", value, offset)[0]
        offset += 4
        for _ in range(count):
            additional.append([read_string(), read_string()])
    return {
        "updateAuthority": update_authority,
        "mint": mint,
        "name": name,
        "symbol": symbol,
        "uri": uri,
        "additionalMetadata": additional,
    }


def decode_mint(data: bytes) -> dict:
    """Decode a Token 2022 mint account from raw bytes.

    Base mint is 82 bytes. With extensions the account is padded
    to 165 bytes (the token account size), byte 165 is the
    account type (1 = mint), then TLV entries follow:
    type u16 LE, length u16 LE, value.
    """
    if len(data) < 82:
        raise ValueError(f"mint account too short: {len(data)}")
    authority_tag = struct.unpack_from("<I", data, 0)[0]
    mint_authority = (
        str(Pubkey.from_bytes(data[4:36])) if authority_tag == 1 else None
    )
    supply = struct.unpack_from("<Q", data, 36)[0]
    decimals = data[44]
    freeze_tag = struct.unpack_from("<I", data, 46)[0]
    freeze_authority = (
        str(Pubkey.from_bytes(data[50:82])) if freeze_tag == 1 else None
    )
    extensions = []
    if len(data) > 82:
        if len(data) < 166 or data[165] != 1:
            raise ValueError("extended mint missing account type byte")
        offset = 166
        while offset + 4 <= len(data):
            ext_type, length = struct.unpack_from("<HH", data, offset)
            offset += 4
            if ext_type == 0:
                break  # uninitialized padding
            value = data[offset : offset + length]
            if len(value) < length:
                raise ValueError("truncated extension value")
            offset += length
            entry: dict = {
                "type": ext_type,
                "name": EXTENSION_NAMES.get(ext_type, f"unknown{ext_type}"),
                "length": length,
            }
            if ext_type == 1:
                entry["state"] = _decode_transfer_fee_config(value)
            elif ext_type == 18:
                entry["state"] = _decode_metadata_pointer(value)
            elif ext_type == 19:
                entry["state"] = _decode_token_metadata(value)
            extensions.append(entry)
    return {
        "mintAuthority": mint_authority,
        "supply": supply,
        "decimals": decimals,
        "freezeAuthority": freeze_authority,
        "extensions": extensions,
    }


# ---------------------------------------------------------------------------
# Instruction builders (hand built, like the Week 2 top up call).
# ---------------------------------------------------------------------------

def _coption_pubkey_bytes(key: Pubkey | None) -> bytes:
    """COption<Pubkey> in instruction data: 1 tag byte, then key."""
    return b"\x00" if key is None else b"\x01" + bytes(key)


def create_ata_idempotent_ix(
    payer: Pubkey, owner: Pubkey, mint: Pubkey,
    token_program: Pubkey = TOKEN_2022_PROGRAM_ID,
) -> Instruction:
    """Create the associated token account if it does not exist."""
    ata = associated_token_address(owner, mint, token_program)
    return Instruction(
        ATA_PROGRAM_ID,
        bytes([1]),  # CreateIdempotent
        [
            AccountMeta(payer, is_signer=True, is_writable=True),
            AccountMeta(ata, is_signer=False, is_writable=True),
            AccountMeta(owner, is_signer=False, is_writable=False),
            AccountMeta(mint, is_signer=False, is_writable=False),
            AccountMeta(SYSTEM_PROGRAM_ID, is_signer=False, is_writable=False),
            AccountMeta(token_program, is_signer=False, is_writable=False),
        ],
    )


def transfer_checked_ix(
    source: Pubkey, mint: Pubkey, destination: Pubkey, owner: Pubkey,
    amount: int, decimals: int,
    token_program: Pubkey = LEGACY_TOKEN_PROGRAM_ID,
) -> Instruction:
    """TransferChecked (12): amount u64 LE, decimals u8."""
    data = bytes([12]) + struct.pack("<Q", amount) + bytes([decimals])
    return Instruction(
        token_program,
        data,
        [
            AccountMeta(source, is_signer=False, is_writable=True),
            AccountMeta(mint, is_signer=False, is_writable=False),
            AccountMeta(destination, is_signer=False, is_writable=True),
            AccountMeta(owner, is_signer=True, is_writable=False),
        ],
    )


def transfer_checked_with_fee_ix(
    source: Pubkey, mint: Pubkey, destination: Pubkey, owner: Pubkey,
    amount: int, decimals: int, fee: int,
) -> Instruction:
    """TransferCheckedWithFee: extension 26, sub instruction 1,
    amount u64 LE, decimals u8, expected fee u64 LE. The program
    rejects the transfer if the real fee differs, so the sender
    can never be surprised by a fee change."""
    data = (
        bytes([26, 1])
        + struct.pack("<Q", amount)
        + bytes([decimals])
        + struct.pack("<Q", fee)
    )
    return Instruction(
        TOKEN_2022_PROGRAM_ID,
        data,
        [
            AccountMeta(source, is_signer=False, is_writable=True),
            AccountMeta(mint, is_signer=False, is_writable=False),
            AccountMeta(destination, is_signer=False, is_writable=True),
            AccountMeta(owner, is_signer=True, is_writable=False),
        ],
    )


MINT_CREDIT_TOKENS_DISCRIMINATOR = hashlib.sha256(
    b"global:mint_credit_tokens"
).digest()[:8]


def mint_credit_tokens_ix(
    program_id: Pubkey, admin: Pubkey, mint: Pubkey,
    destination: Pubkey, owner: Pubkey, amount: int,
) -> Instruction:
    """Call the Anchor program to mint credit tokens via its PDA."""
    return Instruction(
        program_id,
        MINT_CREDIT_TOKENS_DISCRIMINATOR + struct.pack("<Q", amount),
        [
            AccountMeta(admin, is_signer=True, is_writable=True),
            AccountMeta(mint, is_signer=False, is_writable=True),
            AccountMeta(destination, is_signer=False, is_writable=True),
            AccountMeta(owner, is_signer=False, is_writable=False),
            AccountMeta(
                mint_authority_pda(program_id),
                is_signer=False,
                is_writable=False,
            ),
            AccountMeta(
                TOKEN_2022_PROGRAM_ID, is_signer=False, is_writable=False
            ),
        ],
    )


# ---------------------------------------------------------------------------
# Thin RPC reads.
# ---------------------------------------------------------------------------

def rpc(rpc_url: str, method: str, params: list) -> dict:
    with httpx.Client(timeout=30.0) as client:
        reply = client.post(
            rpc_url,
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        )
        reply.raise_for_status()
        body = reply.json()
    if body.get("error"):
        raise RuntimeError(f"{method} failed: {body['error']}")
    return body["result"]


def account_data(rpc_url: str, address: Pubkey) -> bytes | None:
    result = rpc(
        rpc_url,
        "getAccountInfo",
        [str(address), {"encoding": "base64", "commitment": "confirmed"}],
    )
    if result["value"] is None:
        return None
    return base64.b64decode(result["value"]["data"][0])


def token_balance(
    rpc_url: str,
    ata: Pubkey,
    expected_mint: Pubkey | None = None,
    expected_owner: Pubkey | None = None,
) -> int | None:
    """Base unit balance of a token account, None if it is absent.

    When expected mint or owner are given, the account bytes must
    match them (mint at offset 0, owner at offset 32, amount at
    offset 64) and the account must be owned by Token 2022. An
    associated token address alone is never trusted as proof of
    what the account holds.
    """
    result = rpc(
        rpc_url,
        "getAccountInfo",
        [str(ata), {"encoding": "base64", "commitment": "confirmed"}],
    )
    value = result["value"]
    if value is None:
        return None
    if expected_mint is not None or expected_owner is not None:
        if value.get("owner") != str(TOKEN_2022_PROGRAM_ID):
            raise ValueError("token account is not owned by Token 2022")
    data = base64.b64decode(value["data"][0])
    if len(data) < 72:
        raise ValueError("token account too short")
    if expected_mint is not None and data[0:32] != bytes(expected_mint):
        raise ValueError("token account mint mismatch")
    if expected_owner is not None and data[32:64] != bytes(expected_owner):
        raise ValueError("token account owner mismatch")
    return struct.unpack_from("<Q", data, 64)[0]


def latest_blockhash(rpc_url: str):
    from solders.hash import Hash

    result = rpc(rpc_url, "getLatestBlockhash", [{"commitment": "confirmed"}])
    return Hash.from_string(result["value"]["blockhash"])


def send_and_confirm(rpc_url: str, tx) -> str:
    """Send a signed transaction and wait for confirmation.

    Raises on an on-chain error instead of returning a signature
    for a failed transaction, so callers never report false proof.
    """
    import time

    raw = base64.b64encode(bytes(tx)).decode()
    signature = rpc(
        rpc_url,
        "sendTransaction",
        [raw, {"encoding": "base64", "preflightCommitment": "confirmed"}],
    )
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        status = rpc(
            rpc_url,
            "getSignatureStatuses",
            [[signature], {"searchTransactionHistory": False}],
        )["value"][0]
        if status is not None:
            if status.get("err"):
                raise RuntimeError(
                    f"transaction {signature} failed on chain: {status['err']}"
                )
            if status.get("confirmationStatus") in ("confirmed", "finalized"):
                return signature
        time.sleep(2)
    raise RuntimeError(f"transaction {signature} did not confirm in 90s")


def explorer_tx(signature: str) -> str:
    return f"https://explorer.solana.com/tx/{signature}?cluster=devnet"


def explorer_address(address: object) -> str:
    return f"https://explorer.solana.com/address/{address}?cluster=devnet"


def decode_token_account_extensions(data: bytes) -> list[dict]:
    """Decode TLV extensions on a Token 2022 token account.

    Base account is 165 bytes; byte 165 is the account type
    (2 = token account), then TLV entries. The transfer fee
    amount extension (type 2) holds the withheld fee balance as
    a u64: fees withheld on transfers into this account sit here
    until harvested to the mint or withdrawn.
    """
    extensions = []
    if len(data) <= 165:
        return extensions
    if data[165] != 2:
        raise ValueError("extended token account missing account type byte")
    offset = 166
    while offset + 4 <= len(data):
        ext_type, length = struct.unpack_from("<HH", data, offset)
        offset += 4
        if ext_type == 0:
            break
        value = data[offset : offset + length]
        if len(value) < length:
            raise ValueError("truncated extension value")
        offset += length
        entry: dict = {
            "type": ext_type,
            "name": EXTENSION_NAMES.get(ext_type, f"unknown{ext_type}"),
            "length": length,
        }
        if ext_type == 2 and length >= 8:
            entry["state"] = {
                "withheldAmount": struct.unpack_from("<Q", value, 0)[0]
            }
        extensions.append(entry)
    return extensions
