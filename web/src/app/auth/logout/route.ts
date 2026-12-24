import { NextResponse, type NextRequest } from "next/server";

import { deleteSession } from "@/lib/session";

/** POST only, from the sign-out button, so a link on another site can't sign people out. */
export async function POST(request: NextRequest) {
  await deleteSession();
  // 303 makes the browser load the home page with GET; a 307 would repeat the POST there.
  return NextResponse.redirect(new URL("/", request.url), 303);
}
