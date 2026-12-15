import { useEffect, useState } from "react";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle } from "./ui/alert-dialog";

// "Are you sure?" in the app's own window. Use it like this:  if (!(await ask({ title: "…" }))) return;
interface Question { title: string; text?: string; yes?: string; no?: string; danger?: boolean }
type Open = Question & { answer: (yes: boolean) => void };
let show: (q: Open) => void = () => {};

export const ask = (q: Question) => new Promise<boolean>((resolve) => show({ ...q, answer: resolve }));

export function ConfirmHost() {
  const [q, setQ] = useState<Open | null>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    show = (next) => { setQ(next); setOpen(true); };
    return () => { show = () => {}; };
  }, []);
  const reply = (yes: boolean) => { setOpen(false); q?.answer(yes); };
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
