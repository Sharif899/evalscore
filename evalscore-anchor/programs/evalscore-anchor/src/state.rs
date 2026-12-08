use anchor_lang::prelude::*;

/// One prepaid evaluation credit balance per user.
///
/// The account is a PDA derived from ["credits", owner]. It holds the
/// number of evaluations the owner has prepaid for. One credit pays for
/// one evaluation from the evalscore API. The balance only ever moves
/// through this program: deposit adds credits, spend removes one.
#[account]
#[derive(InitSpace)]
pub struct CreditAccount {
    /// The user who owns these credits.
    pub owner: Pubkey,
    /// Number of prepaid evaluations remaining.
    pub balance: u64,
    /// PDA bump, stored so the address can be re-derived off chain.
    pub bump: u8,
}
