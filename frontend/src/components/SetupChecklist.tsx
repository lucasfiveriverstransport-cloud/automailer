import { Check, CircleDashed } from "lucide-react";
import { useApp } from "../context";
import { fmt, plural } from "../lib/api";
import type { TabName } from "../lib/types";
import { Panel } from "./shared";
import { Button } from "./ui/button";

// "Getting ready": shown until the lists, the mailbox, the sign-in and a template are all set up.
export default function SetupChecklist() {
  const { st, showTab } = useApp();
  if (!st) return null;
  const items: [boolean, string, TabName][] = [
    [!!(st.list || st.customers),
      st.list ? `Carrier list loaded: ${fmt(st.list.ports)} ${plural(st.list.ports, "port", "ports")}, ${fmt(st.list.unique_emails)} email addresses.`
        : st.customers ? `Customer list loaded: ${fmt(st.customers.unique_emails)} email addresses.`
          : "Add your carrier list or customer list: an Excel or CSV file.", "list"],
    [st.ids_ok, st.ids_ok ? `${st.provider_name} app connected.`
      : `Connect the ${st.provider_name} app: paste its two codes in Settings (one time).`, "settings"],
    [!!st.user || st.user_offline, st.user ? `Signed in as ${st.user.email}.`
      : st.user_offline ? "Sign-in: checked again when the internet is back." : `Sign in to ${st.provider_name}.`, "settings"],
    [st.templates_ready.length > 0, st.templates_ready.length ? "An email template is ready."
      : "Put your details into an email template.", "templates"],
  ];
  const left = items.filter((i) => !i[0]).length;
  if (!left) return null;
  return (
    <Panel id="setupCard" title="Getting ready" sub={`${left} ${plural(left, "step", "steps")} left before you can send.`} className="mb-6">
      <ul className="divide-y">
        {items.map(([done, text, tab]) => (
          <li key={text} className="flex items-center gap-3 py-2.5">
            {done ? <Check className="size-4 shrink-0 text-success" /> : <CircleDashed className="size-4 shrink-0 text-warning" />}
            <span className={done ? "flex-1 text-muted-foreground" : "flex-1 font-medium"}>{text}</span>
            {!done && <Button type="button" size="sm" variant="outline" onClick={() => showTab(tab)}>Go there</Button>}
          </li>
        ))}
      </ul>
    </Panel>
  );
}
