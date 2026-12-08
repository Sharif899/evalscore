use anchor_lang::prelude::*;

use crate::{constants::*, error::ErrorCode, state::CreditAccount};

/// Spend one prepaid evaluation credit.
///
/// Called when an evaluation is served. Only the account owner can
/// spend their own credits, and the spend fails if the balance is
/// zero, so an evaluation can never be served on credit the user
/// does not have. The evalscore seller checks the on-chain balance
/// before judging, then calls this after the evaluation is delivered.
#[derive(Accounts)]
pub struct Spend<'info> {
    #[account(
        mut,
        seeds = [CREDITS_SEED, credit_account.owner.as_ref()],
        bump = credit_account.bump,
        has_one = owner @ ErrorCode::Unauthorized,
    )]
    pub credit_account: Account<'info, CreditAccount>,
    /// The owner, who must sign so nobody else can burn their credits.
    pub owner: Signer<'info>,
}

pub fn handle_spend(ctx: Context<Spend>) -> Result<()> {
    require!(
        ctx.accounts.credit_account.balance >= CREDITS_PER_EVALUATION,
        ErrorCode::NoCredits,
    );

    let credit_account = &mut ctx.accounts.credit_account;
    credit_account.balance -= CREDITS_PER_EVALUATION;
    msg!(
        "evalscore: spent 1 credit for {}, balance is now {}",
        credit_account.owner,
        credit_account.balance
    );
    Ok(())
}
