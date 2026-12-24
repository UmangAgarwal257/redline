import Link from "next/link";
import { Suspense } from "react";

import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { getAccounts } from "@/lib/dal";
import { installUrl } from "@/lib/env";

export const metadata = { title: "Your accounts · Redline" };

/** The heading renders right away; the accounts, which need the session and GitHub, stream in. */
export default function Dashboard() {
  return (
    <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-10 md:px-6">
      <div className="space-y-1">
        <h1 className="text-3xl font-semibold tracking-tight">Your accounts</h1>
        <p className="text-sm text-muted-foreground">Accounts and organizations where Redline is installed and you have access.</p>
      </div>
      <Suspense fallback={<AccountsSkeleton />}>
        <Accounts />
      </Suspense>
    </main>
  );
}

async function Accounts() {
  const accounts = await getAccounts();
  const install = installUrl();
  return (
    <>
      {install && accounts.length > 0 && (
        <a href={install} className={buttonVariants({ variant: "outline", className: "mt-6" })}>
          Add another account
        </a>
      )}

      {accounts.length === 0 ? (
        <div className="mt-10 rounded-lg border border-dashed p-10 text-center">
          <h2 className="text-base font-medium">Redline isn&apos;t installed anywhere you can access yet</h2>
          <p className="mx-auto mt-2 max-w-md text-sm text-muted-foreground">
            Install it on your account or an organization, choose the repositories it should review, and they&apos;ll show
            up here.
          </p>
          {install && (
            <a href={install} className={buttonVariants({ className: "mt-6" })}>
              Install on GitHub
            </a>
          )}
        </div>
      ) : (
        <ul className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {accounts.map((a) => (
            <li key={a.id}>
              <Link
                href={`/dashboard/${a.id}`}
                className="flex h-full flex-col gap-4 rounded-lg border bg-card p-5 transition-colors hover:border-foreground/20 focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
              >
                <div className="flex items-center gap-3">
                  <Avatar>
                    <AvatarImage src={a.account.avatar_url} alt="" />
                    <AvatarFallback>{a.account.login.slice(0, 2).toUpperCase()}</AvatarFallback>
                  </Avatar>
                  <div className="min-w-0">
                    <p className="truncate font-medium">{a.account.login}</p>
                    <p className="text-xs text-muted-foreground">
                      {a.account.type === "Organization" ? "Organization" : "Personal account"} ·{" "}
                      {a.repository_selection === "all" ? "all repositories" : "selected repositories"}
                    </p>
                  </div>
                </div>
                {a.hasOwnKey ? (
                  <Badge variant="secondary" className="w-fit font-mono">
                    {a.model}
                  </Badge>
                ) : (
                  <Badge variant="outline" className="w-fit">
                    No AI key added
                  </Badge>
                )}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function AccountsSkeleton() {
  return (
    <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-3" aria-busy="true" aria-label="Loading accounts">
      {[0, 1, 2].map((i) => (
        <Skeleton key={i} className="h-32 rounded-lg" />
      ))}
    </div>
  );
}
