import { CircleCheckIcon, OctagonXIcon } from "lucide-react"
import { Toaster as Sonner, type ToasterProps } from "sonner"

import { useDark } from "@/lib/theme"

const Toaster = (props: ToasterProps) => (
  <Sonner
    theme={useDark() ? "dark" : "light"}
    className="toaster group"
    icons={{
      success: <CircleCheckIcon className="size-4 text-success" />,
      error: <OctagonXIcon className="size-4 text-destructive" />,
    }}
    style={
      {
        "--normal-bg": "var(--popover)",
        "--normal-text": "var(--popover-foreground)",
        "--normal-border": "var(--border)",
        "--border-radius": "calc(var(--radius) + 2px)",
        fontFamily: "inherit",
      } as React.CSSProperties
    }
    {...props}
  />
)

export { Toaster }
