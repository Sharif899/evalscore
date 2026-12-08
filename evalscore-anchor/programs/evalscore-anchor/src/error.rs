use anchor_lang::prelude::*;

#[error_code]
pub enum ErrorCode {
    #[msg("Only the admin can top up credits")]
    Unauthorized,
    #[msg("Not enough prepaid evaluation credits")]
    NoCredits,
    #[msg("Top up would overflow the credit balance")]
    Overflow,
    #[msg("Top up amount must be greater than zero")]
    ZeroTopUp,
}
