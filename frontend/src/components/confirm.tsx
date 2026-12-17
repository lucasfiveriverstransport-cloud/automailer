import { useEffect, useState } from "react";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle } from "./ui/alert-dialog";

// "Are you sure?" in the app's own window. Use it like this:  if (!(await ask({ title: "…" }))) return;
interface Question { title: string; text?: string; yes?: string; no?: string; danger?: boolean }
type Open = Question & { answer: (yes: boolean) => void };
let show: (q: Open) => void = () => {};
let current: Open | null = null; // the box on the screen now, if any

export const ask = (q: Question) => new Promise<boolean>((resolve) => show({ ...q, answer: resolve }));
/** the box on the screen now: its title and the words on its two buttons */
export const openBox = () => current && { title: current.title, yes: current.yes || "OK", no: current.no || "Cancel" };
/** "no" said to Chomu: the same as pressing the box's "Not yet" (never its yes button: that one needs your click) */
export const sayNo = () => { const q = current; if (q) { current = null; closeBox(); q.answer(false); } };
let closeBox: () => void = () => {};

export function ConfirmHost() {
  const [q, setQ] = useState<Open | null>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    show = (next) => { current = next; setQ(next); setOpen(true); };
    closeBox = () => setOpen(false);
    return () => { show = () => {}; closeBox = () => {}; current = null; };
  }, []);
  const reply = (yes: boolean) => {
    setOpen(false);
    if (q && current === q) { current = null; q.answer(yes); }
  };
  return (
    <AlertDialog open={open} onOpenChange={(o) => { if (!o && open) reply(false); }}>
      {q && (
        <AlertDialogContent id="confirmBox">
          <AlertDialogHeader>
            <AlertDialogTitle>{q.title}</AlertDialogTitle>
            <AlertDialogDescription className="leading-relaxed whitespace-pre-line">{q.text}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel onClick={(e) => { e.preventDefault(); reply(false); }}>{q.no || "Cancel"}</AlertDialogCancel>
            <AlertDialogAction variant={q.danger ? "destructive" : "default"} onClick={(e) => { e.preventDefault(); reply(true); }}>
              {q.yes || "OK"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      )}
    </AlertDialog>
  );
}
