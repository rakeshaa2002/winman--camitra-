// A button that is switched off while it saves loses the focus, and the next key then goes to the browser: F12 would open its
// tools instead of closing the panel. A key pressed with nothing focused is handed to the panel or window on top.
import { useEffect } from "react";

export default function useLostKeys(...keys: string[]) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target !== document.body || !keys.includes(e.key)) return;
      const top = [...document.querySelectorAll<HTMLElement>(".overlay .drawer, .overlay .modal, .overlay .gst-window")].at(-1);
      if (top && !top.dispatchEvent(new KeyboardEvent("keydown", { key: e.key, repeat: e.repeat, bubbles: true, cancelable: true }))) e.preventDefault();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [keys.join()]); // eslint-disable-line react-hooks/exhaustive-deps
}
