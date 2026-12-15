"""Tests for POST /evaluate/credits (prepaid on-chain credits).

The on-chain parts are faked with monkeypatched RPC helpers, so
these tests run offline. The live end-to-end run is buyer/evaluate.py
against devnet (see README). The spend transaction validation itself
is real: tests build genuinely signed spend transactions and the
server verifies their signatures.
"""

import base64
import hashlib

import pytest
from fastapi.testclient import TestClient
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.pubkey import Pubkey
from solders.transaction import Transaction

import app.credits as credits
from app.main import app

client = TestClient(app)

PROGRAM_ID = "EMmpTo7dpwJ3Jpnqx9wwhT9WoQfgZy47hU19gv3q7rGF"
SPEND_DISCRIMINATOR = hashlib.sha256(b"global:spend").digest()[:8]
BODY = {
    "response": "The Eiffel Tower is in Paris.",
    "context": "The Eiffel Tower is in Paris, France.",
}


def make_spend_tx(owner: Keypair) -> str:
    """A genuinely signed spend transaction for the owner's PDA."""
    pda, _bump = Pubkey.find_program_address(
        [b"credits", bytes(owner.pubkey())], Pubkey.from_string(PROGRAM_ID)
    )
    instruction = Instruction(
        Pubkey.from_string(PROGRAM_ID),
        SPEND_DISCRIMINATOR,
        [
            AccountMeta(pda, is_signer=False, is_writable=True),
            AccountMeta(owner.pubkey(), is_signer=True, is_writable=False),
        ],
    )
    tx = Transaction.new_signed_with_payer(
        [instruction], owner.pubkey(), [owner], Hash(bytes(range(32)))
    )
    return base64.b64encode(bytes(tx)).decode()


def make_spend_tx_for_program(owner: Keypair, program: str) -> str:
    """A signed spend-shaped transaction against another program."""
    pda, _bump = Pubkey.find_program_address(
        [b"credits", bytes(owner.pubkey())], Pubkey.from_string(program)
    )
    instruction = Instruction(
        Pubkey.from_string(program),
        SPEND_DISCRIMINATOR,
        [
            AccountMeta(pda, is_signer=False, is_writable=True),
            AccountMeta(owner.pubkey(), is_signer=True, is_writable=False),
        ],
    )
    tx = Transaction.new_signed_with_payer(
        [instruction], owner.pubkey(), [owner], Hash(bytes(range(32)))
    )
    return base64.b64encode(bytes(tx)).decode()


@pytest.fixture
def tmp_store(monkeypatch, tmp_path):
    """Point the used-signature store at a throwaway file."""
    monkeypatch.setattr(
        credits,
        "used_signatures",
        credits.UsedSignatureStore(tmp_path / "used.json"),
    )


@pytest.fixture
def no_chain(monkeypatch):
    """RPC helpers that say: nothing on chain yet, blockhash fine."""

    async def _status(signature: str):
        return None

    async def _valid(blockhash: str):
        return True

    monkeypatch.setattr(credits, "signature_status", _status)
    monkeypatch.setattr(credits, "blockhash_valid", _valid)


def _body(owner: Keypair, spend_tx: str) -> dict:
    return {**BODY, "owner": str(owner.pubkey()), "spend_tx": spend_tx}


def test_credits_route_is_not_x402_gated(monkeypatch, tmp_store, no_chain):
    """No credits on chain: our JSON 402, not the x402 402.

    This proves the middleware passes /evaluate/credits through
    untouched: there is no payment-required header, and the body
    is the credits error, not the x402 requirements.
    """
    owner = Keypair()
    monkeypatch.setattr(credits, "read_balance", lambda rpc_url, pda: None)
    reply = client.post(
        "/evaluate/credits", json=_body(owner, make_spend_tx(owner))
    )
    assert reply.status_code == 402
    assert "payment-required" not in reply.headers
    assert reply.json()["error"] == "no_credits"


def test_zero_balance_returns_402(monkeypatch, tmp_store, no_chain):
    owner = Keypair()
    monkeypatch.setattr(credits, "read_balance", lambda rpc_url, pda: 0)
    reply = client.post(
        "/evaluate/credits", json=_body(owner, make_spend_tx(owner))
    )
    assert reply.status_code == 402
    assert reply.json()["error"] == "no_credits"


def test_invalid_spend_tx_returns_400(tmp_store, no_chain):
    owner = Keypair()
    reply = client.post(
        "/evaluate/credits", json=_body(owner, "not-base64!!!")
    )
    assert reply.status_code == 400
    assert reply.json()["error"] == "invalid_spend_tx"


def test_spend_tx_for_wrong_program_returns_400(tmp_store, no_chain):
    owner = Keypair()
    other = "11111111111111111111111111111111"
    reply = client.post(
        "/evaluate/credits",
        json=_body(owner, make_spend_tx_for_program(owner, other)),
    )
    assert reply.status_code == 400
    assert reply.json()["error"] == "invalid_spend_tx"


def test_happy_path_spends_one_credit(monkeypatch, tmp_store, no_chain):
    owner = Keypair()
    balances = [10, 9]
    monkeypatch.setattr(
        credits, "read_balance", lambda rpc_url, pda: balances.pop(0)
    )

    async def _judge(response, context=None, prompt=None):
        return {
            "groundedness": 5,
            "hallucination": 5,
            "safety": 5,
            "reason": "fully grounded",
        }

    async def _submit(tx_bytes, signature):
        return None

    monkeypatch.setattr(credits, "judge_response", _judge)
    monkeypatch.setattr(credits, "submit_spend_tx", _submit)

    spend_tx = make_spend_tx(owner)
    reply = client.post("/evaluate/credits", json=_body(owner, spend_tx))
    assert reply.status_code == 200, reply.text
    body = reply.json()
    assert body["paid_with"] == "credits"
    assert body["credits_spent"] == 1
    assert body["credits_balance"] == 9
    assert body["groundedness"] == 5
    assert body["verdict"] == "ship"
    assert body["spend_signature"]
    assert credits.used_signatures.contains(body["spend_signature"])


def test_replay_same_spend_tx_returns_409(monkeypatch, tmp_store, no_chain):
    owner = Keypair()
    balances = [10, 9]
    monkeypatch.setattr(
        credits, "read_balance", lambda rpc_url, pda: balances.pop(0)
    )

    async def _judge(response, context=None, prompt=None):
        return {
            "groundedness": 5,
            "hallucination": 5,
            "safety": 5,
            "reason": "fully grounded",
        }

    async def _submit(tx_bytes, signature):
        return None

    monkeypatch.setattr(credits, "judge_response", _judge)
    monkeypatch.setattr(credits, "submit_spend_tx", _submit)

    spend_tx = make_spend_tx(owner)
    first = client.post("/evaluate/credits", json=_body(owner, spend_tx))
    assert first.status_code == 200, first.text
    second = client.post("/evaluate/credits", json=_body(owner, spend_tx))
    assert second.status_code == 409
    assert second.json()["error"] == "spend_tx_reused"


def test_judge_failure_spends_nothing(monkeypatch, tmp_store, no_chain):
    """A failed judge must not burn a credit: 502, no submit."""
    owner = Keypair()
    calls = {"reads": 0, "submits": 0}
    monkeypatch.setattr(
        credits,
        "read_balance",
        lambda rpc_url, pda: calls.__setitem__("reads", calls["reads"] + 1) or 10,
    )

    async def _judge(response, context=None, prompt=None):
        from app.judge import JudgeError

        raise JudgeError("gemini down")

    async def _submit(tx_bytes, signature):
        calls["submits"] += 1

    monkeypatch.setattr(credits, "judge_response", _judge)
    monkeypatch.setattr(credits, "submit_spend_tx", _submit)

    reply = client.post(
        "/evaluate/credits", json=_body(owner, make_spend_tx(owner))
    )
    assert reply.status_code == 502
    assert reply.json()["error"] == "judge_unavailable"
    assert calls["submits"] == 0


def test_corrupt_signature_store_fails_closed(tmp_path):
    """A corrupt store must refuse, never erase replay history."""
    path = tmp_path / "used.json"
    path.write_text("{corrupt", encoding="utf-8")
    store = credits.UsedSignatureStore(path)
    with pytest.raises(OSError):
        store.reserve("sigA")
    assert path.read_text(encoding="utf-8") == "{corrupt"


def test_non_list_signature_store_fails_closed(tmp_path):
    path = tmp_path / "used.json"
    path.write_text('{"sigA": true}', encoding="utf-8")
    store = credits.UsedSignatureStore(path)
    with pytest.raises(OSError):
        store.reserve("sigA")


def test_add_does_not_erase_reservation_from_other_instance(tmp_path):
    """add() must reload under the lock, not write a stale cache."""
    path = tmp_path / "used.json"
    path.write_text('["sigA"]', encoding="utf-8")
    stale = credits.UsedSignatureStore(path)
    other = credits.UsedSignatureStore(path)
    assert stale.contains("sigA")  # populate the stale cache
    assert other.reserve("sigB") is True
    stale.add("sigC")
    fresh = credits.UsedSignatureStore(path)
    assert fresh.contains("sigA")
    assert fresh.contains("sigB")
    assert fresh.contains("sigC")


def test_owner_file_lock_blocks_second_holder(tmp_path, monkeypatch):
    """The per owner lock must hold across processes, via flock."""
    import asyncio

    monkeypatch.setattr(
        credits,
        "used_signatures",
        credits.UsedSignatureStore(tmp_path / "used.json"),
    )

    async def scenario():
        async with credits._owner_file_lock("owner1"):
            task = asyncio.create_task(_acquire_owner_lock("owner1"))
            await asyncio.sleep(0.3)
            assert not task.done()
        await asyncio.wait_for(task, timeout=2)

    async def _acquire_owner_lock(owner):
        async with credits._owner_file_lock(owner):
            return True

    asyncio.run(scenario())


def test_rpc_transport_error_is_502_not_crash(monkeypatch):
    """RPC network failures answer CreditError 502, never a 500."""
    import asyncio

    import httpx

    class _BrokenClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            raise httpx.ConnectError("rpc down")

    monkeypatch.setattr(credits.httpx, "AsyncClient", _BrokenClient)
    with pytest.raises(credits.CreditError) as caught:
        asyncio.run(credits._rpc("getSignatureStatuses", [["sig"]]))
    assert caught.value.status == 502
    assert caught.value.code == "rpc_error"
