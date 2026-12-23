import { NextResponse, type NextRequest } from "next/server";

/**
 * A quick check before dashboard pages render: no session cookie means straight to sign-in.
 * It only looks for the cookie; the real check (decrypting it, asking GitHub what this person
 * can access) happens in src/lib/dal.ts next to the data.
 */
export function proxy(request: NextRequest) {
  if (!request.cookies.has("redline_session")) {
    return NextResponse.redirect(new URL("/auth/login", request.url));
  }
  return NextResponse.next();
}

export const config = { matcher: ["/dashboard", "/dashboard/:path*"] };
