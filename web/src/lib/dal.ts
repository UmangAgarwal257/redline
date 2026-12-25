import "server-only";

import { and, desc, eq, gte, inArray, sql } from "drizzle-orm";
import { redirect } from "next/navigation";
import { cache } from "react";

import { db } from "./db";
import { canManage, GitHubError, listAccessibleRepos, listInstallations, type Installation } from "./github";
import { listModels } from "./key-check";
import { nextMonth } from "./limit";
import { MODEL_NOTES, providerById } from "./providers";
import { commentFeedback, installations, jobs, modelUsage, reviews } from "./schema";
import { decryptKey } from "./secrets";
import { readSession, type Session } from "./session";

/**
 * Every read and write goes through here, and every function checks the session first.
 * Authorization comes from GitHub: a person sees an account only if GitHub lists that
 * installation for them, and sees only the repositories GitHub says they can access.
 */

export const verifySession = cache(async (): Promise<Session> => {
  const session = await readSession();
  if (!session) redirect("/auth/login");
  return session;
});

/** The signed-in person, for the header. Null when signed out (doesn't redirect). */
export const currentUser = cache(async () => {
  const s = await readSession();
  return s ? { login: s.login, avatarUrl: s.avatarUrl } : null;
});

/** GitHub rejected the token (revoked or expired): send them through sign-in again. */
async function withGitHub<T>(fn: () => Promise<T>): Promise<T> {
  try {
    return await fn();
  } catch (err) {
    if (err instanceof GitHubError && err.status === 401) redirect("/auth/login");
    throw err;
  }
}

export type Account = Installation & { model: string | null; hasOwnKey: boolean };

export const getAccounts = cache(async (): Promise<Account[]> => {
  const session = await verifySession();
  const found = await withGitHub(() => listInstallations(session.token));
  if (found.length === 0) return [];
  const rows = await db()
    .select({ id: installations.installationId, model: installations.model, key: installations.apiKeyEncrypted })
    .from(installations)
    .where(inArray(installations.installationId, found.map((i) => i.id)));
  const byId = new Map(rows.map((r) => [r.id, r]));
  return found.map((i) => ({ ...i, model: byId.get(i.id)?.model ?? null, hasOwnKey: Boolean(byId.get(i.id)?.key) }));
});

/** One account the person can see, or null (shown as not found, so ids can't be probed). */
export const getAccount = cache(async (installationId: number) => {
  const session = await verifySession();
  const account = (await getAccounts()).find((a) => a.id === installationId);
  if (!account) return null;
  const [repos, manageable] = await withGitHub(() =>
    Promise.all([listAccessibleRepos(session.token, installationId), canManage(session.token, session.login, account.account)]),
  );
  return { ...account, repos, canManage: manageable };
});

/**
 * The account's monthly spending limit, or null when it can't apply (no key of its own). This month's
 * spend is counted the way the worker counts it. It covers every repository, including ones this
 * person may not see, so only people who manage the account get the amounts.
 */
export const getSpendingLimit = cache(async (installationId: number) => {
  const account = await getAccount(installationId);
  if (!account?.hasOwnKey) return null;
  const [[settings], [spent]] = await Promise.all([
    db()
      .select({ limitUsd: installations.monthlyLimitUsd })
      .from(installations)
      .where(eq(installations.installationId, installationId)),
    db()
      .select({ usd: sql<number>`coalesce(sum(${modelUsage.costUsd}), 0)`.mapWith(Number) })
      .from(modelUsage)
      .where(
        and(eq(modelUsage.installationId, installationId), sql`${modelUsage.createdAt} >= date_trunc('month', now(), 'UTC')`),
      ),
  ]);
  const limitUsd = settings?.limitUsd ?? null;
  return {
    paused: limitUsd !== null && spent.usd >= limitUsd,
    startsOver: nextMonth(),
    amounts: account.canManage ? { limitUsd, spentUsd: spent.usd } : null,
  };
});

export type ActivityRow = {
  id: number;
  repo: string;
  prNumber: number;
  model: string;
  comments: number;
  costUsd: number;
  latencyS: number;
  createdAt: Date;
};

export const getActivity = cache(async (installationId: number) => {
  const account = await getAccount(installationId);
  if (!account || account.repos.length === 0) return null;
  const visible = and(eq(jobs.installationId, installationId), inArray(reviews.repo, account.repos), eq(reviews.tool, "review"));
  const since = new Date(Date.now() - 30 * 24 * 60 * 60 * 1000);

  const [recent, [totals], [spend], feedback] = await Promise.all([
    db()
      .select({
        id: reviews.id,
        repo: reviews.repo,
        prNumber: reviews.prNumber,
        model: reviews.model,
        comments: sql<number>`jsonb_array_length(${reviews.comments})`.mapWith(Number),
        costUsd: reviews.costUsd,
        latencyS: reviews.latencyS,
        createdAt: reviews.createdAt,
      })
      .from(reviews)
      .innerJoin(jobs, eq(jobs.id, reviews.jobId))
      .where(visible)
      .orderBy(desc(reviews.createdAt))
      .limit(25),
    db()
      .select({
        reviews: sql<number>`count(*)`.mapWith(Number),
        comments: sql<number>`coalesce(sum(jsonb_array_length(${reviews.comments})), 0)`.mapWith(Number),
      })
      .from(reviews)
      .innerJoin(jobs, eq(jobs.id, reviews.jobId))
      .where(and(visible, gte(reviews.createdAt, since))),
    // Everything billed to the key, not just reviews: descriptions, /ask, /test and the rest.
    db()
      .select({ costUsd: sql<number>`coalesce(sum(${modelUsage.costUsd}), 0)`.mapWith(Number) })
      .from(modelUsage)
      .where(
        and(
          eq(modelUsage.installationId, installationId),
          inArray(modelUsage.repo, account.repos),
          gte(modelUsage.createdAt, since),
        ),
      ),
    db()
      .select({
        comments: sql<number>`count(*)`.mapWith(Number),
        thumbsUp: sql<number>`coalesce(sum(${commentFeedback.thumbsUp}), 0)`.mapWith(Number),
        thumbsDown: sql<number>`coalesce(sum(${commentFeedback.thumbsDown}), 0)`.mapWith(Number),
        suggestions: sql<number>`count(*) filter (where ${commentFeedback.hasSuggestion})`.mapWith(Number),
        applied: sql<number>`count(*) filter (where ${commentFeedback.suggestionApplied})`.mapWith(Number),
      })
      .from(commentFeedback)
      .where(and(eq(commentFeedback.installationId, installationId), inArray(commentFeedback.repo, account.repos))),
  ]);
  return { recent: recent as ActivityRow[], last30Days: { ...totals, costUsd: spend.costUsd }, feedback: feedback[0] };
});

export type ModelChoices =
  | { ok: true; provider: string; current: string; suggested: { id: string; note: string }[]; others: string[] }
  | { ok: false; message: string };

/**
 * Models the account's stored key can switch between, without pasting the key again.
 * The key is decrypted here on the server to ask the provider; it never reaches the browser.
 */
export const getModelChoices = cache(async (installationId: number): Promise<ModelChoices | null> => {
  const account = await getAccount(installationId);
  if (!account?.canManage || !account.hasOwnKey || !account.model) return null;
  const [row] = await db()
    .select({ key: installations.apiKeyEncrypted })
    .from(installations)
    .where(eq(installations.installationId, installationId));
  if (!row?.key) return null;

  const [provider, ...rest] = account.model.split("/");
  const current = rest.join("/");
  const listed = await listModels(provider, decryptKey(row.key, installationId));
  if (!listed.ok) return { ok: false, message: listed.message };

  const available = listed.ids ?? [current]; // provider doesn't list models: only the current one is known to work
  const wanted = providerById(provider)?.models ?? [];
  const suggested = wanted
    .filter((id) => available.includes(id))
    .map((id) => ({ id, note: MODEL_NOTES[`${provider}/${id}`] ?? "" }));
  const others = available.filter((id) => !wanted.includes(id));
  return { ok: true, provider, current, suggested, others };
});
