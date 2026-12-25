import { cn } from "cn";
import localFont from "next/font/local";

import { Tally } from "@/components/pen";
import { Proof } from "@/components/proof";
import { buttonVariants } from "@/components/ui/button";
import { installUrl } from "@/lib/env";
import { PROVIDERS } from "@/lib/providers";

/** Recursive's handwriting, for the pen's own words. Only this page uses it, so only this page loads it. */
const pen = localFont({ src: "./fonts/recursive-pen.woff2", variable: "--recursive-pen", weight: "400 700" });

const REPO = "https://github.com/UmangAgarwal257/redline";
const ACCURACY = `${REPO}/blob/main/agent/evals/README.md`;
const SETUP = `${REPO}/blob/main/docs/setup.md`;
const CONFIGURATION = `${REPO}/blob/main/docs/configuration.md`;

const COMMANDS = [
  ["/review", "A fresh review of the whole pull request"],
  ["/ask", "An answer about the change. Reply to one of Redline's comments to ask about that line."],
  ["/describe", "The pull request description, rewritten"],
  ["/improve", "Suggestions that aren't bugs: readability, performance, idioms"],
  ["/test", "Unit tests for the changed code, in the framework your repository already uses"],
  ["/docs", "Doc comments for the functions you changed"],
  ["/changelog", "A changelog entry"],
];

const KEY_FACTS = [
  {
    title: "You pay your AI provider directly",
    body: "With Claude Sonnet 5.6, reviewing a small pull request has cost 1 to 4 cents, and one with 2,750 new lines cost 38 cents. Set a monthly limit, and Redline stops when it gets there.",
  },
  {
    title: "Your code goes only to the provider you pick",
    body: "Redline downloads the repository to review a pull request, then deletes that copy.",
  },
  {
    title: "Your key is stored encrypted",
    body: "It's never shown again, not even to you. Uninstall Redline and the key is deleted, along with your settings and history.",
  },
];

const STEPS = [
  {
    title: "Install Redline",
    body: "Pick the repositories it should review. It asks to read code, comment on pull requests and set a status check.",
  },
  { title: "Add your AI key", body: "Sign in here, open your account and paste the key. Redline checks it with your provider first." },
  {
    title: "Open a pull request",
    body: "The review usually arrives within a minute or two. Push more commits and Redline looks only at what changed.",
  },
];

const link = "underline decoration-1 underline-offset-4 hover:decoration-2";

export default function Home() {
  const install = installUrl();
  const providers = new Intl.ListFormat("en").format(PROVIDERS.map((p) => p.label));

  return (
    <main className={cn(pen.variable, "flex-1")}>
      <div className="wrap">
        <div className="pt-8 pb-10 md:pt-10 md:pb-12">
          <h1 className="text-[clamp(2.625rem,6.35vw,5.25rem)] leading-[0.98] font-extrabold tracking-[-0.048em] text-balance">
            Catch bugs in pull requests before your reviewers do.
          </h1>
          <div className="mt-7 grid gap-7 lg:grid-cols-[minmax(0,1fr)_var(--margin-w)] lg:items-end lg:gap-0">
            <p className="max-w-[38rem] text-lg leading-[1.6]">
              Redline reads each pull request and the code around it, then comments only on lines that are actually wrong, most
              with a fix you can commit in one click. When it finds nothing, it says nothing.
            </p>
            <div className="lg:pl-7">
              <a href={install ?? "/auth/login"} className={buttonVariants({ size: "lg" })}>
                {install ? "Install on GitHub" : "Sign in with GitHub"}
              </a>
            </div>
          </div>
        </div>

        <div className="sheet pb-20 md:pb-26">
          <Proof
            source={
              <>
                A real comment, from a{" "}
                <a href={`${REPO}/pull/1`} className={cn(link, "text-foreground")}>
                  test pull request
                </a>{" "}
                with a bug planted in Redline&apos;s own code.
              </>
            }
          />

          <Section
            id="accuracy"
            title="Tested on 199 pull requests from real open-source projects"
            note={
              <>
                <p>
                  Each stroke is one pull request. The real bugs were once fixed in projects like gson, dayjs and ripgrep, and put
                  back for the test.
                </p>
                <p>A catch counts only if two AI judges agree that the comment describes the bug, or a person settles it.</p>
                <p>Tested in Python, JavaScript, TypeScript, Go, Rust and Java, with Claude Sonnet 5.6.</p>
                <p>
                  <a href={ACCURACY} className={cn(link, "text-foreground")}>
                    How we measured, and where Redline falls short
                  </a>
                </p>
              </>
            }
          >
            <div className="space-y-12">
              <Result text="It caught 48 of 59 real bugs.">
                <Tally total={59} marked={48} label="59 strokes, 48 of them red" />
              </Result>
              <Result text="It raised a false alarm on 1 of 35 pull requests that had no bug.">
                <Tally total={35} marked={1} label="35 strokes, 1 of them red" />
              </Result>
              <p className="max-w-[60ch]">
                The other 105 had a small bug planted in real code, and it caught 88% of those. Of all its comments, 94% pointed at
                a real problem.
              </p>
            </div>
          </Section>

          <Section
            id="commands"
            title="Ask for more in a comment"
            note={
              <p>
                Commands work for people with write access to the repository. When anyone else opens a pull request, Redline waits
                for one of you to comment <code className="text-foreground">/review</code>, so strangers can&apos;t spend your money.
              </p>
            }
          >
            <dl>
              {COMMANDS.map(([command, text]) => (
                <div key={command} className="grid gap-x-6 gap-y-1 border-t py-3.5 last:border-b sm:grid-cols-[9.5rem_minmax(0,1fr)]">
                  <dt className="font-mono font-bold">{command}</dt>
                  <dd className="text-muted-foreground">{text}</dd>
                </div>
              ))}
            </dl>
          </Section>

          <Section id="key" title="It runs on your own AI key" note={<p>Works with keys from {providers}.</p>}>
            <dl className="space-y-8">
              {KEY_FACTS.map((f) => (
                <div key={f.title} className="max-w-[60ch]">
                  <dt className="text-lg font-bold tracking-[-0.01em]">{f.title}</dt>
                  <dd className="mt-1.5 text-muted-foreground">{f.body}</dd>
                </div>
              ))}
            </dl>
          </Section>

          <Section
            id="setup"
            title="Set it up in three steps"
            note={
              <>
                <p>Redline works on personal accounts, not organizations.</p>
                <p>
                  Rather run your own copy? Follow the{" "}
                  <a href={SETUP} className={cn(link, "text-foreground")}>
                    setup guide
                  </a>
                  . It takes about 15 minutes.
                </p>
              </>
            }
          >
            <ol className="space-y-8">
              {STEPS.map((s, i) => (
                <li key={s.title} className="grid max-w-[64ch] grid-cols-[2.5rem_minmax(0,1fr)]">
                  <span aria-hidden className="text-lg font-bold tabular-nums">
                    {i + 1}
                  </span>
                  <div>
                    <h3 className="text-lg font-bold tracking-[-0.01em]">{s.title}</h3>
                    <p className="mt-1.5 text-muted-foreground">{s.body}</p>
                  </div>
                </li>
              ))}
            </ol>
            {install && (
              <a href={install} className={buttonVariants({ size: "lg", className: "mt-10 sm:ml-10" })}>
                Install on GitHub
              </a>
            )}
          </Section>
        </div>
      </div>

      <footer className="wrap flex flex-wrap items-center gap-x-7 gap-y-3 py-10 text-[0.9375rem]">
        <a href={REPO} className={link}>
          Source code
        </a>
        <a href={ACCURACY} className={link}>
          How accurate is it?
        </a>
        <a href={CONFIGURATION} className={link}>
          Settings per repository
        </a>
      </footer>
    </main>
  );
}

/** One part of the sheet, with its note in the margin beside the heading. */
function Section({ id, title, note, children }: { id: string; title: string; note: React.ReactNode; children: React.ReactNode }) {
  return (
    <section aria-labelledby={id} className="sheet-row pt-20 md:pt-26">
      <div className="px-4 md:px-10 lg:pr-16">
        <h2 id={id} className="max-w-[30ch] text-[clamp(1.75rem,3.2vw,2.5rem)] leading-[1.1] font-extrabold tracking-[-0.035em] text-balance">
          {title}
        </h2>
        <div className="mt-10">{children}</div>
      </div>
      <div className="mt-10 space-y-3 px-4 text-sm leading-6 text-muted-foreground md:px-10 lg:mt-2 lg:px-7">{note}</div>
    </section>
  );
}

function Result({ text, children }: { text: string; children: React.ReactNode }) {
  return (
    <div>
      <p className="text-lg font-bold tracking-[-0.01em] text-balance">{text}</p>
      <div className="mt-4">{children}</div>
    </div>
  );
}
