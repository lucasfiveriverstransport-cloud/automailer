import { createContext, useContext } from "react";

// Everything the screens share: the program's state, toasts, tabs, and the little "signals"
// one screen uses to tell another that something changed (see App.jsx).
export const AppContext = createContext(null);
export const useApp = () => useContext(AppContext);
