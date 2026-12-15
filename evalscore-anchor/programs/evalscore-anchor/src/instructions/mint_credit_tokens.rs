use anchor_lang::prelude::*;
use anchor_lang::solana_program::{
    instruction::{AccountMeta, Instruction},
    program::invoke_signed,
};

use crate::{constants::*, error::ErrorCode};

/// Mint evalscore credit tokens (Token 2022) to a buyer.
///
/// Week 3 design, and why it is shaped this way:
///
/// - The mint authority is a PDA of this program
///   (seeds ["mint_authority"]), not the seller wallet. Nobody can
///   mint by signing a Token 2022 `MintTo` directly; the only path
///   is this instruction, and this instruction requires the ADMIN
///   (seller) signer, which the seller only provides after payment.
///   In the buy flow the USDC payment and this mint are in one
///   atomic transaction, so payment without minting, or minting
///   without payment, cannot happen.
/// - Every account is checked by hand because this program does not
///   depend on anchor-spl: the mint must be owned by Token 2022,
///   its mint authority must be exactly our PDA, and its decimals
///   must be the credit decimals. The destination must be a Token
///   2022 account for that mint owned by the named buyer. A caller
///   cannot point this at some other mint they control, or mint
///   into a stranger's account while naming someone else.
/// - The amount is capped per call. Even a compromised admin key
///   cannot inflate supply in one transaction.
///
/// The CPI is `MintToChecked` (Token 2022 instruction 14) signed
/// with the PDA seeds.
#[derive(Accounts)]
pub struct MintCreditTokens<'info> {
    /// The seller wallet. Must be exactly ADMIN.
    #[account(mut, address = ADMIN)]
    pub admin: Signer<'info>,
    /// The credit token mint. Checked by hand in the handler:
    /// Token 2022 owned, mint authority is our PDA, decimals match.
    ///
    /// CHECK: validated against the Token 2022 mint layout below.
    #[account(mut)]
    pub mint: UncheckedAccount<'info>,
    /// The buyer's token account for this mint. Checked by hand:
    /// Token 2022 owned, mint matches, owner is the buyer.
    ///
    /// CHECK: validated against the Token 2022 account layout below.
    #[account(mut)]
    pub destination: UncheckedAccount<'info>,
    /// The buyer who must own the destination account.
    ///
    /// CHECK: only compared with the destination account's owner
    /// field; it does not need to sign because receiving tokens
    /// needs no consent, and the admin signer is the gate.
    pub owner: UncheckedAccount<'info>,
    /// The mint authority PDA, seeds ["mint_authority"].
    ///
    /// CHECK: Anchor derives it from the seeds and bump; it only
    /// signs through invoke_signed in the handler.
    #[account(seeds = [MINT_AUTHORITY_SEED], bump)]
    pub mint_authority: UncheckedAccount<'info>,
    /// Must be the Token 2022 program, pinned by address.
    ///
    /// CHECK: pinned to TOKEN_2022_PROGRAM_ID by the constraint.
    #[account(address = TOKEN_2022_PROGRAM_ID)]
    pub token_program: UncheckedAccount<'info>,
}

/// Token 2022 mint layout (base, before extensions):
/// mint_authority COption tag u32 at 0, authority pubkey at 4..36,
/// supply u64 at 36..44, decimals u8 at 44.
fn check_mint(mint: &AccountInfo, expected_authority: &Pubkey) -> Result<()> {
    require_keys_eq!(*mint.owner, TOKEN_2022_PROGRAM_ID, ErrorCode::InvalidMint);
    let data = mint.try_borrow_data()?;
    require!(data.len() >= 82, ErrorCode::InvalidMint);
    // Extended mints are padded to 165 bytes with an account type
    // byte (1 = mint) at 165 before the TLV area. The base layout
    // above never shifts, but verify the type byte when present
    // so a token account can never be passed off as a mint.
    if data.len() > 82 {
        require!(data.len() >= 166 && data[165] == 1, ErrorCode::InvalidMint);
    }
    let authority_tag = u32::from_le_bytes(
        data[0..4].try_into().map_err(|_| ErrorCode::InvalidMint)?,
    );
    require!(authority_tag == 1, ErrorCode::InvalidMint);
    let authority = Pubkey::try_from(&data[4..36])
        .map_err(|_| ErrorCode::InvalidMint)?;
    require_keys_eq!(authority, *expected_authority, ErrorCode::InvalidMint);
    require!(
        data[44] == CREDIT_TOKEN_DECIMALS,
        ErrorCode::InvalidMint
    );
    Ok(())
}

/// Token 2022 token account layout (base): mint pubkey at 0..32,
/// owner pubkey at 32..64, amount u64 at 64..72.
fn check_destination(
    destination: &AccountInfo,
    mint: &Pubkey,
    owner: &Pubkey,
) -> Result<()> {
    require_keys_eq!(
        *destination.owner,
        TOKEN_2022_PROGRAM_ID,
        ErrorCode::InvalidDestination
    );
    let data = destination.try_borrow_data()?;
    require!(data.len() >= 165, ErrorCode::InvalidDestination);
    if data.len() > 165 {
        require!(
            data.len() >= 166 && data[165] == 2,
            ErrorCode::InvalidDestination
        );
    }
    let account_mint = Pubkey::try_from(&data[0..32])
        .map_err(|_| ErrorCode::InvalidDestination)?;
    let account_owner = Pubkey::try_from(&data[32..64])
        .map_err(|_| ErrorCode::InvalidDestination)?;
    require_keys_eq!(account_mint, *mint, ErrorCode::InvalidDestination);
    require_keys_eq!(account_owner, *owner, ErrorCode::InvalidDestination);
    Ok(())
}

pub fn handle_mint_credit_tokens(
    ctx: Context<MintCreditTokens>,
    amount: u64,
) -> Result<()> {
    require!(
        amount > 0 && amount <= MAX_MINT_PER_CALL,
        ErrorCode::InvalidMintAmount
    );
    check_mint(
        &ctx.accounts.mint.to_account_info(),
        &ctx.accounts.mint_authority.key(),
    )?;
    check_destination(
        &ctx.accounts.destination.to_account_info(),
        &ctx.accounts.mint.key(),
        &ctx.accounts.owner.key(),
    )?;

    // MintToChecked: discriminator 14, amount u64 LE, decimals u8.
    let mut data = Vec::with_capacity(10);
    data.push(14u8);
    data.extend_from_slice(&amount.to_le_bytes());
    data.push(CREDIT_TOKEN_DECIMALS);

    let instruction = Instruction {
        program_id: TOKEN_2022_PROGRAM_ID,
        accounts: vec![
            AccountMeta::new(ctx.accounts.mint.key(), false),
            AccountMeta::new(ctx.accounts.destination.key(), false),
            AccountMeta::new_readonly(ctx.accounts.mint_authority.key(), true),
        ],
        data,
    };
    let bump = ctx.bumps.mint_authority;
    let seeds: &[&[u8]] = &[MINT_AUTHORITY_SEED, &[bump]];
    invoke_signed(
        &instruction,
        &[
            ctx.accounts.mint.to_account_info(),
            ctx.accounts.destination.to_account_info(),
            ctx.accounts.mint_authority.to_account_info(),
            ctx.accounts.token_program.to_account_info(),
        ],
        &[seeds],
    )?;
    msg!(
        "evalscore: minted {} credit token units to {}",
        amount,
        ctx.accounts.owner.key()
    );
    Ok(())
}
