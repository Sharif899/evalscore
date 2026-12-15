use anchor_lang::prelude::*;
use anchor_lang::solana_program::{
    instruction::{AccountMeta, Instruction},
    program::invoke,
};

use crate::{constants::*, error::ErrorCode, state::CreditAccount};

/// Buy prepaid credits with devnet USDC, in one atomic transaction.
///
/// Week 3, Exercise 2. The buyer signs once. This program checks
/// every account by constraint and by layout, calls the legacy
/// Token Program by CPI (`TransferChecked`) to move the exact
/// USDC price from the buyer's token account to the seller
/// treasury token account, and only then adds the credits to the
/// buyer's credits PDA. If the payment fails, the whole
/// transaction fails and no credits appear. If crediting would
/// overflow, the payment never moves. Nobody, including the
/// seller, can grant credits through this instruction without
/// the USDC moving in the same transaction.
///
/// Account checks are deliberately not client supplied values:
/// the mint must be exactly the devnet USDC mint, the source
/// token account must hold that mint and be owned by the signing
/// user, and the treasury token account must hold that mint and
/// be owned by ADMIN. This program has no anchor-spl dependency,
/// so, as in `mint_credit_tokens`, the token layouts are checked
/// by hand against the SPL Token base layouts.
#[derive(Accounts)]
pub struct BuyCredits<'info> {
    /// The buyer. Signs, pays the transaction fee and, on the
    /// first purchase, the credits account rent.
    #[account(mut)]
    pub user: Signer<'info>,
    /// Devnet USDC mint, pinned by address. A fake mint with a
    /// familiar name or symbol cannot pass.
    ///
    /// CHECK: pinned to DEVNET_USDC_MINT and layout checked below.
    #[account(address = DEVNET_USDC_MINT)]
    pub usdc_mint: UncheckedAccount<'info>,
    /// Buyer's USDC token account. Layout checked below: legacy
    /// Token Program owned, mint is devnet USDC, owner is user.
    ///
    /// CHECK: validated against the SPL Token account layout below.
    #[account(mut)]
    pub user_usdc: UncheckedAccount<'info>,
    /// Seller treasury USDC token account. Layout checked below:
    /// legacy Token Program owned, mint is devnet USDC, owner is
    /// ADMIN, so payment cannot be redirected to another wallet.
    ///
    /// CHECK: validated against the SPL Token account layout below.
    #[account(mut)]
    pub treasury_usdc: UncheckedAccount<'info>,
    /// The buyer's credits PDA, created on first purchase.
    #[account(
        init_if_needed,
        payer = user,
        space = 8 + CreditAccount::INIT_SPACE,
        seeds = [CREDITS_SEED, user.key().as_ref()],
        bump
    )]
    pub credit_account: Account<'info, CreditAccount>,
    /// Must be the legacy SPL Token Program, pinned by address.
    /// Devnet USDC lives there, not on Token 2022.
    ///
    /// CHECK: pinned to LEGACY_TOKEN_PROGRAM_ID by the constraint.
    #[account(address = LEGACY_TOKEN_PROGRAM_ID)]
    pub token_program: UncheckedAccount<'info>,
    pub system_program: Program<'info, System>,
}

/// SPL Token mint layout: mint authority COption at 0..36, supply
/// u64 at 36..44, decimals u8 at 44, freeze authority at 46..82.
fn check_usdc_mint(mint: &AccountInfo) -> Result<()> {
    require_keys_eq!(*mint.owner, LEGACY_TOKEN_PROGRAM_ID, ErrorCode::InvalidUsdcMint);
    let data = mint.try_borrow_data()?;
    require!(data.len() == 82, ErrorCode::InvalidUsdcMint);
    require!(data[44] == USDC_DECIMALS, ErrorCode::InvalidUsdcMint);
    require!(data[45] == 1, ErrorCode::InvalidUsdcMint);
    Ok(())
}

/// SPL Token account layout: mint pubkey at 0..32, owner pubkey
/// at 32..64, amount u64 at 64..72, state byte at 108
/// (1 = initialized). Returns the amount.
fn check_token_account(
    account: &AccountInfo,
    mint: &Pubkey,
    owner: &Pubkey,
) -> Result<u64> {
    require_keys_eq!(
        *account.owner,
        LEGACY_TOKEN_PROGRAM_ID,
        ErrorCode::InvalidTokenAccount
    );
    let data = account.try_borrow_data()?;
    require!(data.len() == 165, ErrorCode::InvalidTokenAccount);
    let account_mint =
        Pubkey::try_from(&data[0..32]).map_err(|_| ErrorCode::InvalidTokenAccount)?;
    let account_owner =
        Pubkey::try_from(&data[32..64]).map_err(|_| ErrorCode::InvalidTokenAccount)?;
    require_keys_eq!(account_mint, *mint, ErrorCode::InvalidTokenAccount);
    require_keys_eq!(account_owner, *owner, ErrorCode::InvalidTokenAccount);
    require!(data[108] == 1, ErrorCode::InvalidTokenAccount);
    Ok(u64::from_le_bytes(
        data[64..72]
            .try_into()
            .map_err(|_| ErrorCode::InvalidTokenAccount)?,
    ))
}

pub fn handle_buy_credits(ctx: Context<BuyCredits>, amount: u64) -> Result<()> {
    require!(
        amount > 0 && amount <= MAX_BUY_CREDITS_PER_CALL,
        ErrorCode::InvalidBuyAmount
    );
    // Checked multiplication first: an excessive amount fails
    // here, before any money moves. 10,000 base units is $0.01.
    let total_usdc = amount
        .checked_mul(USDC_BASE_UNITS_PER_CREDIT)
        .ok_or(ErrorCode::Overflow)?;

    check_usdc_mint(&ctx.accounts.usdc_mint.to_account_info())?;
    let user_balance = check_token_account(
        &ctx.accounts.user_usdc.to_account_info(),
        &ctx.accounts.usdc_mint.key(),
        &ctx.accounts.user.key(),
    )?;
    check_token_account(
        &ctx.accounts.treasury_usdc.to_account_info(),
        &ctx.accounts.usdc_mint.key(),
        &ADMIN,
    )?;
    require!(
        user_balance >= total_usdc,
        ErrorCode::InsufficientUsdc
    );

    // An existing credits account for this PDA must already belong
    // to this user. A fresh account reads as the default pubkey.
    let existing_owner = ctx.accounts.credit_account.owner;
    require!(
        existing_owner == Pubkey::default() || existing_owner == ctx.accounts.user.key(),
        ErrorCode::Unauthorized
    );
    let new_balance = ctx
        .accounts
        .credit_account
        .balance
        .checked_add(amount)
        .ok_or(ErrorCode::Overflow)?;

    // TransferChecked (12): amount u64 LE, decimals u8. The Token
    // Program rechecks mint, decimals, authority and balance, so
    // this CPI is the payment, not a promise to pay.
    let mut data = Vec::with_capacity(10);
    data.push(12u8);
    data.extend_from_slice(&total_usdc.to_le_bytes());
    data.push(USDC_DECIMALS);
    let instruction = Instruction {
        program_id: LEGACY_TOKEN_PROGRAM_ID,
        accounts: vec![
            AccountMeta::new(ctx.accounts.user_usdc.key(), false),
            AccountMeta::new_readonly(ctx.accounts.usdc_mint.key(), false),
            AccountMeta::new(ctx.accounts.treasury_usdc.key(), false),
            AccountMeta::new_readonly(ctx.accounts.user.key(), true),
        ],
        data,
    };
    invoke(
        &instruction,
        &[
            ctx.accounts.user_usdc.to_account_info(),
            ctx.accounts.usdc_mint.to_account_info(),
            ctx.accounts.treasury_usdc.to_account_info(),
            ctx.accounts.user.to_account_info(),
            ctx.accounts.token_program.to_account_info(),
        ],
    )?;

    let credit_account = &mut ctx.accounts.credit_account;
    credit_account.owner = ctx.accounts.user.key();
    credit_account.bump = ctx.bumps.credit_account;
    credit_account.balance = new_balance;
    msg!(
        "evalscore: bought {} credits for {} USDC base units, balance is now {}",
        amount,
        total_usdc,
        credit_account.balance
    );
    Ok(())
}
