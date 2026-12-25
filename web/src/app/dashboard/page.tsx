import { PlusIcon } from "lucide-react";
import Link from "next/link";
import { Suspense } from "react";

import { PageHeader } from "@/components/page-header";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { buttonVariants } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { getAccounts } from "@/lib/dal";
import { installUrl } from "@/lib/env";

export const metadata = { title: "Your accounts" };

/** The heading renders right away; the accounts, which need the session and GitHub, stream in. */
export default function Dashboard() {
  return (
    <main className="wrap flex-1 pb-20">
      <PageHeader title="Your accounts" />
      <div className="sheet">
        <Suspense fallback={<AccountsSkeleton />}>
          <Accounts />
        </Suspense>
      </div>
    </main>
  );
}

async function Accounts() {
  const accounts = await getAccounts();
  const install = installUrl();

  if (accounts.length === 0) {
    return (
      <div className="sheet-row py-10 md:py-14">
        <div className="px-4 md:px-10">
          <h2 className="text-2xl font-extrabold tracking-[-0.03em]">Redline isn&apos;t on your account yet</h2>
          <p className="mt-3 max-w-[52ch] text-muted-foreground">
            Install it on your GitHub account and pick the repositories it should review. Then come back here to add your AI key.
          </p>
          {install && (
            <a href={install} className={buttonVariants({ size: "lg", className: "mt-7" })}>
              Install on GitHub
            </a>
          )}
        </div>
      </div>
    );
  }

  return (
    <ul>
      {accounts.map((a) => (
        <li key={a.id} className="border-b">
          <Link href={`/dashboard/${a.id}`} className="group sheet-row items-center py-5 -outline-offset-4 hover:bg-muted/60">
            <span className="flex items-center gap-4 px-4 md:px-10">
              <Avatar size="lg">
                <AvatarImage src={a.account.avatar_url} alt="" />
                <AvatarFallback>{a.account.login.slice(0, 2).toUpperCase()}</AvatarFallback>
              </Avatar>
              <span className="min-w-0">
                <span className="block text-xl leading-7 font-bold tracking-[-0.02em] wrap-anywhere decoration-2 underline-offset-4 group-hover:underline">
                  {a.account.login}
                </span>
                <span className="block text-muted-foreground">
                  {a.repository_selection === "all" ? "All repositories" : "Selected repositories"}
                </span>
              </span>
            </span>
            <span className="mt-1 pr-4 pl-18 md:pr-10 md:pl-24 lg:mt-0 lg:px-7">
              {a.hasOwnKey ? (
                <span className="font-mono text-[0.9375rem] wrap-anywhere">{a.model?.split("/").slice(1).join("/")}</span>
              ) : (
                <span className="font-semibold text-pen">No AI key yet</span>
              )}
            </span>
          </Link>
        </li>
      ))}
      {install && (
        <li className="px-4 py-5 md:px-10">
          <a
            href={install}
            className="inline-flex min-h-10 items-center gap-4 rounded-sm font-semibold decoration-2 underline-offset-4 hover:underline"
          >
            <span className="grid size-10 place-items-center rounded-full border-[1.5px] border-dashed border-input">
              <PlusIcon aria-hidden className="size-4.5" />
            </span>
            Install on another account
          </a>
        </li>
      )}
    </ul>
  );
}

function AccountsSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading accounts">
      {[0, 1].map((i) => (
        <div key={i} className="flex h-[5.75rem] items-center gap-4 border-b px-4 md:px-10">
          <Skeleton className="size-10 rounded-full" />
          <div className="space-y-2">
            <Skeleton className="h-5 w-32" />
            <Skeleton className="h-4 w-44" />
          </div>
        </div>
      ))}
    </div>
  );
}
