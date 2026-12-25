"use server";

import { eq } from "drizzle-orm";
import { revalidatePath } from "next/cache";
import { z } from "zod";

import { getAccount } from "@/lib/dal";
import { db } from "@/lib/db";
import { usd } from "@/lib/format";
import { checkKey } from "@/lib/key-check";
import { parseLimit } from "@/lib/limit";
import { PROVIDERS, providerById } from "@/lib/providers";
import { installations } from "@/lib/schema";
import { decryptKey, encryptKey } from "@/lib/secrets";

export type KeyFormState = {
  status: "idle" | "saved" | "removed" | "error";
  message?: string;
  fieldErrors?: Partial<Record<"provider" | "model" | "apiKey", string>>;
  // Never the key: it isn't sent back to the browser, even after a failed save.
  values?: { provider: string; model: string };
  /** Counts submissions, so the form can rebuild its fields from `values` after each one. */
  round?: number;
};

const schema = z.object({
  provider: z.enum(PROVIDERS.map((p) => p.id) as [string, ...string[]], { error: "Choose a provider." }),
  model: z
    .string()
    .trim()
    .min(1, "Enter a model name.")
    .max(120, "That model name is too long.")
    .regex(/^[\w.:@/-]+$/, "Model names use letters, numbers, dots, dashes and slashes only."),
  apiKey: z
    .string()
    .trim()
    .min(8, "Paste the whole API key.")
    .max(500, "That doesn't look like an API key.")
    .regex(/^\S+$/, "API keys don't contain spaces."),
});

function refresh(id: number) {
  revalidatePath("/dashboard");
  revalidatePath(`/dashboard/${id}`);
  revalidatePath(`/dashboard/${id}/settings`);
}

export async function saveKey(installationId: number, prev: KeyFormState, formData: FormData): Promise<KeyFormState> {
  return { ...(await saveKeyChecked(installationId, formData)), round: (prev.round ?? 0) + 1 };
}

async function saveKeyChecked(installationId: number, formData: FormData): Promise<KeyFormState> {
  // Server Actions are public endpoints: check who's asking every time, not just when the page rendered.
  const account = await getAccount(installationId);
  if (!account?.canManage) {
    return { status: "error", message: "You can't change the key for this account. Ask its owner or an organization admin." };
  }
  const raw = { provider: String(formData.get("provider") ?? ""), model: String(formData.get("model") ?? ""), apiKey: String(formData.get("apiKey") ?? "") };
  const values = { provider: raw.provider, model: raw.model };
  const parsed = schema.safeParse(raw);
  if (!parsed.success) {
    const fieldErrors: KeyFormState["fieldErrors"] = {};
    for (const issue of parsed.error.issues) {
      const field = issue.path[0] as keyof NonNullable<KeyFormState["fieldErrors"]>;
      fieldErrors[field] ??= issue.message;
    }
    return { status: "error", fieldErrors, values };
  }
  const { provider, model, apiKey } = parsed.data;
  const checked = await checkKey(provider, model, apiKey);
  if (!checked.ok) return { status: "error", fieldErrors: { [checked.field]: checked.message }, values };

  const row = { account: account.account.login, model: `${provider}/${model}`, apiKeyEncrypted: encryptKey(apiKey, installationId) };
  await db()
    .insert(installations)
    .values({ installationId, ...row })
    .onConflictDoUpdate({ target: installations.installationId, set: { ...row, updatedAt: new Date() } });
  refresh(installationId);
  const label = providerById(provider)?.label ?? provider;
  return { status: "saved", message: `Key checked and saved. Reviews now run on ${model} (${label}).`, values };
}

export async function removeKey(installationId: number): Promise<KeyFormState> {
  const account = await getAccount(installationId);
  if (!account?.canManage) {
    return { status: "error", message: "You can't change the key for this account. Ask its owner or an organization admin." };
  }
  // The row stays for its spending limit, which still applies if a key is added again.
  await db()
    .update(installations)
    .set({ model: null, apiKeyEncrypted: null, updatedAt: new Date() })
    .where(eq(installations.installationId, installationId));
  refresh(installationId);
  return { status: "removed", message: "Key removed. Redline stops reviewing until a new key is added." };
}

export type LimitFormState = {
  status: "idle" | "saved" | "error";
  message?: string;
  /** What was typed, when it couldn't be saved, so it can be corrected instead of retyped. */
  value?: string;
  /** Counts submissions, so the form can rebuild its field after each one. */
  round?: number;
};

/** Set, change or (left empty) remove the account's monthly spending limit. The worker enforces it. */
export async function saveLimit(installationId: number, prev: LimitFormState, formData: FormData): Promise<LimitFormState> {
  const round = (prev.round ?? 0) + 1;
  const account = await getAccount(installationId);
  if (!account?.canManage) {
    const message = "You can't change the limit for this account. Ask its owner or an organization admin.";
    return { status: "error", message, round };
  }
  const value = String(formData.get("limit") ?? "").slice(0, 40);
  const parsed = parseLimit(value);
  if (!parsed.ok) return { status: "error", message: parsed.message, value, round };

  const saved = await db()
    .update(installations)
    .set({ monthlyLimitUsd: parsed.usd })
    .where(eq(installations.installationId, installationId))
    .returning({ id: installations.installationId });
  if (saved.length === 0) return { status: "error", message: "Add a key first.", value, round };
  refresh(installationId);
  const message =
    parsed.usd === null
      ? "Limit removed. Redline no longer stops at a monthly amount."
      : `Limit saved. Redline stops for the month once it has spent ${usd(parsed.usd)}.`;
  return { status: "saved", message, round };
}

const modelName = schema.shape.model;

/** Switch to another model of the same provider, using the key already stored. */
export async function switchModel(installationId: number, _prev: KeyFormState, formData: FormData): Promise<KeyFormState> {
  const account = await getAccount(installationId);
  if (!account?.canManage) {
    return { status: "error", message: "You can't change the model for this account. Ask its owner or an organization admin." };
  }
  if (!account.hasOwnKey || !account.model) return { status: "error", message: "Add a key first." };
  const parsed = modelName.safeParse(String(formData.get("model") ?? ""));
  if (!parsed.success) return { status: "error", message: parsed.error.issues[0].message };
  const model = parsed.data;
  const [provider] = account.model.split("/");

  const [row] = await db()
    .select({ key: installations.apiKeyEncrypted })
    .from(installations)
    .where(eq(installations.installationId, installationId));
  if (!row?.key) return { status: "error", message: "Add a key first." };
  const checked = await checkKey(provider, model, decryptKey(row.key, installationId));
  if (!checked.ok) return { status: "error", message: checked.message };

  await db()
    .update(installations)
    .set({ model: `${provider}/${model}`, updatedAt: new Date() })
    .where(eq(installations.installationId, installationId));
  refresh(installationId);
  return { status: "saved", message: `Switched to ${model}. The next review uses it.` };
}
