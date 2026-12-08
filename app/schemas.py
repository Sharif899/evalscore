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
        description="'usdc' or 'credits'.",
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


class EvaluateWithCreditsRequest(BaseModel):
    """One LLM response to score, paid with 1 prepaid credit.

    The buyer signs a spend transaction for their own credits PDA
    and sends it with the request. The server verifies it, judges,
    then submits it. The server never holds the buyer's key.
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
        description=(
            "Base64 signed legacy transaction holding exactly one "
            "spend instruction for the owner's credits PDA."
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
