import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";

import { SiteHeader } from "@/components/site-header";
import { ThemeProvider } from "@/components/theme-provider";
import { Toaster } from "@/components/ui/sonner";
import { env } from "@/lib/env";

import "./globals.css";

/** Recursive for text and code, cut down to the characters and styles used here (see brand.md). */
const text = localFont({ src: "./fonts/recursive-text.woff2", variable: "--recursive-text", weight: "400 900" });

export const metadata: Metadata = {
  metadataBase: new URL(env.appUrl()),
  title: { default: "Redline: catch bugs in pull requests before your reviewers do", template: "%s | Redline" },
  description: "An AI reviewer for GitHub that comments only on lines that are actually wrong, most with a fix you can commit in one click.",
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#BAE3F2" },
    { media: "(prefers-color-scheme: dark)", color: "#1C3C66" },
  ],
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    // next-themes sets the theme class before React loads, so the server and browser markup differ there.
    <html lang="en" suppressHydrationWarning className={`${text.variable} h-full antialiased`}>
      <body className="flex min-h-full flex-col">
        <ThemeProvider>
          <SiteHeader />
          {children}
          <Toaster />
        </ThemeProvider>
      </body>
    </html>
  );
}
