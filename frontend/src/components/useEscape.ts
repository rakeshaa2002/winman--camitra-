import { useEffect, useRef } from "react";

/** Escape closes a window even when the keyboard is nowhere: a field that had it may be gone, or a pressed button switched off. */
export function useEscape(onClose: () => void) {
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !e.repeat && document.activeElement === document.body) close.current(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
}
