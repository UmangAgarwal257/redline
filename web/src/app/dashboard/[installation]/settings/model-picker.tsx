"use client";

import { useActionState, useId, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { NativeSelect } from "@/components/ui/native-select";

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
    <form action={action} aria-busy={pending}>
      {/* React resets the form after each submission. Rebuilding the choices keeps the picked one selected if it failed. */}
      <fieldset key={state.round ?? 0}>
        <legend className="sr-only">Model</legend>
        {suggested.map((m) => (
          <Option key={m.id} value={m.id} checked={choice === m.id} onChange={setChoice} current={m.id === current}>
            <span className="font-mono font-semibold wrap-anywhere">{m.id}</span>
            {m.note && <span className="mt-0.5 block text-[0.9375rem] leading-6 text-muted-foreground">{m.note}</span>}
          </Option>
        ))}
        {others.length > 0 && (
          <Option
            value={OTHER}
            checked={choice === OTHER}
            onChange={setChoice}
            current={!inSuggested}
            details={
              <>
                <label htmlFor={selectId} className="sr-only">
                  Choose a model
                </label>
                <NativeSelect id={selectId} defaultValue={other} onChange={(e) => setOther(e.target.value)} className="font-mono">
                  {others.map((id) => (
                    <option key={id} value={id}>
                      {id}
                    </option>
                  ))}
                </NativeSelect>
              </>
            }
          >
            <span className="font-semibold">Another model</span>
          </Option>
        )}
      </fieldset>
      <input type="hidden" name="model" value={chosen} />
      {state.status === "error" && state.message && (
        <p role="alert" className="mt-4 text-[0.9375rem] text-destructive">
          {state.message}
        </p>
      )}
      <Button type="submit" className="mt-5 max-w-full" disabled={pending || !chosen || chosen === current}>
        <span className="truncate">{pending ? "Switching…" : chosen === current ? "Switch model" : `Switch to ${chosen}`}</span>
      </Button>
    </form>
  );
}

function Option({
  value,
  checked,
  current,
  onChange,
  details,
  children,
}: {
  value: string;
  checked: boolean;
  current: boolean;
  onChange: (v: string) => void;
  /** Shown under the option while it's picked. */
  details?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div className="border-t last:border-b">
      <label className="group flex cursor-pointer gap-4 py-4">
        <input
          type="radio"
          name="model-choice"
          value={value}
          checked={checked}
          onChange={() => onChange(value)}
          className="mt-0.5 size-5 shrink-0 appearance-none rounded-full border-[1.5px] border-input group-hover:border-primary checked:border-6 checked:border-primary"
        />
        <span className="min-w-0 flex-1">{children}</span>
        {current && <span className="text-[0.9375rem] leading-6 font-semibold whitespace-nowrap text-success">In use</span>}
      </label>
      {details && checked && <div className="-mt-1 pb-4 pl-9">{details}</div>}
    </div>
  );
}
