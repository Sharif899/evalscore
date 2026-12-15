# evalscore Anchor program — Week 2 bootstrap

An Anchor program holding prepaid evaluation credits per user, at a PDA.
This is the Week 2 layer of evalscore: the LLM response scoring API
($0.01 per evaluation, behind x402 on devnet). Week 1 proved the paywall;
Week 2 moves the prepaid balance on chain so a user buys credits once
and spends one per evaluation.

## The program

Program ID: `EMmpTo7dpwJ3Jpnqx9wwhT9WoQfgZy47hU19gv3q7rGF`
(devnet; change it in `Anchor.toml` and `lib.rs` before a fresh deploy)

One account per user, a PDA from seeds `["credits", owner_pubkey]`:

| Field | Type | Meaning |
| --- | --- | --- |
| owner | Pubkey | the user these credits belong to |
| balance | u64 | prepaid evaluations remaining |
| bump | u8 | PDA bump, stored for off-chain derivation |

## Instructions (Deck 02 shape)

- `top_up(amount)` — add credits. ADMIN (the seller wallet)
  only: the `address = ADMIN` constraint rejects any other signer,
  so nobody can mint credits for themselves. Creates the credits
  account on the first top up (`init_if_needed`, admin pays the
  rent), so there is no separate initialize step. Amount must be
  above zero and must not overflow the balance.
- `spend` — spend one credit for one evaluation. Owner only
  (`has_one = owner`). Fails with `NoCredits` when the balance is
  zero, so an evaluation can never be served on credit the user
  does not have.

## How it fits the API

1. Buyer tops up: pays $0.10 through `POST /topup` on the seller;
   the seller signs `top_up(10)` as ADMIN and the credits land in
   the buyer's PDA.
2. Buyer requests an evaluation: the FastAPI seller reads the
   on-chain balance from the PDA. Zero balance means 402, top up
   first.
3. Seller judges the response with Gemini, returns the score, then
   calls `spend` to burn one credit.

## Build and test

```sh
anchor build   # compiles the program, generates the IDL
cargo test --manifest-path programs/evalscore-anchor/Cargo.toml
```

Tests run on LiteSVM (no validator needed). Six tests: the happy
path (top up 10, spend 3, balance 7), a second top up adding to
the balance, and the four deck attacks, each of which must fail:
spend someone else's credits, spend at zero balance, top up
without the admin key (and no account is created), top up a huge
amount to overflow. One LiteSVM quirk is documented in the test:
the blockhash must be expired before each transaction or the
second one is rejected as AlreadyProcessed. The top_up tests sign
with the real seller keypair at
`~/workspace/solana-bootcamp/devnet-wallet.json`, because only
that keypair can pass the `address = ADMIN` constraint.

## Status

Reshaped to Deck 02 Tue 8 Dec 2026 and **deployed to devnet**:
program `EMmpTo7dpwJ3Jpnqx9wwhT9WoQfgZy47hU19gv3q7rGF`,
authority the seller wallet, deployed in slot 530676850, deploy
cost about 0.378 SOL. `anchor build` passes clean, 6 LiteSVM
tests pass. Paid top up proven live the same morning: buyer paid
$0.10 through `POST /topup`, top_up tx
`3jutEDi8sT2ZmRtswPkpKfdc61tAuviFw1ZGtVhY2YCYS923p6x8XBJWqRC6quQTtGzazv5hSPFsVmjGtiMY54NH`,
buyer credits went from no account to 10, verified on chain
(PDA `8K8BXtKAgP3qhrAs6x2bvzicDRLpTvGY5UJvSjQQAVxv`, owned by
the program, balance 10, bump 255).

## Week 3: mint_credit_tokens (Tue 15 Dec 2026)

Third instruction: `mint_credit_tokens(amount)` mints the
evalscore credit token (Token 2022, EVALC, decimals 2, mint
`FbakDJikCet3bqqZzrAhkhbM1Z6qnxJtaver5eTTH5pZ`). The mint
authority is this program's PDA (seeds `["mint_authority"]`,
`5mBDLB87oZRjkeDXxDWStJE33MvcLA193dGySydzcaJv`), so no wallet
can mint. The instruction requires the ADMIN signer, caps each
mint at 100.00 tokens, checks the mint and destination accounts
by hand against the Token 2022 layouts (no anchor-spl
dependency), and CPIs `MintToChecked` signed with the PDA
seeds. Upgraded on devnet in slot 533199753, hardening redeploy
slot 533200435. Five new LiteSVM tests (11 total): happy path
mint, stranger cannot mint, zero and over cap amounts fail,
destination owner mismatch fails, and a mint whose authority is
not the PDA is refused. Live buy and transfer proof is in the
evalscore README Week 3 section.

## Week 3: buy_credits (Tue 15 Dec 2026, Deck 03 recheck)

Fourth instruction: `buy_credits(amount)` is the Deck 03
Exercise 2 shape. The buyer signs once; the program pins the
mint to devnet USDC, layout checks the buyer's USDC account
(owner must be the signer) and the treasury USDC account
(owner must be ADMIN), calculates the price with checked
multiplication at 10,000 base units ($0.01) per credit, moves
the USDC by CPI `TransferChecked` to the legacy Token Program,
and only then adds the credits to the buyer's PDA, creating it
on first purchase with the buyer paying rent. Amounts are
capped at 1,000 credits per call. Payment and crediting are
atomic: if the payment fails, no credits appear. Upgraded on
devnet in slot 533235034, upgrade signature
`2txfzSy3xG5LZD5LuMyoanHDtSV2JBWnMgdPxACGPDzjxHjpRZFY3LZtGkAd13pBVdfnSfSThjLLoh4BhxHTYEJf`.

Seven new LiteSVM tests (18 total): happy path buy 10 then 5
(USDC and credits move exactly), wrong mint, wrong treasury,
wrong source authority, zero, over cap and overflow amounts,
replay of the exact signed purchase (no double credit, no
double charge), and insufficient USDC. Live proof: buyer
`7BwN4styqm4WZCqmps4UaVPGxqeEpFjCYHyfU9acJxVm` bought 10
credits for $0.10, treasury
`CYrGRQCZZ7HQcq8ioXewD3fXSDRQvoejAiJ7oVEB2jTN` USDC 0.26 to
0.36, buyer USDC 19.74 to 19.64, credits 7 to 17, tx
`3NDhGd4vQfzU7fdHg9jKBUSf51P98cbNFEy9tToGqxf5o5sXAuX3nSJWzPXhytsuuNkckhE5HYy54cWq5WyDG149`
(https://explorer.solana.com/tx/3NDhGd4vQfzU7fdHg9jKBUSf51P98cbNFEy9tToGqxf5o5sXAuX3nSJWzPXhytsuuNkckhE5HYy54cWq5WyDG149?cluster=devnet).
The seller does not sign and does not need to be online.
