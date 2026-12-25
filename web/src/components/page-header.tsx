import Link from "next/link";

/** The top of a page: its title, a sentence about it, and the main action, which lines up with the sheet's margin. */
export function PageHeader({
  back,
  title,
  action,
  children,
}: {
  back?: React.ReactNode;
  title: React.ReactNode;
  action?: React.ReactNode;
  children?: React.ReactNode;
}) {
  return (
    <div className="pt-4 pb-9 md:pt-6 md:pb-11">
      {back && <div className="mb-3 h-6">{back}</div>}
      <div className="grid gap-y-6 lg:grid-cols-[minmax(0,1fr)_var(--margin-w)] lg:items-end">
        <div>
          <h1 className="text-[clamp(2.375rem,4.8vw,3.75rem)] leading-[1.02] font-extrabold tracking-[-0.045em] wrap-anywhere">
            {title}
          </h1>
          {children && <div className="mt-3.5 max-w-[38rem] text-lg leading-[1.6]">{children}</div>}
        </div>
        {action && <div className="lg:pl-7">{action}</div>}
      </div>
    </div>
  );
}

export function BackLink({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <Link href={href} className="underline decoration-1 underline-offset-4 hover:decoration-2">
      {children}
    </Link>
  );
}
