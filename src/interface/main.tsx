// Layer 8: interface. The entry point that starts the app. Imports: ui.
// Add ?preview to the address for the design preview, which shows every state from made-up content.
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Charm, Studio } from "../ui";

const preview = new URLSearchParams(location.search).has("preview");

createRoot(document.getElementById("root")!).render(<StrictMode>{preview ? <Studio /> : <Charm />}</StrictMode>);
