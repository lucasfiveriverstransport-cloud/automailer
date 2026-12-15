// The building blocks every page is made of.
import { useEffect, useId, useRef, useState, type ComponentProps, type ReactNode } from "react";
import { cn } from "cn";
import { Check, ChevronRight, ChevronsUpDown, CircleAlert, CircleCheck, FileUp, Info, LoaderCircle, Paperclip, Search, TriangleAlert, X } from "lucide-react";
import { useApp } from "../context";
import { fmt } from "../lib/api";
import { Button } from "./ui/button";
import { Checkbox } from "./ui/checkbox";
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "./ui/command";
import { Input } from "./ui/input";
import { Label } from "./ui/label";
import { Popover, PopoverContent, PopoverTrigger } from "./ui/popover";
import { Switch } from "./ui/switch";
import { Tooltip, TooltipContent, TooltipTrigger } from "./ui/tooltip";

/** A button that shows a spinner and cannot be pressed again while its job runs. Errors become a red message. */
export function BusyButton({ onClick, busyText, children, disabled, ...rest }:
  Omit<ComponentProps<typeof Button>, "onClick"> & { onClick: () => unknown; busyText?: string }) {
  const { toast } = useApp();
  const [busy, setBusy] = useState(false);
  return (
    <Button type="button" disabled={disabled || busy} {...rest}
      onClick={async () => {
        setBusy(true);
        try { await onClick(); } catch (e) { toast((e as Error).message, true); } finally { setBusy(false); }
      }}>
      {busy ? <><LoaderCircle className="animate-spin" />{busyText || "Working…"}</> : children}
    </Button>
  );
}

const NOTICE = {
  info: [Info, "border-info-line bg-info-soft [&>svg]:text-primary"],
  ok: [CircleCheck, "border-success-line bg-success-soft [&>svg]:text-success"],
  warn: [TriangleAlert, "border-warning-line bg-warning-soft [&>svg]:text-warning"],
  err: [CircleAlert, "border-danger-line bg-danger-soft [&>svg]:text-destructive"],
} as const;

export function Notice({ kind = "info", children, className, ...rest }: ComponentProps<"div"> & { kind?: keyof typeof NOTICE }) {
  const [Icon, look] = NOTICE[kind];
  return (
    <div role={kind === "err" ? "alert" : undefined} data-notice={kind} {...rest}
      className={cn("flex gap-2.5 rounded-md border px-3.5 py-2.5 text-[13px] leading-relaxed", look, className)}>
      <Icon className="mt-[3px] size-4 shrink-0" />
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

export function PageHeader({ title, sub, children }: { title: string; sub: string; children?: ReactNode }) {
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
      <div>
        <h1 className="text-[26px] leading-tight font-semibold tracking-[-0.02em]">{title}</h1>
        <p className="mt-1 text-muted-foreground">{sub}</p>
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </header>
  );
}

/** A white panel with a heading, and buttons on the right of it */
export function Panel({ title, sub, actions, children, className, flush = false, ...rest }:
  Omit<ComponentProps<"section">, "title"> & { title?: ReactNode; sub?: ReactNode; actions?: ReactNode; flush?: boolean }) {
  return (
    <section className={cn("rounded-xl border bg-card shadow-[0_1px_2px_rgb(15_23_42/0.04)]", className)} {...rest}>
      {title && (
        <div className={cn("flex flex-wrap items-start justify-between gap-x-4 gap-y-2 px-5 pt-4.5", flush && "pb-3.5")}>
          <div className="min-w-0">
            <h2 className="text-[15px] leading-6 font-semibold tracking-[-0.01em]">{title}</h2>
            {sub && <p className="text-[13px] text-muted-foreground">{sub}</p>}
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </div>
      )}
      {flush ? children : <div className="px-5 pt-4 pb-5">{children}</div>}
    </section>
  );
}

export const Hint = ({ className, ...rest }: ComponentProps<"p">) => (
  <p className={cn("text-[13px] leading-relaxed text-muted-foreground", className)} {...rest} />
);

/** A label above one box. `children` gets the id, so a click on the label goes to the box. */
export function Field({ title, optional, hint, className, children }:
  { title: ReactNode; optional?: boolean; hint?: ReactNode; className?: string; children: (id: string) => ReactNode }) {
  const id = useId();
  return (
    <div className={cn("min-w-0", className)}>
      <Label htmlFor={id} className="mb-1.5 text-[13px] leading-5 font-medium">
        {title}{optional && <span className="font-normal text-muted-foreground">optional</span>}
      </Label>
      {children(id)}
      {hint && <Hint className="mt-1.5">{hint}</Hint>}
    </div>
  );
}

export function TextField({ title, optional, hint, className, ...input }:
  Omit<ComponentProps<typeof Input>, "title"> & { title: ReactNode; optional?: boolean; hint?: ReactNode }) {
  return <Field title={title} optional={optional} hint={hint} className={className}>{(id) => <Input id={id} autoComplete="off" {...input} />}</Field>;
}

/** A switch with its name and a line of explanation */
export function SwitchRow({ title, hint, id, checked, onChange, disabled, children }:
  { title: ReactNode; hint?: ReactNode; id?: string; checked: boolean; onChange: (on: boolean) => void; disabled?: boolean; children?: ReactNode }) {
  const auto = useId();
  const useThis = id || auto;
  return (
    <div className="flex items-start justify-between gap-6 py-3">
      <div className="min-w-0">
        <label htmlFor={useThis} className={cn("block font-medium", disabled && "text-muted-foreground")}>{title}</label>
        {hint && <Hint>{hint}</Hint>}
        {children}
      </div>
      <Switch id={useThis} checked={checked} disabled={disabled} onCheckedChange={onChange} className="mt-0.5" />
    </div>
  );
}

/** true when Windows is set to show fewer animations (Settings > Accessibility > Visual effects) */
export const calmMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** a number that rolls smoothly to its new value instead of jumping */
export function CountUp({ n, ms = 600 }: { n: number; ms?: number }) {
  const [shown, setShown] = useState(calmMotion() ? n : 0);
  const at = useRef(shown);
  useEffect(() => {
    const from = at.current, start = performance.now();
    if (from === n || calmMotion() || document.hidden) { at.current = n; setShown(n); return undefined; }
    let raf = 0;
    const step = (t: number) => {
      const k = Math.min((t - start) / ms, 1);
      at.current = Math.round(from + (n - from) * (1 - (1 - k) ** 3));
      setShown(at.current);
      if (k < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [n, ms]);
  return <>{fmt(shown)}</>;
}

/** A row of figures, divided by thin lines */
export function Figures({ items, className }:
  { items: { n: number; text: string; tone?: "main" | "bad" }[]; className?: string }) {
  return (
    <dl className={cn("flex flex-wrap gap-y-4", className)}>
      {items.map(({ n, text, tone }, i) => (
        <div key={text} className={cn("min-w-28 flex-1 border-l pl-5", i === 0 && "border-l-0 pl-0")}>
          <dd className={cn("font-display text-2xl leading-8 font-semibold tracking-[-0.02em] tabular-nums",
            tone === "main" && "text-primary", tone === "bad" && n > 0 && "text-destructive")}><CountUp n={n} /></dd>
          <dt className="text-[13px] leading-snug text-muted-foreground">{text}</dt>
        </div>
      ))}
    </dl>
  );
}

/** Extra information, folded away until you click it */
export function More({ title, children, open, onToggle, className }:
  { title: ReactNode; children: ReactNode; open?: boolean; onToggle?: (open: boolean) => void; className?: string }) {
  return (
    <details open={open} className={cn("group/more", className)} onToggle={(e) => onToggle?.(e.currentTarget.open)}>
      <summary className="inline-flex list-none items-center gap-1.5 rounded-sm text-[13px] font-medium text-muted-foreground outline-none select-none hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/50 [&::-webkit-details-marker]:hidden">
        <ChevronRight className="size-3.5 transition-transform group-open/more:rotate-90" />{title}
      </summary>
      <div className="pt-3">{children}</div>
    </details>
  );
}

/** Help text with bullets or numbers */
export const Prose = ({ className, ...rest }: ComponentProps<"div">) => (
  <div {...rest} className={cn("space-y-2 text-[13px] leading-relaxed text-muted-foreground [&_b]:font-semibold [&_b]:text-foreground",
    "[&_code]:rounded [&_code]:bg-muted [&_code]:px-1 [&_code]:py-0.5 [&_code]:font-mono [&_code]:text-xs [&_code]:text-foreground",
    "[&_li]:pl-1 [&_ol]:list-decimal [&_ol]:space-y-1.5 [&_ol]:pl-5 [&_ul]:list-disc [&_ul]:space-y-1.5 [&_ul]:pl-5", className)} />
);

export function SearchBox({ className, ...rest }: ComponentProps<typeof Input>) {
  return (
    <div className={cn("relative", className)}>
      <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
      <Input type="search" autoComplete="off" className="pl-9" {...rest} />
    </div>
  );
}

export const Empty = ({ className, ...rest }: ComponentProps<"div">) => (
  <div className={cn("px-5 py-10 text-center text-muted-foreground", className)} {...rest} />
);

/** a small explanation when the mouse rests on something */
export const Tip = ({ text, children }: { text: ReactNode; children: ReactNode }) => (
  <Tooltip><TooltipTrigger asChild>{children}</TooltipTrigger><TooltipContent className="max-w-72">{text}</TooltipContent></Tooltip>
);

/** a dashed area to drop a file on, or click to choose one */
export function DropZone({ onFile, title, hint, accept }:
  { onFile: (f: File | undefined) => Promise<void>; title: string; hint: string; accept: string }) {
  const { guard } = useApp();
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  return (
    <>
      <button type="button" onClick={() => input.current?.click()} data-over={over || undefined}
        className="group flex w-full flex-col items-center rounded-lg border-2 border-dashed border-input px-6 py-8 text-center transition-colors outline-none hover:border-primary/60 hover:bg-info-soft focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 data-over:border-primary data-over:bg-info-soft"
        onDragEnter={(e) => { e.preventDefault(); setOver(true); }}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); guard(onFile)(e.dataTransfer.files[0]); }}>
        <span className="mb-3 grid size-10 place-items-center rounded-lg bg-muted text-muted-foreground transition-colors group-hover:bg-card group-hover:text-primary">
          <FileUp className="size-5" /></span>
        <span className="font-medium">{title}</span>
        <span className="mt-0.5 text-[13px] text-muted-foreground">{hint}</span>
      </button>
      <input type="file" className="hidden" accept={accept} ref={input}
        onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; guard(onFile)(f); }} />
    </>
  );
}

export function FileChip({ name, size, onRemove }: { name: string; size: number; onRemove: () => Promise<void> }) {
  const { guard } = useApp();
  return (
    <span className="inline-flex max-w-full items-center gap-2 rounded-md border bg-muted/50 py-1 pr-1 pl-2.5 text-[13px]">
      <Paperclip className="size-3.5 shrink-0 text-muted-foreground" />
      <span className="truncate">{name}</span>
      <span className="text-muted-foreground tabular-nums">{Math.ceil(size / 1024)} KB</span>
      <Button type="button" variant="ghost" size="icon-xs" aria-label={`Remove ${name}`} onClick={guard(onRemove)}><X /></Button>
    </span>
  );
}

/** A tick box that looks like a small button, with a count */
export function TickChip({ title, count, checked, onChange }:
  { title: ReactNode; count?: number; checked: boolean; onChange: (on: boolean) => void }) {
  return (
    <label className={cn("inline-flex min-h-8 items-center gap-2 rounded-md border px-2.5 py-1 text-[13px] font-medium transition-colors select-none",
      checked ? "border-primary/40 bg-info-soft" : "border-input bg-card text-muted-foreground hover:text-foreground")}>
      <Checkbox checked={checked} onCheckedChange={(v) => onChange(v === true)} />
      {title}
      {count !== undefined && <span className="font-normal text-muted-foreground tabular-nums">{fmt(count)}</span>}
    </label>
  );
}

export interface Option { value: string; title: string; side?: string; detail?: string }

/** A box that opens a list you can search by typing */
export function Combobox({ id, value, onChange, options, placeholder, searchHint, nothing }:
  { id?: string; value: string; onChange: (v: string) => void; options: Option[]; placeholder: string; searchHint: string; nothing: string }) {
  const [open, setOpen] = useState(false);
  const chosen = options.find((o) => o.value === value);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button id={id} type="button" role="combobox" aria-expanded={open}
          className="flex min-h-9 w-full items-center gap-3 rounded-md border border-input bg-card px-3 py-1.5 text-left text-sm shadow-xs transition-[color,box-shadow] outline-none hover:border-ring/60 focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50">
          {chosen ? (
            <>
              <span className="min-w-0 flex-1"><span className="block truncate font-medium">{chosen.title}</span>
                {chosen.detail && <span className="block truncate text-xs text-muted-foreground">{chosen.detail}</span>}</span>
              {chosen.side && <span className="shrink-0 text-muted-foreground tabular-nums">{chosen.side}</span>}
            </>
          ) : <span className="flex-1 text-muted-foreground">{placeholder}</span>}
          <ChevronsUpDown className="size-4 shrink-0 text-muted-foreground" />
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-(--radix-popover-trigger-width) min-w-72 p-0">
        <Command defaultValue={value} filter={(v, search) => (v.toLowerCase().includes(search.trim().toLowerCase()) ? 1 : 0)}>
          <CommandInput placeholder={searchHint} />
          <CommandList className="max-h-80">
            <CommandEmpty className="px-4 py-6 text-center text-sm text-muted-foreground">{nothing}</CommandEmpty>
            <CommandGroup>
              {options.map((o) => (
                <CommandItem key={o.value} value={o.value} onSelect={() => { onChange(o.value); setOpen(false); }} className="gap-3 px-2.5 py-2">
                  <Check className={cn("size-4", o.value === value ? "text-primary" : "opacity-0")} />
                  <span className="min-w-0 flex-1"><span className="block truncate">{o.title}</span>
                    {o.detail && <span className="block truncate text-xs text-muted-foreground">{o.detail}</span>}</span>
                  {o.side && <span className="text-muted-foreground tabular-nums">{o.side}</span>}
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}

/** An email address shown in full: too long for its column, it goes on after the "@" on the next line */
export function Address({ email }: { email: string }) {
  const at = email.indexOf("@") + 1;
  return <span className="block font-medium wrap-anywhere">{email.slice(0, at)}<wbr />{email.slice(at)}</span>;
}
