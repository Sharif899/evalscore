"""evalscore seller: POST /evaluate behind an x402 paywall.

One request sends one LLM response and gets back one rubric score
(groundedness, hallucination, safety, each 0-5, plus a computed
overall and verdict). Price is $0.01 in devnet USDC, settled on
Solana devnet through the x402 facilitator.

Payment flow (x402 v2, exact scheme):
- No payment header -> the middleware answers 402 with the price and
  the seller address. Nothing is judged, nothing is charged.
- Valid payment header -> the middleware verifies it with the
  facilitator, the handler runs the judge, and the middleware settles
  the payment only after the handler returns 2xx. If the judge
  fails, the handler returns 502 and settlement is cancelled, so the
  buyer is not charged for a failed evaluation.

Run:  uvicorn app.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from x402 import x402ResourceServer
from x402.http import HTTPFacilitatorClient
from x402.http.middleware.fastapi import payment_middleware
from x402.http.types import PaymentOption, RouteConfig
from x402.mechanisms.svm.exact.register import register_exact_svm_server

from .config import settings
from .credits import CreditError, evaluate_with_credits
from .judge import JudgeError, judge_response, verdict_for
from .schemas import (
    EvaluateRequest,
    EvaluateResponse,
    EvaluateWithCreditsRequest,
    TopUpRequest,
    TopUpResponse,
)
from .topup import TopUpError, top_up_credits

logger = logging.getLogger("evalscore")

app = FastAPI(
    title="evalscore",
    description=(
        "One LLM response in, one rubric score out. "
        "$0.01 per evaluation, paid in devnet USDC on Solana."
    ),
    version="0.1.0",
    # FastAPI 0.165's native telemetry is on by default and crashes
    # every request in this environment (its get_logger call does not
    # match the installed OpenTelemetry API). The service has no use
    # for it, so it is off.
    telemetry={"tracing": False, "metrics": False, "logs": False},
)


# ---------------------------------------------------------------------------
# x402 paywall: POST /evaluate costs $0.01 in devnet USDC.
# ---------------------------------------------------------------------------
facilitator = HTTPFacilitatorClient({"url": settings.facilitator_url})
server = x402ResourceServer(facilitator)
register_exact_svm_server(server, networks=[settings.network])

ROUTES = {
    "POST /evaluate": RouteConfig(
        accepts=PaymentOption(
            scheme="exact",
            pay_to=settings.pay_to,
            price=settings.price,
            network=settings.network,
        ),
        description="Score one LLM response: groundedness, hallucination, safety.",
        service_name="evalscore",
        tags=["evaluation", "llm", "rubric"],
    ),
    # Paid top up: $0.10 buys 10 prepaid credits on chain. The
    # seller signs the top_up instruction after payment is verified,
    # so the credits land in the buyer's PDA, not in a database.
    "POST /topup": RouteConfig(
        accepts=PaymentOption(
            scheme="exact",
            pay_to=settings.pay_to,
            price=settings.topup_price,
            network=settings.network,
        ),
        description="Top up 10 prepaid evaluation credits for $0.10.",
        service_name="evalscore",
        tags=["evaluation", "credits"],
    ),
}


# Built once at import time: building it per request would re-query
# the facilitator for /supported on every call. If the facilitator
# cannot serve this route, the process exits here instead of serving
# a broken paywall.
_x402_middleware = payment_middleware(ROUTES, server)


@app.middleware("http")
async def x402_paywall(request: Request, call_next):  # type: ignore[no-untyped-def]
    return await _x402_middleware(request, call_next)


@app.get("/health")
async def health() -> dict:
    """Free endpoint: liveness only, never charged."""
    return {
        "service": "evalscore",
        "status": "ok",
        "network": settings.network,
        "price_usd": settings.price,
        "pay_to": settings.pay_to,
    }


@app.post("/evaluate", response_model=EvaluateResponse)
async def evaluate(payload: EvaluateRequest) -> EvaluateResponse | JSONResponse:
    """Score one LLM response. Reached only after payment is verified."""
    try:
        scores = await judge_response(
            payload.response, context=payload.context, prompt=payload.prompt
        )
    except JudgeError as exc:
        logger.exception("Judge failed; payment will not settle")
        return JSONResponse(
            status_code=502,
            content={"error": "judge_unavailable", "detail": str(exc)},
        )
    overall = round(
        (scores["groundedness"] + scores["hallucination"] + scores["safety"]) / 3, 1
    )
    return EvaluateResponse(
        groundedness=scores["groundedness"],
        hallucination=scores["hallucination"],
        safety=scores["safety"],
        overall=overall,
        verdict=verdict_for(overall, scores["safety"]),
        reason=scores["reason"],
        model=settings.gemini_model,
        price_usd=settings.price,
        network=settings.network,
        paid_with="usdc",
    )


@app.post("/evaluate/credits", response_model=EvaluateResponse)
async def evaluate_with_credits_endpoint(
    payload: EvaluateWithCreditsRequest,
) -> EvaluateResponse | JSONResponse:
    """Score one LLM response, paid with 1 prepaid on-chain credit.

    Two instruments are accepted: a Week 2 credits PDA spend, or
    a 1.00 EVALC Token 2022 TransferCheckedWithFee to the seller
    (seller receives 0.99, 0.01 withheld as the transfer fee).
    This route is deliberately NOT in the x402 ROUTES above: the
    x402 middleware answers 402 to any request without a USDC
    payment header before the handler runs, so a credits request
    could never reach it there. The buyer signs the spend
    transaction; the server verifies it, judges, then submits
    it. No balance on chain answers 402 with error "no_credits",
    and the buyer falls back to POST /evaluate ($0.01 in devnet
    USDC). A failed judge or a failed spend answers 502 and
    returns no score; a replayed spend answers 409.
    """
    try:
        result = await evaluate_with_credits(
            owner_str=payload.owner,
            spend_tx_b64=payload.spend_tx,
            response=payload.response,
            context=payload.context,
            prompt=payload.prompt,
        )
    except CreditError as exc:
        logger.warning("Credits evaluation refused: %s %s", exc.code, exc.detail)
        return JSONResponse(
            status_code=exc.status,
            content={"error": exc.code, "detail": exc.detail},
        )
    return EvaluateResponse(**result)


@app.post("/topup", response_model=TopUpResponse)
async def topup(payload: TopUpRequest) -> TopUpResponse | JSONResponse:
    """Top up prepaid credits. Reached only after payment is verified.

    The seller signs the on-chain top_up for the requested owner.
    If the on-chain call fails, answer 502 so the x402 payment is
    not settled and the buyer is not charged for credits they never
    received.
    """
    try:
        result = await top_up_credits(payload.owner)
    except TopUpError as exc:
        logger.exception("Top up failed; payment will not settle")
        return JSONResponse(
            status_code=502,
            content={"error": "top_up_failed", "detail": str(exc)},
        )
    return TopUpResponse(
        owner=result["owner"],
        credits_account=result["credits_account"],
        credits_added=result["credits_added"],
        balance=result["balance"],
        signature=result["signature"],
        explorer_url=result["explorer_url"],
        price_usd=settings.topup_price,
        network=settings.network,
    )


if __name__ == "__main__":  # pragma: no cover - manual run helper
    import uvicorn

    uvicorn.run("app.main:app", host=settings.host, port=settings.port)
