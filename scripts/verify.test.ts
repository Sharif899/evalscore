/**
 * Offline tests for scripts/verify.ts. Fixtures use the exact
 * jsonParsed getTransaction shape: pre and post token balances
 * with accountIndex, mint, owner and uiTokenAmount.amount.
 * Run: node --test scripts/verify.test.ts
 */

import assert from "node:assert/strict";
import test from "node:test";

import {
  DEVNET_USDC_MINT,
  SELLER,
  verifyPayment,
  type ParsedTransaction,
  type TokenBalance,
} from "./verify.ts";

const BUYER = "7BwN4styqm4WZCqmps4UaVPGxqeEpFjCYHyfU9acJxVm";
const BUYER_ATA = "BuyerAta1111111111111111111111111111111111";
const SELLER_ATA = "C7RVYqErEk5Q2RboVATk4D6BAnsK5yAvxNuaAkDEYteT";
const SIGNATURE = "testSignature";

function balance(
  accountIndex: number,
  mint: string,
  owner: string,
  amount: string,
): TokenBalance {
  return {
    accountIndex,
    mint,
    owner,
    uiTokenAmount: { amount, decimals: 6 },
  };
}

function paymentTx(
  overrides: Partial<ParsedTransaction["meta"]> = {},
): ParsedTransaction {
  return {
    meta: {
      err: null,
      preTokenBalances: [
        balance(1, DEVNET_USDC_MINT, BUYER, "20000000"),
        balance(2, DEVNET_USDC_MINT, SELLER, "0"),
      ],
      postTokenBalances: [
        balance(1, DEVNET_USDC_MINT, BUYER, "19990000"),
        balance(2, DEVNET_USDC_MINT, SELLER, "10000"),
      ],
      ...overrides,
    },
    transaction: {
      message: { accountKeys: [BUYER, BUYER_ATA, SELLER_ATA] },
    },
  };
}

function expected(overrides: object = {}) {
  return {
    signature: SIGNATURE,
    mint: DEVNET_USDC_MINT,
    recipient: SELLER,
    amountBaseUnits: 10_000n,
    ...overrides,
  };
}

test("accepts a real shaped 0.01 USDC payment", () => {
  const result = verifyPayment(paymentTx(), expected());
  assert.equal(result.ok, true);
  assert.deepEqual(result.reasons, []);
  assert.equal(result.receivedBaseUnits, "10000");
});

test("accepts overpayment and recipient named by token account", () => {
  const result = verifyPayment(
    paymentTx(),
    expected({ recipient: SELLER_ATA, amountBaseUnits: 5_000n }),
  );
  assert.equal(result.ok, true);
});

test("rejects wrong mint", () => {
  const fakeMint = "FakeMint11111111111111111111111111111111111";
  const tx = paymentTx({
    preTokenBalances: [balance(2, fakeMint, SELLER, "0")],
    postTokenBalances: [balance(2, fakeMint, SELLER, "10000")],
  });
  const result = verifyPayment(tx, expected());
  assert.equal(result.ok, false);
  assert.ok(result.reasons.includes("wrong_mint"));
});

test("rejects wrong recipient", () => {
  const stranger = "Stranger1111111111111111111111111111111111";
  const tx = paymentTx({
    preTokenBalances: [balance(2, DEVNET_USDC_MINT, stranger, "0")],
    postTokenBalances: [balance(2, DEVNET_USDC_MINT, stranger, "10000")],
  });
  const result = verifyPayment(tx, expected());
  assert.equal(result.ok, false);
  assert.ok(result.reasons.includes("wrong_recipient"));
});

test("rejects underpayment", () => {
  const tx = paymentTx({
    postTokenBalances: [
      balance(1, DEVNET_USDC_MINT, BUYER, "19995000"),
      balance(2, DEVNET_USDC_MINT, SELLER, "5000"),
    ],
  });
  const result = verifyPayment(tx, expected());
  assert.equal(result.ok, false);
  assert.ok(result.reasons.includes("underpayment"));
  assert.equal(result.receivedBaseUnits, "5000");
});

test("rejects failed transaction even if balances moved", () => {
  const tx = paymentTx({ err: { InstructionError: [0, "Custom"] } });
  const result = verifyPayment(tx, expected());
  assert.equal(result.ok, false);
  assert.ok(result.reasons.includes("failed_transaction"));
});

test("rejects replay of a seen signature", () => {
  const result = verifyPayment(
    paymentTx(),
    expected({ seenSignatures: new Set([SIGNATURE]) }),
  );
  assert.equal(result.ok, false);
  assert.ok(result.reasons.includes("replay"));
});

test("rejects a missing transaction", () => {
  const result = verifyPayment(null, expected());
  assert.equal(result.ok, false);
  assert.deepEqual(result.reasons, ["not_found"]);
});

test("rejects the sender named as recipient as wrong recipient", () => {
  const result = verifyPayment(paymentTx(), expected({ recipient: BUYER }));
  assert.equal(result.ok, false);
  assert.ok(result.reasons.includes("wrong_recipient"));
  assert.equal(result.receivedBaseUnits, "-10000");
});
