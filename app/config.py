"""Configuration for the evalscore seller.

All values come from the environment (``.env`` in the project root).
No secrets live here: ``GEMINI_API_KEY`` is optional and only used for
deploys outside this machine. On this machine the judge authenticates
through the Secure Vault surrogate (see ``judge.py``), so the key is
never written to disk.
"""

from __future__ import annotations

import os

from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Egress proxy fix (this VM only).
#
# This machine routes outbound traffic through an egress proxy, and its
# NO_PROXY list contains bracketed IPv6 entries such as ``[::1]``.
# httpx parses NO_PROXY as URL patterns when a client is built, and the
# bracketed entries make that parse fail with
# ``httpx.InvalidURL: Invalid port: ':1]'``. That failure surfaces as
# "failed to initialize x402 server" at startup, even though the
# facilitator itself is reachable.
#
# Fix: drop bracketed entries from NO_PROXY/no_proxy before any httpx
# client is constructed. ``localhost`` and ``127.0.0.1`` stay listed,
# so local traffic still bypasses the proxy. The proxy credentials
# themselves are untouched.
# ---------------------------------------------------------------------------
for _var in ("NO_PROXY", "no_proxy"):
    _value = os.environ.get(_var)
    if _value:
        _kept = [part for part in _value.split(",") if not part.strip().startswith("[")]
        os.environ[_var] = ",".join(_kept)

load_dotenv()

# Solana devnet (CAIP-2) and the devnet USDC the paywall accepts.
SOLANA_DEVNET = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"
DEVNET_USDC_MINT = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"


class Settings:
    """Runtime settings, read once at import time."""

    def __init__(self) -> None:
        self.pay_to: str = os.environ.get(
            "PAY_TO", "CYrGRQCZZ7HQcq8ioXewD3fXSDRQvoejAiJ7oVEB2jTN"
        )
        self.network: str = os.environ.get("NETWORK", SOLANA_DEVNET)
        self.price: str = os.environ.get("PRICE", "$0.01")
        self.facilitator_url: str = os.environ.get(
            "FACILITATOR_URL", "https://x402.org/facilitator"
        )
        self.host: str = os.environ.get("HOST", "127.0.0.1")
        self.port: int = int(os.environ.get("PORT", "8000"))
        # Optional. When set, the judge uses it as a Bearer token against
        # the Gemini API. When unset, the judge uses the Secure Vault
        # surrogate (local dev path). Never commit a real key.
        self.gemini_api_key: str | None = os.environ.get("GEMINI_API_KEY") or None
        self.gemini_model: str = os.environ.get(
            "GEMINI_MODEL", "gemini-3.5-flash-lite"
        )
        self.gemini_endpoint: str = os.environ.get(
            "GEMINI_ENDPOINT",
            "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        )


settings = Settings()
