"use client";

import { useActionState, useEffect, useId } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { limitText } from "@/lib/limit";

import { saveLimit, type LimitFormState } from "./actions";

type Props = { installationId: number; limitUsd: number | null; hintId: string };

/** The account's monthly spending limit. Empty means no limit. */
export function LimitForm({ installationId, limitUsd, hintId }: Props) {
  const [state, action, pending] = useActionState(saveLimit.bind(null, installationId), { status: "idle" } as LimitFormState);
  const id = useId();
  const failed = state.status === "error";

  // A link to #limit is followed before this section has loaded, so the browser can't scroll to it by itself.
  useEffect(() => {
    if (window.location.hash === "#limit") document.getElementById("limit")?.scrollIntoView();
  }, []);

  return (
    <form action={action} autoComplete="off" className="space-y-2.5" aria-busy={pending}>
      <Label htmlFor={id}>Limit in US dollars</Label>
      <div className="flex gap-2.5">
        <div className="relative max-w-56 flex-1">
          <span aria-hidden className="pointer-events-none absolute inset-y-0 left-3.5 grid place-items-center text-muted-foreground">
            $
          </span>
          <Input
            key={state.round ?? 0 /* React clears the form after each submission: rebuild it from what was saved */}
            id={id}
            name="limit"
            type="text"
            inputMode="decimal"
            defaultValue={failed ? (state.value ?? limitText(limitUsd)) : limitText(limitUsd)}
            placeholder="No limit"
            className="pl-7.5 tabular-nums"
            aria-invalid={failed ? true : undefined}
            aria-describedby={`${hintId}${state.message ? ` ${id}-result` : ""}`}
          />
        </div>
        <Button type="submit" variant="outline" className="h-11" disabled={pending}>
          {pending ? "Saving…" : "Save limit"}
        </Button>
      </div>
      {state.message && (
        <p id={`${id}-result`} role={failed ? "alert" : "status"} className={`text-[0.9375rem] ${failed ? "text-destructive" : "text-success"}`}>
          {state.message}
        </p>
      )}
    </form>
  );
}
