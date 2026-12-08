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
