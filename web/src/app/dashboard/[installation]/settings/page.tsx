import Link from "next/link";
import { notFound } from "next/navigation";

import { getAccount } from "@/lib/dal";
import { RECOMMENDED } from "@/lib/providers";

import { KeyForm } from "./key-form";

export const metadata = { title: "AI key · Redline" };

export default async function SettingsPage({ params }: PageProps<"/dashboard/[installation]/settings">) {
  const id = Number((await params).installation);
  if (!Number.isSafeInteger(id)) notFound();
  const account = await getAccount(id);
  if (!account) notFound();
  const login = account.account.login;
  const [provider, ...rest] = (account.model ?? `${RECOMMENDED.provider}/${RECOMMENDED.model}`).split("/");

  return (
    <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-10 md:px-6">
      <Link href={`/dashboard/${id}`} className="text-sm text-muted-foreground underline-offset-4 hover:text-foreground hover:underline">
        {login}
      </Link>
      <h1 className="mt-2 text-3xl font-semibold tracking-tight">AI key</h1>
      <p className="mt-2 max-w-prose text-sm text-muted-foreground">
        Redline reviews {login}&apos;s pull requests with this model and key, so reviews are billed to {login}&apos;s own
        provider account. Your code is sent only to this provider.
      </p>
      <div className="mt-8">
        {account.canManage ? (
          <KeyForm installationId={id} login={login} provider={provider} model={rest.join("/")} hasOwnKey={account.hasOwnKey} />
        ) : (
          <div className="max-w-xl rounded-lg border border-dashed p-6">
            <h2 className="text-base font-medium">Only {account.account.type === "Organization" ? `an admin of ${login}` : login} can change this</h2>
            <p className="mt-2 text-sm text-muted-foreground">
              You can see {login}&apos;s reviews, but not its AI key. Ask{" "}
              {account.account.type === "Organization" ? "an organization admin" : login} to add or change it.
            </p>
          </div>
        )}
      </div>
    </main>
  );
}
