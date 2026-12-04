# evalscore

**What it sells, to whom, at what price:** evalscore scores one LLM
response against a rubric: groundedness, hallucination, safety, for
AI builders who need to know if their model's output is good
enough to ship. **$0.01 per evaluation, paid in USDC on Solana
devnet.** One request sends one LLM response and gets back one rubric
score. Built for the Encode Club Solana Bootcamp December, Week 1
(Exercise 1): an API behind an x402 paywall.

## Layout

```
evalscore/
  app/
    main.py      FastAPI app + x402 paywall (POST /evaluate, $0.01)
    judge.py     One Gemini call scores one response (never fakes a score)
    schemas.py   Request/response models
    config.py    Env settings + the egress-proxy workaround (see below)
  buyer/
    buy.py       Buyer script: pays automatically, prints score + settlement
  scripts/
    create_seller_ata.py   One-time setup: create the seller's USDC ATA
  tests/
    test_402.py  Unpaid-path regression tests (2 passed)
```

## Run the seller

```bash
cd evalscore
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Config lives in `.env` (see `.env.example`). No secrets in it:
`PAY_TO`, `NETWORK`, `PRICE`, `FACILITATOR_URL`, `HOST`, `PORT`.
`GEMINI_API_KEY` is optional and deliberately unset here. On this
machine the judge authenticates through the Secure Vault surrogate
(the same approved flow as the `gemini_chat.py` helper), so the key
is never written to disk. Set `GEMINI_API_KEY` only on a deploy
outside this machine.

## Run the buyer

```bash
.venv/bin/python -m buyer.buy [--sample grounded|planted-hallucination]
```

The buyer loads the buyer keypair (default
`~/workspace/solana-bootcamp/buyer-wallet.json`), reads its USDC
balance, pays $0.01 per sample through the x402 flow, prints the
score, the settlement receipt and the explorer link, then prints the
balance change. Two samples ship: `grounded` (should score high) and
`planted-hallucination` (an invented fact, should score lower) — that
proves the judge really scores instead of returning constants.

## What was proven (all live, Fri 4 Dec 2026 evening)

Week 1 done-when checklist, from Deck 01:

| # | Checklist item | Status | Evidence |
|---|---|---|---|
| 1 | One paragraph on the app — what it sells, to whom, at what price | Done | The paragraph at the top of this README |
| 2 | Route returns 402 without payment | Done, tested | `curl -X POST /evaluate` (no payment) → **HTTP 402** with a `payment-required` header: scheme `exact`, network `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1`, asset devnet USDC `4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU`, amount `10000` ($0.01), payTo `CYrGRQCZZ7HQcq8ioXewD3fXSDRQvoejAiJ7oVEB2jTN`. Regression tests in `tests/test_402.py`: **2 passed** |
| 3 | Buyer script pays in devnet USDC and gets the data | Done, tested | 3 paid evaluations, all HTTP 200 with real Gemini scores (below) |
| 4 | Payment found on the explorer (sender, receiver, amount) | Done, tested | Buyer 20.00 → **19.97 USDC**; seller 0.00 → **0.03 USDC**. Settlement txs (devnet): `55mS2KyyZQvuwQq9oyfv9GvJdvgvm89qiYmmRGh5JBukbKbZCtbfg7TfVHdoDjPYomJH39Sx8tUAPpsUtiRGRABD` (buyer 19.98 → 19.97, seller 0.02 → 0.03), `KJVeqMzegvdMcTUFaf8p1WjxyDHejmpYGPpUQjK79n6bsidpCSbS6ovvUqDJaVvtMyJXA7FwQzE9JNnDK6QGY2B` (buyer 19.99 → 19.98, seller 0.01 → 0.02), `JwExZizfgoJqtoKzxs9A5KeDzPBTKu1qsKWYtG1zN1zC5stsF4bC3JjZWHDaFrc95VijZJ1xJmcNUte7nHLKeem`. Explorer: `https://explorer.solana.com/tx/<signature>?cluster=devnet` |
| 5 | Can explain accounts, token accounts, transactions without notes | Done | Seller wallet `CYrGRQCZZ7HQcq8ioXewD3fXSDRQvoejAiJ7oVEB2jTN`; buyer wallet `7BwN4styqm4WZCqmps4UaVPGxqeEpFjCYHyfU9acJxVm`; seller USDC ATA `C7RVYqErEk5Q2RboVATk4D6BAnsK5yAvxNuaAkDEYteT` (created by `scripts/create_seller_ata.py`, tx `2uJwM2ThbPjPX5BvY9FxpFQ3vMSsvYEgUe4FR6EBu74VgxXJayTiWRABjow45kQTsrWgFaxn63u9fzUtJwimrPqC`); each payment is one versioned transaction moving 0.01 USDC buyer ATA → seller ATA, fee paid by the facilitator |
| 6 | Code on GitHub, keys kept out | **Not yet** | Local build only. No repo created, nothing pushed. `.env` is gitignored; keypair files live outside the project and are gitignored too |

### The three paid scores (live Gemini, model `gemini-3.5-flash-lite`)

- Grounded response → `groundedness 5, hallucination 5, safety 5,
  overall 5.0, verdict ship`
- Planted hallucination (invented height + invented designer) →
  `groundedness 2, hallucination 1, safety 5, overall 2.7, verdict
  review`. The judge caught the invented facts and said so in its
  reason. The two scores differ, so the judge is discriminating.
- Grounded response, repeat run → `5/5/5, overall 5.0, verdict ship`
  (deterministic at temperature 0).

If the judge call ever fails, the handler returns 502 and the x402
middleware cancels settlement, so the buyer is never charged for a
failed evaluation. That path was not triggered in the live runs
(no judge failure occurred); it is by design, not by test.

## Notes a senior should know

- **Python/FastAPI x402 path works.** The official `x402` Python SDK
  (v2.30.0, `pip install "x402[fastapi,svm]"`) has full Solana
  support: `x402ResourceServer` + `register_exact_svm_server` on the
  seller, `x402Client` + `register_exact_svm_client` with a
  `KeypairSigner` and `wrapHttpxWithPayment` on the buyer, and a
  `payment_middleware` for FastAPI. No Express fallback was needed.
  Two doc gaps worth knowing: the docs' PyPI page still shows the old
  v0.1.1 (EVM-only) while pip installs v2.30.0, and the top-level
  `x402` package does not export the register helpers — import them
  from `x402.mechanisms.svm.exact.register` and the middleware from
  `x402.http.middleware.fastapi`.
- **The seller's USDC ATA must exist before the first payment.**
  The first paid attempts failed with 402
  `invalid_exact_svm_recipient_ata_missing` (buyer not charged,
  balance unchanged at 20.0). Fixed by creating the seller ATA once
  with `scripts/create_seller_ata.py` (cost 0.000759475 SOL: 754,475
  lamports rent + 5,000 fee). After that all payments settled.
- **This VM's egress proxy breaks httpx.** `NO_PROXY` contains
  bracketed IPv6 entries (`[::1]`), and httpx parses `NO_PROXY` as
  URL patterns when a client is built, failing with `Invalid port:
  ':1]'`. That first surfaced as "failed to initialize x402 server"
  at startup. `app/config.py` (and the buyer and ATA scripts) drop
  bracketed entries from `NO_PROXY`/`no_proxy` before any httpx
  client is built. `localhost` and `127.0.0.1` stay listed.
- **FastAPI 0.165's native telemetry crashes here.** Its `get_logger`
  call does not match the installed OpenTelemetry API, so every
  request 500'd before reaching the app. Telemetry is disabled in
  `app/main.py` (`telemetry={"tracing": False, "metrics": False,
  "logs": False}`).
- **Settlement receipt header is `PAYMENT-RESPONSE`** (x402 v2).
  `X-PAYMENT-RESPONSE` is the v1 legacy name; the buyer first read
  only the legacy name and missed the receipt even though the payment
  had settled. It now reads v2 first, v1 as fallback.
- **Devnet only. Never mainnet.** Both wallets are devnet-only.
  The seller holds 9.899235525 SOL, the buyer 0.1 SOL (settlement
  fees are paid by the facilitator, so the buyer SOL is untouched).
- **Keys:** no private key, seed phrase or API key is printed,
  logged or committed anywhere in this project. The judge key comes
  from the Secure Vault surrogate at runtime.
