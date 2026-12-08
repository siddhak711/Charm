// Stages the demo video's opening: drops a Brightspace "new assignment" note into the running agent's inbox,
// exactly as the Brightspace watcher would, so Charm speaks first without waiting for a real due date.
//   npm run demo -- "Problem Set 4" --course "Operations Management" --due "Fri Dec 11, 11:59 PM"
const args = process.argv.slice(2);
const flag = (name, fallback) => {
  const at = args.indexOf(`--${name}`);
  return at === -1 ? fallback : args[at + 1];
};
const title = args.find((arg, i) => !arg.startsWith("--") && !args[i - 1]?.startsWith("--")) ?? "Problem Set";
const course = flag("course", "Operations Management");
const due = flag("due", "Fri, 11:59 PM");
const port = process.env.CHARM_AGENT_PORT ?? "8125";

const note = {
  source: "brightspace",
  sender: course,
  title,
  text: `New on Brightspace: ${title}, ${due}. Course: ${course}.`,
};
const response = await fetch(`http://127.0.0.1:${port}/inbox`, {
  method: "POST",
  headers: { "content-type": "application/json" },
  body: JSON.stringify(note),
}).catch(() => null);
if (!response?.ok) {
  console.error(`demo: the agent on port ${port} did not take the note. Is npm run dev running?`);
  process.exit(1);
}
console.log(`demo: posted "${note.text}" (note ${(await response.json()).id})`);
