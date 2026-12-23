import { randomBytes } from "node:crypto";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { env } from "@/lib/env";
import { authorizeUrl } from "@/lib/github";

/** Start "Sign in with GitHub". The random state, kept in a short-lived cookie, stops forged callbacks. */
export async function GET() {
  const state = randomBytes(24).toString("base64url");
  (await cookies()).set("redline_oauth_state", state, {
    httpOnly: true,
    secure: env.appUrl().startsWith("https://"),
    sameSite: "lax",
    path: "/auth/callback",
    maxAge: 10 * 60,
  });
  redirect(authorizeUrl(state));
}
