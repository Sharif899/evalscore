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
