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
    #[msg("Mint amount must be greater than zero and within the per call cap")]
    InvalidMintAmount,
    #[msg("Mint account is not a Token 2022 mint controlled by this program")]
    InvalidMint,
    #[msg("Destination is not a Token 2022 account for this mint and owner")]
    InvalidDestination,
    #[msg("Buy amount must be greater than zero and within the per call cap")]
    InvalidBuyAmount,
    #[msg("Mint is not the devnet USDC mint")]
    InvalidUsdcMint,
    #[msg("Token account does not hold devnet USDC for the expected owner")]
    InvalidTokenAccount,
    #[msg("Not enough devnet USDC to buy these credits")]
    InsufficientUsdc,
}
