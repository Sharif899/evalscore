//! LiteSVM tests for the deck-shaped program: two instructions,
//! `top_up` (ADMIN only, creates the account on first top up) and
//! `spend` (owner only, refused at zero).
//!
//! The ADMIN constant is the real seller wallet, so the top_up tests
//! sign with the seller keypair at
//! `~/workspace/solana-bootcamp/devnet-wallet.json`. That is the
//! honest way to test an admin-only instruction: only that keypair
//! can ever pass the `address = ADMIN` constraint.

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

/// The seller keypair, loaded from disk. It must be the ADMIN
/// constant or the top_up tests cannot sign as admin.
fn load_admin_keypair() -> Keypair {
    let home = std::env::var("HOME").expect("HOME is set");
    let path = format!("{home}/workspace/solana-bootcamp/devnet-wallet.json");
    let text = std::fs::read_to_string(&path)
        .unwrap_or_else(|_| panic!("cannot read seller keypair at {path}"));
    let bytes: Vec<u8> = text
        .trim()
        .trim_start_matches('[')
        .trim_end_matches(']')
        .split(',')
        .map(|piece| piece.trim().parse::<u8>().expect("keypair bytes"))
        .collect();
    // solana-keypair 3.x builds from the 32-byte secret seed, which
    // is the first half of the 64-byte keypair file.
    let seed: [u8; 32] = bytes[..32]
        .try_into()
        .expect("keypair file holds 64 bytes");
    let keypair = Keypair::new_from_array(seed);
    assert_eq!(
        keypair.pubkey(),
        evalscore_anchor::constants::ADMIN,
        "seller keypair must be the ADMIN constant"
    );
    keypair
}

fn send_tx(
    svm: &mut LiteSVM,
    ix: Instruction,
    fee_payer: &Pubkey,
    signers: &[&Keypair],
) -> Result<(), String> {
    // Expire the blockhash first: LiteSVM reuses the latest blockhash
    // until it is expired, and a second transaction built on the same
    // blockhash is rejected as AlreadyProcessed.
    svm.expire_blockhash();
    let blockhash = svm.latest_blockhash();
    let msg = Message::new_with_blockhash(&[ix], Some(fee_payer), &blockhash);
    let tx = VersionedTransaction::try_new(VersionedMessage::Legacy(msg), signers)
        .unwrap();
    svm.send_transaction(tx).map_err(|e| format!("{e:?}"))?;
    Ok(())
}

fn credit_pda(owner: &Pubkey, program_id: &Pubkey) -> (Pubkey, u8) {
    Pubkey::find_program_address(
        &[evalscore_anchor::constants::CREDITS_SEED, owner.as_ref()],
        program_id,
    )
}

fn read_credits(
    svm: &LiteSVM,
    pda: &Pubkey,
) -> evalscore_anchor::state::CreditAccount {
    let account = svm.get_account(pda).expect("credits account exists");
    let mut data: &[u8] = &account.data;
    evalscore_anchor::state::CreditAccount::try_deserialize(&mut data).unwrap()
}

/// Fresh chain with the program loaded; admin and owner funded.
/// Returns (svm, program_id, admin, owner, credits PDA).
fn setup() -> (LiteSVM, Pubkey, Keypair, Keypair, Pubkey) {
    let program_id = evalscore_anchor::id();
    let admin = load_admin_keypair();
    let owner = Keypair::new();
    let (pda, _bump) = credit_pda(&owner.pubkey(), &program_id);

    let mut svm = LiteSVM::new();
    let bytes = include_bytes!(concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../../target/deploy/evalscore_anchor.so"
    ));
    svm.add_program(program_id, bytes).unwrap();
    svm.airdrop(&admin.pubkey(), 1_000_000_000).unwrap();
    svm.airdrop(&owner.pubkey(), 1_000_000_000).unwrap();
    (svm, program_id, admin, owner, pda)
}

fn top_up_ix(
    program_id: Pubkey,
    admin: Pubkey,
    pda: Pubkey,
    owner: Pubkey,
    amount: u64,
) -> Instruction {
    Instruction::new_with_bytes(
        program_id,
        &evalscore_anchor::instruction::TopUp { amount }.data(),
        evalscore_anchor::accounts::TopUp {
            admin,
            credit_account: pda,
            owner,
            system_program: system_program::ID,
        }
        .to_account_metas(None),
    )
}

fn spend_ix(program_id: Pubkey, pda: Pubkey, owner: Pubkey) -> Instruction {
    Instruction::new_with_bytes(
        program_id,
        &evalscore_anchor::instruction::Spend {}.data(),
        evalscore_anchor::accounts::Spend {
            credit_account: pda,
            owner,
        }
        .to_account_metas(None),
    )
}

/// Deck happy path: top up 10, spend 3, balance reads 7.
/// The first top up also creates the credits account.
#[test]
fn test_top_up_and_spend_happy_path() {
    let (mut svm, program_id, admin, owner, pda) = setup();
    let (expected_pda, expected_bump) = credit_pda(&owner.pubkey(), &program_id);
    assert_eq!(pda, expected_pda);

    let ix = top_up_ix(
        program_id,
        admin.pubkey(),
        pda,
        owner.pubkey(),
        10,
    );
    send_tx(&mut svm, ix, &admin.pubkey(), &[&admin]).unwrap();
    let state = read_credits(&svm, &pda);
    assert_eq!(state.owner, owner.pubkey());
    assert_eq!(state.balance, 10);
    assert_eq!(state.bump, expected_bump);

    for _ in 0..3 {
        let ix = spend_ix(program_id, pda, owner.pubkey());
        send_tx(&mut svm, ix, &owner.pubkey(), &[&owner]).unwrap();
    }
    assert_eq!(read_credits(&svm, &pda).balance, 7);
}

/// A second top up adds to the balance instead of resetting it.
#[test]
fn test_top_up_twice_adds() {
    let (mut svm, program_id, admin, owner, pda) = setup();

    let ix = top_up_ix(program_id, admin.pubkey(), pda, owner.pubkey(), 10);
    send_tx(&mut svm, ix, &admin.pubkey(), &[&admin]).unwrap();
    let ix = top_up_ix(program_id, admin.pubkey(), pda, owner.pubkey(), 5);
    send_tx(&mut svm, ix, &admin.pubkey(), &[&admin]).unwrap();
    assert_eq!(read_credits(&svm, &pda).balance, 15);
}

/// Attack 1: a stranger cannot spend the owner's credits.
#[test]
fn test_attack_spend_strangers_credits() {
    let (mut svm, program_id, admin, owner, pda) = setup();
    let stranger = Keypair::new();
    svm.airdrop(&stranger.pubkey(), 1_000_000_000).unwrap();

    let ix = top_up_ix(program_id, admin.pubkey(), pda, owner.pubkey(), 10);
    send_tx(&mut svm, ix, &admin.pubkey(), &[&admin]).unwrap();

    let ix = spend_ix(program_id, pda, stranger.pubkey());
    let err = send_tx(&mut svm, ix, &stranger.pubkey(), &[&stranger]);
    assert!(err.is_err(), "stranger spend must fail");
    assert_eq!(read_credits(&svm, &pda).balance, 10);
}

/// Attack 2: spending with a zero balance must fail.
#[test]
fn test_attack_spend_at_zero_balance() {
    let (mut svm, program_id, admin, owner, pda) = setup();

    let ix = top_up_ix(program_id, admin.pubkey(), pda, owner.pubkey(), 1);
    send_tx(&mut svm, ix, &admin.pubkey(), &[&admin]).unwrap();
    let ix = spend_ix(program_id, pda, owner.pubkey());
    send_tx(&mut svm, ix, &owner.pubkey(), &[&owner]).unwrap();
    assert_eq!(read_credits(&svm, &pda).balance, 0);

    let ix = spend_ix(program_id, pda, owner.pubkey());
    let err = send_tx(&mut svm, ix, &owner.pubkey(), &[&owner]);
    assert!(err.is_err(), "spend at zero balance must fail");
    assert_eq!(read_credits(&svm, &pda).balance, 0);
}

/// Attack 3: topping up without the admin key must fail, and no
/// credits account may be created by it.
#[test]
fn test_attack_top_up_without_admin() {
    let (mut svm, program_id, _admin, owner, pda) = setup();
    let stranger = Keypair::new();
    svm.airdrop(&stranger.pubkey(), 1_000_000_000).unwrap();

    let ix = top_up_ix(program_id, stranger.pubkey(), pda, owner.pubkey(), 10);
    let err = send_tx(&mut svm, ix, &stranger.pubkey(), &[&stranger]);
    assert!(err.is_err(), "top up without admin must fail");
    assert!(
        svm.get_account(&pda).is_none(),
        "no credits account may be created without admin"
    );
}

/// Attack 4: topping up a huge amount must fail on overflow, and the
/// balance must be unchanged.
#[test]
fn test_attack_top_up_overflow() {
    let (mut svm, program_id, admin, owner, pda) = setup();

    let ix = top_up_ix(program_id, admin.pubkey(), pda, owner.pubkey(), 10);
    send_tx(&mut svm, ix, &admin.pubkey(), &[&admin]).unwrap();

    let ix = top_up_ix(program_id, admin.pubkey(), pda, owner.pubkey(), u64::MAX);
    let err = send_tx(&mut svm, ix, &admin.pubkey(), &[&admin]);
    assert!(err.is_err(), "overflow top up must fail");
    assert_eq!(read_credits(&svm, &pda).balance, 10);
}
