import Link from "next/link";

/** The wordmark: "Redline" with the red line under it. */
export function Logo() {
  return (
    <Link
      href="/"
      className="group inline-flex items-center rounded-md py-2 text-base font-semibold tracking-tight focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
    >
      <span className="relative">
        Redline
        <span aria-hidden className="absolute inset-x-0 -bottom-1 h-0.5 rounded-full bg-primary" />
      </span>
    </Link>
  );
}
