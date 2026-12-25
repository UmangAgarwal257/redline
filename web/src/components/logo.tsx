import Link from "next/link";

import { PenLine } from "@/components/pen";

/** The wordmark: "Redline", underlined by hand. */
export function Logo() {
  return (
    // Not prefetched: that would download the home page's handwriting font on every other page.
    <Link
      href="/"
      prefetch={false}
      className="inline-flex h-10 items-center rounded-sm text-[1.375rem] font-extrabold tracking-[-0.035em]"
    >
      <span className="relative">
        Redline
        <PenLine className="absolute -bottom-1 -left-0.5 h-2 w-[calc(100%+0.375rem)]" />
      </span>
    </Link>
  );
}
