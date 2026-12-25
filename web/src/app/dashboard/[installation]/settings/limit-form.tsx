"use client";

import { useActionState, useId } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { limitText } from "@/lib/limit";

import { saveLimit, type LimitFormState } from "./actions";

type Props = { installationId: number; limitUsd: number | null; startsOver: string };

/** The account's monthly spending limit. Empty means no limit. */
export function LimitForm({ installationId, limitUsd, startsOver }: Props) {
  const [state, action, pending] = useActionState(saveLimit.bind(null, installationId), { status: "idle" } as LimitFormState);
  const id = useId();
  const failed = state.status === "error";

  return (
    <form action={action} autoComplete="off" className="max-w-xl space-y-1.5" aria-busy={pending}>
      <Label htmlFor={id}>Limit in US dollars</Label>
      <div className="flex gap-2">
        <Input
          key={state.round ?? 0 /* React clears the form after each submission: rebuild it from what was saved */}
          id={id}
          name="limit"
          type="text"
          inputMode="decimal"
          defaultValue={failed ? (state.value ?? limitText(limitUsd)) : limitText(limitUsd)}
          placeholder="No limit"
          className="h-9 tabular-nums"
          aria-invalid={failed ? true : undefined}
          aria-describedby={`${id}-hint${state.message ? ` ${id}-result` : ""}`}
        />
        <Button type="submit" variant="outline" className="h-9 shrink-0" disabled={pending}>
          {pending ? "Saving…" : "Save limit"}
        </Button>
      </div>
      <p id={`${id}-hint`} className="text-xs text-muted-foreground">
        Leave it empty for no limit. The count starts over on {startsOver}. With a limit set, Redline won&apos;t run a model
        whose price it doesn&apos;t know, because it couldn&apos;t count the cost.
      </p>
      {state.message && (
        <p id={`${id}-result`} role={failed ? "alert" : "status"} className={`text-xs ${failed ? "text-destructive" : "text-success"}`}>
          {state.message}
        </p>
      )}
    </form>
  );
}
