"use client";

import { useActionState, useId, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";

import { switchModel, type KeyFormState } from "./actions";

type Props = {
  installationId: number;
  current: string;
  suggested: { id: string; note: string }[];
  others: string[];
};

const OTHER = "__other";

/** Switch between the models the stored key can use. Saving is explicit, never on change. */
export function ModelPicker({ installationId, current, suggested, others }: Props) {
  const [state, action, pending] = useActionState(async (prev: KeyFormState, formData: FormData) => {
    const result = await switchModel(installationId, prev, formData);
    // Toast here, not in an effect: the page rebuilds this picker for the new model before an effect would run.
    if (result.status === "saved" && result.message) toast.success(result.message);
    return { ...result, round: (prev.round ?? 0) + 1 };
  }, { status: "idle" } as KeyFormState);
  const inSuggested = suggested.some((m) => m.id === current);
  const [choice, setChoice] = useState(inSuggested ? current : OTHER);
  const [other, setOther] = useState(inSuggested ? (others[0] ?? "") : current);
  const selectId = useId();
  const chosen = choice === OTHER ? other : choice;

  return (
    <form action={action} className="max-w-xl space-y-4" aria-busy={pending}>
      {/* React resets the form after each submission. Rebuilding the choices keeps the picked one selected if it failed. */}
      <fieldset key={state.round ?? 0} className="space-y-2">
        <legend className="sr-only">Model</legend>
        {suggested.map((m) => (
          <Option key={m.id} value={m.id} checked={choice === m.id} onChange={setChoice} current={m.id === current}>
            <span className="font-mono text-sm">{m.id}</span>
            {m.note && <span className="block text-xs text-muted-foreground">{m.note}</span>}
          </Option>
        ))}
        {others.length > 0 && (
          <Option value={OTHER} checked={choice === OTHER} onChange={setChoice} current={!inSuggested}>
            <span className="text-sm">Another model</span>
            {choice === OTHER && (
              <>
                <label htmlFor={selectId} className="sr-only">
                  Choose a model
                </label>
                <select
                  id={selectId}
                  defaultValue={other}
                  onChange={(e) => setOther(e.target.value)}
                  className="mt-2 h-9 w-full rounded-lg border border-input bg-background px-2.5 font-mono text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50"
                >
                  {others.map((id) => (
                    <option key={id} value={id}>
                      {id}
                    </option>
                  ))}
                </select>
              </>
            )}
          </Option>
        )}
      </fieldset>
      <input type="hidden" name="model" value={chosen} />
      {state.status === "error" && state.message && (
        <p role="alert" className="text-sm text-destructive">
          {state.message}
        </p>
      )}
      <Button type="submit" disabled={pending || !chosen || chosen === current}>
        {pending ? "Switching…" : chosen === current ? "In use" : `Switch to ${chosen}`}
      </Button>
    </form>
  );
}

function Option({
  value,
  checked,
  current,
  onChange,
  children,
}: {
  value: string;
  checked: boolean;
  current: boolean;
  onChange: (v: string) => void;
  children: React.ReactNode;
}) {
  return (
    <label className="flex cursor-pointer gap-3 rounded-lg border p-4 transition-colors hover:bg-muted/50 has-checked:border-primary has-focus-visible:ring-3 has-focus-visible:ring-ring/50">
      <input type="radio" name="model-choice" value={value} checked={checked} onChange={() => onChange(value)} className="mt-1 accent-primary" />
      <span className="min-w-0 flex-1">
        {children}
        {current && <span className="mt-1 block text-xs font-medium text-primary">In use now</span>}
      </span>
    </label>
  );
}
