import Link from "next/link";

import { PageHeader } from "@/components/page-header";
import { buttonVariants } from "@/components/ui/button";

export const metadata = { title: "Page not found" };

export default function NotFound() {
  return (
    <main className="wrap flex-1 pb-20">
      <PageHeader title="There's nothing here">
        <p>The link may be old or mistyped.</p>
        <Link href="/" className={buttonVariants({ size: "lg", className: "mt-7" })}>
          Go to the home page
        </Link>
      </PageHeader>
    </main>
  );
}
