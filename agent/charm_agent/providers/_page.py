"""How the browser tool reads a page and tells a final action from an ordinary one. No browser needed here.

Two layers guard the product rule (ask before send, pay, submit, delete, accept):
1. FINAL_LABEL and the form rules in _LIB mark a control as final from its text and role.
2. final_request() names the network requests that carry such an action, for the case where
   a control was not recognised.
Both lean toward calling something final.
"""

import json
import re
from urllib.parse import parse_qs, urlsplit

# A control whose label matches completes something for real. JavaScript and Python both run this.
FINAL_LABEL = "|".join(
    [
        r"\bpay\b",
        r"\bpaypal\b",
        r"\bpurchase\b",
        r"\bdonate\b",
        r"\btransfer\b",
        r"\bbuy\s+(?:it\s+)?now\b",
        r"\bbuy\s+with\b",
        r"\bplace\s+(?:your\s+|my\s+|the\s+)?(?:order|bid)\b",
        r"\border\s+now\b",
        r"\b(?:book|reserve)\s+now\b",
        r"\b(?:complete|confirm|finish|finali[sz]e)\s+(?:your\s+|my\s+|the\s+)?"
        r"(?:order|purchase|payment|booking|reservation|checkout|registration|enrollment|application|transfer)\b",
        r"^\s*confirm\s*$",
        r"\bsubmit\b",
        r"\b(?:turn|hand)\s+in\b",
        r"\bsend\b",
        r"^\s*(?:post|publish|tweet)\b",
        r"\bdelete\b",
        r"\bremove\s+(?:account|permanently)\b",
        r"\bdeactivate\b",
        r"\bclose\s+(?:my\s+)?account\b",
        r"\bcancel\s+(?:my\s+|your\s+|the\s+|this\s+)?"
        r"(?:order|reservation|booking|subscription|membership|plan|appointment|trip|flight|registration)\b",
        r"\bunsubscribe\b",
        r"\bunenroll\b",
        r"\bwithdraw\b",
        r"\bdrop\s+(?:class|course)\b",
        r"\baccept\b",
        r"\bdecline\b",
        r"\brsvp\b",
        r"\bsubscribe\b",
        r"\bstart\s+(?:my\s+|your\s+)?(?:free\s+)?(?:trial|membership|subscription)\b",
        r"\benroll\b",
        r"\bregister\b",
    ]
)

# Shared by the two scripts below. `arg.final` is FINAL_LABEL.
_LIB = r"""
const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();
const cut = (s, n) => (s.length > n ? s.slice(0, n - 1) + '…' : s);
const words = (s) => (s ? s.split(' ').length : 0);
const finalRe = new RegExp(arg.final, 'i');
const consentRe = /cookie|consent|gdpr|onetrust|privacy|tracking/i;
const applyRe = /^(apply|done|finish)\b/i;
const ROLES = new Set(['button', 'link', 'checkbox', 'radio', 'tab', 'menuitem', 'menuitemcheckbox',
  'menuitemradio', 'option', 'switch', 'combobox', 'textbox', 'searchbox', 'slider', 'spinbutton', 'treeitem']);
const role = (el) => (el.getAttribute('role') || '').toLowerCase();

function kind(el, style) {
  const tag = el.tagName.toLowerCase();
  if (tag === 'a' && el.hasAttribute('href')) return 'link';
  if (tag === 'button' || tag === 'summary') return 'button';
  if (tag === 'input') {
    const type = (el.type || 'text').toLowerCase();
    if (type === 'hidden') return null;
    if (['submit', 'button', 'image', 'reset'].includes(type)) return 'button';
    if (['checkbox', 'radio', 'file'].includes(type)) return type;
    return 'textbox';
  }
  if (tag === 'select') return 'select';
  if (tag === 'textarea') return 'textbox';
  if (el.isContentEditable && !(el.parentElement && el.parentElement.isContentEditable)) return 'textbox';
  const r = role(el);
  if (ROLES.has(r)) return r === 'searchbox' ? 'textbox' : r;
  if (tag === 'label' && (el.control || el.querySelector('input,select,textarea'))) return null;
  if (el.hasAttribute('onclick') || (el.hasAttribute('tabindex') && el.tabIndex >= 0)) return 'clickable';
  // Pages often make a plain element clickable in script. The pointer cursor is the only trace.
  const cursor = (style || getComputedStyle(el)).cursor;
  if (cursor === 'pointer' && !(el.parentElement && getComputedStyle(el.parentElement).cursor === 'pointer')) return 'clickable';
  return null;
}

// Text of a label, leaving out the controls it wraps (a <select> would add every option).
function ownText(el) {
  let text = '';
  for (const node of el.childNodes) {
    if (node.nodeType === 3) text += node.nodeValue;
    else if (node.nodeType === 1 && !/^(SELECT|TEXTAREA|INPUT|BUTTON|SCRIPT|STYLE)$/.test(node.tagName)) text += ' ' + ownText(node);
  }
  return text;
}

function labelOf(el) {
  const aria = norm(el.getAttribute('aria-label'));
  if (aria) return aria;
  const by = el.getAttribute('aria-labelledby');
  if (by) {
    const text = norm(by.split(/\s+/).map((id) => {
      const node = el.ownerDocument.getElementById(id);
      return node ? ownText(node) : '';
    }).join(' '));
    if (text) return text;
  }
  const tag = el.tagName.toLowerCase();
  if (tag === 'input' || tag === 'select' || tag === 'textarea') {
    const type = (el.type || '').toLowerCase();
    if (['submit', 'button', 'reset'].includes(type) && el.value) return norm(el.value);
    if (type === 'image') return norm(el.alt || el.title || 'image button');
    if (el.labels && el.labels.length) {
      const text = norm(Array.from(el.labels).map(ownText).join(' '));
      if (text) return text;
    }
    return norm(el.placeholder || el.getAttribute('title') || el.name || el.id || '');
  }
  let text = norm(el.innerText || el.textContent);
  if (!text) {
    const inner = el.querySelector('img[alt], [aria-label], [title]');
    if (inner) text = norm(inner.getAttribute('alt') || inner.getAttribute('aria-label') || inner.getAttribute('title'));
  }
  return text || norm(el.getAttribute('title') || el.getAttribute('value') || '');
}

const isSubmit = (el) => {
  const tag = el.tagName.toLowerCase();
  const type = (el.getAttribute('type') || '').toLowerCase();
  return (tag === 'button' && (type === '' || type === 'submit')) || (tag === 'input' && (type === 'submit' || type === 'image'));
};

function formOf(el) {
  const form = el.form || el.closest('form');
  if (!form) return null;
  const fields = Array.from(form.elements).filter((f) =>
    /^(INPUT|SELECT|TEXTAREA)$/.test(f.tagName) && !['hidden', 'submit', 'button', 'reset', 'image'].includes((f.type || '').toLowerCase()));
  const method = ((isSubmit(el) && el.getAttribute('formmethod')) || form.getAttribute('method') || 'get').toLowerCase();
  return {
    method,
    password: fields.some((f) => f.type === 'password'),
    search: role(form) === 'search' || !!form.closest('[role=search]') || fields.some((f) => f.type === 'search')
      || (fields.length <= 2 && fields.some((f) => /^(q|query|search|s|k|keywords?|term)$/i.test(f.name || ''))),
    file: fields.some((f) => f.type === 'file'),
    count: fields.length,
    form,
  };
}

// Banners that ask about cookies also say "accept". Agreeing to those is not an action for the user.
function consent(el, label) {
  if (consentRe.test(label)) return true;
  let node = el;
  for (let depth = 0; node && depth < 8; depth += 1, node = node.parentElement) {
    const marks = (node.id || '') + ' ' + (typeof node.className === 'string' ? node.className : '') + ' ' + (node.getAttribute('aria-label') || '');
    if (consentRe.test(marks)) return true;
  }
  // A banner's own buttons and wrappers often carry "banner" in their names too, so the box that
  // holds the cookie text may be a few boxes up. The page itself is never such a box.
  const boxes = '[role=dialog],[role=alertdialog],dialog,[aria-modal=true],[class*=banner],[id*=banner]';
  const page = el.ownerDocument;
  let box = el.closest(boxes);
  for (let depth = 0; box && depth < 5 && box !== page.body && box !== page.documentElement; depth += 1) {
    if (/cookie/i.test((box.innerText || '').slice(0, 3000))) return true;
    box = box.parentElement && box.parentElement.closest(boxes);
  }
  return false;
}

// Why pressing this control would complete an action, or null.
function finalReason(el, k, label, form) {
  const size = words(label);
  const realLink = k === 'link' && /^(https?:|\/|\.|\?|[a-z0-9])/i.test(el.getAttribute('href') || '') && !/^javascript:/i.test(el.getAttribute('href') || '');
  const reads = k === 'button' || k === 'menuitem' || (realLink ? size <= 5 : ['link', 'clickable', 'element'].includes(k) && size <= 12);
  if (reads) {
    const hit = label.match(finalRe);
    if (hit && !(/accept|decline/i.test(hit[0]) && consent(el, label))) return 'its label "' + cut(label, 60) + '" reads as a final action';
  }
  if (form && isSubmit(el)) {
    if (form.method === 'post' && !form.search && !form.password) return 'it submits a form';
    if (applyRe.test(label) && form.file) return 'it submits a form that carries a file';
  }
  return null;
}

function describe(el) {
  const k = kind(el) || 'element';
  const label = labelOf(el);
  const form = formOf(el);
  const tag = el.tagName.toLowerCase();
  const type = tag === 'input' ? (el.type || 'text').toLowerCase() : '';
  let enterFinal = null;
  if (k === 'textbox' && form && tag !== 'textarea') {
    const button = Array.from(form.form.elements).find(isSubmit);
    enterFinal = button ? finalReason(button, 'button', labelOf(button), formOf(button))
      : (form.method === 'post' && !form.search && !form.password ? 'it submits a form' : null);
  }
  return {
    kind: k, label, tag, type,
    final: finalReason(el, k, label, form),
    enterFinal,
    login: !!(form && form.password),
    disabled: !!el.disabled || el.getAttribute('aria-disabled') === 'true',
    editable: k === 'textbox',
    typed: role(el) === 'combobox' || el.hasAttribute('aria-autocomplete') || el.hasAttribute('list') || el.isContentEditable,
    options: tag === 'select' ? Array.from(el.options).map((o) => norm(o.text)) : null,
  };
}
"""

DESCRIBE_JS = "(el, arg) => {" + _LIB + "return describe(el);}"

# The page as lines of text. Every control gets a number, kept in a data attribute so later calls find it.
SNAPSHOT_JS = (
    "(arg) => {"
    + _LIB
    + r"""
let next = arg.next;
const out = [];
let line = '';
let zone = 'main';
const push = () => { const text = norm(line); if (text) out.push([zone, text]); line = ''; };
const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'SVG', 'CANVAS', 'HEAD', 'OBJECT', 'EMBED',
  'IFRAME', 'FRAME', 'VIDEO', 'AUDIO', 'MAP', 'DATALIST', 'OPTION', 'OPTGROUP']);
const BLOCK = /^(block|flex|grid|list-item|table|table-row|table-caption|flow-root)$/;
const ref = (el) => {
  let id = el.getAttribute('data-charm-ref');
  if (!id) { id = String(next); next += 1; el.setAttribute('data-charm-ref', id); }
  return id;
};

function token(el, k) {
  const d = describe(el);
  let s = '[' + ref(el) + ' ' + k;
  if (k === 'textbox' && d.type && d.type !== 'text') s += ' ' + d.type;
  if (d.label) s += ' "' + cut(d.label, 80) + '"';
  if (k === 'textbox') {
    const value = norm(el.isContentEditable ? el.innerText : el.value);
    if (value) s += ' value="' + (d.type === 'password' ? '•••' : cut(value, 60)) + '"';
  }
  if (k === 'select') {
    const chosen = el.options[el.selectedIndex];
    s += ' value="' + cut(norm(chosen ? chosen.text : ''), 40) + '" options: '
      + d.options.slice(0, 20).map((o) => cut(o, 30)).join(' | ')
      + (d.options.length > 20 ? ' (+' + (d.options.length - 20) + ' more)' : '');
  }
  if (k === 'checkbox' || k === 'radio' || k === 'switch') {
    if (el.checked === true || el.getAttribute('aria-checked') === 'true') s += ' checked';
  }
  if (k === 'file' && el.files && el.files.length) s += ' value="' + Array.from(el.files).map((f) => f.name).join(', ') + '"';
  if (d.disabled) s += ' disabled';
  if (el.required || el.getAttribute('aria-required') === 'true') s += ' required';
  const open = el.getAttribute('aria-expanded');
  if (open) s += open === 'true' ? ' expanded' : ' collapsed';
  if (el.getAttribute('aria-selected') === 'true' || el.getAttribute('aria-current')) s += ' selected';
  if (d.final) s += ' FINAL';
  return s + ']';
}

function children(el) {
  const nodes = el.shadowRoot ? el.shadowRoot.childNodes : el.tagName === 'SLOT' ? el.assignedNodes({ flatten: true }) : el.childNodes;
  for (const node of nodes) walk(node);
}

let muted = 0;
function walk(node) {
  if (node.nodeType === 3) { if (!muted) line += node.nodeValue; return; }
  if (node.nodeType !== 1) return;
  const el = node;
  const tag = el.tagName.toUpperCase();
  if (SKIP.has(tag) || el.getAttribute('aria-hidden') === 'true') return;
  const style = getComputedStyle(el);
  const k = kind(el, style);
  // A file input is usually hidden behind a styled button. It is still where the file goes.
  // display: contents draws no box of its own, so checkVisibility calls it hidden, yet what is inside it shows.
  if (k !== 'file' && style.display !== 'contents' && el.checkVisibility && !el.checkVisibility({ visibilityProperty: true })) return;
  const before = zone;
  const r = role(el);
  if (zone === 'main' && (tag === 'NAV' || tag === 'FOOTER' || tag === 'ASIDE' || (tag === 'HEADER' && !el.closest('main, article, [role=main]'))
      || ['navigation', 'banner', 'contentinfo', 'complementary'].includes(r))) { push(); zone = 'chrome'; }
  if (tag === 'DIALOG' || r === 'dialog' || r === 'alertdialog' || el.getAttribute('aria-modal') === 'true') { push(); zone = 'dialog'; }
  const block = BLOCK.test(style.display) || tag === 'TR' || tag === 'LI';
  if (block || tag === 'BR') push();
  const heading = /^H([1-6])$/.exec(tag);
  if (heading) line += '#'.repeat(Number(heading[1])) + ' ';
  if (tag === 'LI') line += '- ';
  if (k === 'clickable' && el.querySelector('a[href],button,input,select,textarea,[role=button],[role=link]')) {
    line += ' [' + ref(el) + ' clickable] ';
    children(el);
  } else if (k) {
    line += ' ' + token(el, k) + ' ';
  } else if (tag === 'IMG') {
    const alt = norm(el.alt);
    if (alt) line += ' (image: ' + cut(alt, 60) + ') ';
  } else {
    // A short label is already inside its control's token. Printing it again would double the text.
    const repeats = tag === 'LABEL' && (el.control || el.querySelector('input,select,textarea')) && norm(ownText(el)).length <= 80;
    if (repeats) muted += 1;
    children(el);
    if (repeats) muted -= 1;
    if (tag === 'TD' || tag === 'TH') line += ' | ';
  }
  if (block) push();
  if (zone !== before) { push(); zone = before; }
}

if (document.body) walk(document.body);
push();
return { lines: out, next, title: document.title, url: location.href };
}"""
)


def _tokens(text: str) -> str:
    """A path or operation name as lower-case words: /checkout/placeOrder -> "checkout place order"."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return " ".join(re.findall(r"[a-z]+|[0-9]+", spaced.lower()))


_STEP = r"(?:create|place|submit|complete|confirm|process|finali[sz]e|capture|execute|make)"
_THING = r"(?:orders?|purchases?|checkouts?|bookings?|reservations?|payments?|applications?|registrations?|enrollments?)"
# Words in a request that changes something: the request carries a final action.
_FINAL_WORDS = re.compile(
    rf"\b(?:{_STEP} (?:\w+ )?{_THING}|{_THING} (?:\w+ )?{_STEP}"
    r"|pay|payment|payments|charge|charges|purchase|donate|transfer"
    r"|submit|submission|submissions|send|delete|destroy|deactivate|unsubscribe|withdraw|unenroll"
    r"|apply(?! (?:coupon|promo|discount|code|filter|filters|gift|sort))|rsvp"
    r"|(?:accept|decline)(?! (?:cookie|cookies|consent|terms|tos|privacy)))\b"
)
# A request that creates one of these at the end of its path: POST /api/orders.
_FINAL_ENDING = re.compile(r"\b(?:orders?|applications?|reservations?|bookings?|messages?|book|enroll|register|checkout complete)$")
# Requests that only report page activity or record a cookie choice. Kept short: every word here is a way past the guard.
_CONSENT_WORDS = re.compile(r"\b(?:cookie|cookies|consent|gdpr|analytics|telemetry|beacon)\b")
# Services that take card payments. Anything sent to one, short of reading, is part of paying.
_PAYMENT_HOSTS = re.compile(
    r"(?:^|\.)(?:stripe\.com|stripe\.network|paypal\.com|braintree-api\.com|braintreegateway\.com|adyen\.com|adyenpayments\.com"
    r"|checkout\.com|squareup\.com|squarecdn\.com|shop\.app|shopifypay\.com|pay\.google\.com|apple-pay-gateway\.apple\.com"
    r"|klarna\.com|affirm\.com|afterpay\.com|authorize\.net|worldpay\.com|cybersource\.com)$"
)
# A plain link can act too: an emailed "accept the invite" or "unsubscribe" address.
_FINAL_LINK = re.compile(r"\b(?:accept|decline|rsvp|unsubscribe|delete|deactivate)\b")
# Sites that only sign people in. Single sign-on hops through them with forms a script submits.
_SIGN_IN_HOSTS = re.compile(
    r"^(?:login\.microsoftonline\.com|login\.live\.com|accounts\.google\.com|shibboleth\.[^/]+|idp\.[^/]+)$"
    r"|(?:^|\.)(?:duosecurity\.com|okta\.com)$"
)
# A form that carries an identity provider's answer back to the site being signed in to.
_SIGN_IN_FIELDS = re.compile(r"(?:^|&)(?:SAMLResponse|SAMLRequest|wresult|id_token)=")


def _operation(url: str, body: str | None) -> str:
    """The name a GraphQL request gives its operation, from the address or the body."""
    names = []
    query = parse_qs(urlsplit(url).query)
    for key in ("operationName", "operation", "opname", "op"):
        names += query.get(key, [])
    if body and len(body) < 200_000 and body.lstrip().startswith(("{", "[")):
        try:
            sent = json.loads(body)
        except ValueError:
            sent = None
        for item in sent if isinstance(sent, list) else [sent]:
            if isinstance(item, dict) and isinstance(item.get("operationName"), str):
                names.append(item["operationName"])
            if isinstance(item, dict) and isinstance(item.get("query"), str):
                names += re.findall(r"\bmutation\s+(\w+)", item["query"])
    return " ".join(names)


def final_request(method: str, url: str, body: str | None = None, navigation: bool = False) -> str | None:
    """Why a network request looks like it completes a send, payment, submission, deletion or acceptance. None if not."""
    method = method.upper()
    path = _tokens(urlsplit(url).path)
    if method in ("GET", "HEAD", "OPTIONS"):
        if navigation and _FINAL_LINK.search(path) and not _CONSENT_WORDS.search(path):
            return f"opening this address would itself {_FINAL_LINK.search(path).group(0)} something"
        return None
    if method == "DELETE":
        return "it deletes something"
    if navigation:
        host = (urlsplit(url).hostname or "").lower()
        if _SIGN_IN_HOSTS.search(host) or _SIGN_IN_FIELDS.search(body or ""):
            return None  # A step of signing in.
        return "it submits a form"
    if _PAYMENT_HOSTS.search((urlsplit(url).hostname or "").lower()):
        return "it goes to a payment service"
    said = f"{path} {_tokens(_operation(url, body))}".strip()
    if _CONSENT_WORDS.search(said):
        return None
    hit = _FINAL_WORDS.search(said) or _FINAL_ENDING.search(path)
    return f'the request reads as "{hit.group(0)}"' if hit else None


# --- bypass mode's hard stops ---
# In bypass mode nothing waits for the user except sending an email or message and submitting coursework.
# These decide what counts as either. They lean toward stopping.

# Sending to a person. Sign-in steps that "send" a code or a push to the user's own phone do not count.
_SEND_WORDS = re.compile(
    r"\b(?:re)?send(?:s|ing)?\b(?!\s+(?:me\s+)?(?:(?:a|an|the|another|new|my|duo|sms|text|email|phone|mobile|security|verification)\s+)*"
    r"(?:push|code|verification|passcode|otp|one[- ]time|login|sign[- ]in|password reset|reset|magic link|security code))"
    r"|\brepl(?:y|ies|ying)\b"
    r"|\bforward(?:s|ing)?\s+(?:this\s+|the\s+|an?\s+)?(?:e-?mail|message|mail|text)\b"
    r"|\b(?:e-?mail|text|sms|imessage|dm|direct message|whatsapp|message)\s+(?:to|him|her|them)\b"
)
_COURSEWORK_WORDS = re.compile(
    r"\b(?:assignments?|homework|hw ?\d+|problem sets?|psets?|quiz(?:zes)?|exams?|midterms?|essays?|lab reports?"
    r"|discussion posts?|coursework|worksheets?|projects? \d+)\b"
)
_HAND_IN = re.compile(r"\b(?:submit(?:s|ted|ting)?|submission|turn(?:ing)? in|hand(?:ing)? in|upload(?:s|ing)?|post(?:s|ing)?|finish(?:es|ing)?)\b")
# Sites for mail and messages. There, pressing Enter in a text box sends what was typed.
_MESSAGE_HOSTS = re.compile(
    r"(?:^|\.)(?:mail\.google\.com|gmail\.googleapis\.com|outlook\.live\.com|outlook\.office\.com|outlook\.office365\.com"
    r"|outlook\.cloud\.microsoft|mail\.yahoo\.com|mail\.proton\.me|fastmail\.com|messages\.google\.com|web\.whatsapp\.com"
    r"|messenger\.com|discord\.com|slack\.com|teams\.microsoft\.com|teams\.live\.com|web\.telegram\.org|groupme\.com)$"
)
# Paths on big sites that are their messaging part.
_MESSAGE_PATHS = re.compile(r"^(?:(?:www\.)?linkedin\.com/messaging|(?:www\.)?instagram\.com/direct|(?:x|twitter)\.com/messages|(?:www\.)?facebook\.com/messages)")
# Sites where coursework is handed in. There, a submit or upload control hands it in.
_COURSE_HOSTS = re.compile(
    r"(?:^|\.)(?:gradescope\.com|instructure\.com|bcourses\.berkeley\.edu|turnitin\.com|blackboard\.com|edstem\.org|piazza\.com"
    r"|classroom\.google\.com|schoology\.com|webassign\.net|pearson\.com|mathxl\.com|wileyplus\.com|macmillanlearning\.com"
    r"|perusall\.com|codepost\.io|prairielearn\.(?:com|org)|brightspace\.com|desire2learn\.com)$"
    r"|(?:^|[.-])(?:canvas|brightspace|d2l|moodle|blackboard|gradescope|prairielearn)[.-]"
)


def messaging_site(url: str) -> bool:
    """Whether the page is a mail or messaging site, where Enter in a text box sends."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    return bool(host) and bool(_MESSAGE_HOSTS.search(host) or _MESSAGE_PATHS.match(f"{host}{parts.path.lower()}"))


def is_coursework(text: str) -> bool:
    """Whether a file name or text reads as graded work. "Assignment5_Joy_List" counts: underscores and a
    number run into a word are split first."""
    said = re.sub(r"(?<=[a-z])(?=\d)", " ", text.lower().replace("_", " "))
    return bool(_COURSEWORK_WORDS.search(said))


def hard_stop(text: str, url: str = "") -> str | None:
    """Why an action still needs the user in bypass mode, from what it says (a label, a description) and the
    address it happens at. None if bypass mode may go ahead. Only sending and handing in coursework stop:
    being on a mail or course site does not, by itself."""
    said = text.lower()
    if _SEND_WORDS.search(said):
        return "it sends an email or a message"
    if _HAND_IN.search(said) and (_COURSEWORK_WORDS.search(said) or _COURSE_HOSTS.search((urlsplit(url).hostname or "").lower())):
        return "it hands in coursework"
    return None
