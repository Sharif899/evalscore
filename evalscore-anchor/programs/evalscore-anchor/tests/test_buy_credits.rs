//! LiteSVM tests for Week 3 `buy_credits`: the program moves
//! devnet USDC to the seller treasury by CPI and adds credits
//! atomically. Attack tests cover the deck list: wrong mint,
//! wrong treasury, wrong source authority, overflow or excessive
//! amount, and replay or double crediting. Insufficient USDC and
//! zero amount are covered too.
//!
//! The devnet USDC mint account is injected at its real address
//! with the SPL Token mint layout, and the token accounts are
//! injected with the SPL Token account layout, so the CPI runs
//! against the real legacy Token Program in LiteSVM.

use {
    anchor_lang::{
        prelude::Pubkey,
        solana_program::{instruction::Instruction, system_program},
        AccountDeserialize, InstructionData, ToAccountMetas,
    },
    litesvm::LiteSVM,
    solana_keypair::Keypair,
    solana_message::{Message, VersionedMessage},
    solana_signer::Signer,
    solana_transaction::versioned::VersionedTransaction,
};

fn send_tx(
    svm: &mut LiteSVM,
    ix: Instruction,
    payer: &Pubkey,
    signers: &[&Keypair],
) -> Result<(), String> {
    svm.expire_blockhash();
    let msg = Message::new_with_blockhash(&[ix], Some(payer), &svm.latest_blockhash());
    let tx = VersionedTransaction::try_new(VersionedMessage::Legacy(msg), signers).unwrap();
    svm.send_transaction(tx).map_err(|e| format!("{e:?}"))?;
    Ok(())
}

fn mint_account_data(decimals: u8) -> Vec<u8> {
    let mut data = vec![0u8; 82];
    data[0..4].copy_from_slice(&1u32.to_le_bytes()); // mint authority present
    data[44] = decimals;
    data[45] = 1; // initialized
    data
}

fn token_account_data(mint: &Pubkey, owner: &Pubkey, amount: u64) -> Vec<u8> {
    let mut data = vec![0u8; 165];
    data[0..32].copy_from_slice(mint.as_ref());
    data[32..64].copy_from_slice(owner.as_ref());
    data[64..72].copy_from_slice(&amount.to_le_bytes());
    data[108] = 1; // initialized
    data
}

fn inject(svm: &mut LiteSVM, address: Pubkey, owner: Pubkey, data: Vec<u8>) {
    svm.set_account(
        address,
        solana_account::Account {
            lamports: 2_000_000,
            data,
            owner,
            executable: false,
            rent_epoch: 0,
        },
    )
    .unwrap();
}

struct Fixture {
    svm: LiteSVM,
    program_id: Pubkey,
    user: Keypair,
    user_usdc: Pubkey,
    treasury_usdc: Pubkey,
    credits_pda: Pubkey,
}

/// Fresh chain: program loaded, devnet USDC mint injected at its
/// real address, user holds 1.00 USDC, treasury holds 0.
fn setup() -> Fixture {
    let program_id = evalscore_anchor::id();
    let user = Keypair::new();
    let user_usdc = Pubkey::new_unique();
    let treasury_usdc = Pubkey::new_unique();
    let credits_pda = Pubkey::find_program_address(
        &[
            evalscore_anchor::constants::CREDITS_SEED,
            user.pubkey().as_ref(),
        ],
        &program_id,
    )
    .0;

    let mut svm = LiteSVM::new();
    let bytes = include_bytes!(concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../../target/deploy/evalscore_anchor.so"
    ));
    svm.add_program(program_id, bytes).unwrap();
    svm.airdrop(&user.pubkey(), 1_000_000_000).unwrap();

    let token_program = evalscore_anchor::constants::LEGACY_TOKEN_PROGRAM_ID;
    let usdc_mint = evalscore_anchor::constants::DEVNET_USDC_MINT;
    inject(&mut svm, usdc_mint, token_program, mint_account_data(6));
    inject(
        &mut svm,
        user_usdc,
        token_program,
        token_account_data(&usdc_mint, &user.pubkey(), 1_000_000),
    );
    inject(
        &mut svm,
        treasury_usdc,
        token_program,
        token_account_data(
            &usdc_mint,
            &evalscore_anchor::constants::ADMIN,
            0,
        ),
    );
    Fixture {
        svm,
        program_id,
        user,
        user_usdc,
        treasury_usdc,
        credits_pda,
    }
}

fn buy_ix(
    f: &Fixture,
    usdc_mint: Pubkey,
    user_usdc: Pubkey,
    treasury_usdc: Pubkey,
    amount: u64,
) -> Instruction {
    Instruction::new_with_bytes(
        f.program_id,
        &evalscore_anchor::instruction::BuyCredits { amount }.data(),
        evalscore_anchor::accounts::BuyCredits {
            user: f.user.pubkey(),
            usdc_mint,
            user_usdc,
            treasury_usdc,
            credit_account: f.credits_pda,
            token_program: evalscore_anchor::constants::LEGACY_TOKEN_PROGRAM_ID,
            system_program: system_program::ID,
        }
        .to_account_metas(None),
    )
}

fn default_buy_ix(f: &Fixture, amount: u64) -> Instruction {
    buy_ix(
        f,
        evalscore_anchor::constants::DEVNET_USDC_MINT,
        f.user_usdc,
        f.treasury_usdc,
        amount,
    )
}

fn token_amount(svm: &LiteSVM, account: &Pubkey) -> u64 {
    let account = svm.get_account(account).expect("token account exists");
    u64::from_le_bytes(account.data[64..72].try_into().unwrap())
}

fn credits_balance(svm: &LiteSVM, pda: &Pubkey) -> Option<u64> {
    let account = svm.get_account(pda)?;
    let mut data: &[u8] = &account.data;
    Some(
        evalscore_anchor::state::CreditAccount::try_deserialize(&mut data)
            .unwrap()
            .balance,
    )
}

/// Happy path: buy 10 credits, 0.10 USDC moves user to treasury,
/// credits PDA is created with balance 10. A second buy adds.
#[test]
fn test_buy_credits_moves_usdc_and_credits() {
    let mut f = setup();
    let ix = default_buy_ix(&f, 10);
    send_tx(&mut f.svm, ix, &f.user.pubkey(), &[&f.user]).unwrap();
    assert_eq!(token_amount(&f.svm, &f.user_usdc), 900_000);
    assert_eq!(token_amount(&f.svm, &f.treasury_usdc), 100_000);
    assert_eq!(credits_balance(&f.svm, &f.credits_pda), Some(10));

    let ix = default_buy_ix(&f, 5);
    send_tx(&mut f.svm, ix, &f.user.pubkey(), &[&f.user]).unwrap();
    assert_eq!(token_amount(&f.svm, &f.user_usdc), 850_000);
    assert_eq!(token_amount(&f.svm, &f.treasury_usdc), 150_000);
    assert_eq!(credits_balance(&f.svm, &f.credits_pda), Some(15));
}

/// Attack: paying with a fake mint must fail. No USDC moves and
/// no credits account is created.
#[test]
fn test_attack_wrong_mint_fails() {
    let mut f = setup();
    let fake_mint = Pubkey::new_unique();
    let fake_user = Pubkey::new_unique();
    let fake_treasury = Pubkey::new_unique();
    let token_program = evalscore_anchor::constants::LEGACY_TOKEN_PROGRAM_ID;
    inject(&mut f.svm, fake_mint, token_program, mint_account_data(6));
    inject(
        &mut f.svm,
        fake_user,
        token_program,
        token_account_data(&fake_mint, &f.user.pubkey(), 1_000_000),
    );
    inject(
        &mut f.svm,
        fake_treasury,
        token_program,
        token_account_data(&fake_mint, &evalscore_anchor::constants::ADMIN, 0),
    );
    let ix = buy_ix(&f, fake_mint, fake_user, fake_treasury, 10);
    assert!(send_tx(&mut f.svm, ix, &f.user.pubkey(), &[&f.user]).is_err());
    assert_eq!(token_amount(&f.svm, &fake_user), 1_000_000);
    assert_eq!(credits_balance(&f.svm, &f.credits_pda), None);
}

/// Attack: payment to a treasury owned by a stranger must fail,
/// even though the mint and source are correct.
#[test]
fn test_attack_wrong_treasury_fails() {
    let mut f = setup();
    let stranger = Keypair::new();
    let wrong_treasury = Pubkey::new_unique();
    inject(
        &mut f.svm,
        wrong_treasury,
        evalscore_anchor::constants::LEGACY_TOKEN_PROGRAM_ID,
        token_account_data(
            &evalscore_anchor::constants::DEVNET_USDC_MINT,
            &stranger.pubkey(),
            0,
        ),
    );
    let ix = buy_ix(
        &f,
        evalscore_anchor::constants::DEVNET_USDC_MINT,
        f.user_usdc,
        wrong_treasury,
        10,
    );
    assert!(send_tx(&mut f.svm, ix, &f.user.pubkey(), &[&f.user]).is_err());
    assert_eq!(token_amount(&f.svm, &f.user_usdc), 1_000_000);
    assert_eq!(credits_balance(&f.svm, &f.credits_pda), None);
}

/// Attack: spending from someone else's USDC account must fail.
#[test]
fn test_attack_wrong_source_authority_fails() {
    let mut f = setup();
    let stranger = Keypair::new();
    let stranger_usdc = Pubkey::new_unique();
    inject(
        &mut f.svm,
        stranger_usdc,
        evalscore_anchor::constants::LEGACY_TOKEN_PROGRAM_ID,
        token_account_data(
            &evalscore_anchor::constants::DEVNET_USDC_MINT,
            &stranger.pubkey(),
            1_000_000,
        ),
    );
    let ix = buy_ix(
        &f,
        evalscore_anchor::constants::DEVNET_USDC_MINT,
        stranger_usdc,
        f.treasury_usdc,
        10,
    );
    assert!(send_tx(&mut f.svm, ix, &f.user.pubkey(), &[&f.user]).is_err());
    assert_eq!(token_amount(&f.svm, &stranger_usdc), 1_000_000);
    assert_eq!(credits_balance(&f.svm, &f.credits_pda), None);
}

/// Attack: zero, over cap and overflow amounts must fail before
/// any money moves.
#[test]
fn test_attack_excessive_and_overflow_amounts_fail() {
    let mut f = setup();
    for amount in [
        0,
        evalscore_anchor::constants::MAX_BUY_CREDITS_PER_CALL + 1,
        u64::MAX,
        u64::MAX / evalscore_anchor::constants::USDC_BASE_UNITS_PER_CREDIT + 1,
    ] {
        let ix = default_buy_ix(&f, amount);
        assert!(
            send_tx(&mut f.svm, ix, &f.user.pubkey(), &[&f.user]).is_err(),
            "amount {amount} must fail"
        );
    }
    assert_eq!(token_amount(&f.svm, &f.user_usdc), 1_000_000);
    assert_eq!(token_amount(&f.svm, &f.treasury_usdc), 0);
    assert_eq!(credits_balance(&f.svm, &f.credits_pda), None);
}

/// Attack: replaying the exact signed purchase transaction must
/// not credit twice or charge twice. Solana signature uniqueness
/// is the replay guard; this proves the second submission fails.
#[test]
fn test_attack_replay_does_not_double_credit() {
    let mut f = setup();
    f.svm.expire_blockhash();
    let ix = default_buy_ix(&f, 10);
    let msg = Message::new_with_blockhash(
        &[ix],
        Some(&f.user.pubkey()),
        &f.svm.latest_blockhash(),
    );
    let tx = VersionedTransaction::try_new(VersionedMessage::Legacy(msg), &[&f.user]).unwrap();
    f.svm.send_transaction(tx.clone()).unwrap();
    assert_eq!(credits_balance(&f.svm, &f.credits_pda), Some(10));
    assert!(
        f.svm.send_transaction(tx).is_err(),
        "replayed purchase must fail"
    );
    assert_eq!(token_amount(&f.svm, &f.user_usdc), 900_000);
    assert_eq!(token_amount(&f.svm, &f.treasury_usdc), 100_000);
    assert_eq!(credits_balance(&f.svm, &f.credits_pda), Some(10));
}

/// Buying more credits than the USDC balance covers must fail
/// with no credits granted.
#[test]
fn test_insufficient_usdc_fails() {
    let mut f = setup();
    // 101 credits cost 1.01 USDC; the user holds 1.00.
    let ix = default_buy_ix(&f, 101);
    assert!(send_tx(&mut f.svm, ix, &f.user.pubkey(), &[&f.user]).is_err());
    assert_eq!(token_amount(&f.svm, &f.user_usdc), 1_000_000);
    assert_eq!(credits_balance(&f.svm, &f.credits_pda), None);
}
