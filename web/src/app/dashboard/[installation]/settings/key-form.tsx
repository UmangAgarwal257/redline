"use client";

import { useActionState, useEffect, useId, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { PROVIDERS, providerById } from "@/lib/providers";

import { removeKey, saveKey, type KeyFormState } from "./actions";

type Props = { installationId: number; login: string; provider: string; model: string; hasOwnKey: boolean };

export function KeyForm({ installationId, login, provider: initialProvider, model: initialModel, hasOwnKey }: Props) {
  const [state, action, pending] = useActionState(saveKey.bind(null, installationId), {
    status: "idle",
    values: { provider: initialProvider, model: initialModel },
  } satisfies KeyFormState);

  useEffect(() => {
    if (state.status === "saved" && state.message) toast.success(state.message);
  }, [state]);

  return (
    <div className="space-y-10">
      <form action={action} autoComplete="off" className="max-w-xl space-y-6" aria-busy={pending}>
        {state.status === "error" && state.message && (
          <p role="alert" className="rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">
            {state.message}
          </p>
        )}
        {state.status === "saved" && (
          <p role="status" className="rounded-lg border border-success/30 bg-success/10 px-4 py-3 text-sm text-success">
            {state.message}
          </p>
        )}

        {/* React clears the form after each submission. Rebuilding the fields from what the server sent back
            keeps the provider shown in sync with the one selected (the key itself is never sent back). */}
        <KeyFields
          key={state.round ?? 0}
          provider={state.values?.provider ?? initialProvider}
          model={state.values?.model ?? initialModel}
          errors={state.fieldErrors ?? {}}
        />

        <Button type="submit" size="lg" disabled={pending}>
          {pending ? "Checking key…" : hasOwnKey ? "Check and replace key" : "Check and save key"}
        </Button>
      </form>

      {hasOwnKey && <RemoveKey installationId={installationId} login={login} />}
    </div>
  );
}

function KeyFields({
  provider: startProvider,
  model: startModel,
  errors,
}: {
  provider: string;
  model: string;
  errors: NonNullable<KeyFormState["fieldErrors"]>;
}) {
  const [provider, setProvider] = useState(startProvider);
  const [showKey, setShowKey] = useState(false);
  const ids = { provider: useId(), model: useId(), key: useId(), models: useId() };
  const p = providerById(provider);

  return (
    <>
        <div className="space-y-1.5">
          <Label htmlFor={ids.provider}>Provider</Label>
          <select
            id={ids.provider}
            name="provider"
            // Not `value`: React resets the form after each submission, and a reset only knows about defaults.
            defaultValue={startProvider}
            onChange={(e) => setProvider(e.target.value)}
            aria-invalid={errors.provider ? true : undefined}
            className="h-9 w-full rounded-lg border border-input bg-transparent px-2.5 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 dark:bg-input/30"
          >
            {PROVIDERS.map((option) => (
              <option key={option.id} value={option.id}>
                {option.label}
              </option>
            ))}
          </select>
        </div>

        <div className="space-y-1.5">
          <Label htmlFor={ids.model}>Model</Label>
          <Input
            id={ids.model}
            name="model"
            key={provider /* reset the suggestion when the provider changes */}
            defaultValue={provider === startProvider ? startModel : (p?.models[0] ?? "")}
            list={p?.models.length ? ids.models : undefined}
            required
            autoComplete="off"
            spellCheck={false}
            className="font-mono"
            aria-invalid={errors.model ? true : undefined}
            aria-describedby={`${ids.model}-hint${errors.model ? ` ${ids.model}-error` : ""}`}
          />
          {p?.models.length ? (
            <datalist id={ids.models}>
              {p.models.map((m) => (
                <option key={m} value={m} />
              ))}
            </datalist>
          ) : null}
          <p id={`${ids.model}-hint`} className="text-xs text-muted-foreground">
            {provider === "anthropic"
              ? "claude-sonnet-5-6 is recommended: it caught 81% of real bugs in our tests for about 1 cent a review."
              : "The model name exactly as your provider lists it."}
          </p>
          {errors.model && (
            <p id={`${ids.model}-error`} className="text-xs text-destructive">
              {errors.model}
            </p>
          )}
        </div>

        <div className="space-y-1.5">
          <Label htmlFor={ids.key}>API key</Label>
          <div className="flex gap-2">
            <Input
              id={ids.key}
              name="apiKey"
              // A plain text field, hidden with CSS: a password-type field makes browsers offer to save the
              // key as a website login (with the model as the "username"). The data- attributes ask
              // password-manager extensions (1Password, LastPass, Bitwarden, Dashlane) to ignore it too.
              type="text"
              required
              autoComplete="off"
              autoCorrect="off"
              autoCapitalize="off"
              spellCheck={false}
              data-1p-ignore="true"
              data-lpignore="true"
              data-bwignore="true"
              data-form-type="other"
              placeholder={p?.keyHint || undefined}
              className={showKey ? "font-mono" : "font-mono [-webkit-text-security:disc]"}
              aria-invalid={errors.apiKey ? true : undefined}
              aria-describedby={`${ids.key}-hint${errors.apiKey ? ` ${ids.key}-error` : ""}`}
            />
            <Button type="button" variant="outline" className="h-9 shrink-0" onClick={() => setShowKey((v) => !v)} aria-pressed={showKey}>
              {showKey ? "Hide" : "Show"}
            </Button>
          </div>
          <p id={`${ids.key}-hint`} className="text-xs text-muted-foreground">
            {p && (
              <>
                Get one from{" "}
                <a href={p.docs} target="_blank" rel="noreferrer" className="underline underline-offset-4 hover:text-foreground">
                  {p.label}
                </a>
                .{" "}
              </>
            )}
            Redline checks it with your provider, stores it encrypted, and never shows it again.
          </p>
          {errors.apiKey && (
            <p id={`${ids.key}-error`} className="text-xs text-destructive">
              {errors.apiKey}
            </p>
          )}
        </div>

    </>
  );
}

function RemoveKey({ installationId, login }: { installationId: number; login: string }) {
  const [confirming, setConfirming] = useState(false);
  const [, action, pending] = useActionState(async () => {
    const result = await removeKey(installationId);
    // Toast here, not in an effect: once the key is gone this section unmounts before an effect would run.
    if (result.status === "removed" && result.message) toast.success(result.message);
    if (result.status === "error" && result.message) toast.error(result.message);
    return result;
  }, { status: "idle" } as KeyFormState);

  return (
    <section aria-labelledby="remove" className="max-w-xl space-y-3 border-t pt-8">
      <h2 id="remove" className="text-base font-medium">
        Remove the key
      </h2>
      <p className="text-sm text-muted-foreground">Redline stops reviewing {login}&apos;s pull requests until a new key is added.</p>
      {confirming ? (
        <form action={action} className="flex flex-wrap gap-2">
          <Button type="submit" variant="destructive" disabled={pending}>
            {pending ? "Removing…" : "Yes, remove the key"}
          </Button>
          <Button type="button" variant="outline" onClick={() => setConfirming(false)} disabled={pending}>
            Keep it
          </Button>
        </form>
      ) : (
        <Button type="button" variant="destructive" onClick={() => setConfirming(true)}>
          Remove key
        </Button>
      )}
    </section>
  );
}
