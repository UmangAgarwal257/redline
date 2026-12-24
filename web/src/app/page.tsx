import { ExampleComment } from "@/components/example-comment";
import { buttonVariants } from "@/components/ui/button";
import { installUrl } from "@/lib/env";

const REPO = "https://github.com/UmangAgarwal257/redline";

const RESULTS = [
  { value: "81%", label: "of real bugs caught", note: "bugs that were really fixed in projects like gson, dayjs and ripgrep" },
  { value: "94%", label: "of comments point at a real problem", note: "two AI judges must agree, ties settled by a person" },
  { value: "1 in 35", label: "bug-free pull requests got a false alarm", note: "any comment on a bug-free pull request counts against Redline" },
  { value: "~1¢", label: "per pull request", note: "with Claude Sonnet 5.6, on your own key" },
];

const STEPS = [
  { title: "Install the app", body: "Pick the repositories Redline should review. It asks only for what it needs: read code, comment on pull requests." },
  { title: "Add your AI key", body: "Claude, GPT, Gemini and others. Your key is stored encrypted, and Redline sends your code only to the provider you choose." },
  { title: "Open a pull request", body: "Within a minute you get a short review. Push more commits and Redline looks only at what changed." },
];

const COMMANDS = [
  ["/review", "A fresh review of the whole pull request"],
  ["/ask", "An answer about the change, or about one line"],
  ["/describe", "The pull request description, written for you"],
  ["/improve", "Suggestions that aren't bugs: readability, performance"],
  ["/test", "Unit tests in your repo's own test framework"],
  ["/docs", "Doc comments for the functions you changed"],
];

export default function Home() {
  const install = installUrl();
  return (
    <main className="flex-1">
      <section className="mx-auto grid w-full max-w-6xl items-center gap-12 px-4 py-16 md:px-6 md:py-24 lg:grid-cols-2">
        <div className="min-w-0 space-y-6">
          <h1 className="text-4xl font-semibold tracking-tight text-balance md:text-5xl">
            Catch bugs in pull requests before your reviewers do.
          </h1>
          <p className="max-w-prose text-base leading-7 text-muted-foreground">
            Redline reads each pull request and the code around it, then comments only on lines that are actually wrong, each
            with a fix you can commit in one click. When it finds nothing, it says nothing.
          </p>
          <div className="flex flex-wrap gap-2">
            {install && (
              <a href={install} className={buttonVariants({ size: "lg" })}>
                Install on GitHub
              </a>
            )}
            <a href="/auth/login" className={buttonVariants({ size: "lg", variant: "outline" })}>
              Sign in
            </a>
          </div>
          <p className="text-xs text-muted-foreground">Python · JavaScript · TypeScript · Go · Rust · Java</p>
        </div>
        <ExampleComment />
      </section>

      <section aria-labelledby="results" className="border-y bg-card">
        <div className="mx-auto w-full max-w-6xl px-4 py-16 md:px-6">
          <h2 id="results" className="text-xl font-semibold">
            Tested on 199 pull requests from real open-source projects
          </h2>
          <dl className="mt-8 grid gap-8 sm:grid-cols-2 lg:grid-cols-4">
            {RESULTS.map((r) => (
              <div key={r.label} className="space-y-1">
                <dt className="sr-only">{r.label}</dt>
                <dd className="text-3xl font-semibold tracking-tight tabular-nums text-primary">{r.value}</dd>
                <dd className="text-sm font-medium">{r.label}</dd>
                <dd className="text-xs text-muted-foreground">{r.note}</dd>
              </div>
            ))}
          </dl>
          <a
            href={`${REPO}/blob/main/agent/evals/README.md`}
            className="mt-8 inline-block text-sm underline underline-offset-4 hover:text-primary"
          >
            How we measured, and where Redline falls short
          </a>
        </div>
      </section>

      <section aria-labelledby="how" className="mx-auto w-full max-w-6xl px-4 py-16 md:px-6">
        <h2 id="how" className="text-xl font-semibold">
          Set up in three steps
        </h2>
        <ol className="mt-8 grid gap-8 md:grid-cols-3">
          {STEPS.map((s, i) => (
            <li key={s.title} className="space-y-2">
              <span className="font-mono text-sm text-muted-foreground">0{i + 1}</span>
              <h3 className="text-base font-medium">{s.title}</h3>
              <p className="text-sm leading-6 text-muted-foreground">{s.body}</p>
            </li>
          ))}
        </ol>
      </section>

      <section aria-labelledby="commands" className="mx-auto w-full max-w-6xl px-4 pb-24 md:px-6">
        <h2 id="commands" className="text-xl font-semibold">
          Ask for more in any comment
        </h2>
        <dl className="mt-6 grid gap-x-8 gap-y-4 sm:grid-cols-2 lg:grid-cols-3">
          {COMMANDS.map(([cmd, text]) => (
            <div key={cmd} className="space-y-1">
              <dt className="font-mono text-sm">{cmd}</dt>
              <dd className="text-sm text-muted-foreground">{text}</dd>
            </div>
          ))}
        </dl>
      </section>

      <footer className="border-t">
        <div className="mx-auto flex w-full max-w-6xl flex-wrap items-center justify-between gap-2 px-4 py-6 text-xs text-muted-foreground md:px-6">
          <span>Redline</span>
          <a href={REPO} className="underline-offset-4 hover:text-foreground hover:underline">
            Source on GitHub
          </a>
        </div>
      </footer>
    </main>
  );
}
