import { redirect } from "next/navigation";

import { deleteSession } from "@/lib/session";

/** POST only, from the sign-out button, so a link on another site can't sign people out. */
export async function POST() {
  await deleteSession();
  redirect("/");
}
