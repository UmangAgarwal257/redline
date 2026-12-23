import "server-only";

import { createCipheriv, createDecipheriv, randomBytes } from "node:crypto";

import { env } from "./env";

/**
 * Stored API keys, in the same format as the worker's agent/src/redline/crypto.py:
 * "v1." + base64url(nonce[12] + ciphertext + tag[16]), AES-256-GCM, with the installation id
 * authenticated alongside, so a key copied into another account's row can't be decrypted there.
 */
const PREFIX = "v1.";

function secret(): Buffer {
  const key = Buffer.from(env.redlineSecretKey(), "base64");
  if (key.length !== 32) throw new Error("REDLINE_SECRET_KEY must be 32 bytes, base64 (openssl rand -base64 32).");
  return key;
}

const aad = (installationId: number) => Buffer.from(`redline-installation:${installationId}`);
// Python's urlsafe_b64decode needs the = padding, so keep it.
const toB64Url = (b: Buffer) => b.toString("base64").replace(/\+/g, "-").replace(/\//g, "_");
const fromB64Url = (s: string) => Buffer.from(s.replace(/-/g, "+").replace(/_/g, "/"), "base64");

export function encryptKey(plaintext: string, installationId: number): string {
  const nonce = randomBytes(12);
  const cipher = createCipheriv("aes-256-gcm", secret(), nonce);
  cipher.setAAD(aad(installationId));
  const sealed = Buffer.concat([cipher.update(plaintext, "utf8"), cipher.final(), cipher.getAuthTag()]);
  return PREFIX + toB64Url(Buffer.concat([nonce, sealed]));
}

export function decryptKey(token: string, installationId: number): string {
  if (!token.startsWith(PREFIX)) throw new Error("stored key is in an unknown format");
  const blob = fromB64Url(token.slice(PREFIX.length));
  const decipher = createDecipheriv("aes-256-gcm", secret(), blob.subarray(0, 12));
  decipher.setAAD(aad(installationId));
  decipher.setAuthTag(blob.subarray(blob.length - 16));
  return Buffer.concat([decipher.update(blob.subarray(12, blob.length - 16)), decipher.final()]).toString("utf8");
}
