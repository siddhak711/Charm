// A small Markdown renderer for agent replies: headings, lists, tables, code,
// bold, italic, links. Builds React elements only, so reply text can never
// inject HTML. Written in-house to avoid a dependency; swap for a library if
// replies need more (nested lists, images).
import type { ReactNode } from "react";

const INLINE = /(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|(\*[^*\s][^*\n]*\*)|(\[[^\]\n]+\]\((https?:\/\/[^\s)]+)\))/g;

function inline(text: string, key: string): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  let n = 0;
  for (const match of text.matchAll(INLINE)) {
    const token = match[0];
    const k = `${key}.${n++}`;
    if (match.index > last) out.push(text.slice(last, match.index));
    if (match[1]) out.push(<code key={k}>{token.slice(1, -1)}</code>);
    else if (match[2]) out.push(<strong key={k}>{inline(token.slice(2, -2), k)}</strong>);
    else if (match[3]) out.push(<em key={k}>{inline(token.slice(1, -1), k)}</em>);
    else
      out.push(
        <a key={k} href={match[5]} target="_blank" rel="noreferrer noopener">
          {inline(token.slice(1, token.indexOf("](")), k)}
        </a>,
      );
    last = match.index + token.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

const FENCE = /^\s*```/;
const HEADING = /^(#{1,6})\s+(.*)$/;
const ITEM = /^\s*(?:[-*+]|(\d+)[.)])\s+(.*)$/;
const ROW = /^\s*\|.*\|\s*$/;
const DIVIDER = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;

const cells = (row: string) => row.trim().replace(/^\||\|$/g, "").split("|").map((cell) => cell.trim());

export function Markdown({ text }: { text: string }) {
  const lines = text.split("\n");
  const blocks: ReactNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const key = `b${blocks.length}`;

    if (FENCE.test(line)) {
      const code: string[] = [];
      for (i++; i < lines.length && !FENCE.test(lines[i]); i++) code.push(lines[i]);
      i++; // the closing fence, or past the end while the reply is still streaming
      blocks.push(
        <pre key={key}>
          <code>{code.join("\n")}</code>
        </pre>,
      );
    } else if (HEADING.test(line)) {
      const [, marks, title] = line.match(HEADING)!;
      const Tag = marks.length <= 2 ? "h3" : "h4";
      blocks.push(<Tag key={key}>{inline(title, key)}</Tag>);
      i++;
    } else if (ROW.test(line) && i + 1 < lines.length && DIVIDER.test(lines[i + 1])) {
      const head = cells(line);
      const rows: string[][] = [];
      for (i += 2; i < lines.length && ROW.test(lines[i]); i++) rows.push(cells(lines[i]));
      blocks.push(
        <table key={key}>
          <thead>
            <tr>
              {head.map((cell, c) => (
                <th key={c}>{inline(cell, `${key}.h${c}`)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, r) => (
              <tr key={r}>
                {row.map((cell, c) => (
                  <td key={c}>{inline(cell, `${key}.${r}.${c}`)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>,
      );
    } else if (ITEM.test(line)) {
      const ordered = line.match(ITEM)![1] !== undefined;
      const items: string[] = [];
      for (; i < lines.length && ITEM.test(lines[i]); i++) items.push(lines[i].match(ITEM)![2]);
      const List = ordered ? "ol" : "ul";
      blocks.push(
        <List key={key}>
          {items.map((item, n) => (
            <li key={n}>{inline(item, `${key}.${n}`)}</li>
          ))}
        </List>,
      );
    } else if (line.trim() === "") {
      i++;
    } else {
      const para: string[] = [];
      for (
        ;
        i < lines.length &&
        lines[i].trim() !== "" &&
        !FENCE.test(lines[i]) &&
        !HEADING.test(lines[i]) &&
        !ITEM.test(lines[i]) &&
        !(ROW.test(lines[i]) && i + 1 < lines.length && DIVIDER.test(lines[i + 1]));
        i++
      )
        para.push(lines[i]);
      blocks.push(<p key={key}>{inline(para.join("\n"), key)}</p>);
    }
  }

  return <>{blocks}</>;
}
