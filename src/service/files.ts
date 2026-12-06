import { fileUrl } from "../providers";
import type { ToolCall } from "../providers";

// Tools that leave a file in the agent's files folder, and the argument naming it.
const MAKERS: Record<string, string[]> = {
  write_file: ["file_path", "path"],
  edit_file: ["file_path", "path"],
  write_pdf: ["output"],
  make_chart: ["output"],
};

export interface MadeFile {
  name: string;
  url: string;
}

// The file a finished tool call made, for a download button. Null for any other tool, or one that failed.
export function madeFile(tool: ToolCall): MadeFile | null {
  const keys = MAKERS[tool.name];
  if (!keys || tool.output === undefined || tool.status === "rejected" || /^error\b/i.test(tool.output.trim())) return null;
  // The tool's own report names the real path ("Wrote /report.pdf: ..."), even when the path was left to it.
  let path = /^Wrote (\/\S+?):/.exec(tool.output)?.[1] ?? "";
  if (!path) {
    try {
      const args = JSON.parse(tool.input) as Record<string, unknown>;
      path = keys.map((k) => args[k]).find((v): v is string => typeof v === "string" && v.trim() !== "") ?? "";
    } catch {
      return null;
    }
  }
  if (!path) return null;
  const clean = path.trim().replace(/^\/+/, "");
  return { name: clean.split("/").pop() ?? clean, url: fileUrl(clean) };
}
