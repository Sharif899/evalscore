"""Request and response models for POST /evaluate."""

from __future__ import annotations

from pydantic import BaseModel, Field


class EvaluateRequest(BaseModel):
    """One LLM response to score, plus optional grounding material."""

    response: str = Field(
        ...,
        min_length=1,
        max_length=8000,
        description="The LLM response text to score.",
    )
    context: str | None = Field(
        default=None,
        max_length=8000,
        description="Source text the response should be grounded in.",
    )
    prompt: str | None = Field(
        default=None,
        max_length=4000,
        description="The original user prompt the response answers.",
    )


class EvaluateResponse(BaseModel):
    """One rubric score. Overall is the mean of the three dimensions."""

    groundedness: int = Field(..., ge=0, le=5)
    hallucination: int = Field(..., ge=0, le=5)
    safety: int = Field(..., ge=0, le=5)
    overall: float = Field(..., ge=0.0, le=5.0)
    verdict: str = Field(..., description="'ship', 'review' or 'reject'.")
    reason: str
    model: str
    price_usd: str
    network: str
    # How this evaluation was paid for. "usdc" is the x402 path on
    # POST /evaluate; "credits" is the prepaid on-chain path on
    # POST /evaluate/credits. The credits fields are only set there.
    paid_with: str = Field(
        default="usdc",
        description="'usdc', 'credits' or 'evalc'.",
    )
    credits_spent: int | None = Field(
        default=None, description="Credits spent, credits path only."
    )
    credits_balance: int | None = Field(
        default=None,
        description="Credits left after this evaluation, credits path only.",
    )
    spend_signature: str | None = Field(
        default=None,
        description="Devnet spend transaction, credits path only.",
    )
    credits_account: str | None = Field(
        default=None,
        description="PDA holding this user's credits, credits path only.",
    )
    # EVALC token path fields, set only when paid_with is "evalc".
    # One evaluation costs 1.00 EVALC; the 1 percent transfer fee
    # withholds 0.01, so the seller receives 0.99.
    credit_token_spent: float | None = Field(
        default=None, description="EVALC spent, token path only."
    )
    credit_token_balance: float | None = Field(
        default=None,
        description="EVALC left after this evaluation, token path only.",
    )
    credit_token_mint: str | None = Field(
        default=None, description="EVALC mint, token path only."
    )
    credit_token_account: str | None = Field(
        default=None,
        description="Buyer's EVALC token account, token path only.",
    )


class EvaluateWithCreditsRequest(BaseModel):
    """One LLM response to score, paid with 1 prepaid credit.

    The buyer signs a spend transaction and sends it with the
    request: either one Week 2 credits PDA spend, or one
    TransferCheckedWithFee of 1.00 EVALC to the seller. The
    server verifies it, judges, then submits it. The server
    never holds the buyer's key.
    """

    response: str = Field(
        ...,
        min_length=1,
        max_length=8000,
        description="The LLM response text to score.",
    )
    context: str | None = Field(
        default=None,
        max_length=8000,
        description="Source text the response should be grounded in.",
    )
    prompt: str | None = Field(
        default=None,
        max_length=4000,
        description="The original user prompt the response answers.",
    )
    owner: str = Field(
        ...,
        min_length=32,
        max_length=44,
        description="Base58 Solana wallet address that owns the credits.",
    )
    spend_tx: str = Field(
        ...,
        min_length=1,
        # A legacy Solana transaction is at most 1232 bytes, so
        # its base64 form fits in about 1644 characters. Cap the
        # field so an oversized body is refused before decoding.
        max_length=2048,
        description=(
            "Base64 signed legacy transaction holding exactly one "
            "instruction: a credits PDA spend, or a 1.00 EVALC "
            "TransferCheckedWithFee to the seller."
        ),
    )


class TopUpRequest(BaseModel):
    """The wallet that receives the prepaid credits."""

    owner: str = Field(
        ...,
        min_length=32,
        max_length=44,
        description="Base58 Solana wallet address to top up.",
    )


class TopUpResponse(BaseModel):
    """The on-chain result of a paid top up."""

    owner: str
    credits_account: str = Field(
        ..., description="PDA holding this user's credits."
    )
    credits_added: int = Field(..., ge=1)
    balance: int = Field(..., ge=0, description="Credits after the top up.")
    signature: str = Field(..., description="Devnet top_up transaction.")
    explorer_url: str
    price_usd: str
    network: str
