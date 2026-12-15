/**
 * Week 3, Exercise 1: check a payment properly.
 *
 * Fetches a transaction with Solana Kit (`getTransaction`,
 * jsonParsed, confirmed, maxSupportedTransactionVersion 1; the
 * deck example uses 0, but x402 facilitator settlements are
 * version 1 transactions, and a verifier that cannot read the
 * product's own payments would be useless) and
 * verifies, from the chain's own pre and post token balances:
 *
 *   1. the transaction did not fail (meta.err is null);
 *   2. the token mint is the expected mint (devnet USDC by
 *      default), not a lookalike;
 *   3. the recipient is the expected seller, matched by token
 *      account owner or by token account address;
 *   4. the amount received is at least the expected amount
 *      (10,000 base units is 0.01 USDC);
 *   5. the signature has not been seen before, so one payment
 *      cannot be replayed for two evaluations.
 *
 * The pure `verifyPayment` function takes the parsed transaction
 * shape, so every rejection is unit tested offline in
 * scripts/verify.test.ts. The CLI fetches the real transaction
 * and prints the verdict as JSON. Exit code 0 means accepted,
 * 1 means rejected, 2 means the check itself could not run.
 *
 * Usage:
 *   node scripts/verify.ts <signature>
 *   node scripts/verify.ts <signature> --amount 10000 \
 *     --recipient CYrGRQCZZ7HQcq8ioXewD3fXSDRQvoejAiJ7oVEB2jTN \
 *     --mint 4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU \
 *     --seen-file data/verified_payments.json
 *
 * Devnet only by default. Never point this at mainnet for
 * evalscore payments.
 */

import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { dirname } from "node:path";
import { pathToFileURL } from "node:url";

export const DEVNET_RPC = "https://api.devnet.solana.com";
export const DEVNET_USDC_MINT =
  "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU";
export const SELLER = "CYrGRQCZZ7HQcq8ioXewD3fXSDRQvoejAiJ7oVEB2jTN";
export const PRICE_BASE_UNITS = 10_000n; // 0.01 USDC

export interface TokenBalance {
  accountIndex: number;
  mint: string;
  owner?: string;
  uiTokenAmount: { amount: string; decimals: number };
}

export interface ParsedTransaction {
  meta: {
    err: unknown;
    preTokenBalances?: TokenBalance[] | null;
    postTokenBalances?: TokenBalance[] | null;
    loadedAddresses?: {
      writable: string[];
      readonly: string[];
    } | null;
  } | null;
  transaction: {
    message: {
      accountKeys: Array<string | { pubkey: string }>;
    };
  };
}

export interface VerifyExpectation {
  signature: string;
  mint: string;
  recipient: string;
  amountBaseUnits: bigint;
  seenSignatures?: ReadonlySet<string>;
}

export interface VerifyResult {
  ok: boolean;
  signature: string;
  reasons: string[];
  receivedBaseUnits: string;
  mint: string;
  recipient: string;
  expectedBaseUnits: string;
}

function accountKeyAt(tx: ParsedTransaction, index: number): string {
  // Versioned transactions append loaded addresses after the
  // static account keys, writable first, then readonly. Token
  // balance accountIndex values count across both lists.
  const keys: Array<string | { pubkey: string }> = [
    ...tx.transaction.message.accountKeys,
    ...(tx.meta?.loadedAddresses?.writable ?? []),
    ...(tx.meta?.loadedAddresses?.readonly ?? []),
  ];
  const key = keys[index];
  if (key === undefined) return "";
  return typeof key === "string" ? key : key.pubkey;
}

function isRecipient(
  tx: ParsedTransaction,
  balance: TokenBalance,
  recipient: string,
): boolean {
  return (
    balance.owner === recipient ||
    accountKeyAt(tx, balance.accountIndex) === recipient
  );
}

/**
 * Verify one parsed transaction against an expected payment.
 * Pure: no network, no clock, no mutation of the seen set. The
 * caller records the signature only after an accepted verdict.
 */
export function verifyPayment(
  tx: ParsedTransaction | null,
  expected: VerifyExpectation,
): VerifyResult {
  const base = {
    signature: expected.signature,
    mint: expected.mint,
    recipient: expected.recipient,
    expectedBaseUnits: expected.amountBaseUnits.toString(),
  };
  if (tx === null) {
    return { ...base, ok: false, reasons: ["not_found"], receivedBaseUnits: "0" };
  }
  const reasons: string[] = [];
  if (expected.seenSignatures?.has(expected.signature)) {
    reasons.push("replay");
  }
  if (!tx.meta || tx.meta.err !== null) {
    reasons.push("failed_transaction");
  }

  const pre = tx.meta?.preTokenBalances ?? [];
  const post = tx.meta?.postTokenBalances ?? [];

  // Received amount for the expected mint and recipient: post
  // minus pre, summed over every matching token account, so a
  // split payment into two accounts still counts in full.
  let received = 0n;
  const indexes = new Set<number>();
  for (const balance of [...pre, ...post]) {
    if (balance.mint === expected.mint && isRecipient(tx, balance, expected.recipient)) {
      indexes.add(balance.accountIndex);
    }
  }
  for (const index of indexes) {
    const before = pre.find(
      (b) => b.accountIndex === index && b.mint === expected.mint,
    );
    const after = post.find(
      (b) => b.accountIndex === index && b.mint === expected.mint,
    );
    received +=
      BigInt(after?.uiTokenAmount.amount ?? "0") -
      BigInt(before?.uiTokenAmount.amount ?? "0");
  }

  if (indexes.size === 0) {
    // Nothing arrived for this mint and recipient. Say why as
    // precisely as the balances allow: the recipient was paid in
    // a different mint, or the expected mint went elsewhere.
    const recipientPaidOtherMint = post.some(
      (b) => b.mint !== expected.mint && isRecipient(tx, b, expected.recipient),
    );
    const mintPaidElsewhere = post.some(
      (b) => b.mint === expected.mint && !isRecipient(tx, b, expected.recipient),
    );
    if (recipientPaidOtherMint) reasons.push("wrong_mint");
    if (mintPaidElsewhere) reasons.push("wrong_recipient");
    if (!recipientPaidOtherMint && !mintPaidElsewhere) {
      reasons.push("wrong_recipient");
    }
  } else if (received < expected.amountBaseUnits) {
    // A recipient whose balance fell, or did not rise, while the
    // mint was paid to someone else is the wrong recipient, not
    // merely an underpayment. This covers naming the sender.
    const mintPaidElsewhere = post.some((b) => {
      if (b.mint !== expected.mint || isRecipient(tx, b, expected.recipient)) {
        return false;
      }
      const before = pre.find(
        (p) => p.accountIndex === b.accountIndex && p.mint === b.mint,
      );
      return (
        BigInt(b.uiTokenAmount.amount) >
        BigInt(before?.uiTokenAmount.amount ?? "0")
      );
    });
    if (received <= 0n && mintPaidElsewhere) {
      reasons.push("wrong_recipient");
    } else {
      reasons.push("underpayment");
    }
  }

  return {
    ...base,
    ok: reasons.length === 0,
    reasons,
    receivedBaseUnits: received.toString(),
  };
}

/** Fetch a transaction with Solana Kit, exactly as the deck asks. */
export async function fetchTransaction(
  signature: string,
  rpcUrl: string = DEVNET_RPC,
): Promise<ParsedTransaction | null> {
  const { createSolanaRpc, signature: toSignature } =
    await import("@solana/kit");
  const rpc = createSolanaRpc(rpcUrl);
  const tx = await rpc
    .getTransaction(toSignature(signature), {
      encoding: "jsonParsed",
      commitment: "confirmed",
      maxSupportedTransactionVersion: 1,
    })
    .send();
  return tx as ParsedTransaction | null;
}

function parseArgs(argv: string[]): {
  signature: string;
  mint: string;
  recipient: string;
  amount: bigint;
  rpcUrl: string;
  seenFile: string | null;
} {
  const [signature, ...rest] = argv;
  if (!signature) {
    throw new Error("usage: node scripts/verify.ts <signature> [options]");
  }
  const out = {
    signature,
    mint: DEVNET_USDC_MINT,
    recipient: SELLER,
    amount: PRICE_BASE_UNITS,
    rpcUrl: DEVNET_RPC,
    seenFile: null as string | null,
  };
  for (let i = 0; i < rest.length; i += 2) {
    const flag = rest[i];
    const value = rest[i + 1];
    if (value === undefined) throw new Error(`missing value for ${flag}`);
    if (flag === "--mint") out.mint = value;
    else if (flag === "--recipient") out.recipient = value;
    else if (flag === "--amount") out.amount = BigInt(value);
    else if (flag === "--rpc") out.rpcUrl = value;
    else if (flag === "--seen-file") out.seenFile = value;
    else throw new Error(`unknown option ${flag}`);
  }
  return out;
}

function loadSeen(path: string | null): Set<string> {
  if (!path) return new Set();
  try {
    const parsed = JSON.parse(readFileSync(path, "utf8"));
    return new Set(Array.isArray(parsed) ? parsed.map(String) : []);
  } catch {
    return new Set();
  }
}

function recordSeen(path: string | null, seen: Set<string>): void {
  if (!path) return;
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, JSON.stringify([...seen].sort(), null, 2) + "\n");
}

async function main(): Promise<number> {
  const args = parseArgs(process.argv.slice(2));
  const seen = loadSeen(args.seenFile);
  const tx = await fetchTransaction(args.signature, args.rpcUrl);
  const result = verifyPayment(tx, {
    signature: args.signature,
    mint: args.mint,
    recipient: args.recipient,
    amountBaseUnits: args.amount,
    seenSignatures: seen,
  });
  console.log(JSON.stringify(result, null, 2));
  console.log(
    `explorer: https://explorer.solana.com/tx/${args.signature}?cluster=devnet`,
  );
  if (result.ok) {
    seen.add(args.signature);
    recordSeen(args.seenFile, seen);
    return 0;
  }
  return 1;
}

const isMain =
  process.argv[1] !== undefined &&
  import.meta.url === pathToFileURL(process.argv[1]).href;
if (isMain) {
  main()
    .then((code) => {
      process.exitCode = code;
    })
    .catch((error) => {
      console.error(`verify failed to run: ${error.message ?? error}`);
      process.exitCode = 2;
    });
}
