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

    /// Spend one prepaid evaluation credit. Owner only.
    pub fn spend(ctx: Context<Spend>) -> Result<()> {
        crate::instructions::spend::handle_spend(ctx)
    }
}
