"use client";

import { Button } from "@/components/ui/button";

export default function DashboardError({ retry }: { error: Error; retry: () => void }) {
  return (
    <main className="mx-auto flex w-full max-w-md flex-1 flex-col justify-center gap-4 px-4 py-24">
      <h1 className="text-2xl font-semibold tracking-tight">This page didn&apos;t load</h1>
      <p className="text-sm text-muted-foreground">
        Redline couldn&apos;t reach GitHub or its database just now. Nothing was changed. Try again in a moment.
      </p>
      <Button onClick={() => retry()} className="w-fit">
        Try again
      </Button>
    </main>
  );
}
