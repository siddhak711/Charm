// Layer 8: interface. The entry point that starts the app. Imports: ui.
// The design mockup shows by default; add ?classic to the address for the wired chat.
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App, Studio } from "../ui";

const classic = new URLSearchParams(location.search).has("classic");

createRoot(document.getElementById("root")!).render(<StrictMode>{classic ? <App /> : <Studio />}</StrictMode>);
