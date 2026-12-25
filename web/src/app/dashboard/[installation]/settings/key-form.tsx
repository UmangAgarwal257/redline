"use client";

import { useActionState, useEffect, useId, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { PROVIDERS, providerById } from "@/lib/providers";

import { removeKey, saveKey, type KeyFormState } from "./actions";

type Props = { installationId: number; provider: string; model: string; hasOwnKey: boolean };

export function KeyForm({ installationId, provider: initialProvider, model: initialModel, hasOwnKey }: Props) {
  const [state, action, pending] = useActionState(saveKey.bind(null, installationId), {
    status: "idle",
    values: { provider: initialProvider, model: initialModel },
  } satisfies KeyFormState);

  useEffect(() => {
    if (state.status === "saved" && state.message) toast.success(state.message);
  }, [state]);

  return (
    <form action={action} autoComplete="off" className="space-y-6" aria-busy={pending}>
      {state.status === "error" && state.message && (
        <p role="alert" className="rounded-lg bg-destructive/8 px-4 py-3 text-destructive">
          {state.message}
        </p>
      )}
      {state.status === "saved" && (
        <p role="status" className="rounded-lg bg-success/8 px-4 py-3 text-success">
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

      <Button type="submit" disabled={pending}>
        {pending ? "Checking key…" : hasOwnKey ? "Check and replace key" : "Check and save key"}
      </Button>
    </form>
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
      <Field id={ids.provider} label="Provider" error={errors.provider}>
        <NativeSelect
          id={ids.provider}
          name="provider"
          // Not `value`: React resets the form after each submission, and a reset only knows about defaults.
          defaultValue={startProvider}
          onChange={(e) => setProvider(e.target.value)}
          aria-invalid={errors.provider ? true : undefined}
          aria-describedby={errors.provider ? `${ids.provider}-error` : undefined}
        >
          {PROVIDERS.map((option) => (
            <option key={option.id} value={option.id}>
              {option.label}
            </option>
          ))}
        </NativeSelect>
      </Field>

      <Field
        id={ids.model}
        label="Model"
        error={errors.model}
        hint={
          provider === "anthropic"
            ? "We recommend claude-sonnet-5-6. It caught 81% of real bugs in our tests, and a small pull request costs 1 to 4 cents."
            : "The model name exactly as your provider lists it."
        }
      >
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
      </Field>

      <Field
        id={ids.key}
        label="API key"
        error={errors.apiKey}
        hint={
          p && (
            <>
              Get one from{" "}
              <a
                href={p.docs}
                target="_blank"
                rel="noreferrer"
                className="text-foreground underline decoration-1 underline-offset-4 hover:decoration-2"
              >
                {p.label}
              </a>
              .
            </>
          )
        }
      >
        <div className="flex gap-2.5">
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
          <Button type="button" variant="outline" className="h-11 w-18 px-0" onClick={() => setShowKey((v) => !v)} aria-pressed={showKey}>
            {showKey ? "Hide" : "Show"}
          </Button>
        </div>
      </Field>
    </>
  );
}

/** A labelled field, its hint, and what's wrong with it. */
function Field({ id, label, hint, error, children }: { id: string; label: string; hint?: React.ReactNode; error?: string; children: React.ReactNode }) {
  return (
    <div className="space-y-2.5">
      <Label htmlFor={id}>{label}</Label>
      {children}
      {error && (
        <p id={`${id}-error`} className="text-[0.9375rem] leading-6 text-destructive">
          {error}
        </p>
      )}
      {hint && (
        <p id={`${id}-hint`} className="text-[0.9375rem] leading-6 text-muted-foreground">
          {hint}
        </p>
      )}
    </div>
  );
}

export function RemoveKey({ installationId }: { installationId: number }) {
  const [confirming, setConfirming] = useState(false);
  const [, action, pending] = useActionState(async () => {
    const result = await removeKey(installationId);
    // Toast here, not in an effect: once the key is gone this section unmounts before an effect would run.
    if (result.status === "removed" && result.message) toast.success(result.message);
    if (result.status === "error" && result.message) toast.error(result.message);
    return result;
  }, { status: "idle" } as KeyFormState);

  if (!confirming) {
    return (
      <Button type="button" variant="outline" onClick={() => setConfirming(true)}>
        Remove key
      </Button>
    );
  }
  return (
    <form action={action} className="flex flex-wrap gap-2.5">
      <Button type="submit" variant="destructive" disabled={pending}>
        {pending ? "Removing…" : "Yes, remove the key"}
      </Button>
      <Button type="button" variant="outline" onClick={() => setConfirming(false)} disabled={pending}>
        Keep it
      </Button>
    </form>
  );
}
