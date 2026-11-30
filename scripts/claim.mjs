#!/usr/bin/env node
// File claims between agents. An open pull request is the lock: it claims every
// file it changes plus every path listed in its claims block. See AGENTS.md.
//
//   npm run claim -- list                    show every active claim
//   npm run claim -- check <path>...         exit 1 if a path is claimed by another PR
//   npm run claim -- take <slug> <path>...   new branch + draft PR claiming the paths
//   npm run claim -- add <path>...           claim more paths on the current branch's PR
//   npm run claim -- verify <pr-number>      CI: fail if that PR overlaps an earlier PR
import { execFileSync } from "node:child_process";

const START = "<!-- claims:start -->";
const END = "<!-- claims:end -->";

const run = (cmd, args, opts = {}) =>
  execFileSync(cmd, args, { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], ...opts }).trim();
const gh = (...args) => run("gh", args);
const git = (...args) => run("git", args);
const fail = (message) => {
  console.error(message);
  process.exit(1);
};

const norm = (path) => path.trim().replace(/^\.\//, "").replace(/^`|`$/g, "");

function bodyClaims(body = "") {
  const from = body.indexOf(START);
  const to = body.indexOf(END);
  if (from === -1 || to === -1) return [];
  return body
    .slice(from + START.length, to)
    .split("\n")
    .map((line) => norm(line.replace(/^\s*[-*]\s*/, "")))
    .filter(Boolean);
}

const block = (paths) => `${START}\n${paths.map((p) => `- ${p}`).join("\n")}\n${END}`;

// A claim ending in "/" covers everything under that folder.
const overlaps = (a, b) => a === b || (a.endsWith("/") && b.startsWith(a)) || (b.endsWith("/") && a.startsWith(b));

function openClaims() {
  const prs = JSON.parse(gh("pr", "list", "--state", "open", "--limit", "200", "--json", "number,headRefName,title,body,files"));
  return prs.map((pr) => ({
    number: pr.number,
    branch: pr.headRefName,
    title: pr.title,
    paths: [...new Set([...(pr.files ?? []).map((f) => f.path), ...bodyClaims(pr.body)])],
  }));
}

function conflicts(paths, claims) {
  const found = [];
  for (const claim of claims)
    for (const theirs of claim.paths)
      for (const mine of paths)
        if (overlaps(mine, theirs)) found.push(`${mine} is claimed by #${claim.number} (${claim.branch})`);
  return [...new Set(found)];
}

const currentBranch = () => git("rev-parse", "--abbrev-ref", "HEAD");

const [command, ...args] = process.argv.slice(2);

if (command === "list") {
  const claims = openClaims();
  if (!claims.length) console.log("no active claims");
  for (const claim of claims) for (const path of claim.paths) console.log(`#${claim.number}\t${claim.branch}\t${path}`);
} else if (command === "check") {
  if (!args.length) fail("usage: claim check <path>...");
  const branch = currentBranch();
  const found = conflicts(args.map(norm), openClaims().filter((c) => c.branch !== branch));
  if (found.length) fail(found.join("\n"));
  console.log("free");
} else if (command === "take") {
  const [slug, ...paths] = args.map(norm);
  if (!slug || !paths.length) fail("usage: claim take <slug> <path>...");
  const found = conflicts(paths, openClaims());
  if (found.length) fail(`${found.join("\n")}\nnot claimed: pick other work or wait for that PR to merge`);
  git("fetch", "-q", "origin", "main");
  git("switch", "-q", "-c", slug, "origin/main");
  git("commit", "-q", "--allow-empty", "-m", `claim: ${slug}`);
  git("push", "-q", "-u", "origin", slug);
  console.log(gh("pr", "create", "--draft", "--head", slug, "--title", slug, "--body", `Work in progress.\n\n${block(paths)}`));
} else if (command === "add") {
  if (!args.length) fail("usage: claim add <path>...");
  const branch = currentBranch();
  const paths = args.map(norm);
  const found = conflicts(paths, openClaims().filter((c) => c.branch !== branch));
  if (found.length) fail(found.join("\n"));
  const body = gh("pr", "view", branch, "--json", "body", "-q", ".body");
  const all = [...new Set([...bodyClaims(body), ...paths])];
  const from = body.indexOf(START);
  const to = body.indexOf(END);
  const next = from !== -1 && to !== -1 ? body.slice(0, from) + block(all) + body.slice(to + END.length) : `${body}\n\n${block(all)}`;
  gh("pr", "edit", branch, "--body", next);
  console.log(`claimed: ${paths.join(", ")}`);
} else if (command === "verify") {
  const number = Number(args[0]);
  if (!number) fail("usage: claim verify <pr-number>");
  const claims = openClaims();
  const mine = claims.find((c) => c.number === number);
  if (!mine) fail(`#${number} is not an open pull request`);
  // The earlier pull request holds the claim.
  const found = conflicts(mine.paths, claims.filter((c) => c.number < number));
  if (found.length) fail(found.join("\n"));
  console.log("claims ok");
} else {
  fail("usage: claim <list|check|take|add|verify> ...");
}
