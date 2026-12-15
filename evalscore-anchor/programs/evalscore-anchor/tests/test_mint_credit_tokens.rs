//! LiteSVM tests for Week 3 `mint_credit_tokens`: the Token 2022
//! mint authority is the program PDA, only ADMIN can trigger a
//! mint, amounts are capped, and the destination must belong to
//! the named owner for that exact mint.

use {
    anchor_lang::{
        prelude::Pubkey,
        solana_program::{instruction::Instruction, system_program},
        InstructionData, ToAccountMetas,
    },
    litesvm::LiteSVM,
    solana_keypair::Keypair,
    solana_message::{Message, VersionedMessage},
    solana_signer::Signer,
    solana_transaction::versioned::VersionedTransaction,
};

const TOKEN_2022: &str = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb";
const ATA_PROGRAM: &str = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL";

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
    let seed: [u8; 32] = bytes[..32].try_into().expect("64 byte keypair");
    let keypair = Keypair::new_from_array(seed);
    assert_eq!(keypair.pubkey(), evalscore_anchor::constants::ADMIN);
    keypair
}

fn send(
    svm: &mut LiteSVM,
    ixs: &[Instruction],
    payer: &Pubkey,
    signers: &[&Keypair],
) -> Result<(), String> {
    svm.expire_blockhash();
    let msg = Message::new_with_blockhash(ixs, Some(payer), &svm.latest_blockhash());
    let tx = VersionedTransaction::try_new(VersionedMessage::Legacy(msg), signers).unwrap();
    svm.send_transaction(tx).map_err(|e| format!("{e:?}"))?;
    Ok(())
}

fn ata(owner: &Pubkey, mint: &Pubkey) -> Pubkey {
    Pubkey::find_program_address(
        &[
            owner.as_ref(),
            Pubkey::from_str_const(TOKEN_2022).as_ref(),
            mint.as_ref(),
        ],
        &Pubkey::from_str_const(ATA_PROGRAM),
    )
    .0
}

struct Fixture {
    svm: LiteSVM,
    program_id: Pubkey,
    admin: Keypair,
    buyer: Keypair,
    mint: Keypair,
    mint_authority: Pubkey,
    destination: Pubkey,
}

/// Fresh chain, program loaded, a Token 2022 mint (decimals 2)
/// whose authority is the program PDA, and the buyer's ATA.
fn setup(mint_authority_is_pda: bool) -> Fixture {
    let program_id = evalscore_anchor::id();
    let admin = load_admin_keypair();
    let buyer = Keypair::new();
    let mint = Keypair::new();
    let (mint_authority, _bump) = Pubkey::find_program_address(
        &[evalscore_anchor::constants::MINT_AUTHORITY_SEED],
        &program_id,
    );
    let authority = if mint_authority_is_pda {
        mint_authority
    } else {
        admin.pubkey()
    };
    let destination = ata(&buyer.pubkey(), &mint.pubkey());

    let mut svm = LiteSVM::new();
    let bytes = include_bytes!(concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../../target/deploy/evalscore_anchor.so"
    ));
    svm.add_program(program_id, bytes).unwrap();
    svm.airdrop(&admin.pubkey(), 2_000_000_000).unwrap();
    svm.airdrop(&buyer.pubkey(), 1_000_000_000).unwrap();

    // Create the mint account, owned by Token 2022, then
    // InitializeMint2 (20): decimals, authority, no freeze authority.
    let create = anchor_lang::solana_program::system_instruction::create_account(
        &admin.pubkey(),
        &mint.pubkey(),
        2_000_000,
        82,
        &Pubkey::from_str_const(TOKEN_2022),
    );
    let mut init_data = vec![20u8, evalscore_anchor::constants::CREDIT_TOKEN_DECIMALS];
    init_data.extend_from_slice(authority.as_ref());
    init_data.push(0); // freeze authority: none
    let init = Instruction::new_with_bytes(
        Pubkey::from_str_const(TOKEN_2022),
        &init_data,
        vec![anchor_lang::solana_program::instruction::AccountMeta::new(
            mint.pubkey(),
            false,
        )],
    );
    // Create the buyer's associated token account (idempotent = 1).
    let create_ata = Instruction::new_with_bytes(
        Pubkey::from_str_const(ATA_PROGRAM),
        &[1u8],
        vec![
            anchor_lang::solana_program::instruction::AccountMeta::new(admin.pubkey(), true),
            anchor_lang::solana_program::instruction::AccountMeta::new(destination, false),
            anchor_lang::solana_program::instruction::AccountMeta::new_readonly(buyer.pubkey(), false),
            anchor_lang::solana_program::instruction::AccountMeta::new_readonly(mint.pubkey(), false),
            anchor_lang::solana_program::instruction::AccountMeta::new_readonly(system_program::ID, false),
            anchor_lang::solana_program::instruction::AccountMeta::new_readonly(
                Pubkey::from_str_const(TOKEN_2022),
                false,
            ),
        ],
    );
    send(
        &mut svm,
        &[create, init, create_ata],
        &admin.pubkey(),
        &[&admin, &mint],
    )
    .expect("mint and ATA setup");
    Fixture {
        svm,
        program_id,
        admin,
        buyer,
        mint,
        mint_authority,
        destination,
    }
}

fn mint_ix(f: &Fixture, admin: Pubkey, owner: Pubkey, amount: u64) -> Instruction {
    Instruction::new_with_bytes(
        f.program_id,
        &evalscore_anchor::instruction::MintCreditTokens { amount }.data(),
        evalscore_anchor::accounts::MintCreditTokens {
            admin,
            mint: f.mint.pubkey(),
            destination: f.destination,
            owner,
            mint_authority: f.mint_authority,
            token_program: Pubkey::from_str_const(TOKEN_2022),
        }
        .to_account_metas(None),
    )
}

fn destination_amount(f: &Fixture) -> u64 {
    let account = f.svm.get_account(&f.destination).expect("ATA exists");
    u64::from_le_bytes(account.data[64..72].try_into().unwrap())
}

#[test]
fn test_admin_mints_to_buyer() {
    let mut f = setup(true);
    let ix = mint_ix(&f, f.admin.pubkey(), f.buyer.pubkey(), 10_00);
    send(&mut f.svm, &[ix], &f.admin.pubkey(), &[&f.admin]).unwrap();
    assert_eq!(destination_amount(&f), 10_00);
}

#[test]
fn test_attack_stranger_cannot_mint() {
    let mut f = setup(true);
    let stranger = Keypair::new();
    f.svm.airdrop(&stranger.pubkey(), 1_000_000_000).unwrap();
    let ix = mint_ix(&f, stranger.pubkey(), f.buyer.pubkey(), 10_00);
    assert!(send(&mut f.svm, &[ix], &stranger.pubkey(), &[&stranger]).is_err());
    assert_eq!(destination_amount(&f), 0);
}

#[test]
fn test_attack_zero_and_over_cap_amounts_fail() {
    let mut f = setup(true);
    for amount in [0, evalscore_anchor::constants::MAX_MINT_PER_CALL + 1] {
        let ix = mint_ix(&f, f.admin.pubkey(), f.buyer.pubkey(), amount);
        assert!(send(&mut f.svm, &[ix], &f.admin.pubkey(), &[&f.admin]).is_err());
    }
    assert_eq!(destination_amount(&f), 0);
}

#[test]
fn test_attack_destination_owner_mismatch_fails() {
    let mut f = setup(true);
    let other = Keypair::new();
    let ix = mint_ix(&f, f.admin.pubkey(), other.pubkey(), 10_00);
    assert!(send(&mut f.svm, &[ix], &f.admin.pubkey(), &[&f.admin]).is_err());
    assert_eq!(destination_amount(&f), 0);
}

#[test]
fn test_attack_mint_not_controlled_by_pda_fails() {
    // A mint whose authority is the admin wallet, not our PDA:
    // the program must refuse to mint it, so it can never be used
    // to inflate some other token through this instruction.
    let mut f = setup(false);
    let ix = mint_ix(&f, f.admin.pubkey(), f.buyer.pubkey(), 10_00);
    assert!(send(&mut f.svm, &[ix], &f.admin.pubkey(), &[&f.admin]).is_err());
    assert_eq!(destination_amount(&f), 0);
}
