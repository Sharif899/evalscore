# evalscore

[![CI](https://github.com/Sharif899/evalscore/actions/workflows/ci.yml/badge.svg)](https://github.com/Sharif899/evalscore/actions/workflows/ci.yml)

Tests: 35 passed. Live devnet payment proof is recorded below.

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
    main.py      FastAPI app + x402 paywall (POST /evaluate, $0.01; POST /topup, $0.10; POST /evaluate/credits, 1 credit)
    judge.py     One Gemini call scores one response (never fakes a score)
    schemas.py   Request/response models
    config.py    Env settings + the egress-proxy workaround (see below)
    topup.py     On-chain top_up call: seller signs, sends, confirms, reads balance
    credits.py   Credits spend flow: verify buyer-signed PDA spend or 1.00 EVALC transfer, judge, submit, replay guards
    token2022.py Week 3 Token 2022 helpers: extension decode, fee maths, instruction builders
  buyer/
    buy.py       Buyer script: pays automatically, prints score + settlement
    topup.py     Top-up buyer: pays $0.10, prints credits before/after + settlement
    evaluate.py  Credit buyer: evaluates from PDA credits or EVALC (--pay-with evalc), falls back to $0.01 USDC
    buy_credits.py  Week 3 buyer: buy PDA credits through the program buy_credits CPI
    buy_credit_tokens.py  Week 3 buyer: pay USDC, receive EVALC, one atomic transaction
    transfer_credit_tokens.py  Week 3 transfer proof with fee withheld
  scripts/
    create_seller_ata.py   One-time setup: create the seller's USDC ATA
    verify.ts    Week 3 Exercise 1: verify a USDC payment with Solana Kit (9 tests in verify.test.ts)
    week3_create_credit_token.py  One-time EVALC mint creation, idempotent
    week3_balances.py  Mint extension decode plus buyer and seller balances
  tests/
    test_402.py  Unpaid-path regression tests (3 passed)
    test_credits.py  Credits-path tests: 402 no credits, replay 409, judge failure spends nothing (7 passed)
    test_token2022.py  Token 2022 decode, fee and instruction tests (6 passed)
    test_evalc_spend.py  EVALC spend tests: happy path, replay, wrong amount, fee, mint, destination, meta deltas (12 passed)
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

## Week 2: prepaid credits on chain (Tue 8 Dec 2026)

Deck 02 "Your Own Program" reshaped the Week 2 layer to the exact
deck shape and deployed it to devnet. The Anchor program is at
`../evalscore-anchor/`, program ID
`EMmpTo7dpwJ3Jpnqx9wwhT9WoQfgZy47hU19gv3q7rGF`, deployed in slot
530676850, authority the seller wallet. Two instructions only:
`top_up` (ADMIN/seller only, creates the credits account on the
first top up) and `spend` (owner only, refused at zero). Six
LiteSVM tests pass: happy path top up 10, spend 3, balance 7, plus
the four deck attacks, each failing as expected.

The seller gained `POST /topup`: $0.10 buys 10 credits, paid in
devnet USDC behind the same x402 paywall. After payment is
verified, the seller signs the on-chain `top_up` with its own
keypair and returns the balance, the transaction signature and an
Explorer link. If the on-chain call fails, the handler returns 502
and the payment is not settled. Unpaid `/topup` returns 402.
`buyer/topup.py` runs the paid flow: `python -m buyer.topup
[--url http://127.0.0.1:8001]`.

Proven live Tue 8 Dec morning: buyer paid $0.10 (USDC 19.97 →
19.87), top_up tx
`3jutEDi8sT2ZmRtswPkpKfdc61tAuviFw1ZGtVhY2YCYS923p6x8XBJWqRC6quQTtGzazv5hSPFsVmjGtiMY54NH`,
buyer credits went from no account to 10, verified on chain at PDA
`8K8BXtKAgP3qhrAs6x2bvzicDRLpTvGY5UJvSjQQAVxv` (owned by the
program, balance 10, bump 255). A paid evaluation afterwards still
works: grounded sample scored 5/5/5, verdict ship, $0.01 settled.

Two fixes along the way, both in the seller, not the program:
solders 0.29 has no `Transaction.serialize()` (use `bytes(tx)`),
and the first `pkill` restart matched its own shell command line
and killed itself — restart through `keepalive.sh` instead.

## Week 2 follow-up: spend credits for an evaluation (Tue 8 Dec 2026)

The credits are now actually usable. `POST /evaluate/credits`
scores one response for 1 prepaid credit instead of $0.01 USDC.

Why a separate route, not `/evaluate` itself: the x402
middleware intercepts `POST /evaluate` before any handler code
runs and answers 402 whenever there is no USDC payment header.
A credits request carries no payment header, so it could never
reach the handler on that path. Putting credits on `/evaluate`
would mean removing the route from the middleware and
reimplementing the verify/settle protocol by hand, which would
put the proven Week 1 paid path at risk. `/evaluate`, `/topup`
and `/health` are untouched; the credits route passes straight
through the middleware.

How it works (`app/credits.py`): the buyer signs a spend
transaction for their own credits PDA and sends it with the
request. The server verifies it (exactly one `spend`
instruction, for this owner's PDA, fee payer is the owner,
signatures valid, not already used), reads the on-chain balance,
runs the judge, and only then submits the spend. A failed judge
never burns a credit; a failed spend never returns a score.
Replay protection is three layers: a persistent store of used
spend signatures (`data/used_spend_signatures.json`, survives
restarts), an on-chain status check for already-confirmed
signatures, and a balance check after the spend (it must drop by
exactly 1). Concurrent evaluations for the same owner are
serialised with a per-owner lock. The server never holds a
user's key, and the program is not weakened.

No credits on chain answers 402 with error `no_credits`, and
the buyer falls back to `POST /evaluate` ($0.01 USDC).
`buyer/evaluate.py` runs the whole flow: `python -m
buyer.evaluate [--url http://127.0.0.1:8001] [--sample
grounded|planted-hallucination]`. Seller tests: 10 passed
(`tests/test_402.py` 3, `tests/test_credits.py` 7, including a
replay test and a judge-failure-spends-nothing test).

Proven live Tue 8 Dec 2026: buyer evaluated twice from credits,
no USDC spent. Grounded sample scored 5/5/5, verdict ship, spend
tx
`38CaS9eUDmsVVKHQLB3dGGdQAKK3sndhTazj8WQFioKmNb3GpvU1oH11KsY5NYSp49mwNCVFtyqf1h8g2yZkR1s`
(slot 530687809, program log "spent 1 credit ..., balance is now
9"), credits 10 → 9, USDC untouched at 19.86. Planted
hallucination scored 2/1/5, verdict review, spend tx
`qUvyVFKc24uvk7Eq7HWBepKqyTro2RsREnzDa6ezn9WA62UwLtGT1K63hkwhHe3MDT21TKCCaxFrYncXSivg333`,
credits 9 → 8. A replay of the same signed spend transaction was
answered 409 `spend_tx_reused` and the balance stayed put, so one
credit buys exactly one evaluation. A fresh wallet with no credits
account gets 402 `no_credits` from the credits route, and the
unpaid `/evaluate` still answers the x402 402 ($0.01). The x402
path itself was re-proven the same morning: grounded sample 5/5/5,
settlement tx
`2NYkTx2JEBpikqQtJjLvcu3v3Zrv9VKNAxJA4GF9TCgSKtD48rDJE6YFwcTtsJw8fUrQjVhndmESV7qPwQQ6WSRU`,
USDC 19.86 → 19.85.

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

## Week 3: credit token on Token 2022 (Tue 15 Dec 2026)

The prepaid credits are now also a real Token 2022 token:
**evalscore credit (EVALC)**, mint
`FbakDJikCet3bqqZzrAhkhbM1Z6qnxJtaver5eTTH5pZ`, decimals 2, so
one evaluation costs 1.00 token and a $0.10 top up buys 10.00.
Public facts are in `week3.json`. Explorer:
https://explorer.solana.com/address/FbakDJikCet3bqqZzrAhkhbM1Z6qnxJtaver5eTTH5pZ?cluster=devnet

Extensions on the mint, decoded from raw TLV bytes by
`app/token2022.py` and cross checked against the RPC parsed
view (`scripts/week3_balances.py` prints both, they match):

- **Transfer fee config:** 100 basis points (1 percent),
  maximum fee 1.00 token. Two decimals are deliberate: at zero
  decimals the fee on a one credit transfer would round up to a
  whole credit; at two decimals it withholds exactly 0.01.
- **Metadata pointer** to the mint itself, plus **token
  metadata** in the mint account: name evalscore credit, symbol
  EVALC, uri this repo.

**Mint authority is the Anchor program PDA**
(`5mBDLB87oZRjkeDXxDWStJE33MvcLA193dGySydzcaJv`, seeds
`["mint_authority"]`), never a wallet. The program gained a
third instruction, `mint_credit_tokens(amount)`: ADMIN (seller)
signer only, amount capped at 100.00 per call, mint and
destination checked by hand against the Token 2022 layouts
(mint authority must be exactly the PDA, decimals must match,
destination must be a Token 2022 account for this mint owned by
the named buyer, extended account type bytes verified), then a
`MintToChecked` CPI signed with the PDA seeds. No anchor-spl
dependency; the checks are explicit in
`evalscore-anchor/programs/evalscore-anchor/src/instructions/mint_credit_tokens.rs`.
Bootstrap note: initializing token metadata requires the mint
authority to sign and a PDA cannot sign a client transaction, so
the creation transaction starts with the seller as mint
authority, initializes the extensions and metadata, and its
last instruction hands mint authority to the PDA, atomically.
The transfer fee authorities stay with the seller wallet so the
fee can be governed and withheld fees collected (for example
`spl-token withdraw-withheld-tokens`); that is a deliberate,
documented trust point, unlike minting, which no wallet can do.

**Buying is one atomic transaction** (`buyer/buy_credit_tokens.py`,
signed by buyer and seller): create the buyer credit ATA if
needed, `TransferChecked` $0.10 devnet USDC buyer to seller,
then `mint_credit_tokens` mints 10.00 EVALC to the buyer. The
buyer cannot pay without receiving tokens and tokens cannot be
minted without the payment in the same transaction. That is
stronger than the Week 2 x402 top up, where settlement and the
credit top up are two steps. **Transferring**
(`buyer/transfer_credit_tokens.py`) uses
`TransferCheckedWithFee` with the expected fee stated in the
instruction, so Token 2022 rejects the transfer if the real fee
ever differs from what the sender agreed to.

Proven live Tue 15 Dec 2026, all devnet:

| Step | Evidence |
| --- | --- |
| Program upgrade deployed | Slot 533199753, then hardening redeploy slot 533200435. Program `EMmpTo7dpwJ3Jpnqx9wwhT9WoQfgZy47hU19gv3q7rGF` |
| Token created, authority handed to PDA | Tx `4vBCbFSNKWYUKbULW64j9XkLp21NM4j3zavuUaFrn8a7qDo5qkiV21nW3ATUvHZgsMerkdBYPtVjc3QSiss8mRhB`. Mint authority reads back as the PDA, supply 0, three extensions decode raw and parsed identically |
| Buy 10 credits for $0.10 USDC, atomic | Tx `5cc2JqnA3Bdj4GDuyqfauiEdFGnfgrPTSBUFvauTg24gC9yX25Q7AVQURQh3VwjJik8aR8ZHCzN784yV6523qMBm`. Buyer USDC 19.85 to 19.75, EVALC 0.00 to 10.00 |
| Transfer 1.00 EVALC buyer to seller, fee withheld | Tx `2gyQU5eJ8SLYSAxTkSNENcAERoXo4Q2F6bFSDu7bmNwf9kP3N2Yh5hPFPzbtXrsLdnbvT4wqa5qASTBArmFbwxRA`. Buyer 10.00 to 9.00, seller receives 0.99, withheld amount in the seller token account reads 1 base unit (0.01) |
| Buy 1 more credit after hardening redeploy | Tx `2MjdFzkYiXy2cjHi46AvSoJ5WxxhYHcX7NG35BnjRAT2rLrr7sdrbnBmrWobDnSSZxPXvY7XoFvuANTUxjv96JFD`. Buyer USDC 19.75 to 19.74, EVALC 9.00 to 10.00, supply 11.00 |

Tests: Anchor LiteSVM 11 passed (6 Week 2 credits, 5 Week 3
mint: happy path plus stranger cannot mint, zero and over cap
amounts fail, destination owner mismatch fails, mint not
controlled by the PDA fails). Python seller suite at that
stage 16 passed (10 existing, 6 new Token 2022: raw TLV decode against the
layout verified on a real devnet mint, fee rounding and cap,
PDA pinning, instruction encodings). Second tool review:
Gemini and Groq reviewed the new program and client code. Groq
reported no real security bugs. Gemini mostly raised generic
points that the live proof already answers (base mint offsets
do not shift with extensions, the owner check runs in the
handler before the CPI, devnet USDC is on the legacy token
program); its one useful hardening, verifying the extended
account type bytes, was applied, retested and redeployed, then
proven with the 1 credit buy above.

Run it:

```bash
.venv/bin/python scripts/week3_create_credit_token.py  # once, idempotent
.venv/bin/python -m buyer.buy_credit_tokens            # $0.10, 10.00 EVALC
.venv/bin/python -m buyer.transfer_credit_tokens       # 1.00, fee 0.01
.venv/bin/python scripts/week3_balances.py             # balances + decode
```

## Week 3 Deck 03 completion (Tue 15 Dec 2026 recheck)

Deck 03 rendered on the recheck and its exact done when list
was compared with the build above. Three items were missing
or weaker than the deck and were fixed the same morning.
EVALC spending, the known gap from the first Week 3 report,
was fixed with them.

**Exercise 1, verify a payment properly: `scripts/verify.ts`.**
Solana Kit `getTransaction` (jsonParsed, confirmed,
maxSupportedTransactionVersion 1; the deck example uses 0, but
x402 facilitator settlements are version 1, so 0 cannot read
the product's own payments). It checks meta.err is null, the
mint is devnet USDC, the recipient is the seller by token
account owner or address, the received amount from pre and
post token balances is at least the expected amount, and the
signature is not in the seen set. Nine offline tests cover
accept, overpayment, wrong mint, wrong recipient, sender
named as recipient, underpayment, failed transaction, replay
and missing transaction. Live proof against the real $0.01
x402 settlement
`2NYkTx2JEBpikqQtJjLvcu3v3Zrv9VKNAxJA4GF9TCgSKtD48rDJE6YFwcTtsJw8fUrQjVhndmESV7qPwQQ6WSRU`
(https://explorer.solana.com/tx/2NYkTx2JEBpikqQtJjLvcu3v3Zrv9VKNAxJA4GF9TCgSKtD48rDJE6YFwcTtsJw8fUrQjVhndmESV7qPwQQ6WSRU?cluster=devnet):
accepted at 10,000 base units received, and rejected live as
wrong_recipient, wrong_mint, underpayment and replay when
each expectation was changed. Run it:
`node scripts/verify.ts <signature> [--amount 10000] [--seen-file data/verified_payments.json]`
after `npm install`. Tests: `node --test scripts/verify.test.ts`.

**Exercise 2, buy_credits CPI.** The Anchor program gained
`buy_credits(amount)`: buyer signs, mint pinned to devnet
USDC, source account owner must be the buyer, treasury owner
must be ADMIN, price by checked multiplication at 10,000 base
units per credit, cap 1,000 per call, CPI `TransferChecked`
moves the USDC, then credits are added to the buyer's PDA in
the same transaction. Upgraded on devnet in slot 533235034.
Seven new LiteSVM attack and happy path tests (Anchor 18
total): wrong mint, wrong treasury, wrong source authority,
zero, over cap and overflow amounts, replay with no double
credit or charge, insufficient USDC, and buy 10 then 5 moving
USDC and credits exactly. Live proof: buyer
`7BwN4styqm4WZCqmps4UaVPGxqeEpFjCYHyfU9acJxVm` to treasury
`CYrGRQCZZ7HQcq8ioXewD3fXSDRQvoejAiJ7oVEB2jTN`, $0.10, buyer
USDC 19.74 to 19.64, treasury 0.26 to 0.36, credits 7 to 17,
tx `3NDhGd4vQfzU7fdHg9jKBUSf51P98cbNFEy9tToGqxf5o5sXAuX3nSJWzPXhytsuuNkckhE5HYy54cWq5WyDG149`
(https://explorer.solana.com/tx/3NDhGd4vQfzU7fdHg9jKBUSf51P98cbNFEy9tToGqxf5o5sXAuX3nSJWzPXhytsuuNkckhE5HYy54cWq5WyDG149?cluster=devnet),
also accepted by verify.ts at 100,000 base units. Buyer:
`.venv/bin/python -m buyer.buy_credits --credits 10`. The
seller does not sign.

**Exercise 3, token of your own.** Already done above and
unchanged: EVALC mint
`FbakDJikCet3bqqZzrAhkhbM1Z6qnxJtaver5eTTH5pZ`
(https://explorer.solana.com/address/FbakDJikCet3bqqZzrAhkhbM1Z6qnxJtaver5eTTH5pZ?cluster=devnet),
purpose prepaid evaluation credit, extensions transfer fee
(100 basis points, maximum 1.00), metadata pointer and token
metadata (name evalscore credit, symbol EVALC, uri this repo),
decimals 2, supply 11.00 after the first buys. Mint authority
decision: program PDA
`5mBDLB87oZRjkeDXxDWStJE33MvcLA193dGySydzcaJv`, so minting
follows program rules and no wallet can mint by hand. Freeze
authority: none, deliberately, so no wallet can freeze a
buyer's credits. Transfer fee and metadata update authorities
stay with the seller wallet, documented above as the one
governance trust point.

**EVALC is now accepted by `POST /evaluate/credits`.** The
buyer signs one `TransferCheckedWithFee` of exactly 1.00
EVALC from their token account to the seller's, fee 0.01
stated in the instruction. The server verifies program, mint,
source, destination, amount, fee, signer and fee payer,
checks the balance (account bytes must name the EVALC mint and
the owner, under Token 2022), judges first, then submits, then
verifies exact deltas in the confirmed transaction meta: buyer
minus 1.00, seller plus 0.99, the 0.01 fee withheld in the
seller token account. Balance reads are only the fallback when
meta is unavailable. The spend signature is atomically reserved in the replay
store under a file lock before judging, so the same signed
transaction cannot score twice across seller processes or
burn judge quota by failing after judging; a failed attempt
burns that transaction, never the balance, and the buyer
signs a fresh one. Replay store, on chain status check,
blockhash check, per owner lock and judge failure spends
nothing are shared with the PDA path. PDA credits and EVALC
are bought separately and never converted, so accepting both
cannot double spend one purchase. Seller suite 35 tests passed.

Live proof, twice on devnet. First: grounded sample scored
5/5/5, verdict ship, paid_with evalc, buyer EVALC 10.00 to
9.00, seller 0.99 to 1.98, spend tx
`3KXyAbNWaSVKPszDbjSvKQ5k8st3s9PEz66Qd3RreKE22CNNnmuBtaEJxuFSx8giuY3UsmudUSzeXCqqWRDLEnVX`.
Second, after hardening: score 5/5/5 ship, buyer 9.00 to 8.00,
seller 1.98 to 2.97 with 0.03 withheld in total, USDC unchanged
at 19.64, spend tx
`3TjAgzFcfsUt4yiRRx44uNFpuTRCTy8qZLwpG6jXLkSTUN6Vgx4WBWLZsqEqA4vS4gKuRo2Y97e1YsRUobeDQpGG`
(https://explorer.solana.com/tx/3TjAgzFcfsUt4yiRRx44uNFpuTRCTy8qZLwpG6jXLkSTUN6Vgx4WBWLZsqEqA4vS4gKuRo2Y97e1YsRUobeDQpGG?cluster=devnet),
and resubmitting the same signed transaction answered 409
spend_tx_reused with the balance unchanged.
Buyer: `.venv/bin/python -m buyer.evaluate --pay-with evalc --sample grounded`.

Second tool review: Gemini reported no real bugs in the full
EVALC spend code. Groq reported no exploitable bugs in the
verifier, and its race claim was false inside one process
(per owner lock) but real across seller processes sharing the
data directory, which the atomic signature reservation above
now closes. Copilot, Claude and Codex could not run here: no
Claude or Copilot CLI, Codex not logged in, GitHub CLI not
logged in. Hardening from self
review, applied and tested: exact meta deltas instead of
balance read comparison, mint and owner verification on token
balance reads, a size cap on spend_tx, and a replay store write
failure no longer withholds a score that was already paid for.

Honest limits: withheld fees are collectable only by the
seller wallet as withdraw withheld authority. The seller
EVALC token account must exist before token spends are
accepted; it does on devnet. Devnet only, never mainnet.

## Licence

MIT. See LICENSE.
