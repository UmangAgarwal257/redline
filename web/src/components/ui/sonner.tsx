"use client"

import { useTheme } from "next-themes"
import { Toaster as Sonner, type ToasterProps } from "sonner"

/** Short confirmations, in ink so they stand out on both the board and the sheet. */
function Toaster(props: ToasterProps) {
  const { theme = "system" } = useTheme()

  return (
    <Sonner
      theme={theme as ToasterProps["theme"]}
      style={
        {
          fontFamily: "inherit",
          "--normal-bg": "var(--foreground)",
          "--normal-text": "var(--card)",
          "--normal-border": "var(--foreground)",
          "--border-radius": "var(--radius)",
        } as React.CSSProperties
      }
      toastOptions={{ classNames: { toast: "text-[0.9375rem]! leading-6 font-medium" } }}
      {...props}
    />
  )
}

export { Toaster }
