"""Tests for EVALC spending on POST /evaluate/credits.

The buyer signs a Token 2022 TransferCheckedWithFee of exactly
1.00 EVALC to the seller. Tests build genuinely signed transfers
and fake only the RPC balance reads, judge and submission, the
same pattern as tests/test_credits.py. The live run is
buyer/evaluate.py --pay-with evalc against devnet.
"""

import base64

import pytest
from fastapi.testclient import TestClient
from solders.hash import Hash
from solders.keypair import Keypair
from solders.pubkey import Pubkey
from solders.transaction import Transaction

import app.credits as credits
from app.config import settings
from app.main import app
from app.token2022 import (
    associated_token_address,
    transfer_checked_with_fee_ix,
)

client = TestClient(app)
BODY = {
    "response": "The Eiffel Tower is in Paris.",
    "context": "The Eiffel Tower is in Paris, France.",
}
MINT = Pubkey.from_string(settings.credit_token_mint)
SELLER = Pubkey.from_string(settings.pay_to)


def make_token_tx(
    owner: Keypair,
    amount: int = 100,
    fee: int = 1,
    mint: Pubkey = MINT,
    destination_owner: Pubkey = SELLER,
) -> str:
    ix = transfer_checked_with_fee_ix(
        associated_token_address(owner.pubkey(), mint),
        mint,
        associated_token_address(destination_owner, mint),
        owner.pubkey(),
        amount,
        2,
        fee,
    )
    tx = Transaction.new_signed_with_payer(
        [ix], owner.pubkey(), [owner], Hash(bytes(range(32)))
    )
    return base64.b64encode(bytes(tx)).decode()


@pytest.fixture
def tmp_store(monkeypatch, tmp_path):
    monkeypatch.setattr(
        credits,
        "used_signatures",
        credits.UsedSignatureStore(tmp_path / "used.json"),
    )


@pytest.fixture
def no_chain(monkeypatch):
    async def _status(signature: str):
        return None

    async def _valid(blockhash: str):
        return True

    monkeypatch.setattr(credits, "signature_status", _status)
    monkeypatch.setattr(credits, "blockhash_valid", _valid)

    async def _deltas(signature, buyer_account, seller_account):
        return None

    monkeypatch.setattr(credits, "confirmed_token_deltas", _deltas)


def _body(owner: Keypair, spend_tx: str) -> dict:
    return {**BODY, "owner": str(owner.pubkey()), "spend_tx": spend_tx}


def _fake_judge_and_submit(monkeypatch, submits: list | None = None):
    async def _judge(response, context=None, prompt=None):
        return {
            "groundedness": 5,
            "hallucination": 5,
            "safety": 5,
            "reason": "fully grounded",
        }

    async def _submit(tx_bytes, signature):
        if submits is not None:
            submits.append(signature)

    monkeypatch.setattr(credits, "judge_response", _judge)
    monkeypatch.setattr(credits, "submit_spend_tx", _submit)


def _fake_balances(monkeypatch, owner: Keypair, buyer: list, seller: list):
    buyer_ata = associated_token_address(owner.pubkey(), MINT)
    seller_ata = associated_token_address(SELLER, MINT)

    def _balance(rpc_url, account, **_expected):
        if account == buyer_ata:
            return buyer.pop(0)
        if account == seller_ata:
            return seller.pop(0)
        raise AssertionError(f"unexpected account {account}")

    monkeypatch.setattr(credits, "token_balance", _balance)


def test_evalc_happy_path(monkeypatch, tmp_store, no_chain):
    owner = Keypair()
    _fake_balances(monkeypatch, owner, [1000, 900], [99, 198])
    _fake_judge_and_submit(monkeypatch)
    reply = client.post(
        "/evaluate/credits", json=_body(owner, make_token_tx(owner))
    )
    assert reply.status_code == 200, reply.text
    body = reply.json()
    assert body["paid_with"] == "evalc"
    assert body["credits_spent"] == 1
    assert body["credits_balance"] is None
    assert body["credit_token_spent"] == 1.0
    assert body["credit_token_balance"] == 9.0
    assert body["credit_token_mint"] == str(MINT)
    assert credits.used_signatures.contains(body["spend_signature"])


def test_evalc_replay_returns_409(monkeypatch, tmp_store, no_chain):
    owner = Keypair()
    _fake_balances(monkeypatch, owner, [1000, 900], [99, 198])
    _fake_judge_and_submit(monkeypatch)
    spend_tx = make_token_tx(owner)
    first = client.post("/evaluate/credits", json=_body(owner, spend_tx))
    assert first.status_code == 200, first.text
    second = client.post("/evaluate/credits", json=_body(owner, spend_tx))
    assert second.status_code == 409
    assert second.json()["error"] == "spend_tx_reused"


def test_evalc_insufficient_balance_returns_402(
    monkeypatch, tmp_store, no_chain
):
    owner = Keypair()
    _fake_balances(monkeypatch, owner, [99], [])
    reply = client.post(
        "/evaluate/credits", json=_body(owner, make_token_tx(owner))
    )
    assert reply.status_code == 402
    assert reply.json()["error"] == "no_credits"


def test_evalc_wrong_amount_returns_400(tmp_store, no_chain):
    owner = Keypair()
    reply = client.post(
        "/evaluate/credits",
        json=_body(owner, make_token_tx(owner, amount=50, fee=1)),
    )
    assert reply.status_code == 400
    assert reply.json()["error"] == "invalid_spend_tx"


def test_evalc_wrong_fee_returns_400(tmp_store, no_chain):
    owner = Keypair()
    reply = client.post(
        "/evaluate/credits",
        json=_body(owner, make_token_tx(owner, amount=100, fee=0)),
    )
    assert reply.status_code == 400
    assert reply.json()["error"] == "invalid_spend_tx"


def test_evalc_wrong_destination_returns_400(tmp_store, no_chain):
    owner = Keypair()
    stranger = Keypair()
    reply = client.post(
        "/evaluate/credits",
        json=_body(
            owner,
            make_token_tx(owner, destination_owner=stranger.pubkey()),
        ),
    )
    assert reply.status_code == 400
    assert reply.json()["error"] == "invalid_spend_tx"


def test_evalc_wrong_mint_returns_400(tmp_store, no_chain):
    owner = Keypair()
    fake_mint = Pubkey.new_unique()
    reply = client.post(
        "/evaluate/credits",
        json=_body(owner, make_token_tx(owner, mint=fake_mint)),
    )
    assert reply.status_code == 400
    assert reply.json()["error"] == "invalid_spend_tx"


def test_evalc_judge_failure_spends_nothing(
    monkeypatch, tmp_store, no_chain
):
    owner = Keypair()
    _fake_balances(monkeypatch, owner, [1000], [99])
    submits: list = []

    async def _judge(response, context=None, prompt=None):
        from app.judge import JudgeError

        raise JudgeError("gemini down")

    async def _submit(tx_bytes, signature):
        submits.append(signature)

    monkeypatch.setattr(credits, "judge_response", _judge)
    monkeypatch.setattr(credits, "submit_spend_tx", _submit)
    reply = client.post(
        "/evaluate/credits", json=_body(owner, make_token_tx(owner))
    )
    assert reply.status_code == 502
    assert reply.json()["error"] == "judge_unavailable"
    assert submits == []


def test_evalc_concurrent_seller_credit_still_succeeds(
    monkeypatch, tmp_store, no_chain
):
    """Another buyer paying the seller mid evaluation must not
    fail this spend: seller balance rises by more than 0.99."""
    owner = Keypair()
    _fake_balances(monkeypatch, owner, [1000, 900], [99, 297])
    _fake_judge_and_submit(monkeypatch)
    reply = client.post(
        "/evaluate/credits", json=_body(owner, make_token_tx(owner))
    )
    assert reply.status_code == 200, reply.text


def test_evalc_meta_deltas_exact_despite_concurrent_transfer(
    monkeypatch, tmp_store, no_chain
):
    """Buyer also transfers elsewhere during judging, so the
    balance drop is more than 1.00. Exact meta deltas for this
    spend still prove payment and the score is served."""
    owner = Keypair()
    _fake_balances(monkeypatch, owner, [1000, 700], [99, 198])
    _fake_judge_and_submit(monkeypatch)

    async def _deltas(signature, buyer_account, seller_account):
        return (-100, 99)

    monkeypatch.setattr(credits, "confirmed_token_deltas", _deltas)
    reply = client.post(
        "/evaluate/credits", json=_body(owner, make_token_tx(owner))
    )
    assert reply.status_code == 200, reply.text
    assert reply.json()["credit_token_balance"] == 7.0


def test_evalc_meta_deltas_wrong_returns_502(
    monkeypatch, tmp_store, no_chain
):
    owner = Keypair()
    _fake_balances(monkeypatch, owner, [1000, 900], [99, 198])
    _fake_judge_and_submit(monkeypatch)

    async def _deltas(signature, buyer_account, seller_account):
        return (-100, 50)

    monkeypatch.setattr(credits, "confirmed_token_deltas", _deltas)
    reply = client.post(
        "/evaluate/credits", json=_body(owner, make_token_tx(owner))
    )
    assert reply.status_code == 502
    assert reply.json()["error"] == "spend_failed"


def test_evalc_oversized_spend_tx_refused(tmp_store, no_chain):
    owner = Keypair()
    reply = client.post(
        "/evaluate/credits", json=_body(owner, "A" * 3000)
    )
    assert reply.status_code == 422


def test_reserve_is_atomic_across_store_instances(tmp_path):
    """Two seller processes share the data directory: the second
    store instance must see the first instance's claim, so the
    same signed spend cannot score twice across processes."""
    path = tmp_path / "used.json"
    first = credits.UsedSignatureStore(path)
    second = credits.UsedSignatureStore(path)
    assert first.reserve("sig-one") is True
    assert second.reserve("sig-one") is False
    assert second.reserve("sig-two") is True
    assert first.reserve("sig-two") is False


def test_judge_failure_burns_tx_not_balance(
    monkeypatch, tmp_store, no_chain
):
    """A spend tx is claimed before judging, so resubmitting the
    same tx after a judge failure answers 409 and never judges
    twice. The buyer balance is unspent; a fresh tx retries."""
    owner = Keypair()
    _fake_balances(monkeypatch, owner, [1000], [99])
    judge_calls: list = []

    async def _judge(response, context=None, prompt=None):
        from app.judge import JudgeError

        judge_calls.append(1)
        raise JudgeError("gemini down")

    monkeypatch.setattr(credits, "judge_response", _judge)
    spend_tx = make_token_tx(owner)
    first = client.post("/evaluate/credits", json=_body(owner, spend_tx))
    assert first.status_code == 502
    second = client.post("/evaluate/credits", json=_body(owner, spend_tx))
    assert second.status_code == 409
    assert second.json()["error"] == "spend_tx_reused"
    assert judge_calls == [1]
