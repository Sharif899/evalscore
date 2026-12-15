pub mod constants;
pub mod error;
pub mod instructions;
pub mod state;

use anchor_lang::prelude::*;

pub use constants::*;
pub use instructions::*;
pub use state::*;

declare_id!("EMmpTo7dpwJ3Jpnqx9wwhT9WoQfgZy47hU19gv3q7rGF");

#[program]
pub mod evalscore_anchor {
    use super::*;

    /// Top up a user's prepaid credits. ADMIN (seller) only, after
    /// payment. Creates the credits account on the first top up.
    pub fn top_up(ctx: Context<TopUp>, amount: u64) -> Result<()> {
        crate::instructions::top_up::handle_top_up(ctx, amount)
    }

    /// Mint Token 2022 credit tokens to a buyer. ADMIN only, and
    /// the mint authority is this program's PDA, never a wallet.
    pub fn mint_credit_tokens(
        ctx: Context<MintCreditTokens>,
        amount: u64,
    ) -> Result<()> {
        crate::instructions::mint_credit_tokens::handle_mint_credit_tokens(ctx, amount)
    }

    /// Buy credits with devnet USDC. The program moves the USDC
    /// to the seller treasury by CPI and adds the credits in the
    /// same transaction, so payment and crediting are atomic.
    pub fn buy_credits(ctx: Context<BuyCredits>, amount: u64) -> Result<()> {
        crate::instructions::buy_credits::handle_buy_credits(ctx, amount)
    }

    /// Spend one prepaid evaluation credit. Owner only.
    pub fn spend(ctx: Context<Spend>) -> Result<()> {
        crate::instructions::spend::handle_spend(ctx)
    }
}
