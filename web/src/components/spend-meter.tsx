import { usd } from "@/lib/format";

/** Where the limit sits on the bar, in percent. The rest is room to show spending that went past it. */
const LIMIT_AT = 84;

/** Dollars spent this month against the account's limit, which is the red line. */
export function SpendMeter({ spentUsd, limitUsd }: { spentUsd: number; limitUsd: number }) {
  const filled = Math.min(100, (spentUsd / limitUsd) * LIMIT_AT);
  return (
    <div
      role="meter"
      aria-label="Spent this month"
      aria-valuemin={0}
      aria-valuemax={limitUsd}
      aria-valuenow={Math.min(spentUsd, limitUsd)}
      aria-valuetext={`${usd(spentUsd)} of ${usd(limitUsd)}`}
      className="relative h-2.5 rounded-full bg-border"
    >
      {spentUsd > 0 && <div className="h-full min-w-2.5 rounded-full bg-primary" style={{ width: `${filled}%` }} />}
      {/* The gap around the line keeps it readable where the bar runs past it. */}
      <div className="absolute -inset-y-1.5 w-[3px] rotate-4 rounded-full bg-pen ring-2 ring-card" style={{ left: `${LIMIT_AT}%` }} />
    </div>
  );
}
