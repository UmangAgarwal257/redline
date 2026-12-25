import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { Skeleton } from "@/components/ui/skeleton";
import { getAccount, getModelChoices, getSpendingLimit } from "@/lib/dal";
import { usd } from "@/lib/format";
import { RECOMMENDED } from "@/lib/providers";

import { KeyForm } from "./key-form";
import { LimitForm } from "./limit-form";
import { ModelPicker } from "./model-picker";

export const metadata = { title: "AI model and key · Redline" };

/** The heading renders right away; everything that needs the session streams in below it. */
export default function SettingsPage({ params }: PageProps<"/dashboard/[installation]/settings">) {
  return (
    <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-10 md:px-6">
      <Suspense fallback={<Skeleton className="h-5 w-32" />}>
        <BackLink params={params} />
      </Suspense>
      <h1 className="mt-2 text-3xl font-semibold tracking-tight">AI model and key</h1>
      <p className="mt-2 max-w-prose text-sm text-muted-foreground">
        Reviews for this account run on this model and are billed to the account&apos;s own provider key. Your code is sent only
        to this provider.
      </p>
      <Suspense fallback={<SettingsSkeleton />}>
        <Settings params={params} />
      </Suspense>
    </main>
  );
}

type Params = PageProps<"/dashboard/[installation]/settings">["params"];

async function accountFrom(params: Params) {
  const id = Number((await params).installation);
  if (!Number.isSafeInteger(id)) notFound();
  const account = await getAccount(id);
  if (!account) notFound();
  return { id, account };
}

async function BackLink({ params }: { params: Params }) {
  const { id, account } = await accountFrom(params);
  return (
    <Link href={`/dashboard/${id}`} className="text-sm text-muted-foreground underline-offset-4 hover:text-foreground hover:underline">
      {account.account.login}
    </Link>
  );
}

async function Settings({ params }: { params: Params }) {
  const { id, account } = await accountFrom(params);
  const login = account.account.login;
  if (!account.canManage) {
    const who = account.account.type === "Organization" ? `an admin of ${login}` : login;
    return (
      <div className="mt-8 max-w-xl rounded-lg border border-dashed p-6">
        <h2 className="text-base font-medium">Only {who} can change this</h2>
        <p className="mt-2 text-sm text-muted-foreground">You can see {login}&apos;s reviews, but not its model or key. Ask {who}.</p>
      </div>
    );
  }
  const [provider, ...rest] = (account.model ?? `${RECOMMENDED.provider}/${RECOMMENDED.model}`).split("/");
  const limit = await getSpendingLimit(id);
  return (
    <div className="mt-8 space-y-12">
      {account.hasOwnKey && (
        <section aria-labelledby="model" className="space-y-4">
          <div className="space-y-1">
            <h2 id="model" className="text-xl font-semibold">
              Model
            </h2>
            <p className="text-sm text-muted-foreground">Switch models any time with the key you already added.</p>
          </div>
          <Suspense fallback={<PickerSkeleton />}>
            <Models installationId={id} />
          </Suspense>
        </section>
      )}
      {limit?.amounts && (
        <section aria-labelledby="limit" className="space-y-4">
          <div className="space-y-1">
            <h2 id="limit" className="text-xl font-semibold">
              Monthly spending limit
            </h2>
            <p className="text-sm text-muted-foreground">
              Redline stops for the rest of the month once it has spent this much on your key. It has spent{" "}
              {usd(limit.amounts.spentUsd)} so far this month.
            </p>
            {limit.paused && (
              <p className="text-sm text-destructive">
                Paused: this month&apos;s limit is reached. Redline starts again on {limit.startsOver}, or when you raise the limit.
              </p>
            )}
          </div>
          <LimitForm installationId={id} limitUsd={limit.amounts.limitUsd} startsOver={limit.startsOver} />
        </section>
      )}
      <section aria-labelledby="key" className="space-y-4">
        <div className="space-y-1">
          <h2 id="key" className="text-xl font-semibold">
            {account.hasOwnKey ? "Change provider or key" : "Add a key"}
          </h2>
          {account.hasOwnKey && (
            <p className="text-sm text-muted-foreground">Only needed for a new key or a different provider.</p>
          )}
        </div>
        <KeyForm installationId={id} login={login} provider={provider} model={rest.join("/")} hasOwnKey={account.hasOwnKey} />
      </section>
    </div>
  );
}

async function Models({ installationId }: { installationId: number }) {
  const choices = await getModelChoices(installationId);
  if (!choices) return null;
  if (!choices.ok) {
    return (
      <p role="alert" className="max-w-xl rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">
        Couldn&apos;t load your models: {choices.message} If the key was revoked, add a new one below.
      </p>
    );
  }
  return (
    <ModelPicker
      key={`${choices.provider}/${choices.current}` /* a new key or model starts the picker fresh */}
      installationId={installationId}
      current={choices.current}
      suggested={choices.suggested}
      others={choices.others}
    />
  );
}

function PickerSkeleton() {
  return (
    <div className="max-w-xl space-y-2" aria-busy="true" aria-label="Loading models">
      {[0, 1, 2].map((i) => (
        <Skeleton key={i} className="h-16 rounded-lg" />
      ))}
    </div>
  );
}

function SettingsSkeleton() {
  return (
    <div className="mt-8 max-w-xl space-y-4" aria-busy="true" aria-label="Loading">
      <Skeleton className="h-7 w-32" />
      <PickerSkeleton />
    </div>
  );
}
