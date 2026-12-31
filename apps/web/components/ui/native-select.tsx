import { ChevronDown } from "lucide-react"
import * as React from "react"
import { cn } from "cn"

/**
 * The browser's own dropdown, dressed like Input. Its built-in arrow sits against the right edge
 * whatever the padding, so it's hidden and drawn here instead. `className` sizes the whole field.
 */
function NativeSelect({ className, ...props }: React.ComponentProps<"select">) {
  return (
    <div className={cn("relative w-full min-w-0 sm:w-fit", className)}>
      <select
        data-slot="native-select"
        className="h-8 w-full min-w-0 appearance-none truncate rounded-lg border border-input bg-transparent py-1 pr-8 pl-2.5 text-base text-foreground transition-colors outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-3 aria-invalid:ring-destructive/20 md:text-sm dark:bg-input/30 dark:aria-invalid:border-destructive/50 dark:aria-invalid:ring-destructive/40"
        {...props}
      />
      <ChevronDown aria-hidden className="pointer-events-none absolute top-1/2 right-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
    </div>
  )
}

export { NativeSelect }
