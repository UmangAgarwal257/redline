import { Button as ButtonPrimitive } from "@base-ui/react/button"
import { cva, type VariantProps } from "class-variance-authority"
import { cn } from "cn"

const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 rounded-lg font-semibold whitespace-nowrap transition-[background-color,color,opacity,translate] duration-100 select-none active:not-aria-[haspopup]:translate-y-px disabled:pointer-events-none disabled:opacity-50 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
  {
    variants: {
      variant: {
        default: "bg-primary text-primary-foreground hover:bg-primary/85",
        outline: "border-[1.5px] border-current hover:bg-foreground/8 aria-pressed:bg-foreground/8",
        secondary: "bg-secondary text-secondary-foreground hover:bg-foreground/12",
        ghost: "hover:bg-foreground/8",
        destructive: "border-[1.5px] border-current text-destructive hover:bg-destructive/8",
        link: "underline decoration-[1.5px] underline-offset-4 hover:decoration-[2.5px]",
      },
      size: {
        default: "h-10 px-4 text-[0.9375rem]",
        lg: "h-12 px-5.5 text-base",
        icon: "size-10",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  }
)

function Button({
  className,
  variant = "default",
  size = "default",
  ...props
}: ButtonPrimitive.Props & VariantProps<typeof buttonVariants>) {
  return (
    <ButtonPrimitive
      data-slot="button"
      className={cn(buttonVariants({ variant, size, className }))}
      {...props}
    />
  )
}

export { Button, buttonVariants }
