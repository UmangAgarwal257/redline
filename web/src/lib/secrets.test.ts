/**
 * Keys saved by the dashboard must be readable by the Python worker, and the reverse.
 * Each side decrypts a value the other side encrypted (see agent/tests/test_byok.py).
 */
import assert from "node:assert/strict";
import { test } from "node:test";

import { decryptKey, encryptKey } from "./secrets";

// The secret is read when a key is encrypted or decrypted, not at import.
process.env.REDLINE_SECRET_KEY = Buffer.alloc(32, "t").toString("base64");

// Made by agent/src/redline/crypto.py: encrypt("sk-test-python-vector", 4242)
const FROM_PYTHON = "v1.cqVFSI8PxMeJwT_fRdwi8t8OH91fUP-1Xg67yjeV88zL7RvdSndvHLy2a7jfACAbLw==";

test("reads a key the Python worker encrypted", () => {
  assert.equal(decryptKey(FROM_PYTHON, 4242), "sk-test-python-vector");
});

test("a key is bound to its installation", () => {
  assert.throws(() => decryptKey(FROM_PYTHON, 4243));
  assert.throws(() => decryptKey(encryptKey("sk-x", 1), 2));
});

test("round trip, fresh nonce each time, never plain", () => {
  const a = encryptKey("sk-ant-secret", 7);
  assert.ok(a.startsWith("v1.") && !a.includes("sk-ant-secret"));
  assert.notEqual(a, encryptKey("sk-ant-secret", 7));
  assert.equal(decryptKey(a, 7), "sk-ant-secret");
});
