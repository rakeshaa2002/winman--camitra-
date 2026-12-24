import type { Hit } from "../types";
import { pickHint } from "./Finder";

/** The sheet of a return, opened at the place an answer names (read by Sheet from ?go=). */
export const goLink = (compId: number, h: Hit) => `/computations/${compId}?go=${encodeURIComponent(JSON.stringify({ place: h.place, hint: pickHint(h) }))}`;
