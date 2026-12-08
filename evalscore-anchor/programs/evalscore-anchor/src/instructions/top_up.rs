use anchor_lang::prelude::*;

use crate::{constants::*, error::ErrorCode, state::CreditAccount};

/// Top up a user's prepaid evaluation credits.
///
/// Only the ADMIN (the evalscore seller wallet) can sign this, and
/// only after the buyer has paid $0.10 for 10 credits through the
/// x402 paywall. The credits account is created on the first top up,
/// with the admin paying the rent, so there is no separate
/// initialize step and nobody can mint credits for themselves.
/// The amount must be greater than zero and must not overflow the
/// balance.
#[derive(Accounts)]
pub struct TopUp<'info> {
    /// The seller wallet. Must be exactly ADMIN.
    #[account(mut, address = ADMIN)]
    pub admin: Signer<'info>,
    #[account(
        init_if_needed,
        payer = admin,
        space = 8 + CreditAccount::INIT_SPACE,
        seeds = [CREDITS_SEED, owner.key().as_ref()],
        bump
    )]
    pub credit_account: Account<'info, CreditAccount>,
    /// The user these credits belong to.
    ///
    /// CHECK: This account is only used as a seed for the PDA
    /// (["credits", owner]). It needs no type check because the PDA
    /// derivation itself binds the account to this key.
    pub owner: UncheckedAccount<'info>,
    pub system_program: Program<'info, System>,
}

pub fn handle_top_up(ctx: Context<TopUp>, amount: u64) -> Result<()> {
    require!(amount > 0, ErrorCode::ZeroTopUp);

    let credit_account = &mut ctx.accounts.credit_account;
    credit_account.owner = ctx.accounts.owner.key();
    credit_account.bump = ctx.bumps.credit_account;
    credit_account.balance = credit_account
        .balance
        .checked_add(amount)
        .ok_or(ErrorCode::Overflow)?;
    msg!(
        "evalscore: topped up {} credits for {}, balance is now {}",
        amount,
        credit_account.owner,
        credit_account.balance
    );
    Ok(())
}
