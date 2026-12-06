// Turns the agent's raw tool calls into short plain-language lines for the activity list.
import type { ToolCall } from "../runtime";

export type ActivityIcon = "calendar" | "search" | "mail" | "globe" | "file" | "clock" | "list" | "lock" | "tool" | "video" | "user" | "message";

export interface Described {
  icon: ActivityIcon;
  title: string;
}

type Args = Record<string, unknown>;

// The input is the tool's arguments as JSON, or plain text for a few tools (web search sends the query).
function parse(input: string): Args | string {
  try {
    const value: unknown = JSON.parse(input);
    if (value && typeof value === "object" && !Array.isArray(value)) return value as Args;
  } catch {
    // Plain text.
  }
  return input;
}

function pick(args: Args | string, ...keys: string[]): string {
  if (typeof args === "string") return args;
  for (const key of keys) {
    const value = args[key];
    if (typeof value === "string" && value.trim()) return value.trim();
    if (Array.isArray(value) && typeof value[0] === "string") return value.join(", ");
  }
  return "";
}

function site(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

const clip = (text: string, max = 60) => (text.length > max ? `${text.slice(0, max - 1).trimEnd()}…` : text);
const quote = (text: string) => (text ? ` “${clip(text)}”` : "");
const to = (text: string) => (text ? ` to ${clip(text, 40)}` : "");

// [running, done]: the line while the tool works, and once it has finished.
type Phrase = (args: Args | string) => [string, string];

const PHRASES: Record<string, [ActivityIcon, Phrase]> = {
  web_search: ["search", (a) => [`Searching the web for${quote(pick(a, "query"))}`, `Searched the web for${quote(pick(a, "query"))}`]],
  fetch_url: ["globe", (a) => [`Reading ${site(pick(a, "url")) || "a page"}`, `Read ${site(pick(a, "url")) || "a page"}`]],
  current_time: ["clock", () => ["Checking the time", "Checked the time"]],
  write_todos: ["list", () => ["Planning the steps", "Planned the steps"]],
  approval_test: ["tool", () => ["Running a test action", "Ran a test action"]],
  request_secret: ["lock", (a) => [`Asking for${quote(pick(a, "label"))}`, `Asked for${quote(pick(a, "label"))}`]],
  browser_open: ["globe", (a) => [`Opening ${site(pick(a, "url")) || "a page"}`, `Opened ${site(pick(a, "url")) || "a page"}`]],
  browser_read: ["globe", () => ["Reading the page", "Read the page"]],
  browser_click: ["globe", (a) => [`Clicking${quote(pick(a, "target", "label", "text"))}`, `Clicked${quote(pick(a, "target", "label", "text"))}`]],
  browser_confirm_action: ["globe", (a) => [`Pressing${quote(pick(a, "target", "label", "text"))}`, `Pressed${quote(pick(a, "target", "label", "text"))}`]],
  browser_type: ["globe", (a) => [`Typing into${quote(pick(a, "target", "field", "label"))}`, `Typed into${quote(pick(a, "target", "field", "label"))}`]],
  browser_fill_secret: ["lock", () => ["Signing in from your vault", "Signed in from your vault"]],
  browser_select: ["globe", (a) => [`Choosing${quote(pick(a, "option", "value"))}`, `Chose${quote(pick(a, "option", "value"))}`]],
  browser_upload: ["file", (a) => [`Uploading${quote(pick(a, "path", "file"))}`, `Uploaded${quote(pick(a, "path", "file"))}`]],
  browser_screenshot: ["globe", () => ["Taking a screenshot", "Took a screenshot"]],
  browser_back: ["globe", () => ["Going back a page", "Went back a page"]],
  browser_wait: ["globe", () => ["Waiting for the page", "Waited for the page"]],
  read_pdf: ["file", (a) => [`Reading${quote(pick(a, "path"))}`, `Read${quote(pick(a, "path"))}`]],
  write_pdf: ["file", (a) => [`Making a PDF${quote(pick(a, "output", "path"))}`, `Made a PDF${quote(pick(a, "output", "path"))}`]],
  make_chart: ["file", (a) => [`Drawing a chart${quote(pick(a, "title"))}`, `Drew a chart${quote(pick(a, "title"))}`]],
  read_file: ["file", (a) => [`Reading${quote(pick(a, "file_path", "path"))}`, `Read${quote(pick(a, "file_path", "path"))}`]],
  write_file: ["file", (a) => [`Writing${quote(pick(a, "file_path", "path"))}`, `Wrote${quote(pick(a, "file_path", "path"))}`]],
  edit_file: ["file", (a) => [`Editing${quote(pick(a, "file_path", "path"))}`, `Edited${quote(pick(a, "file_path", "path"))}`]],
  ls: ["file", () => ["Looking through your files", "Looked through your files"]],
  glob: ["file", () => ["Looking for files", "Looked for files"]],
  grep: ["search", (a) => [`Searching your files for${quote(pick(a, "pattern"))}`, `Searched your files for${quote(pick(a, "pattern"))}`]],
  send_email: ["mail", (a) => [`Sending an email${to(pick(a, "to"))}`, `Sent an email${to(pick(a, "to"))}`]],
  echo: ["tool", () => ["Reading your message", "Read your message"]],
  GMAIL_FETCH_EMAILS: ["mail", (a) => [`Checking your email${pick(a, "query") ? ` for${quote(pick(a, "query"))}` : ""}`, `Checked your email${pick(a, "query") ? ` for${quote(pick(a, "query"))}` : ""}`]],
  GMAIL_LIST_THREADS: ["mail", () => ["Checking your inbox", "Checked your inbox"]],
  GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID: ["mail", () => ["Opening an email", "Opened an email"]],
  GMAIL_CREATE_EMAIL_DRAFT: ["mail", (a) => [`Drafting an email${to(pick(a, "recipient_email", "to"))}`, `Drafted an email${to(pick(a, "recipient_email", "to"))}`]],
  GMAIL_SEND_EMAIL: ["mail", (a) => [`Sending an email${to(pick(a, "recipient_email", "to"))}`, `Sent an email${to(pick(a, "recipient_email", "to"))}`]],
  GOOGLECALENDAR_FIND_EVENT: ["calendar", () => ["Checking your calendar", "Checked your calendar"]],
  GOOGLECALENDAR_FIND_FREE_SLOTS: ["calendar", () => ["Looking for free time", "Found free time"]],
  GOOGLECALENDAR_CREATE_EVENT: ["calendar", (a) => [`Adding${quote(pick(a, "summary", "title"))} to your calendar`, `Added${quote(pick(a, "summary", "title"))} to your calendar`]],
  GOOGLECALENDAR_QUICK_ADD: ["calendar", (a) => [`Adding${quote(pick(a, "text"))} to your calendar`, `Added${quote(pick(a, "text"))} to your calendar`]],
  GOOGLECALENDAR_PATCH_EVENT: ["calendar", () => ["Updating an event", "Updated an event"]],
  GOOGLECALENDAR_DELETE_EVENT: ["calendar", () => ["Removing an event", "Removed an event"]],
  GOOGLEDRIVE_FIND_FILE: ["file", (a) => [`Searching Drive${pick(a, "query", "q") ? ` for${quote(pick(a, "query", "q"))}` : ""}`, `Searched Drive${pick(a, "query", "q") ? ` for${quote(pick(a, "query", "q"))}` : ""}`]],
  GOOGLEDRIVE_DOWNLOAD_FILE: ["file", () => ["Opening a Drive file", "Opened a Drive file"]],
  GOOGLEDRIVE_CREATE_FILE_FROM_TEXT: ["file", (a) => [`Creating${quote(pick(a, "file_name", "name"))} in Drive`, `Created${quote(pick(a, "file_name", "name"))} in Drive`]],
  GOOGLEDRIVE_CREATE_FOLDER: ["file", (a) => [`Creating a folder${quote(pick(a, "folder_name", "name"))}`, `Created a folder${quote(pick(a, "folder_name", "name"))}`]],
  GOOGLEDRIVE_EDIT_FILE: ["file", () => ["Editing a Drive file", "Edited a Drive file"]],
  GOOGLEDRIVE_TRASH_FILE: ["file", () => ["Moving a file to the trash", "Moved a file to the trash"]],
  GOOGLEDOCS_GET_DOCUMENT_PLAINTEXT: ["file", () => ["Reading a Google Doc", "Read a Google Doc"]],
  GRANOLA_MCP_LIST_MEETINGS: ["video", () => ["Checking your meetings", "Checked your meetings"]],
  GRANOLA_MCP_GET_MEETINGS: ["video", () => ["Reading meeting notes", "Read meeting notes"]],
  GRANOLA_MCP_SEARCH_MEETINGS: ["video", (a) => [`Searching meetings for${quote(pick(a, "query"))}`, `Searched meetings for${quote(pick(a, "query"))}`]],
  GRANOLA_MCP_GET_MEETING_TRANSCRIPT: ["video", () => ["Reading a meeting transcript", "Read a meeting transcript"]],
  messages_chats: ["message", (a) => [`Checking your messages${pick(a, "person") ? ` with${quote(pick(a, "person"))}` : ""}`, `Checked your messages${pick(a, "person") ? ` with${quote(pick(a, "person"))}` : ""}`]],
  messages_read: ["message", () => ["Reading a conversation", "Read a conversation"]],
  messages_search: ["message", (a) => [`Searching your messages for${quote(pick(a, "query"))}`, `Searched your messages for${quote(pick(a, "query"))}`]],
  GRANOLA_MCP_SEARCH_TRANSCRIPTS: ["video", (a) => [`Searching transcripts for${quote(pick(a, "query"))}`, `Searched transcripts for${quote(pick(a, "query"))}`]],
};

const SERVICES: [RegExp, ActivityIcon, string][] = [
  [/^GMAIL_/, "mail", "Gmail"],
  [/^GOOGLECALENDAR_/, "calendar", "Calendar"],
  [/^GOOGLEDRIVE_/, "file", "Drive"],
  [/^GOOGLEDOCS_/, "file", "Docs"],
  [/^GRANOLA_(MCP_)?/, "video", "Granola"],
  [/^(linkedin_|LINKEDIN_)/, "user", "LinkedIn"],
  [/^browser_/, "globe", "Browser"],
  [/^messages_/, "message", "Messages"],
];

// "GMAIL_FETCH_EMAILS" → "Gmail: fetch emails". "some_tool" → "Some tool".
function tidy(name: string): Described {
  for (const [pattern, icon, service] of SERVICES)
    if (pattern.test(name)) return { icon, title: `${service}: ${name.replace(pattern, "").replace(/_/g, " ").toLowerCase()}` };
  const words = name.replace(/_/g, " ").replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase();
  return { icon: "tool", title: words.charAt(0).toUpperCase() + words.slice(1) };
}

// "Sending an email…" → "send an email", for "Allow Charm to …?".
const BASE: Record<string, string> = {
  searching: "search", reading: "read", checking: "check", planning: "plan", running: "run", asking: "ask",
  opening: "open", clicking: "click", pressing: "press", typing: "type", signing: "sign", choosing: "choose",
  uploading: "upload", taking: "take", going: "go", waiting: "wait", making: "make", drawing: "draw",
  writing: "write", editing: "edit", looking: "look", drafting: "draft", sending: "send", adding: "add",
  updating: "update", removing: "remove", creating: "create", moving: "move",
};

export function request(tool: ToolCall): string {
  const { title } = describe(tool, false);
  const [first, ...rest] = title.replace(/…$/, "").split(" ");
  const base = BASE[first.toLowerCase()];
  if (base) return `Allow Charm to ${[base, ...rest].join(" ")}?`;
  return `Allow Charm to use ${title.replace(/…$/, "")}?`;
}

export function describe(tool: ToolCall, done: boolean): Described {
  const entry = PHRASES[tool.name];
  if (!entry) return tidy(tool.name);
  const [icon, phrase] = entry;
  const [running, finished] = phrase(parse(tool.input));
  return { icon, title: done ? finished : `${running}…` };
}

// The tool's arguments as label/value rows, for an approval card. Plain text input becomes one row.
export function fields(tool: ToolCall): [string, string][] {
  const args = parse(tool.input);
  if (typeof args === "string") return args.trim() ? [["Details", args]] : [];
  return Object.entries(args)
    .filter(([, value]) => value !== null && value !== undefined && value !== "")
    .map(([key, value]) => {
      const label = key.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
      return [label, typeof value === "string" ? value : JSON.stringify(value, null, 2)];
    });
}

// An email-shaped approval gets the email layout: To, Subject, then the body.
export function email(tool: ToolCall): { to: string; subject: string; body: string } | null {
  const args = parse(tool.input);
  if (typeof args === "string") return null;
  const to = pick(args, "recipient_email", "to");
  const body = pick(args, "body", "message_body");
  if (!to || !body) return null;
  return { to, subject: pick(args, "subject"), body };
}
