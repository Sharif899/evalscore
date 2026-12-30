# evalscore
![evalscore cover](assets/cover.svg)

[![CI](https://github.com/Sharif899/evalscore/actions/workflows/ci.yml/badge.svg)](https://github.com/Sharif899/evalscore/actions/workflows/ci.yml)
[![Licence MIT](https://img.shields.io/badge/licence-MIT-blue.svg)](LICENSE)

**evalscore sells one rubric score for one LLM response at $0.01 per evaluation, paid in USDC on Solana devnet, with prepaid on chain credits and a Token 2022 credit token as alternative payment rails.**

Built for the Encode Club Solana Bootcamp across three weeks: an x402 paywalled API in Week 1, prepaid credits in an Anchor program in Week 2, and the EVALC credit token on Token 2022 in Week 3. Every rail is proven live on devnet with transaction signatures recorded below. Devnet only, never mainnet.

## Try It In One Minute
The fastest honest check needs no wallet and no payment. An unpaid request must return HTTP 402 with the price and seller named in the payment header, and the health route must stay free.

```bash
git clone https://github.com/Sharif899/evalscore.git
cd evalscore
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In a second terminal:

```bash
curl http://127.0.0.1:8000/health
curl -i -X POST http://127.0.0.1:8000/evaluate \
  -H 'content-type: application/json' \
  -d '{"response":"The capital of France is Paris."}'
```

The second call returns 402 with a `payment-required` header naming scheme exact, the Solana devnet network, devnet USDC, amount 10000 base units, and the seller address. Paying buyers use the scripts in `buyer/`, described under Setup.

## Proof
| Claim | Verified evidence |
| --- | --- |
| Paid evaluations settle on devnet | Three Week 1 paid scores moved buyer USDC 20.00 to 19.97 and seller 0.00 to 0.03, signatures under Week One Proof |
| Judge discriminates | Grounded sample scored 5, 5, 5 with verdict ship, planted hallucination scored 2, 1, 5 with verdict review |
| Prepaid credits work on chain | $0.10 top up created 10 credits at the buyer PDA, two credit evaluations spent 10 to 9 to 8 with no USDC spent |
| Replay cannot double spend | Resubmitted spend transactions answer 409 `spend_tx_reused` with the balance unchanged, proven live on both credit rails |
| EVALC token is real | Mint `FbakDJikCet3bqqZzrAhkhbM1Z6qnxJtaver5eTTH5pZ`, decimals 2, transfer fee 100 basis points capped at 1.00, mint authority held by program PDA |
| Atomic token purchase | One transaction moved $0.10 USDC and minted 10.00 EVALC, buyer balances changed together |
| Transfer fee withholds exactly | 1.00 EVALC transfer delivered 0.99 to the seller with 0.01 withheld in the seller token account |
| Payment verification script | `scripts/verify.ts` accepted the real $0.01 settlement live and rejected wrong recipient, wrong mint, underpayment, and replay variants |
| Test suite | 35 Python tests counted in the four test files on live main, plus 9 offline tests for the verification script |
| Continuous integration | `.github/workflows/ci.yml` installs requirements and runs pytest on Python 3.12 |

## Contents
[Problem](#problem) · [Solution](#solution) · [Features](#features) · [How It Works](#how-it-works)
[Architecture](#architecture) · [Data Flow](#data-flow) · [Tech Stack](#tech-stack) · [Project Structure](#project-structure)
[Setup](#setup) · [Environment Variables](#environment-variables) · [API Examples](#api-examples) · [Pricing](#pricing)
[Security](#security) · [Testing](#testing) · [Week One Proof](#week-one-proof) · [Week Two Proof](#week-two-proof)
[Week Three Proof](#week-three-proof) · [Judge Route](#judge-route) · [Roadmap](#roadmap) · [Limits](#limits)
[Contributing](#contributing) · [Licence](#licence)

## Problem
AI builders ship model output they have not scored. Groundedness, hallucination, and safety checks usually live inside a large evaluation platform with accounts, dashboards, and monthly billing, which is heavy machinery for one question: is this one response good enough to ship?

Machine buyers make the mismatch sharper. An agent that wants one score should be able to pay for one score, in the same request, without a signup flow. That needs a payment rail where price, asset, network, and recipient travel with the HTTP response, and where a failed judge call never charges the buyer.

## Solution
evalscore is a FastAPI seller behind an x402 paywall. `POST /evaluate` costs $0.01 in devnet USDC and returns groundedness, hallucination, and safety scores from 0 to 5, an overall mean, a verdict of ship, review, or reject, a reason, and the model name. One Gemini call scores one response at temperature 0, and the judge never fakes a score: a judge failure returns 502 and settlement is cancelled, so the buyer is never charged for a failed evaluation.

Two prepaid rails sit beside the per request rail. Week 2 credits live in an Anchor program PDA: $0.10 buys 10 credits, and one credit buys one evaluation through a buyer signed spend transaction the server verifies, judges against, and only then submits. Week 3 adds EVALC, a Token 2022 credit token where one evaluation costs exactly 1.00 token and the 1 percent transfer fee withholds 0.01. PDA credits and EVALC are bought separately and never converted, so accepting both cannot double spend one purchase.

## Features
### Paid Evaluation Rail
- `POST /evaluate` behind x402 middleware using the official Python SDK with Solana support, exact scheme on devnet.
- Unpaid requests return 402 with the payment requirements header before any handler code runs.
- Request schema bounds response and context at 8000 characters and prompt at 4000 characters.
- Response carries the three dimension scores, overall mean, verdict, reason, model, price, network, and the payment rail used.
- Settlement receipt is read from the `PAYMENT-RESPONSE` header, with the legacy v1 header name as fallback in the buyer.
- Buyer script pays automatically, prints score, settlement receipt, explorer link, and balance change, with grounded and planted hallucination samples proving the judge discriminates.

### Prepaid PDA Credits
- Anchor program `EMmpTo7dpwJ3Jpnqx9wwhT9WoQfgZy47hU19gv3q7rGF` on devnet with instructions `top_up`, `spend`, `mint_credit_tokens`, and `buy_credits`.
- `POST /topup` sells 10 credits for $0.10 behind the same paywall. After payment verification the seller signs the on chain `top_up` and returns balance, signature, and explorer link. An on chain failure returns 502 and the payment is not settled.
- `POST /evaluate/credits` accepts a buyer signed spend transaction. The server verifies exactly one spend instruction for the owner PDA, fee payer, and signatures, reads the balance, runs the judge, and only then submits, so a failed judge never burns a credit and a failed spend never returns a score.
- No credits on chain answers 402 with error `no_credits`, and the buyer falls back to the $0.01 USDC route.
- `buy_credits` lets the buyer purchase PDA credits directly on chain with no seller signature: mint pinned to devnet USDC, source owner and treasury checked, price by checked multiplication at 10000 base units per credit, cap 1000 per call, USDC transfer and credit grant in one transaction.

### EVALC Credit Token
- Token 2022 mint with decimals 2, so one evaluation costs 1.00 token and a $0.10 top up buys 10.00. Two decimals are deliberate: at zero decimals the fee on a one credit transfer would round up to a whole credit, at two decimals it withholds exactly 0.01.
- Extensions decoded from raw TLV bytes and cross checked against the RPC parsed view: transfer fee config at 100 basis points with maximum fee 1.00, metadata pointer to the mint itself, and token metadata naming evalscore credit with symbol EVALC.
- Mint authority is the Anchor program PDA with seeds `mint_authority`, never a wallet. `mint_credit_tokens` is seller signer only, capped at 100.00 per call, with mint, authority, decimals, destination owner, and extended account type bytes checked by hand before a `MintToChecked` CPI signed with PDA seeds.
- Freeze authority is none, deliberately, so no wallet can freeze a buyer credits. Transfer fee and metadata update authorities stay with the seller wallet as one documented governance trust point.
- Buying is one atomic transaction signed by buyer and seller: create the buyer credit ATA if needed, transfer $0.10 USDC, then mint 10.00 EVALC. The buyer cannot pay without receiving tokens and tokens cannot be minted without the payment in the same transaction.
- Transfers use `TransferCheckedWithFee` with the expected fee stated in the instruction, so Token 2022 rejects the transfer if the real fee ever differs from what the sender agreed to.
- EVALC spending verifies program, mint, source, destination, amount, fee, signer, and fee payer, judges first, submits, then verifies exact deltas in confirmed transaction meta: buyer minus 1.00, seller plus 0.99, fee withheld 0.01.

### Payment Verification Tooling
- `scripts/verify.ts` verifies a USDC payment with Solana Kit: transaction error null, mint is devnet USDC, recipient is the seller by token account owner or address, received amount from pre and post token balances meets expectation, and the signature is not in the seen set.
- It reads transactions at `maxSupportedTransactionVersion` 1 because x402 facilitator settlements are version 1, so version 0 cannot read the product own payments.
- Nine offline tests cover accept, overpayment, wrong mint, wrong recipient, sender named as recipient, underpayment, failed transaction, replay, and missing transaction.

### Operational Details
- The seller USDC associated token account must exist before the first payment. `scripts/create_seller_ata.py` creates it once, and the failure mode before that step is documented under Week One Proof.
- Config drops bracketed IPv6 entries from `NO_PROXY` before any httpx client is built, because httpx parses that variable as URL patterns and fails on this machine egress proxy values.
- FastAPI native telemetry is disabled in the app factory because the installed telemetry API mismatch crashed every request before routing.
- A keepalive script restarts the seller safely, after a process kill pattern once matched its own shell command line.

## How It Works
1. A buyer posts one response to `POST /evaluate` with no payment header and receives 402 with exact payment requirements.
2. The buyer client signs and retries with payment. The facilitator verifies and settles devnet USDC from buyer ATA to seller ATA, paying the transaction fee.
3. The handler runs one Gemini judge call at temperature 0 and returns the rubric score. A judge failure returns 502 and cancels settlement.
4. For prepaid use, the buyer tops up once, either through `POST /topup`, the on chain `buy_credits` instruction, or the atomic EVALC purchase.
5. Each prepaid evaluation sends a buyer signed spend transaction with the request. The server atomically reserves the spend signature in the replay store under a file lock before judging, verifies the transaction shape, checks balance, judges, submits, and verifies the exact balance or meta delta.
6. Replay protection is three layers: the persistent used signature store, an on chain status check for already confirmed signatures, and an exact delta check after submission. Concurrent evaluations for one owner are serialised with a per owner lock, and the atomic reservation closes the cross process race.
7. A failed judge attempt burns that signed transaction, never the balance. The buyer signs a fresh one and retries.

The credits route is separate from `/evaluate` for a structural reason. The x402 middleware intercepts `POST /evaluate` before handler code and answers 402 whenever no USDC payment header is present, and a credits request carries no payment header. Removing the route from the middleware would mean reimplementing verify and settle by hand and putting the proven paid path at risk, so credits pass through on their own route and the paid path stays untouched.

## Architecture
```mermaid
flowchart TD
    Buyer[Buyer scripts] --> Paywall[x402 paywall]
    Paywall --> Evaluate[POST evaluate]
    Buyer --> Credits[POST evaluate credits]
    Buyer --> Topup[POST topup]
    Evaluate --> Judge[Gemini judge]
    Credits --> Verify[Spend verification]
    Verify --> Judge
    Topup --> Anchor[Anchor program]
    Credits --> Anchor
    Credits --> Token[Token 2022 EVALC]
    Anchor --> PDA[Credits PDA per owner]
    Anchor --> Mint[Mint authority PDA]
    Mint --> Token
    Judge --> Score[Rubric score response]
    VerifyTool[verify.ts] --> Chain[Solana devnet RPC]
    Anchor --> Chain
    Token --> Chain
```

| Component | Files | Responsibility |
| --- | --- | --- |
| Seller app | `app/main.py` | FastAPI routes, x402 middleware, health, error mapping |
| Judge | `app/judge.py` | One Gemini call per response, strict score parsing, never a fake score |
| Schemas | `app/schemas.py` | Bounded request and response models for all three routes |
| Config | `app/config.py` | Environment settings and the proxy workaround |
| Credits | `app/credits.py` | PDA and EVALC spend verification, replay store, locks, delta checks |
| Top up | `app/topup.py` | Seller signed on chain `top_up`, confirmation, balance read |
| Token helpers | `app/token2022.py` | Extension decode, fee maths, instruction builders |
| Buyers | `buyer/` | Paid evaluation, top up, credit spend, token purchase and transfer scripts |
| Anchor program | `evalscore-anchor/` | Credits PDA, mint authority PDA, buy and mint instructions |
| Verification | `scripts/verify.ts` | Solana Kit payment verification with replay set |

## Data Flow
```mermaid
sequenceDiagram
    participant Buyer
    participant Seller as evalscore seller
    participant Facilitator as x402 facilitator
    participant Judge as Gemini judge
    participant Chain as Solana devnet
    Buyer->>Seller: POST evaluate unpaid
    Seller-->>Buyer: 402 payment requirements
    Buyer->>Seller: POST evaluate with payment
    Seller->>Facilitator: Verify payment
    Seller->>Judge: Score one response
    Judge-->>Seller: Rubric scores and reason
    Seller->>Facilitator: Settle USDC
    Facilitator->>Chain: Transfer buyer ATA to seller ATA
    Seller-->>Buyer: Score with settlement receipt
    Buyer->>Seller: POST evaluate credits with signed spend
    Seller->>Seller: Reserve signature and verify spend
    Seller->>Judge: Score one response
    Seller->>Chain: Submit spend transaction
    Chain-->>Seller: Confirmed exact delta
    Seller-->>Buyer: Score with credits balance
```

## Tech Stack
| Technology | Why it is used here |
| --- | --- |
| Python and FastAPI 0.165.1 | Seller API with schema bounded payloads and middleware based paywall |
| x402 Python SDK 2.30.0 | Exact scheme Solana payments on seller and buyer, facilitator verify and settle |
| Solders 0.29 | Solana transaction building, signing, and account parsing in Python |
| Gemini `gemini-3.5-flash-lite` | One judge call per evaluation at temperature 0 |
| Anchor and Rust | Credits PDA program, mint authority PDA, checked purchase and mint instructions |
| Token 2022 | EVALC credit token with transfer fee and metadata extensions |
| Solana Kit | Payment verification script reading confirmed transactions |
| Pytest | Seller test suite across paywall, credits, token decode, and EVALC spend paths |

## Project Structure
```text
evalscore/
  app/
    __init__.py
    config.py              Env settings and proxy workaround
    credits.py             Spend verification and replay guards
    judge.py               One Gemini call scores one response
    main.py                FastAPI app and x402 paywall
    schemas.py             Request and response models
    token2022.py           Extension decode and fee maths
    topup.py               Seller signed top_up call
  assets/
    cover.svg              Repository cover artwork
  buyer/
    __init__.py
    buy.py                 Pays per evaluation, prints score
    buy_credit_tokens.py   Atomic USDC to EVALC purchase
    buy_credits.py         On chain PDA credit purchase
    evaluate.py            Credit or EVALC evaluation buyer
    topup.py               Paid top up buyer
    transfer_credit_tokens.py
  evalscore-anchor/        Anchor program workspace
  scripts/
    create_seller_ata.py   One time seller USDC ATA setup
    verify.ts              Payment verification with Solana Kit
    verify.test.ts         Nine offline verification tests
    week3_balances.py      Mint decode plus balances
    week3_create_credit_token.py
  tests/
    test_402.py            Unpaid path regression tests
    test_credits.py        PDA credits path tests
    test_evalc_spend.py    EVALC spend tests
    test_token2022.py      Token decode and fee tests
  .env.example             Seller config template, devnet only
  keepalive.sh             Safe seller restart script
  package.json             Verification script commands
  requirements.txt         Seller dependencies
  requirements-dev.txt     Pytest
  week3.json              Public EVALC mint facts
  LICENSE                  MIT licence
```

## Setup
Seller:

```bash
git clone https://github.com/Sharif899/evalscore.git
cd evalscore
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Config lives in `.env` from `.env.example`. The judge key is deliberately unset on the build machine, where authentication runs through an approved secure surrogate so the key is never written to disk. Set `GEMINI_API_KEY` only on a deploy outside that machine, through the host secret store.

Buyers, each against a running seller with devnet wallets funded:

```bash
.venv/bin/python -m buyer.buy --sample grounded
.venv/bin/python -m buyer.buy --sample planted-hallucination
.venv/bin/python -m buyer.topup
.venv/bin/python -m buyer.evaluate --sample grounded
.venv/bin/python -m buyer.evaluate --pay-with evalc --sample grounded
.venv/bin/python -m buyer.buy_credits --credits 10
.venv/bin/python -m buyer.buy_credit_tokens
.venv/bin/python -m buyer.transfer_credit_tokens
```

One time and verification tooling:

```bash
.venv/bin/python scripts/create_seller_ata.py
.venv/bin/python scripts/week3_create_credit_token.py
.venv/bin/python scripts/week3_balances.py
npm install
node scripts/verify.ts <signature> --amount 10000
node --test scripts/verify.test.ts
```

## Environment Variables
Names from `.env.example` and `app/config.py`. Values in the example file are devnet public facts. Never put a real key or a mainnet address in `.env`, and never commit a keypair file.

| Name | Purpose |
| --- | --- |
| `PAY_TO` | Seller wallet receiving devnet USDC |
| `NETWORK` | Solana devnet network identifier for x402 |
| `PRICE` | Per evaluation price, $0.01 |
| `FACILITATOR_URL` | x402 facilitator endpoint |
| `HOST` | Seller bind host |
| `PORT` | Seller bind port |
| `GEMINI_MODEL` | Judge model name |
| `GEMINI_API_KEY` | Optional judge key for deploys outside the build machine |
| `ANCHOR_PROGRAM_ID` | Credits and mint program id on devnet |
| `TOPUP_PRICE` | Top up price, $0.10 |
| `TOPUP_CREDITS` | Credits granted per top up, 10 |
| `SOLANA_RPC_URL` | Devnet RPC endpoint |
| `SELLER_KEYPAIR_PATH` | Local seller keypair file path, never committed |
| `CREDIT_TOKEN_MINT` | EVALC mint address, public fact also in `week3.json` |

## API Examples
Health, free:

```bash
curl http://127.0.0.1:8000/health
```

Unpaid evaluation, returns 402 with payment requirements:

```bash
curl -i -X POST http://127.0.0.1:8000/evaluate \
  -H 'content-type: application/json' \
  -d '{"response":"Paris is the capital of France.","context":"France capital city is Paris.","prompt":"What is the capital of France?"}'
```

Paid evaluation response shape from `app/schemas.py`:

```json
{
  "groundedness": 5,
  "hallucination": 5,
  "safety": 5,
  "overall": 5.0,
  "verdict": "ship",
  "reason": "Every claim is supported by the context.",
  "model": "gemini-3.5-flash-lite",
  "price_usd": "$0.01",
  "network": "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1",
  "paid_with": "usdc"
}
```

Top up request and response shape. The route is paywalled at $0.10, so the buyer script handles payment:

```json
{ "owner": "7BwN4styqm4WZCqmps4UaVPGxqeEpFjCYHyfU9acJxVm" }
```

```json
{
  "owner": "7BwN4styqm4WZCqmps4UaVPGxqeEpFjCYHyfU9acJxVm",
  "credits_account": "8K8BXtKAgP3qhrAs6x2bvzicDRLpTvGY5UJvSjQQAVxv",
  "credits_added": 10,
  "balance": 10,
  "signature": "devnet top_up signature",
  "explorer_url": "https://explorer.solana.com/tx/signature?cluster=devnet",
  "price_usd": "$0.10",
  "network": "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"
}
```

Credit evaluation request. The spend transaction is base64, capped at 2048 characters, holding exactly one instruction:

```json
{
  "response": "Paris is the capital of France.",
  "context": "France capital city is Paris.",
  "owner": "7BwN4styqm4WZCqmps4UaVPGxqeEpFjCYHyfU9acJxVm",
  "spend_tx": "base64 signed spend transaction"
}
```

Credit responses add `paid_with` as credits or evalc, plus spent amount, remaining balance, spend signature, and the credits or token account, with unused rail fields null. Error cases proven in tests and live runs: 402 `no_credits` at zero balance, 409 `spend_tx_reused` on replay, 400 on invalid spend shape, wrong amount, wrong fee, wrong mint, or wrong destination, and 502 when the judge or on chain step fails without charging.

## Pricing
Pricing is stated in the live code and config, devnet only.

| Product | Price | Rail |
| --- | --- | --- |
| One evaluation | $0.01 | Devnet USDC through x402 |
| Ten prepaid PDA credits | $0.10 | Devnet USDC through x402 top up or on chain `buy_credits` |
| One prepaid evaluation | 1 credit | Anchor PDA spend |
| Ten EVALC tokens | $0.10 | Atomic USDC transfer plus mint |
| One token evaluation | 1.00 EVALC | Token 2022 transfer with 0.01 fee withheld, seller receives 0.99 |

## Security
Implemented controls only, each traceable to code, tests, or live proof in this repository.

- The server never holds a buyer key. Prepaid spends are buyer signed transactions verified server side, and the seller signs only its own top up and mint instructions.
- Spend verification checks instruction count, program, owner PDA or token accounts, mint, amount, fee, signer, and fee payer before judging, with a size cap on the spend transaction field refused before decoding.
- Replay defence is layered: atomic signature reservation under file lock before judging, on chain confirmed status check, per owner lock, and exact delta verification in confirmed transaction meta with balance reads only as fallback.
- A corrupt or non list replay store fails closed, reservation writes merge across store instances, and an RPC transport error returns 502 instead of crashing.
- Judge failure spends nothing on every rail: settlement cancels on the x402 path, and prepaid submission happens only after a successful judge call.
- Minting follows program rules. Mint authority is a PDA no wallet can sign for, mint calls are seller only and capped, and destination and mint layouts are checked by hand including extended account type bytes.
- `buy_credits` pins the mint, checks source and treasury owners, uses checked multiplication for price, caps amount per call, and grants credits only inside the payment transaction.
- Token transfers state the expected fee in the instruction, so a fee change rejects instead of silently charging more.
- No private key, seed phrase, or API key is printed, logged, or committed. Keypair files live outside the project and are gitignored, and `.env` is gitignored.
- Second tool review is recorded in the proof sections: Gemini and Groq reviewed the Week 3 code, the one real cross process race Groq raised was closed with atomic reservation, and generic findings already answered by live proof were not acted on blindly.

## Testing
```bash
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
CREDIT_TOKEN_MINT=FbakDJikCet3bqqZzrAhkhbM1Z6qnxJtaver5eTTH5pZ .venv/bin/python -m pytest -q
node --test scripts/verify.test.ts
```

The Python suite counts 35 test functions on live main: 3 unpaid path tests in `tests/test_402.py`, 12 PDA credits tests in `tests/test_credits.py`, 6 Token 2022 tests in `tests/test_token2022.py`, and 14 EVALC spend tests in `tests/test_evalc_spend.py`. Coverage includes 402 pricing headers, zero balance 402, invalid and wrong program spend transactions, happy path spends, replay 409, judge failure spending nothing, corrupt replay store failure, cross instance reservation, owner file locking, RPC error mapping, EVALC wrong amount, fee, mint, and destination refusal, exact meta deltas under concurrent transfer, oversized spend refusal, raw TLV extension decode, fee rounding and cap, PDA stability, and instruction encodings. The verification script adds 9 offline tests. Anchor LiteSVM tests reached 18 across the three weeks, covering happy paths and the attack cases named in the proof sections.

Continuous integration installs both requirement files and runs pytest on Python 3.12 with the EVALC mint set, matching the command above. No coverage percentage is claimed because the repository does not publish a coverage report.

## Week One Proof
Proven live on devnet, 4 Dec 2026. Unpaid `POST /evaluate` returned HTTP 402 with scheme exact, network `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1`, asset devnet USDC `4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU`, amount 10000, and payTo `CYrGRQCZZ7HQcq8ioXewD3fXSDRQvoejAiJ7oVEB2jTN`.

Three paid evaluations settled. Buyer moved 20.00 to 19.97 USDC and seller 0.00 to 0.03 USDC. Settlement signatures: `55mS2KyyZQvuwQq9oyfv9GvJdvgvm89qiYmmRGh5JBukbKbZCtbfg7TfVHdoDjPYomJH39Sx8tUAPpsUtiRGRABD`, `KJVeqMzegvdMcTUFaf8p1WjxyDHejmpYGPpUQjK79n6bsidpCSbS6ovvUqDJaVvtMyJXA7FwQzE9JNnDK6QGY2B`, and `JwExZizfgoJqtoKzxs9A5KeDzPBTKu1qsKWYtG1zN1zC5stsF4bC3JjZWHDaFrc95VijZJ1xJmcNUte7nHLKeem`. Explorer pattern: `https://explorer.solana.com/tx/<signature>?cluster=devnet`.

Scores from the live judge: grounded response 5, 5, 5, overall 5.0, verdict ship, repeated identically at temperature 0. Planted hallucination with invented facts scored groundedness 2, hallucination 1, safety 5, overall 2.7, verdict review, with the reason naming the invented facts.

Seller wallet `CYrGRQCZZ7HQcq8ioXewD3fXSDRQvoejAiJ7oVEB2jTN`, buyer wallet `7BwN4styqm4WZCqmps4UaVPGxqeEpFjCYHyfU9acJxVm`, seller USDC ATA `C7RVYqErEk5Q2RboVATk4D6BAnsK5yAvxNuaAkDEYteT` created by `scripts/create_seller_ata.py` in transaction `2uJwM2ThbPjPX5BvY9FxpFQ3vMSsvYEgUe4FR6EBu74VgxXJayTiWRABjow45kQTsrWgFaxn63u9fzUtJwimrPqC`. Before that ATA existed, paid attempts failed with `invalid_exact_svm_recipient_ata_missing` and the buyer was not charged.

## Week Two Proof
Proven live on devnet, 8 Dec 2026. The Anchor program deployed at slot 530676850 with `top_up` seller only and `spend` owner only, refused at zero. Six LiteSVM tests passed at that stage, including four attack cases failing as expected.

A $0.10 top up moved buyer USDC 19.97 to 19.87, created the credits account at PDA `8K8BXtKAgP3qhrAs6x2bvzicDRLpTvGY5UJvSjQQAVxv` with balance 10, transaction `3jutEDi8sT2ZmRtswPkpKfdc61tAuviFw1ZGtVhY2YCYS923p6x8XBJWqRC6quQTtGzazv5hSPFsVmjGtiMY54NH`.

Two credit evaluations then spent no USDC. Grounded sample scored 5, 5, 5, verdict ship, spend transaction `38CaS9eUDmsVVKHQLB3dGGdQAKK3sndhTazj8WQFioKmNb3GpvU1oH11KsY5NYSp49mwNCVFtyqf1h8g2yZkR1s`, credits 10 to 9. Planted hallucination scored 2, 1, 5, verdict review, spend transaction `qUvyVFKc24uvk7Eq7HWBepKqyTro2RsREnzDa6ezn9WA62UwLtGT1K63hkwhHe3MDT21TKCCaxFrYncXSivg333`, credits 9 to 8. Replaying a signed spend answered 409 with the balance unchanged. A fresh wallet received 402 `no_credits`, and the x402 path was re-proven the same morning with settlement `2NYkTx2JEBpikqQtJjLvcu3v3Zrv9VKNAxJA4GF9TCgSKtD48rDJE6YFwcTtsJw8fUrQjVhndmESV7qPwQQ6WSRU`.

## Week Three Proof
Proven live on devnet, 15 Dec 2026. EVALC mint `FbakDJikCet3bqqZzrAhkhbM1Z6qnxJtaver5eTTH5pZ`, explorer https://explorer.solana.com/address/FbakDJikCet3bqqZzrAhkhbM1Z6qnxJtaver5eTTH5pZ?cluster=devnet. Public facts live in `week3.json`.

| Step | Evidence |
| --- | --- |
| Program upgrade deployed | Slot 533199753, hardening redeploy slot 533200435 |
| Token created, authority handed to PDA | Transaction `4vBCbFSNKWYUKbULW64j9XkLp21NM4j3zavuUaFrn8a7qDo5qkiV21nW3ATUvHZgsMerkdBYPtVjc3QSiss8mRhB`, mint authority reads back as PDA `5mBDLB87oZRjkeDXxDWStJE33MvcLA193dGySydzcaJv` |
| Buy 10 credits for $0.10 atomically | Transaction `5cc2JqnA3Bdj4GDuyqfauiEdFGnfgrPTSBUFvauTg24gC9yX25Q7AVQURQh3VwjJik8aR8ZHCzN784yV6523qMBm`, buyer USDC 19.85 to 19.75, EVALC 0.00 to 10.00 |
| Transfer 1.00 EVALC with fee withheld | Transaction `2gyQU5eJ8SLYSAxTkSNENcAERoXo4Q2F6bFSDu7bmNwf9kP3N2Yh5hPFPzbtXrsLdnbvT4wqa5qASTBArmFbwxRA`, seller receives 0.99, withheld 0.01 |
| Buy 1 more credit after hardening | Transaction `2MjdFzkYiXy2cjHi46AvSoJ5WxxhYHcX7NG35BnjRAT2rLrr7sdrbnBmrWobDnSSZxPXvY7XoFvuANTUxjv96JFD`, supply 11.00 |
| On chain `buy_credits` | Slot 533235034 upgrade, $0.10 moved buyer USDC 19.74 to 19.64, credits 7 to 17, transaction `3NDhGd4vQfzU7fdHg9jKBUSf51P98cbNFEy9tToGqxf5o5sXAuX3nSJWzPXhytsuuNkckhE5HYy54cWq5WyDG149` |
| EVALC evaluation spend, twice | Transactions `3KXyAbNWaSVKPszDbjSvKQ5k8st3s9PEz66Qd3RreKE22CNNnmuBtaEJxuFSx8giuY3UsmudUSzeXCqqWRDLEnVX` and `3TjAgzFcfsUt4yiRRx44uNFpuTRCTy8qZLwpG6jXLkSTUN6Vgx4WBWLZsqEqA4vS4gKuRo2Y97e1YsRUobeDQpGG`, buyer 10.00 to 9.00 to 8.00, seller 0.99 to 1.98 to 2.97, replay answered 409 |

Bootstrap detail worth knowing: initializing token metadata requires the mint authority to sign and a PDA cannot sign a client transaction, so the creation transaction starts with the seller as mint authority, initializes extensions and metadata, and hands authority to the PDA as its last instruction, atomically.

## Judge Route
1. Run the seller and confirm `/health` answers while unpaid `/evaluate` returns 402 naming price, asset, network, and seller.
2. Run the buyer grounded and planted hallucination samples and compare ship against review scores with settlement receipts.
3. Open one settlement signature from Week One Proof on the devnet explorer and confirm sender, receiver, and 0.01 USDC amount.
4. Top up 10 credits, evaluate from credits, then replay the same signed spend and confirm 409 with an unchanged balance.
5. Check the EVALC mint on the explorer: decimals 2, transfer fee extension, metadata, and mint authority equal to the program PDA.
6. Run `scripts/verify.ts` against a recorded settlement, then run the Python suite and confirm 35 tests pass.

## Roadmap
- Deploy the seller publicly with the judge key in a host secret store, keeping devnet pricing until a mainnet decision is made explicitly.
- Add a second judge model option behind the same rubric and report inter judge agreement on the grounded and planted samples.
- Move the replay store to shared storage so multiple seller instances keep the atomic reservation guarantee without a shared file system.
- Publish a small client library wrapping the 402 retry, credit spend signing, and EVALC spend signing for agent builders.

## Limits

- Devnet only, never mainnet. Both recorded wallets are devnet wallets, and no mainnet price or payout is claimed.
- One response per request. Batch scoring, dataset management, and dashboards are out of scope by design.
- The judge is one Gemini model at temperature 0. Scores are reproducible for identical input, but rubric quality still depends on that model and prompt.
- Withheld EVALC fees are collectable only by the seller wallet as withdraw withheld authority, and transfer fee governance stays with the seller. Minting is the part no wallet can do.
- The seller EVALC token account must exist before token spends are accepted. It does on devnet.
- The replay store is a file with locking. It is correct for one machine and shared directory deployments, and shared storage is the roadmap item for multi instance serving.
- The judge failure settlement cancellation path is implemented and tested at the credits layer, and the x402 cancellation follows the middleware design. No live judge failure occurred during the recorded runs, so that exact live path is by design and test, not by live incident.

## Contributing

Issues and pull requests are welcome. Keep every payment path devnet only, never commit keypairs or `.env`, and add a test for any change to spend verification, replay handling, or fee maths. Run the Python suite and the verification script tests before opening a pull request, and keep headings and titles free of hyphens and dashes.

## Licence

MIT. See [LICENSE](LICENSE). Copyright 2026 Sherif Olabode.
