import * as React from "react"
import { cn } from "cn"
import { ChevronDownIcon } from "lucide-react"

/** The browser's own select, so it works with every keyboard, screen reader and phone. */
function NativeSelect({ className, ...props }: React.ComponentProps<"select">) {
  return (
    <span className="relative block">
      <select
        data-slot="native-select"
        className={cn(
          "h-11 w-full appearance-none rounded-lg border-[1.5px] border-input bg-card pr-10 pl-3.5 text-base text-card-foreground aria-invalid:border-destructive md:text-[0.9375rem]",
          className
        )}
        {...props}
      />
      <ChevronDownIcon aria-hidden className="pointer-events-none absolute top-1/2 right-3 size-4.5 -translate-y-1/2 text-muted-foreground" />
    </span>
  )
}

export { NativeSelect }
