import Link from "next/link";

import { PageHeader } from "@/components/page-header";
import { buttonVariants } from "@/components/ui/button";

export default function AccountNotFound() {
  return (
    <main className="wrap flex-1 pb-20">
      <PageHeader title="There's nothing here">
        <p>The link may be old, or it may be for an account you don&apos;t have access to.</p>
        <Link href="/dashboard" className={buttonVariants({ size: "lg", className: "mt-7" })}>
          Go to your accounts
        </Link>
      </PageHeader>
    </main>
  );
}
