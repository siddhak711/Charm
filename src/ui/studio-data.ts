// Hardcoded content for the design mockup. Nothing here talks to the agent.

export type DesignState = "empty" | "conversation" | "thinking" | "streaming" | "approval" | "secret";

export const STATES: { key: DesignState; label: string }[] = [
  { key: "empty", label: "Empty" },
  { key: "conversation", label: "Conversation" },
  { key: "thinking", label: "Thinking" },
  { key: "streaming", label: "Streaming" },
  { key: "approval", label: "Approval" },
  { key: "secret", label: "Secret" },
];

export type ActivityIcon = "calendar" | "search" | "mail" | "globe" | "file";

export interface Activity {
  id: string;
  icon: ActivityIcon;
  title: string;
  detail?: string;
  status: "running" | "done" | "failed";
}

export interface EmailApproval {
  question: string;
  to: string;
  subject: string;
  body: string;
}

export interface SecretAsk {
  site: string;
  label: string;
  reason: string;
}

export type Turn =
  | { id: string; role: "user"; text: string }
  | {
      id: string;
      role: "assistant";
      text: string;
      activities: Activity[];
      thinking?: boolean;
      streaming?: boolean;
      approval?: EmailApproval;
      secret?: SecretAsk;
    };

export const SUGGESTIONS = ["Plan my week from my calendar", "Catch me up on unread email", "Find a flight to Lisbon"];

export const CONNECTIONS = [
  { key: "gmail", label: "Gmail", connected: true },
  { key: "calendar", label: "Google Calendar", connected: true },
  { key: "drive", label: "Google Drive", connected: true },
  { key: "granola", label: "Granola", connected: false },
  { key: "linkedin", label: "LinkedIn", connected: false },
  { key: "browser", label: "Browser sign-ins", connected: true },
] as const;

export const VAULT = [
  { id: "v1", label: "TAP Air Portugal", site: "flytap.com" },
  { id: "v2", label: "GitHub token", site: "github.com" },
  { id: "v3", label: "Netlify", site: "app.netlify.com" },
];

const FLIGHTS = `I found three nonstop-or-one-stop options on **Dec 14** under $600. Your calendar is clear that day, but you have a 10:00 sync with Sam on the 15th.

| Airline | Departs | Arrives | Price |
| --- | --- | --- | --- |
| TAP Air Portugal | 6:40 pm | 2:55 pm +1 | $548 |
| United via EWR | 7:15 am | 7:30 am +1 | $571 |
| Lufthansa via FRA | 3:05 pm | 3:45 pm +1 | $589 |

TAP is the best fit: nonstop, cheapest, and you land with time to rest. Want me to book it?`;

const BASE: Turn[] = [
  { id: "u1", role: "user", text: "Find me a flight to Lisbon on the 14th, under $600, and check it doesn't clash with anything." },
  {
    id: "a1",
    role: "assistant",
    text: FLIGHTS,
    activities: [
      { id: "t1", icon: "calendar", title: "Checked your calendar for Dec 14 to 16", detail: "2 events found. Dec 15, 10:00: Weekly sync with Sam. Dec 16, 14:00: Dentist.", status: "done" },
      { id: "t2", icon: "search", title: "Searched flights from San Francisco to Lisbon", detail: "14 results, 3 under $600 on Dec 14.", status: "done" },
    ],
  },
  { id: "u2", role: "user", text: "Book the TAP one and let Sam know I'm out that week." },
];

const EMAIL: EmailApproval = {
  question: "Send this email to Sam?",
  to: "sam@example.com",
  subject: "Out the week of Dec 14",
  body: "Hi Sam,\n\nHeads up: I'll be in Lisbon the week of the 14th, so let's skip our sync on the 15th. I'll catch up async on anything urgent.\n\nThanks",
};

const REPLY = `Done. Your seat on **TAP 236** is booked for Dec 14 at 6:40 pm, and the confirmation is in your inbox. I also moved your Monday sync with Sam to the following week and sent the note.

Anything else for the trip? I can find a hotel near Chiado if you'd like.`;

export const STREAM_TEXT = REPLY;

export function turnsFor(state: DesignState): Turn[] {
  switch (state) {
    case "empty":
      return [];
    case "conversation":
      return BASE.slice(0, 2);
    case "thinking":
      return [...BASE, { id: "a2", role: "assistant", text: "", activities: [], thinking: true }];
    case "streaming":
      return [
        ...BASE,
        {
          id: "a2",
          role: "assistant",
          text: REPLY,
          streaming: true,
          activities: [
            { id: "t3", icon: "globe", title: "Booked TAP 236 on flytap.com", detail: "Seat 14A. Confirmation LX7Q2P.", status: "done" },
            { id: "t4", icon: "mail", title: "Sent an email to Sam", status: "done" },
            { id: "t5", icon: "calendar", title: "Moving your sync with Sam", status: "running" },
          ],
        },
      ];
    case "approval":
      return [
        ...BASE,
        {
          id: "a2",
          role: "assistant",
          text: "",
          activities: [
            { id: "t3", icon: "globe", title: "Booked TAP 236 on flytap.com", detail: "Seat 14A. Confirmation LX7Q2P.", status: "done" },
            { id: "t4", icon: "mail", title: "Drafted an email to Sam", status: "done" },
          ],
          approval: EMAIL,
        },
      ];
    case "secret":
      return [
        ...BASE,
        {
          id: "a2",
          role: "assistant",
          text: "",
          activities: [{ id: "t3", icon: "globe", title: "Opened the TAP sign-in page", status: "done" }],
          secret: { site: "flytap.com", label: "TAP Air Portugal password", reason: "I need to sign in to your TAP account to finish the booking." },
        },
      ];
  }
}
