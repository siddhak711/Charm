// Layer 8: interface. The entry point that starts the app. Imports: ui.
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "../ui";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
