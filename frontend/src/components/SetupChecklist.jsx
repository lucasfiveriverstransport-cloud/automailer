import { useApp } from "../context.js";
import { fmt } from "../lib.js";

// "Getting ready": shown until the lists, the mailbox, the sign-in and a template are all set up.
export default function SetupChecklist() {
  const { st, showTab } = useApp();
  if (!st) return null;
  const items = [
    [!!(st.list || st.customers),
      st.list ? `Carrier list loaded: ${fmt(st.list.ports)} port${st.list.ports === 1 ? "" : "s"}, ${fmt(st.list.unique_emails)} email addresses.`
        : st.customers ? `Customer list loaded: ${fmt(st.customers.unique_emails)} email addresses.`
          : "Add your carrier list (Carrier list tab) or customer list (Customer list tab): an Excel or CSV file.", "list"],
    [st.ids_ok, st.ids_ok ? `${st.provider_name} app connected.`
      : `Connect the ${st.provider_name} app: paste its two codes in Settings (one time).`, "settings"],
    [!!st.user || st.user_offline, st.user ? `Signed in as ${st.user.email}.` : st.user_offline ? "Sign-in: checked again when the internet is back." : `Sign in to ${st.provider_name} (Settings tab).`, "settings"],
    [st.templates_ready.length > 0, st.templates_ready.length ? "An email template is ready."
      : "Put your details into an email template (Templates & signature tab).", "templates"],
  ];
  if (items.every((i) => i[0])) return null;
  return (
    <section id="setupCard" className="card">
      <h2>Getting ready</h2>
      <ul className="checklist" id="checklist">
        {items.map(([done, text, tab]) => (
          <li key={text}>
            <span className={"mark " + (done ? "done" : "todo")}>{done ? "✓" : "!"}</span>
            <span>{text} {!done && <button className="btn link" type="button" onClick={() => showTab(tab)}>Go there</button>}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
