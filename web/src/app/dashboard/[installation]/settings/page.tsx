import { notFound } from "next/navigation";
import { Suspense } from "react";

import { BackLink, PageHeader } from "@/components/page-header";
import { SpendMeter } from "@/components/spend-meter";
import { Skeleton } from "@/components/ui/skeleton";
import { getAccount, getModelChoices, getSpendingLimit } from "@/lib/dal";
import { usd } from "@/lib/format";
import { RECOMMENDED } from "@/lib/providers";

import { KeyForm, RemoveKey } from "./key-form";
import { LimitForm } from "./limit-form";
import { ModelPicker } from "./model-picker";

export const metadata = { title: "Settings" };

/** The heading renders right away; everything that needs the session streams in below it. */
export default function SettingsPage({ params }: PageProps<"/dashboard/[installation]/settings">) {
  return (
    <main className="wrap flex-1 pb-20">
      <PageHeader
        title="Settings"
        back={
          <Suspense fallback={<Skeleton className="h-5 w-28 bg-foreground/10" />}>
            <AccountLink params={params} />
          </Suspense>
        }
      />
      <div className="sheet">
        <Suspense fallback={<SettingsSkeleton />}>
          <Settings params={params} />
        </Suspense>
      </div>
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

async function AccountLink({ params }: { params: Params }) {
  const { id, account } = await accountFrom(params);
  return <BackLink href={`/dashboard/${id}`}>{account.account.login}</BackLink>;
}

async function Settings({ params }: { params: Params }) {
  const { id, account } = await accountFrom(params);
  const login = account.account.login;
  if (!account.canManage) {
    const organization = account.account.type === "Organization";
    return (
      <Setting id="who" title={organization ? "Redline works on personal accounts" : `Only ${login} can change these`}>
        <p className="text-muted-foreground">
          {organization
            ? `${login} is an organization, and Redline can't tell who runs it. Install Redline on your own account instead.`
            : "You can see the reviews on this account, and which model they run on."}
        </p>
      </Setting>
    );
  }
  const [provider, ...rest] = (account.model ?? `${RECOMMENDED.provider}/${RECOMMENDED.model}`).split("/");
  const limit = await getSpendingLimit(id);
  return (
    <>
      {account.hasOwnKey && (
        <Setting id="model" title="Model" note={<p>Switch any time with the key you already added. The next review uses the model you pick.</p>}>
          <Suspense fallback={<PickerSkeleton />}>
            <Models installationId={id} />
          </Suspense>
        </Setting>
      )}
      {limit?.amounts && (
        <Setting
          id="limit"
          title="Monthly spending limit"
          note={
            <>
              {limit.amounts.limitUsd === null ? (
                <p>
                  <span className="text-foreground tabular-nums">{usd(limit.amounts.spentUsd)}</span> spent so far this month.
                </p>
              ) : (
                <div className="space-y-3 pb-1">
                  <p>
                    <span className="text-foreground tabular-nums">
                      {usd(limit.amounts.spentUsd)} of {usd(limit.amounts.limitUsd)}
                    </span>{" "}
                    spent this month
                  </p>
                  <SpendMeter spentUsd={limit.amounts.spentUsd} limitUsd={limit.amounts.limitUsd} />
                </div>
              )}
              <p id="limit-hint">
                Redline stops once it has spent this much on your key, and starts again on {limit.startsOver}. Leave it empty for
                no limit.
              </p>
              <p>
                With a limit set, Redline won&apos;t run a model whose price it doesn&apos;t know, because it couldn&apos;t count
                the cost.
              </p>
            </>
          }
        >
          {limit.paused && (
            <p className="mb-5 font-semibold text-pen">
              Paused: this month&apos;s limit is reached. Redline starts again on {limit.startsOver}, or when you raise the limit.
            </p>
          )}
          <LimitForm installationId={id} limitUsd={limit.amounts.limitUsd} hintId="limit-hint" />
        </Setting>
      )}
      <Setting
        id="key"
        title={account.hasOwnKey ? "Provider and key" : "Add an AI key"}
        note={
          <>
            {account.hasOwnKey && <p>Only needed for a new key or a different provider.</p>}
            <p>
              Redline checks the key with your provider, stores it encrypted, and never shows it again. Reviews are billed to this
              key, and your code is sent only to this provider.
            </p>
          </>
        }
      >
        <KeyForm installationId={id} provider={provider} model={rest.join("/")} hasOwnKey={account.hasOwnKey} />
      </Setting>
      {account.hasOwnKey && (
        <Setting
          id="remove"
          title="Remove the key"
          note={<p>Redline stops reviewing {login}&apos;s pull requests until a new key is added.</p>}
        >
          <RemoveKey installationId={id} />
        </Setting>
      )}
    </>
  );
}

/** One setting: its heading and form, with the explanation in the margin (above the form on small screens). */
function Setting({ id, title, note, children }: { id: string; title: string; note?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section aria-labelledby={id} className="sheet-row border-t py-9 first:border-t-0 md:py-11 lg:grid-rows-[auto_1fr]">
      <h2 id={id} className="px-4 text-2xl font-extrabold tracking-[-0.03em] md:px-10">
        {title}
      </h2>
      {note && (
        <div className="mt-3 max-w-xl space-y-3 px-4 text-[0.9375rem] leading-6 text-muted-foreground md:px-10 lg:col-start-2 lg:row-span-2 lg:row-start-1 lg:mt-1 lg:px-7">
          {note}
        </div>
      )}
      <div className="mt-6 px-4 md:px-10 lg:col-start-1">
        <div className="max-w-xl">{children}</div>
      </div>
    </section>
  );
}

async function Models({ installationId }: { installationId: number }) {
  const choices = await getModelChoices(installationId);
  if (!choices) return null;
  if (!choices.ok) {
    return (
      <p role="alert" className="font-semibold text-pen">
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

/** As tall as the list usually is, so what's below it doesn't jump when the models arrive. */
function PickerSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading models">
      {["h-[4.625rem]", "h-[4.625rem]", "h-[4.625rem]", "h-6"].map((height, i) => (
        <div key={i} className="border-t py-4 last-of-type:border-b">
          <Skeleton className={height} />
        </div>
      ))}
      <span className="mt-5 block h-10" />
    </div>
  );
}

function SettingsSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading" className="px-4 py-9 md:px-10 md:py-11">
      <Skeleton className="mb-6 h-8 w-32" />
      <div className="max-w-xl">
        <PickerSkeleton />
      </div>
    </div>
  );
}
