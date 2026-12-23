/**
 * A real review comment Redline wrote during testing, on the Rust library tokio-rs/bytes,
 * drawn the way it appears on a GitHub pull request.
 */
export function ExampleComment() {
  return (
    <figure className="w-full min-w-0">
      <div className="overflow-hidden rounded-lg border bg-card text-card-foreground">
        <div className="flex items-center justify-between gap-2 border-b bg-muted px-4 py-2 font-mono text-xs text-muted-foreground">
          <span className="truncate">src/buf/buf_mut.rs</span>
          <span className="shrink-0">line 1082</span>
        </div>
        <div className="space-y-3 p-4">
          <p className="text-sm font-semibold">
            <span aria-hidden className="mr-2 inline-block size-2 rounded-full bg-primary align-middle" />
            Arguments to <code className="font-mono text-[0.8125rem]">panic_does_not_fit</code> are swapped
          </p>
          <p className="text-sm leading-6 text-muted-foreground">
            <code className="font-mono text-[0.8125rem] text-foreground">panic_does_not_fit(size, nbytes)</code> expects the
            integer type&apos;s size first and the requested count second. Calling{" "}
            <code className="font-mono text-[0.8125rem] text-foreground">put_int_le(x, 9)</code> panics with &quot;the integer
            type can fit 9 bytes, but nbytes is 8&quot;, which is the reverse of what happened.
          </p>
          <div className="overflow-x-auto rounded-md border font-mono text-xs leading-6">
            <div className="bg-destructive/10 px-3 whitespace-pre">
              <span aria-hidden className="select-none text-muted-foreground">- </span>
              {"None => panic_does_not_fit(nbytes, slice.len()),"}
            </div>
            <div className="bg-success/10 px-3 whitespace-pre">
              <span aria-hidden className="select-none text-muted-foreground">+ </span>
              {"None => panic_does_not_fit(slice.len(), nbytes),"}
            </div>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2">
            {/* Shown, not clickable: on GitHub this is the button that commits the fix. */}
            <span className="inline-flex h-8 items-center rounded-lg bg-primary px-2.5 text-sm font-medium text-primary-foreground">
              Commit suggestion
            </span>
            <span className="text-xs text-muted-foreground">bug · confidence 95% · Redline</span>
          </div>
        </div>
      </div>
      <figcaption className="mt-3 text-xs text-muted-foreground">
        A real comment Redline wrote during testing, reviewing code from the Rust library{" "}
        <a href="https://github.com/tokio-rs/bytes" className="underline underline-offset-4 hover:text-foreground">
          bytes
        </a>
        . The bug is still there.
      </figcaption>
    </figure>
  );
}
