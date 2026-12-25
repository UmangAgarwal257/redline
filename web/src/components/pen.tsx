import { cn } from "cn";

/**
 * The red pen. Red means one thing on every page: Redline marked this, or something is wrong here.
 */

/** A hand-drawn line that stretches to the width it's given. */
export function PenLine({ className, d = "M1 5C18 2.6 44 6.2 66 3.8S92 3 99 4.4" }: { className?: string; d?: string }) {
  return (
    <svg aria-hidden viewBox="0 0 100 8" preserveAspectRatio="none" className={cn("pen-stroke", className)}>
      <path vectorEffect="non-scaling-stroke" d={d} />
    </svg>
  );
}

/**
 * Tally strokes in groups of five, `marked` of them in red. The label says the same in words, for people who
 * can't see it; leave it out where the text beside it already does.
 */
export function Tally({ total, marked, label, size = "lg" }: { total: number; marked: number; label?: string; size?: "sm" | "lg" }) {
  const large = size === "lg";
  const strokes = Array.from({ length: total }, (_, i) =>
    i < marked ? (
      <span
        key={i}
        className={cn("rounded-full bg-pen", large ? "h-9 w-1" : "h-4 w-[2.5px]")}
        // Drawn by hand, so no two lean the same way. Worked out from the position: the same on every load.
        style={{ rotate: `${((i * 37) % 11) - 5}deg`, translate: `0 ${(((i * 53) % 7) - 3) * (large ? 0.6 : 0.25)}px` }}
      />
    ) : (
      <span key={i} className={cn("rounded-full bg-input", large ? "mx-px h-9 w-0.5" : "mx-[0.75px] h-4 w-px")} />
    ),
  );
  return (
    <span {...(label ? { role: "img", "aria-label": label } : { "aria-hidden": true })} className={cn("flex flex-wrap", large ? "gap-x-3.5 gap-y-3" : "gap-x-2 gap-y-1")}>
      {Array.from({ length: Math.ceil(total / 5) }, (_, group) => (
        <span key={group} className={cn("flex", large ? "gap-x-[0.3125rem]" : "gap-x-[0.1875rem]")}>
          {strokes.slice(group * 5, group * 5 + 5)}
        </span>
      ))}
    </span>
  );
}
