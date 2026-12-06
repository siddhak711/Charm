// Secrets typed into a chat message. Caught before the message is sent, so they go to the vault, not the model.

export interface SpottedSecret {
  value: string;
  kind: "password" | "api_key";
  label: string; // A guess. The user can change it before saving.
  domain: string; // A guess, or empty when there is nothing to go on.
}

// Keys whose shape names the service they belong to. Longest prefixes first.
const KEYS: [RegExp, string, string][] = [
  [/\bsk-ant-[A-Za-z0-9_-]{20,}/, "Anthropic API key", "anthropic.com"],
  [/\bsk-or-[A-Za-z0-9_-]{20,}/, "OpenRouter API key", "openrouter.ai"],
  [/\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}/, "Stripe key", "stripe.com"],
  [/\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}/, "OpenAI API key", "openai.com"],
  [/\bgithub_pat_[A-Za-z0-9_]{30,}/, "GitHub token", "github.com"],
  [/\bgh[pousr]_[A-Za-z0-9]{30,}/, "GitHub token", "github.com"],
  [/\bglpat-[A-Za-z0-9_-]{20,}/, "GitLab token", "gitlab.com"],
  [/\bxox[abpr]-[A-Za-z0-9-]{10,}/, "Slack token", "slack.com"],
  [/\bAKIA[0-9A-Z]{16}\b/, "AWS access key", "aws.amazon.com"],
  [/\bAIza[0-9A-Za-z_-]{35}/, "Google API key", "googleapis.com"],
  [/\bhf_[A-Za-z0-9]{30,}/, "Hugging Face token", "huggingface.co"],
];

// "my github password is hunter22", "password: hunter22", "pw = hunter22".
const PASSWORD = /\b(?:password|passwd|passcode|pwd|pw)(?:\s+(?:is|was)\s+|\s*[:=]\s*)["'“‘]?([^\s"'”’]{4,})/i;
// "api key: abc...", "my token is abc...". Long enough that it is not an ordinary word.
const KEY = /\b(?:api[\s_-]?key|access[\s_-]?key|token|secret)(?:\s+(?:is|was)\s+|\s*[:=]\s*)["'“‘]?([A-Za-z0-9_\-.]{16,})/i;
const DOMAIN = /\b(?:[a-z0-9-]+\.)+[a-z]{2,}\b/i;
// The word before "password" or "key" names the service: "my netflix password", "the notion api key".
const SERVICE = /\b(?:my|the|our)\s+([a-z][a-z0-9]{1,20})\s+(?:password|passwd|login|account|api[\s_-]?key|token)\b/i;
const NOT_SERVICES = new Set(["new", "old", "current", "real", "own", "main", "work", "personal", "email", "wifi"]);
// "my password is wrong": words that say something about a password rather than being one.
const NOT_PASSWORDS = new Set(
  ("that this what which wrong right same weak strong good bad fine okay safe secure insecure long short simple easy hard "
    + "too very really still also just not now gone lost expired incorrect correct invalid different changed broken "
    + "there here something nothing blank empty missing saved stored somewhere required needed")
    .split(" "),
);

// A full stop or comma after the value ends the sentence. Anything else may be part of the password.
function trimmed(value: string): string {
  return value.replace(/[.,;]+$/, "");
}

function guessSite(text: string, value: string): { name: string; domain: string } {
  const rest = text.replace(value, " ");
  const domain = rest.match(DOMAIN)?.[0]?.toLowerCase();
  if (domain) return { name: domain, domain };
  const word = rest.match(SERVICE)?.[1]?.toLowerCase();
  if (word && !NOT_SERVICES.has(word)) return { name: word[0].toUpperCase() + word.slice(1), domain: `${word}.com` };
  return { name: "", domain: "" };
}

export function spotSecret(text: string): SpottedSecret | null {
  for (const [pattern, label, domain] of KEYS) {
    const found = text.match(pattern);
    if (found) return { value: found[0], kind: "api_key", label, domain };
  }
  const password = text.match(PASSWORD);
  if (password) {
    const value = trimmed(password[1]);
    if (value.length >= 4 && !NOT_PASSWORDS.has(value.toLowerCase())) {
      const site = guessSite(text, value);
      return { value, kind: "password", label: site.name ? `${site.name} login` : "", domain: site.domain };
    }
  }
  const key = text.match(KEY);
  if (key) {
    const value = trimmed(key[1]);
    const site = guessSite(text, value);
    return { value, kind: "api_key", label: site.name ? `${site.name} API key` : "", domain: site.domain };
  }
  return null;
}

// A card number anywhere in the text: 13 to 19 digits, spaces or dashes allowed, passing the Luhn check.
export function hasCardNumber(text: string): boolean {
  for (const found of text.matchAll(/\b\d(?:[ -]?\d){12,18}\b/g)) {
    const digits = found[0].replace(/[ -]/g, "");
    let total = 0;
    for (let place = 0; place < digits.length; place++) {
      let digit = Number(digits[digits.length - 1 - place]);
      if (place % 2) digit = digit * 2 > 9 ? digit * 2 - 9 : digit * 2;
      total += digit;
    }
    if (total % 10 === 0) return true;
  }
  return false;
}

// The message as it is sent once the secret is in the vault: the value replaced by where it went.
// saved is what went into the vault, which the user may have corrected from what was spotted.
export function withoutSecret(text: string, spotted: string, saved: string, label: string): string {
  const value = saved && text.includes(saved) ? saved : spotted;
  return text.split(value).join(`[saved in the vault as "${label}"]`);
}
