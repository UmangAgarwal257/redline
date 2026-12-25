import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { buttonVariants } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { getAccount, getActivity, getSpendingLimit } from "@/lib/dal";
import { plural, timeAgo, usd } from "@/lib/format";

/** The page outline renders right away; the account's data streams in below it. */
export default function AccountPage({ params }: PageProps<"/dashboard/[installation]">) {
  return (
    <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-10 md:px-6">
      <Link href="/dashboard" className="text-sm text-muted-foreground underline-offset-4 hover:text-foreground hover:underline">
        Your accounts
      </Link>
      <Suspense fallback={<OverviewSkeleton />}>
        <Overview params={params} />
      </Suspense>
    </main>
  );
}

async function Overview({ params }: { params: PageProps<"/dashboard/[installation]">["params"] }) {
  const id = Number((await params).installation);
  if (!Number.isSafeInteger(id)) notFound();
  const account = await getAccount(id);
  if (!account) notFound();
  const [activity, limit] = await Promise.all([getActivity(id), getSpendingLimit(id)]);
  const login = account.account.login;

  return (
    <>
      <h1 className="mt-2 text-3xl font-semibold tracking-tight">{login}</h1>

      <section aria-labelledby="key" className="mt-8 flex flex-wrap items-center justify-between gap-4 rounded-lg border bg-card p-5">
        <div className="space-y-1">
          <h2 id="key" className="text-base font-medium">
            AI model
          </h2>
          {account.hasOwnKey ? (
            <p className="text-sm text-muted-foreground">
              Reviews run on <span className="font-mono text-foreground">{account.model}</span> with {login}&apos;s own key.
            </p>
          ) : (
            <p className="text-sm text-muted-foreground">No key added yet. Add one so Redline can review pull requests here.</p>
          )}
          {limit?.paused ? (
            <p className="text-sm text-destructive">
              Paused: this month&apos;s spending limit is reached. Redline starts again on {limit.startsOver}
              {account.canManage && ", or when you raise the limit"}.
            </p>
          ) : (
            limit?.amounts?.limitUsd != null && (
              <p className="text-sm text-muted-foreground">
                {usd(limit.amounts.spentUsd)} of your {usd(limit.amounts.limitUsd)} limit spent this month.
              </p>
            )
          )}
        </div>
        {account.canManage ? (
          <Link href={`/dashboard/${id}/settings`} className={buttonVariants({ variant: account.hasOwnKey ? "outline" : "default" })}>
            {account.hasOwnKey ? "Model, key and limit" : "Add a key"}
          </Link>
        ) : (
          <p className="max-w-xs text-xs text-muted-foreground">
            {account.account.type === "Organization" ? `An admin of ${login}` : login} can change the key.
          </p>
        )}
      </section>

      {!activity ? (
        <div className="mt-8 rounded-lg border border-dashed p-10 text-center">
          <h2 className="text-base font-medium">No repositories you can see</h2>
          <p className="mx-auto mt-2 max-w-md text-sm text-muted-foreground">
            Redline is installed on {login}, but on none of the repositories you have access to.
          </p>
        </div>
      ) : (
        <>
          <section aria-labelledby="summary" className="mt-8">
            <h2 id="summary" className="sr-only">
              Last 30 days
            </h2>
            <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <Stat label="Reviews, last 30 days" value={activity.last30Days.reviews.toLocaleString("en")} />
              <Stat label="Comments posted, last 30 days" value={activity.last30Days.comments.toLocaleString("en")} />
              <Stat
                label="Thumbs up / down on comments"
                value={`${activity.feedback.thumbsUp} / ${activity.feedback.thumbsDown}`}
                note={activity.feedback.comments ? "counted when a pull request closes" : "none yet; counted when a pull request closes"}
              />
              <Stat
                label="Suggested fixes committed"
                value={
                  activity.feedback.suggestions
                    ? `${Math.round((activity.feedback.applied / activity.feedback.suggestions) * 100)}%`
                    : "–"
                }
                note={
                  activity.feedback.suggestions
                    ? `${activity.feedback.applied} of ${plural(activity.feedback.suggestions, "fix")}`
                    : "none on closed pull requests yet"
                }
              />
            </dl>
          </section>

          <section aria-labelledby="recent" className="mt-10">
            <div className="flex items-baseline justify-between gap-4">
              <h2 id="recent" className="text-xl font-semibold">
                Recent reviews
              </h2>
              <p className="text-xs text-muted-foreground">{usd(activity.last30Days.costUsd)} spent on AI in the last 30 days</p>
            </div>
            {activity.recent.length === 0 ? (
              <div className="mt-4 rounded-lg border border-dashed p-10 text-center">
                <p className="text-sm font-medium">No reviews yet</p>
                <p className="mx-auto mt-2 max-w-md text-sm text-muted-foreground">
                  Open a pull request on one of {plural(account.repos.length, "repository")} Redline can review, and it shows
                  up here within a minute.
                </p>
              </div>
            ) : (
              <div className="mt-4 overflow-hidden rounded-lg border">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Pull request</TableHead>
                      <TableHead className="text-right">Comments</TableHead>
                      <TableHead className="hidden md:table-cell">Model</TableHead>
                      <TableHead className="hidden text-right sm:table-cell">Cost</TableHead>
                      <TableHead className="text-right">When</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {activity.recent.map((r) => (
                      <TableRow key={r.id}>
                        <TableCell>
                          <a
                            href={`https://github.com/${r.repo}/pull/${r.prNumber}`}
                            className="font-medium underline-offset-4 hover:underline"
                          >
                            {r.repo} #{r.prNumber}
                          </a>
                        </TableCell>
                        <TableCell className="text-right font-mono tabular-nums">{r.comments}</TableCell>
                        <TableCell className="hidden font-mono text-xs text-muted-foreground md:table-cell">{r.model}</TableCell>
                        <TableCell className="hidden text-right font-mono tabular-nums sm:table-cell">{usd(r.costUsd)}</TableCell>
                        <TableCell className="text-right text-muted-foreground">
                          <time dateTime={r.createdAt.toISOString()}>{timeAgo(r.createdAt)}</time>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            )}
          </section>
        </>
      )}
    </>
  );
}

function Stat({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="rounded-lg border bg-card p-5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="mt-2 text-2xl font-semibold tracking-tight tabular-nums">{value}</dd>
      {note && <dd className="mt-1 text-xs text-muted-foreground">{note}</dd>}
    </div>
  );
}

function OverviewSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading">
      <Skeleton className="mt-3 h-9 w-48" />
      <Skeleton className="mt-8 h-24 rounded-lg" />
      <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-28 rounded-lg" />
        ))}
      </div>
      <Skeleton className="mt-10 h-64 rounded-lg" />
    </div>
  );
}
