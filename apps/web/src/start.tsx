import "./index.css";

import { type ReactNode, StrictMode } from "react";
import { createRoot } from "react-dom/client";

/** Draw a page in place of the empty element in its HTML file. */
export function start(page: ReactNode): void {
  const root = document.getElementById("root");
  if (!root) throw new Error("the page has no element with the ID root");
  createRoot(root).render(<StrictMode>{page}</StrictMode>);
}
