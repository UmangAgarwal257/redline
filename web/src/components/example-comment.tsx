/**
 * A real review comment Redline left on a test pull request with a bug planted in its own code
 * (github.com/UmangAgarwal257/redline/pull/1), drawn the way it appears on GitHub.
 */
export function ExampleComment() {
  return (
    <figure className="w-full min-w-0">
      <div className="overflow-hidden rounded-lg border bg-card text-card-foreground">
        <div className="flex items-center justify-between gap-2 border-b bg-muted px-4 py-2 font-mono text-xs text-muted-foreground">
          <span className="truncate">agent/src/redline/feedback.py</span>
          <span className="shrink-0">line 36</span>
        </div>
        <div className="space-y-3 p-4">
          <p className="text-sm font-semibold">
            <span aria-hidden className="mr-2 inline-block size-2 rounded-full bg-primary align-middle" />
            Off-by-one skips the last window when searching for the suggested lines
          </p>
          <p className="text-sm leading-6 text-muted-foreground">
            <code className="font-mono text-[0.8125rem] text-foreground">range(len(file_lines) - n)</code> never checks the
            window that ends on the file&apos;s last line. A committed suggestion at the end of a file, or one covering the
            whole file, is reported as not applied.
          </p>
          <div className="overflow-x-auto rounded-md border font-mono text-xs leading-6">
            <div className="bg-destructive/10 px-3 whitespace-pre">
              <span aria-hidden className="select-none text-muted-foreground">- </span>
              {"return any(file_lines[i : i + n] == lines for i in range(len(file_lines) - n))"}
            </div>
            <div className="bg-success/10 px-3 whitespace-pre">
              <span aria-hidden className="select-none text-muted-foreground">+ </span>
              {"return any(file_lines[i : i + n] == lines for i in range(len(file_lines) - n + 1))"}
            </div>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2">
            {/* Shown, not clickable: on GitHub this is the button that commits the fix. */}
            <span className="inline-flex h-8 items-center rounded-lg bg-primary px-2.5 text-sm font-medium text-primary-foreground">
              Commit suggestion
            </span>
            <span className="text-xs text-muted-foreground">bug · confidence 99% · Redline</span>
          </div>
        </div>
      </div>
      <figcaption className="mt-3 text-xs text-muted-foreground">
        A real comment Redline left on a{" "}
        <a
          href="https://github.com/UmangAgarwal257/redline/pull/1"
          className="underline underline-offset-4 hover:text-foreground"
        >
          test pull request
        </a>{" "}
        with a bug planted in its own code.
      </figcaption>
    </figure>
  );
}
