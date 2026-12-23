import { Skeleton } from "@/components/ui/skeleton";

export default function Loading() {
  return (
    <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-10 md:px-6" aria-busy="true" aria-label="Loading">
      <Skeleton className="h-5 w-28" />
      <Skeleton className="mt-3 h-9 w-48" />
      <Skeleton className="mt-8 h-24 rounded-lg" />
      <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-28 rounded-lg" />
        ))}
      </div>
      <Skeleton className="mt-10 h-64 rounded-lg" />
    </main>
  );
}
