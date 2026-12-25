"use client";

import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";

export default function DashboardError({ retry }: { error: Error; retry: () => void }) {
  return (
    <main className="wrap flex-1 pb-20">
      <PageHeader title="This page didn't load">
        <p>Redline couldn&apos;t reach GitHub or its database just now. Nothing was changed. Try again in a moment.</p>
        <Button size="lg" onClick={() => retry()} className="mt-7">
          Try again
        </Button>
      </PageHeader>
    </main>
  );
}
