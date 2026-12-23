import Link from "next/link";
import { Suspense } from "react";

import { Logo } from "@/components/logo";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { Button, buttonVariants } from "@/components/ui/button";
import { currentUser } from "@/lib/dal";
import { installUrl } from "@/lib/env";

export function SiteHeader() {
  return (
    <header className="border-b">
      <div className="mx-auto flex h-14 w-full max-w-6xl items-center justify-between gap-4 px-4 md:px-6">
        <Logo />
        {/* The session is read in its own boundary so the rest of the page streams without waiting. */}
        <Suspense fallback={<div className="h-8 w-40" />}>
          <HeaderActions />
        </Suspense>
      </div>
    </header>
  );
}

async function HeaderActions() {
  const user = await currentUser();
  if (!user) {
    const install = installUrl();
    return (
      <nav className="flex items-center gap-2">
        <a href="/auth/login" className={buttonVariants({ variant: "ghost" })}>
          Sign in
        </a>
        {install && (
          <a href={install} className={buttonVariants()}>
            Install<span className="hidden sm:inline">&nbsp;on GitHub</span>
          </a>
        )}
      </nav>
    );
  }
  return (
    <nav className="flex items-center gap-1">
      <Link href="/dashboard" className={buttonVariants({ variant: "ghost" })}>
        Dashboard
      </Link>
      <form action="/auth/logout" method="post" className="flex items-center gap-2">
        <Avatar size="sm" className="ml-2">
          <AvatarImage src={user.avatarUrl} alt="" />
          <AvatarFallback>{user.login.slice(0, 2).toUpperCase()}</AvatarFallback>
        </Avatar>
        <span className="hidden text-sm sm:inline">{user.login}</span>
        <Button type="submit" variant="ghost">
          Sign out
        </Button>
      </form>
    </nav>
  );
}
