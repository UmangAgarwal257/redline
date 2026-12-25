import { ThumbsDownIcon, ThumbsUpIcon } from "lucide-react";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { BackLink, PageHeader } from "@/components/page-header";
import { PenLine, Tally } from "@/components/pen";
import { SpendMeter } from "@/components/spend-meter";
import { buttonVariants } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { getAccount, getActivity, getSpendingLimit, type ActivityRow } from "@/lib/dal";
import { installUrl } from "@/lib/env";
import { plural, timeAgo, usd } from "@/lib/format";
import { providerById } from "@/lib/providers";

export const metadata = { title: "Reviews" };

const back = <BackLink href="/dashboard">Your accounts</BackLink>;

/** The page outline renders right away; the account's data streams into it. */
export default function AccountPage({ params }: PageProps<"/dashboard/[installation]">) {
  return (
    <main className="wrap flex-1 pb-20">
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
  const settings = `/dashboard/${id}/settings`;
  const install = installUrl();
  const reviewed = activity !== null && activity.recent.length > 0;

  // Redline can't tell who runs an organization, so nobody could add a key here.
  if (account.account.type === "Organization" && !account.hasOwnKey && !account.canManage) {
    return (
      <PageHeader back={back} title={login}>
        <p>Redline works on personal accounts, not organizations.</p>
        {install && (
          <a href={install} className={buttonVariants({ size: "lg", className: "mt-7" })}>
            Install on your own account
          </a>
        )}
      </PageHeader>
    );
  }

  return (
    <>
      <PageHeader
        back={back}
        title={login}
        action={
          account.canManage && (
            <Link
              href={limit?.paused ? `${settings}#limit` : settings}
              className={buttonVariants({ size: "lg", variant: account.hasOwnKey && !limit?.paused ? "outline" : "default" })}
            >
              {!account.hasOwnKey ? "Add an AI key" : limit?.paused ? "Raise the limit" : "Settings"}
            </Link>
          )
        }
      >
        <Status account={account} limit={limit} last30Days={activity?.last30Days} />
      </PageHeader>

      <div className="sheet">
        <div className="sheet-row">
          {(account.hasOwnKey || reviewed) && (
            <Notes account={account} limit={limit} activity={reviewed ? activity : null} settings={settings} />
          )}

          <section aria-labelledby="recent" className="px-4 py-8 md:px-10 lg:col-start-1 lg:row-start-1 lg:py-10">
            <h2 id="recent" className="text-2xl font-extrabold tracking-[-0.03em]">
              Recent reviews
            </h2>
            {!activity ? (
              <Empty>Redline is installed on {login}, but not on any repository you can see.</Empty>
            ) : !reviewed ? (
              <Empty>
                None yet. {account.hasOwnKey ? "Open" : "Once there's an AI key, open"} a pull request in{" "}
                {account.repos.length === 1 ? account.repos[0] : `one of the ${account.repos.length} repositories Redline can review`}
                , and it shows up here within a minute or two.
              </Empty>
            ) : (
              <ol className="mt-6">
                {activity.recent.map((r) => (
                  <Review key={r.id} review={r} login={login} current={account.model} />
                ))}
              </ol>
            )}
          </section>
        </div>
      </div>
    </>
  );
}

type Account = NonNullable<Awaited<ReturnType<typeof getAccount>>>;
type Limit = Awaited<ReturnType<typeof getSpendingLimit>>;
type StatusProps = { account: Account; limit: Limit; last30Days?: { reviews: number; comments: number } };

/** Whether Redline is working here, in a sentence. */
function Status({ account, limit, last30Days }: StatusProps) {
  if (!account.hasOwnKey) {
    return (
      <p>
        Redline needs an AI key before it can review pull requests here.
        {!account.canManage && ` Only ${account.account.login} can add one.`}
      </p>
    );
  }
  if (limit?.paused) {
    return (
      <p>
        <span className="relative font-bold">
          Paused
          <PenLine className="absolute -bottom-1.5 -left-0.5 h-2 w-[calc(100%+0.25rem)]" />
        </span>
        : this month&apos;s spending limit is reached. Redline starts again on {limit.startsOver}.
      </p>
    );
  }
  if (!last30Days) return null;
  if (last30Days.reviews === 0) return <p>No reviews in the last 30 days.</p>;
  return (
    <p>
      {plural(last30Days.reviews, "review")} and {last30Days.comments ? plural(last30Days.comments, "comment") : "no comments"} in the
      last 30 days.
    </p>
  );
}

type NotesProps = {
  account: Account;
  limit: Limit;
  /** Null until there's a review. */
  activity: Awaited<ReturnType<typeof getActivity>>;
  settings: string;
};

/** The sheet's margin: the model, what it has cost, and what people made of the comments. */
function Notes({ account, limit, activity, settings }: NotesProps) {
  return (
    <div className="grid gap-x-10 gap-y-8 border-b px-4 py-8 text-[0.9375rem] leading-6 sm:grid-cols-2 md:px-10 lg:col-start-2 lg:row-start-1 lg:grid-cols-1 lg:content-start lg:gap-y-10 lg:border-b-0 lg:px-7 lg:py-10">
      {account.hasOwnKey && account.model && (
        <Note title="Model">
          <p className="font-mono wrap-anywhere text-foreground">{modelName(account.model)}</p>
          <p>
            {providerById(account.model.split("/")[0])?.label}, with {account.canManage ? "your" : `${account.account.login}'s`} own key
          </p>
        </Note>
      )}

      {limit?.amounts ? (
        <Note title="Spent this month">
          {limit.amounts.limitUsd === null ? (
            <>
              <p className="text-foreground tabular-nums">{usd(limit.amounts.spentUsd)}</p>
              <p>
                No limit set.{" "}
                <Link href={`${settings}#limit`} className="text-foreground underline decoration-1 underline-offset-4 hover:decoration-2">
                  Set one
                </Link>
              </p>
            </>
          ) : (
            <>
              <p className="mb-3 text-foreground tabular-nums">
                {usd(limit.amounts.spentUsd)} of {usd(limit.amounts.limitUsd)}
              </p>
              <SpendMeter spentUsd={limit.amounts.spentUsd} limitUsd={limit.amounts.limitUsd} />
              <p className="mt-3">
                Redline stops at the red line. The count starts over on {limit.startsOver}.
              </p>
            </>
          )}
        </Note>
      ) : (
        activity && (
          <Note title="Spent in the last 30 days">
            <p className="text-foreground tabular-nums">{usd(activity.last30Days.costUsd)}</p>
          </Note>
        )
      )}

      {activity && (
        <Note title="Feedback on closed pull requests">
          {activity.feedback.comments ? (
            <>
              <p className="flex items-center gap-1.5 text-foreground tabular-nums">
                <ThumbsUpIcon role="img" aria-label="Thumbs up:" className="size-4" /> {activity.feedback.thumbsUp}
                <ThumbsDownIcon role="img" aria-label="Thumbs down:" className="ml-3 size-4" /> {activity.feedback.thumbsDown}
              </p>
              {activity.feedback.suggestions > 0 && (
                <p>
                  {activity.feedback.applied} of {plural(activity.feedback.suggestions, "suggested fix", "suggested fixes")} committed
                </p>
              )}
            </>
          ) : (
            <p>None yet. Redline counts the reactions and committed fixes when a pull request closes.</p>
          )}
        </Note>
      )}
    </div>
  );
}

function Note({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <h2 className="mb-1 font-bold">{title}</h2>
      <div className="text-muted-foreground">{children}</div>
    </section>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return <p className="mt-3 max-w-[56ch] text-muted-foreground">{children}</p>;
}

/** One review. Each value says what it is, so the list needs no column headings. */
function Review({ review: r, login, current }: { review: ActivityRow; login: string; current: string | null }) {
  const repo = r.repo.startsWith(`${login}/`) ? r.repo.slice(login.length + 1) : r.repo;
  return (
    <li className="relative grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-5 gap-y-1 border-t py-3.5 last:border-b sm:grid-cols-[minmax(0,1fr)_9rem_3.5rem_8.25rem]">
      <div>
        <a
          href={`https://github.com/${r.repo}/pull/${r.prNumber}`}
          className="font-semibold wrap-anywhere underline-offset-4 after:absolute after:-inset-x-2 after:inset-y-0 hover:underline focus-visible:outline-none focus-visible:after:rounded-sm focus-visible:after:outline-[2.5px] focus-visible:after:outline-ring"
        >
          {repo} #{r.prNumber}
        </a>
        {r.model !== current && <span className="block font-mono text-sm wrap-anywhere text-muted-foreground">{modelName(r.model)}</span>}
      </div>
      <div className="flex items-center gap-2 max-sm:order-3">
        {r.comments > 0 ? (
          <>
            {plural(r.comments, "comment")}
            <Tally size="sm" total={r.comments} marked={r.comments} />
          </>
        ) : (
          <span className="text-muted-foreground">Nothing found</span>
        )}
      </div>
      <div className="text-right text-muted-foreground tabular-nums max-sm:order-4">{usd(r.costUsd)}</div>
      <time dateTime={r.createdAt.toISOString()} className="text-right whitespace-nowrap text-muted-foreground max-sm:order-2">
        {timeAgo(r.createdAt)}
      </time>
    </li>
  );
}

/** "anthropic/claude-sonnet-5-6" as the provider lists it: "claude-sonnet-5-6". */
function modelName(model: string): string {
  return model.split("/").slice(1).join("/");
}

function OverviewSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading">
      <PageHeader back={back} title={<Skeleton className="h-[1.02em] w-56 bg-foreground/10" />}>
        <Skeleton className="h-7 w-80 max-w-full bg-foreground/10" />
      </PageHeader>
      <div className="sheet px-4 py-8 md:px-10 lg:py-10">
        <Skeleton className="h-8 w-48" />
        <div className="mt-6 space-y-5 lg:mr-(--margin-w)">
          {[0, 1, 2, 3, 4].map((i) => (
            <Skeleton key={i} className="h-7" />
          ))}
        </div>
      </div>
    </div>
  );
}
