import Link from "next/link";
import { Suspense } from "react";

import { Logo } from "@/components/logo";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { Button, buttonVariants } from "@/components/ui/button";
import { currentUser } from "@/lib/dal";

export function SiteHeader() {
  return (
    <header className="wrap flex h-18 items-center justify-between gap-4">
      <Logo />
      {/* The session is read in its own boundary so the rest of the page streams without waiting. */}
      <Suspense fallback={<div className="h-10 w-24" />}>
        <HeaderActions />
      </Suspense>
    </header>
  );
}

async function HeaderActions() {
  const user = await currentUser();
  if (!user) {
    return (
      <a href="/auth/login" className={buttonVariants({ variant: "outline" })}>
        Sign in
      </a>
    );
  }
  return (
    <nav className="flex items-center gap-1">
      <Link href="/dashboard" className={buttonVariants({ variant: "ghost" })}>
        Dashboard
      </Link>
      <form action="/auth/logout" method="post" className="flex items-center gap-1">
        <Button type="submit" variant="ghost">
          Sign out
        </Button>
        <Avatar className="ml-1.5 max-[22.5rem]:hidden" title={`Signed in as ${user.login}`}>
          <AvatarImage src={user.avatarUrl} alt={`Signed in as ${user.login}`} />
          <AvatarFallback>{user.login.slice(0, 2).toUpperCase()}</AvatarFallback>
        </Avatar>
      </form>
    </nav>
  );
}
