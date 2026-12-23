import "server-only";

import { createHash } from "node:crypto";
import { EncryptJWT, jwtDecrypt } from "jose";
import { cookies } from "next/headers";

import { env } from "./env";

const COOKIE = "redline_session";

export type Session = {
  userId: number;
  login: string;
  avatarUrl: string;
  /** GitHub user token for this app; lets us ask GitHub what this person can access. Never sent to the browser. */
  token: string;
  expiresAt: number; // ms since epoch
};

function key(): Uint8Array {
  // Any SESSION_SECRET works; hashing it gives the 32 bytes AES-256-GCM needs.
  return new Uint8Array(createHash("sha256").update(env.sessionSecret()).digest());
}

/** The session is encrypted, not just signed, because it holds the GitHub token. */
export async function createSession(session: Session): Promise<void> {
  const jwt = await new EncryptJWT({ ...session })
    .setProtectedHeader({ alg: "dir", enc: "A256GCM" })
    .setIssuedAt()
    .setExpirationTime(Math.floor(session.expiresAt / 1000))
    .encrypt(key());
  (await cookies()).set(COOKIE, jwt, {
    httpOnly: true,
    secure: env.appUrl().startsWith("https://"),
    sameSite: "lax",
    path: "/",
    expires: new Date(session.expiresAt),
  });
}

export async function readSession(): Promise<Session | null> {
  const raw = (await cookies()).get(COOKIE)?.value;
  if (!raw) return null;
  try {
    const { payload } = await jwtDecrypt(raw, key());
    const s = payload as unknown as Session;
    return s.expiresAt > Date.now() ? s : null;
  } catch {
    return null; // tampered, expired, or made with an older SESSION_SECRET
  }
}

export async function deleteSession(): Promise<void> {
  (await cookies()).delete(COOKIE);
}
