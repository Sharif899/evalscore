use anchor_lang::prelude::*;

/// Seed for the per-user prepaid credit account PDA.
/// The full PDA seeds are [CREDITS_SEED, owner_pubkey].
#[constant]
pub const CREDITS_SEED: &[u8] = b"credits";

/// The only key allowed to top up credits: the evalscore seller
/// wallet. The seller signs a top_up only after the buyer has paid
/// $0.10 for 10 credits through the x402 paywall, so nobody can mint
/// credits for themselves.
#[constant]
pub const ADMIN: Pubkey = pubkey!("CYrGRQCZZ7HQcq8ioXewD3fXSDRQvoejAiJ7oVEB2jTN");

/// Price of one evaluation, in credits. One credit buys one evaluation.
#[constant]
pub const CREDITS_PER_EVALUATION: u64 = 1;

/// Credits granted by one paid top up: $0.10 buys 10 credits.
#[constant]
pub const CREDITS_PER_TOP_UP: u64 = 10;

/// Seed for the Token 2022 mint authority PDA: ["mint_authority"].
/// Only this program can sign for it, and only inside
/// `mint_credit_tokens`, which itself requires the ADMIN signer.
/// No wallet holds the mint authority, so a leaked seller key alone
/// still cannot mint without also passing this program's checks, and
/// the program caps every mint call.
#[constant]
pub const MINT_AUTHORITY_SEED: &[u8] = b"mint_authority";

/// The Token 2022 program. Credit tokens live there, not in the
/// legacy SPL Token program, because they carry extensions.
pub const TOKEN_2022_PROGRAM_ID: Pubkey =
    pubkey!("TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb");

/// Credit token decimals. One evaluation costs 1.00 token, so two
/// decimals keep the 1 percent transfer fee at 0.01 token instead
/// of rounding up to a whole credit on every transfer.
pub const CREDIT_TOKEN_DECIMALS: u8 = 2;

/// Hard cap per mint call: 100.00 tokens. A paid top up mints
/// 10.00, so this leaves headroom without allowing an unbounded
/// mint in one transaction.
pub const MAX_MINT_PER_CALL: u64 = 100_00;

/// Devnet USDC mint. `buy_credits` accepts this mint only; a
/// lookalike mint cannot buy credits. Devnet only, never mainnet.
pub const DEVNET_USDC_MINT: Pubkey =
    pubkey!("4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU");

/// The legacy SPL Token Program, where devnet USDC lives.
pub const LEGACY_TOKEN_PROGRAM_ID: Pubkey =
    pubkey!("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA");

/// Devnet USDC decimals: 1 USDC is 1,000,000 base units.
pub const USDC_DECIMALS: u8 = 6;

/// Price of one credit in USDC base units: 10,000 is $0.01, the
/// same price as one x402 evaluation.
pub const USDC_BASE_UNITS_PER_CREDIT: u64 = 10_000;

/// Hard cap per `buy_credits` call: 1,000 credits ($10.00). The
/// checked multiplication guards overflow; the cap also stops an
/// excessive single purchase from being built by accident.
pub const MAX_BUY_CREDITS_PER_CALL: u64 = 1_000;
