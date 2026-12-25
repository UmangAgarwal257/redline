"use client";

import { cn } from "cn";
import { CheckIcon } from "lucide-react";
import { useState } from "react";

import { PenLine } from "@/components/pen";
import { Button } from "@/components/ui/button";

const KEYWORDS = /\b(def|for|in|return|and|not)\b/;

/** Code in one ink: keywords are bold, not colored, so the pen is the only color on the page. */
function Code({ children }: { children: string }) {
  return children.split(KEYWORDS).map((part, i) => (i % 2 ? <b key={i}>{part}</b> : part));
}

/** The part Redline marked: the wrong range, and the "+ 1" that goes in before the bracket. */
function MarkedRange() {
  return (
    <>
      <span className="proof-target">
        range(len(file_lines) - n
        <PenLine className="proof-underline proof-wipe" d="M.5 5C14 2.8 30 6 48 4.2S82 2.8 99.5 4.4" />
      </span>
      <span className="proof-slot">
        &#8203;
        <svg aria-hidden viewBox="0 0 18 17" className="proof-caret proof-wipe pen-stroke">
          <path d="M2 15.5C4.5 10.5 7 6 9.4 1.8C11.4 6 13.6 11 16.4 15" />
        </svg>
        <ins className="proof-fix no-underline">+ 1</ins>
      </span>
    </>
  );
}

/**
 * A bug Redline caught on github.com/UmangAgarwal257/redline/pull/1, marked up the way an editor would.
 * The code, the comment and the fix are the real ones; the long line is wrapped to fit.
 */
export function Proof({ source }: { source: React.ReactNode }) {
  const [fixed, setFixed] = useState(false);
  const [intro, setIntro] = useState(true); // until the first press, after which the marks move instead of being drawn

  return (
    <figure className="proof" data-fixed={fixed || undefined} data-intro={intro || undefined}>
      <div className="sheet-row lg:grid-rows-[auto_auto_1fr]">
        <div className="px-4 pt-8 md:px-10 md:pt-10 lg:pr-9">
          <p className="mb-2 text-sm text-muted-foreground">agent/src/redline/feedback.py</p>
          <pre className="proof-code hidden md:block">
            <Code>{"def contains(text: str) -> bool:\n    file_lines = [line.rstrip() for line in text.splitlines()]\n    n = len(lines)\n    return any(file_lines[i : i + n] == lines"}</Code>
          </pre>
          <pre className="proof-code md:hidden">
            <Code>{"def contains(text: str) -> bool:\n  file_lines = [line.rstrip()\n    for line in text.splitlines()]\n  n = len(lines)\n  return any(\n    file_lines[i : i + n] == lines"}</Code>
          </pre>
        </div>

        <div className="px-4 md:px-10 lg:col-start-1 lg:row-start-2 lg:pr-0">
          <pre className="proof-code hidden md:block">
            <span className="flex">
              <span className="shrink-0">
                <Code>{"               for i in "}</Code>
                <MarkedRange />
                {"))"}
              </span>
              <span className="relative hidden flex-1 lg:block">
                <PenLine className="proof-leader proof-wipe" d="M0 5C22 6.4 48 2.8 72 3.2S94 4.3 100 3.9" />
              </span>
            </span>
            <Code>{"\nreturn contains(after) and not contains(before)"}</Code>
          </pre>
          <pre className="proof-code md:hidden">
            <Code>{"    for i in "}</Code>
            <MarkedRange />
            <Code>{")\n  )\nreturn contains(after)\n  and not contains(before)"}</Code>
          </pre>
        </div>

        <div className="proof-comment px-4 pt-8 md:px-10 lg:col-start-2 lg:row-span-2 lg:row-start-2 lg:px-7 lg:pt-1.5">
          <p className={cn("font-pen text-[1.1875rem] leading-[1.3] font-semibold text-balance transition-colors", fixed ? "text-muted-foreground" : "text-pen")}>
            Off-by-one skips the last window when searching for the suggested lines
          </p>
          <p className="mt-3 text-[0.9375rem] leading-6 text-muted-foreground">
            <code className="text-foreground">range(len(file_lines) - n)</code> never checks the window that ends on the file&apos;s
            last line. A committed suggestion at the end of a file, or one covering the whole file, is reported as not applied.
          </p>
          <div className="mt-5 flex flex-wrap items-center gap-x-4 gap-y-3">
            <Button
              variant={fixed ? "outline" : "default"}
              onClick={() => {
                setIntro(false);
                setFixed(!fixed);
              }}
            >
              {fixed ? "Undo" : "Commit suggestion"}
            </Button>
            {fixed ? (
              <span className="flex items-center gap-1.5 text-sm font-semibold text-success">
                <CheckIcon aria-hidden className="size-4" strokeWidth={3} />
                Fixed
              </span>
            ) : (
              <span className="text-sm text-muted-foreground">Confidence 99%</span>
            )}
          </div>
          <p role="status" className="sr-only">
            {fixed && "Fixed. The line now reads: for i in range(len(file_lines) - n + 1)."}
          </p>
        </div>

        <figcaption className="px-4 pt-8 text-sm leading-6 text-muted-foreground md:px-10 lg:col-start-1 lg:row-start-3 lg:pt-10">
          {source}
        </figcaption>
      </div>
    </figure>
  );
}
