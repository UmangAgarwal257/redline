import { timingSafeEqual } from "node:crypto";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import type { NextRequest } from "next/server";

import { exchangeCode, getUser } from "@/lib/github";
import { createSession } from "@/lib/session";

function sameState(a: string | undefined, b: string | null): boolean {
  if (!a || !b || a.length !== b.length) return false;
  return timingSafeEqual(Buffer.from(a), Buffer.from(b));
}

export async function GET(request: NextRequest) {
  const params = request.nextUrl.searchParams;
  const jar = await cookies();
  const expected = jar.get("redline_oauth_state")?.value;
  jar.delete({ name: "redline_oauth_state", path: "/auth/callback" });

  const code = params.get("code");
  if (!code || !sameState(expected, params.get("state"))) redirect("/auth/failed");

  let destination = "/dashboard";
  try {
    const { token, expiresIn } = await exchangeCode(code);
    const user = await getUser(token);
    await createSession({
      userId: user.id,
      login: user.login,
      avatarUrl: user.avatar_url,
      token,
      expiresAt: Date.now() + (expiresIn - 60) * 1000, // sign in again shortly before GitHub's token expires
    });
  } catch (err) {
    console.error("GitHub sign-in failed:", err instanceof Error ? err.message : err);
    destination = "/auth/failed";
  }
  redirect(destination);
}
