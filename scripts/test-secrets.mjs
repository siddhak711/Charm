#!/usr/bin/env node
// Tests for catching secrets typed into chat (src/service/secrets.ts). It has no imports, so the project's own
// TypeScript compiler turns it into plain JavaScript in a temporary folder, and Node's test runner checks it.
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { test, after } from "node:test";
import assert from "node:assert/strict";

const out = mkdtempSync(join(tmpdir(), "charm-secrets-"));
after(() => rmSync(out, { recursive: true, force: true }));
execFileSync(
  process.platform === "win32" ? "npx.cmd" : "npx",
  ["tsc", "src/service/secrets.ts", "--outDir", out, "--module", "esnext", "--target", "es2022", "--skipLibCheck", "--ignoreConfig"],
  { stdio: "inherit" },
);
const { spotSecret, hasCardNumber, withoutSecret } = await import(pathToFileURL(join(out, "secrets.js")).href);

// What the model would receive after the user saves what was spotted, unchanged.
const sent = (text, label = "X") => {
  const spotted = spotSecret(text);
  assert.ok(spotted, `not caught: ${text}`);
  return withoutSecret(text, spotted, spotted.value, label);
};

test("passwords and keys are caught, with a guess at the site", () => {
  assert.deepEqual(
    { ...spotSecret("my github password is Hunter22!"), start: 0, end: 0 },
    { value: "Hunter22!", kind: "password", label: "Github login", domain: "github.com", start: 0, end: 0 },
  );
  assert.equal(spotSecret("log into notion.so, password: tr0ub4dor").domain, "notion.so");
  assert.equal(spotSecret("here's my key sk-proj-abcdefghijklmnopqrstuvwxyz123456").label, "OpenAI API key");
  assert.equal(spotSecret("use ghp_abcdefghijklmnopqrstuvwxyz0123456789 please").domain, "github.com");
  assert.equal(spotSecret("the api key is AbCdEf0123456789XyZ").kind, "api_key");
});

test("ordinary talk about passwords is not caught", () => {
  for (const text of [
    "what's a good password manager?",
    "reset my password please",
    "my password is wrong.",
    "I think my password is expired, can you check",
    "store my GitHub password for later",
  ])
    assert.equal(spotSecret(text), null, text);
});

test("no part of the secret reaches the message", () => {
  // Everything to the end of the line is held back: punctuation can be part of a passphrase.
  assert.equal(sent("my netflix password is Cheese-77! can you remember it"), 'my netflix password is [saved in the vault as "X"]');
  assert.equal(spotSecret("my netflix password is Cheese-77! can you remember it").value, "Cheese-77!");
  const phrase = sent("my password is purple otter, quilt seven! use it for the bank");
  assert.equal(phrase, 'my password is [saved in the vault as "X"]');
  assert.ok(!/otter|quilt|seven/.test(phrase));
  // The form's guess stops where the sentence seems to.
  assert.equal(spotSecret("my password is correct horse battery staple, ok").value, "correct horse battery staple");
  // A passphrase whose first word reads like talk about a password is still held.
  assert.ok(spotSecret("my password is correct horse battery staple"));
  assert.equal(sent("pw: hunter22.\nThanks"), 'pw: [saved in the vault as "X"]\nThanks');
});

test("what the user corrects in the form is what leaves the message", () => {
  const text = "my password is hunter22 and it is hunter22 everywhere";
  const spotted = spotSecret(text);
  // The user shortened it in the form. The held-back span still goes, and so does every copy of what was saved.
  const out = withoutSecret(text, spotted, "hunt", "X");
  assert.ok(!out.includes("hunter22"), out);
  // Saved as a short word that happens to be in the message: the span still goes, the word stays.
  assert.ok(!withoutSecret("my password is hunter22 ok", spotSecret("my password is hunter22 ok"), "ok", "X").includes("hunter22"));
  // Saved longer than what was held back, running onto the next line: all of it goes, as one marker.
  const two = "pw: alpha beta\ngamma delta. thanks";
  assert.equal(withoutSecret(two, spotSecret(two), "alpha beta\ngamma delta", "X"), 'pw: [saved in the vault as "X"]. thanks');
});

test("card numbers are recognised and other long numbers are not", () => {
  assert.equal(hasCardNumber("pay with 4242 4242 4242 4242"), true);
  assert.equal(hasCardNumber("4111-1111-1111-1111"), true);
  assert.equal(hasCardNumber("call 212 555 0199"), false);
  assert.equal(hasCardNumber("order 1234567890123"), false);
});
