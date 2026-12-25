import { PageHeader } from "@/components/page-header";
import { buttonVariants } from "@/components/ui/button";

export const metadata = { title: "Sign-in didn't finish" };

export default function SignInFailed() {
  return (
    <main className="wrap flex-1 pb-20">
      <PageHeader title="Sign-in didn't finish">
        <p>GitHub didn&apos;t confirm the sign-in, or it took longer than 10 minutes. Nothing was changed.</p>
        <a href="/auth/login" className={buttonVariants({ size: "lg", className: "mt-7" })}>
          Sign in with GitHub
        </a>
      </PageHeader>
    </main>
  );
}
