import Link from "next/link";

import { buttonVariants } from "@/components/ui/button";

export const metadata = { title: "Sign-in didn't finish · Redline" };

export default function SignInFailed() {
  return (
    <main className="mx-auto flex w-full max-w-md flex-1 flex-col justify-center gap-4 px-4 py-24">
      <h1 className="text-2xl font-semibold tracking-tight">Sign-in didn&apos;t finish</h1>
      <p className="text-sm text-muted-foreground">
        GitHub didn&apos;t confirm the sign-in, or it took longer than 10 minutes. Nothing was changed. Try again.
      </p>
      <div className="flex gap-2">
        <a href="/auth/login" className={buttonVariants()}>
          Sign in with GitHub
        </a>
        <Link href="/" className={buttonVariants({ variant: "outline" })}>
          Back to home
        </Link>
      </div>
    </main>
  );
}
