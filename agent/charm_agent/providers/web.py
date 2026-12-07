"""Read one public web page by address. Plain HTTP: no JavaScript, no sign-in, no browser. Far cheaper than the browser."""

import http.client
import json
import re
import socket
import ssl
import urllib.error
import urllib.request
from collections import OrderedDict
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urldefrag, urljoin, urlsplit

from langchain.tools import tool

from ..repo import settings
from ._net import LOCAL, proxied, public_ip, refuse_url
from ._page import final_request
from .documents import pdf_text

FETCH_CHARS = 8000  # Most text one call returns. About 2,000 tokens.
MAX_BYTES = 3_000_000
TIMEOUT = 20
_AGENT = "Mozilla/5.0 (compatible; CharmAgent/1.0)"

_SKIP = {"script", "style", "noscript", "template", "svg", "canvas", "iframe", "head", "select", "button", "dialog"}
_CHROME = {"nav", "footer", "aside", "header"}
_BLOCK = {
    "p", "div", "section", "article", "main", "ul", "ol", "table", "tr", "blockquote", "pre", "figure", "figcaption",
    "h1", "h2", "h3", "h4", "h5", "h6", "li", "dl", "dt", "dd", "hr", "br", "address", "details", "summary",
    *_CHROME,
}  # fmt: skip
_VOID = {"br", "hr", "img", "input", "meta", "link", "area", "base", "col", "embed", "source", "track", "wbr"}


# Words in an element's class or id that mark it as furniture around the content, not content.
_FURNITURE = {
    "nav", "navbar", "navbox", "navigation", "menu", "dropdown", "sidebar", "breadcrumb", "breadcrumbs", "footer", "toc",
    "social", "share", "sharing", "cookie", "cookies", "consent", "advert", "ads", "promo", "newsletter", "related",
    "recommended", "comments", "popup", "modal", "languages", "interlanguage", "portlet", "skip",
}  # fmt: skip
_FURNITURE_ROLES = {"navigation", "banner", "contentinfo", "complementary", "search", "menu", "menubar", "dialog"}


class _Reader(HTMLParser):
    """HTML to plain lines: headings, lists and links kept; scripts, menus and hidden parts dropped."""

    def __init__(self, base: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base = base
        self.title = ""
        self.lines: list[tuple[bool, bool, str]] = []  # (inside <main> or <article>, inside site furniture, text)
        self._line: list[str] = []
        self._open: list[tuple[str, str]] = []  # Each open tag and what it is: skip, chrome, main, pre or nothing.
        self._count = {"skip": 0, "chrome": 0, "main": 0, "pre": 0, "": 0}
        self._in_title = False
        self._link: tuple[str, int] | None = None  # The address, and where the link's text starts in the line.

    def _flush(self) -> None:
        text = "".join(self._line)
        text = text.strip("\n") if self._count["pre"] else " ".join(text.split())
        if text:
            self.lines.append((self._count["main"] > 0, self._count["chrome"] > 0, text))
        self._line = []

    @staticmethod
    def _kind(tag: str, attrs: dict[str, str | None]) -> str:
        style = (attrs.get("style") or "").replace(" ", "").lower()
        if tag in _SKIP or "hidden" in attrs or attrs.get("aria-hidden") == "true" or "display:none" in style:
            return "skip"
        marks = set(re.split(r"[^a-z0-9]+", f"{attrs.get('class') or ''} {attrs.get('id') or ''}".lower()))
        if tag in _CHROME or (attrs.get("role") or "").lower() in _FURNITURE_ROLES or marks & _FURNITURE:
            return "chrome"
        return "main" if tag in ("main", "article") else "pre" if tag == "pre" else ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "title":
            self._in_title = True
        given = dict(attrs)
        kind = self._kind(tag, given)
        if tag in ("html", "body"):
            kind = ""  # A class on the whole page says nothing about one part of it.
        if tag not in _VOID:
            if tag in _BLOCK or kind:
                self._flush()
            self._open.append((tag, kind))
            self._count[kind] += 1
        if self._count["skip"]:
            return
        if tag in _VOID and tag in _BLOCK:
            self._flush()
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._line.append("#" * int(tag[1]) + " ")
        elif tag == "li":
            self._line.append("- ")
        elif tag in ("td", "th") and self._line:
            self._line.append(" | ")
        elif tag == "a":
            address = given.get("href") or ""
            if address and not address.startswith(("#", "javascript:", "mailto:", "tel:")):
                self._link = (urldefrag(urljoin(self.base, address))[0], len(self._line))

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        if not any(tag == name for name, _ in self._open):
            return
        while self._open:  # Close whatever was left open inside it.
            closed, kind = self._open.pop()
            if not self._count["skip"]:
                if closed == "a" and self._link:
                    address, start = self._link
                    self._link = None
                    text = " ".join("".join(self._line[start:]).split())
                    if text and address != self.base:
                        self._line[start:] = [f"[{text}]({address})"]
                if closed in _BLOCK or kind:
                    self._flush()
            elif closed == "a":
                self._link = None
            self._count[kind] -= 1
            if closed == tag:
                break

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        elif not self._count["skip"]:
            self._line.append(data)


def readable(html: str, base: str) -> tuple[str, str]:
    """A page's title and its text. The main content alone when the page marks it; otherwise everything but menus and footers."""
    reader = _Reader(base)
    reader.feed(html)
    reader.close()
    reader._flush()
    main = [text for inside, chrome, text in reader.lines if inside and not chrome]
    body = [text for _, chrome, text in reader.lines if not chrome]
    everything = [text for _, _, text in reader.lines]
    # A page can mark a sliver as "main". Then the mark says nothing, and the wider reading is kept.
    chosen = next((lines for lines in (main, body) if sum(map(len, lines)) >= max(200, sum(map(len, everything)) // 5)), everything)
    kept = [line for index, line in enumerate(chosen) if index == 0 or line != chosen[index - 1]]
    return " ".join(reader.title.split()), "\n".join(kept)


def _connect_checked(host: str, port: int, timeout: float) -> socket.socket:
    """Connect to a host, to the very address that was checked. A name cannot pass the check and then resolve elsewhere."""
    failure: Exception = OSError(LOCAL)
    for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        if not public_ip(info[4][0]):
            continue
        try:
            return socket.create_connection((info[4][0], port), timeout)
        except OSError as error:
            failure = error
    raise failure


class _CheckedHTTP(http.client.HTTPConnection):
    def connect(self) -> None:
        self.sock = _connect_checked(self.host, self.port, self.timeout)


class _CheckedHTTPS(http.client.HTTPSConnection):
    def connect(self) -> None:
        raw = _connect_checked(self.host, self.port, self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname=self.host)  # type: ignore[attr-defined]


class _CheckedHandler(urllib.request.HTTPHandler, urllib.request.HTTPSHandler):
    def http_open(self, request: urllib.request.Request) -> Any:
        return self.do_open(_CheckedHTTP, request)

    def https_open(self, request: urllib.request.Request) -> Any:
        return self.do_open(_CheckedHTTPS, request, context=ssl.create_default_context())


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    """A public page can redirect to this machine. Every hop is checked like the first."""

    def redirect_request(self, request: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        refused = refuse_url(newurl) or _acts(newurl)
        if refused:
            raise urllib.error.URLError(f"it redirects to {newurl[:200]}, and {refused}")
        return super().redirect_request(request, fp, code, msg, headers, newurl)


def _acts(url: str) -> str | None:
    """Some links do something just by being opened: accept an invite, unsubscribe. Reading must not do that."""
    why = final_request("GET", url, None, True)
    return f"{why}, which needs the user's approval. Use browser_confirm_action with this url" if why else None


def _opener() -> urllib.request.OpenerDirector:
    handlers: list[Any] = [_CheckedRedirects()]
    if not (proxied("http") or proxied("https")):
        handlers.append(_CheckedHandler())  # Through a proxy, the proxy connects and the check above stands alone.
    return urllib.request.build_opener(*handlers)


def _decode(raw: bytes, declared: str | None) -> str:
    named = re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", raw[:4096], re.IGNORECASE)
    for charset in (declared, named.group(1).decode("ascii", "replace") if named else None, "utf-8"):
        try:
            if charset:
                return raw.decode(charset)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", errors="replace")


def _download(url: str) -> tuple[str, str]:
    """The page's final address and its readable text. Raises on any failure."""
    refused = refuse_url(url) or _acts(url)
    if refused:
        raise ValueError(refused)
    request = urllib.request.Request(url, headers={"User-Agent": _AGENT, "Accept": "text/html,text/plain,application/pdf;q=0.9,*/*;q=0.5"})
    with _opener().open(request, timeout=TIMEOUT) as response:
        final = response.geturl()
        kind = response.headers.get_content_type()
        raw = response.read(MAX_BYTES + 1)
        cut = len(raw) > MAX_BYTES
        charset = response.headers.get_content_charset()
    if kind == "application/pdf" or raw[:5] == b"%PDF-":
        if cut:
            raise ValueError("it is a PDF larger than 3 MB. Too large to read here")
        return final, pdf_text(raw)
    if kind.startswith(("image/", "audio/", "video/")) or (b"\x00" in raw[:1024] and not kind.startswith("text/")):
        raise ValueError(f"it is not text ({kind})")
    text = _decode(raw, charset)
    if kind in ("text/html", "application/xhtml+xml") or (kind == "application/octet-stream" and "<html" in text[:2000].lower()):
        title, body = readable(text, final)
        text = f"# {title}\n\n{body}" if title and not body.startswith("# ") else body
    return final, text + ("\n\n[The page was cut off at 3 MB.]" if cut else "")


_pages: OrderedDict[str, tuple[str, str]] = OrderedDict()  # Address -> (final address, text). For reading on without fetching again.


# Search engines' result pages: they answer an automated read with an empty page or a bot challenge.
_SEARCH_PAGES = re.compile(
    r"^(www\.|html\.|lite\.)?(google\.[a-z.]+/search|bing\.com/search|duckduckgo\.com/(html|lite)?/?\?|"
    r"search\.yahoo\.com/search)"
)


def search_engine_page(url: str) -> bool:
    """Whether the address is a search engine's results page."""
    parts = urlsplit(url if "://" in url else "https://" + url)
    return bool(_SEARCH_PAGES.match(f"{parts.netloc.lower()}{parts.path}{'?' if parts.query else ''}"))


def read_page(url: str, offset: int = 0) -> str:
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    if search_engine_page(url):
        return (
            "Error: search engine result pages block automated reads, so this returns nothing useful. Use"
            " web_search if you have it, or fetch the site you are looking for directly."
        )
    key = urldefrag(url)[0]
    if key not in _pages or offset <= 0:
        try:
            _pages[key] = _download(url)
        except urllib.error.HTTPError as error:
            return f"Error: {url} answered {error.code} {error.reason}. If the page needs a sign-in or runs on JavaScript, use the browser."
        except Exception as error:  # Boundary: the open web.
            reason = getattr(error, "reason", None) or error
            return f"Error: could not read {url}: {reason}"
        _pages.move_to_end(key)
        while len(_pages) > 8:
            _pages.popitem(last=False)
    final, text = _pages[key]
    offset = max(0, offset)
    if not text.strip():
        return f"{final}\n\n(The page has no readable text. It may be built by JavaScript: try the browser.)"
    if offset >= len(text):
        return f"{final}\n\n(Nothing past offset {offset}. The page is {len(text)} characters long.)"
    end = min(len(text), offset + FETCH_CHARS)
    if end < len(text):
        line_end = text.rfind("\n", offset, end)
        if line_end > offset:
            end = line_end
    more = f"\n\n[{len(text) - end} more characters. Continue with fetch_url(url, offset={end}).]" if end < len(text) else ""
    return f"{final}\n\n{text[offset:end].strip()}{more}"


@tool
def fetch_url(url: str, offset: int = 0) -> str:
    """Read one public web page or PDF by its address and return its main text, with links. No JavaScript and no sign-in.
    Much cheaper than the browser: use this whenever you only need to read. offset continues a long page."""
    return read_page(url, offset)


def web_tools() -> list[Any]:
    return [fetch_url]


# --- web search for models that have none of their own ---

# Runs on Anthropic's servers. No extra key. The basic variant on purpose: the
# 20260209 variant brings hosted code execution with it, which lets the agent
# run arbitrary commands in Anthropic's sandbox.
WEB_SEARCH: dict[str, Any] = {"type": "web_search_20250305", "name": "web_search", "max_uses": 5}

_OPENROUTER = "https://openrouter.ai/api/v1/chat/completions"
SEARCH_RESULTS = 5
SNIPPET_CHARS = 500


def hosted_search() -> bool:
    """Whether the configured model is served by Anthropic itself, which searches the web on its own servers."""
    return settings.model.startswith("anthropic:") or (":" not in settings.model and settings.model.startswith("claude"))


def search_web(query: str) -> str:
    """Search through OpenRouter's search tool. It only runs inside a model call, so a small model is asked to run
    one search, and the results it was shown are read from the answer. The small model's own words are dropped."""
    request = urllib.request.Request(
        _OPENROUTER,
        data=json.dumps(
            {
                "model": settings.search_model,
                "messages": [{"role": "user", "content": f"Search the web once for exactly this, then answer with the one word done.\n\n{query}"}],
                "tools": [{"type": "openrouter:web_search", "parameters": {"engine": "exa", "max_results": SEARCH_RESULTS, "max_uses": 1, "max_characters": SNIPPET_CHARS}}],
                "max_tokens": 1000,
            }
        ).encode(),
        headers={"Authorization": f"Bearer {settings.openrouter_api_key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            answer = json.load(response)
    except urllib.error.HTTPError as error:
        said = error.read(300).decode(errors="replace")
        if error.code in (401, 402, 403, 404):
            return (
                f"Error: web search is not working: the search service refused the request ({error.code}: {said})."
                f" The search model is {settings.search_model}. Retrying will not help, and search engine pages"
                " (Google, Bing, DuckDuckGo) block automated reads. Fetch sites you know directly, or tell the user"
                " web search needs fixing."
            )
        return f"Error: the search service answered {error.code}: {said}"
    except Exception as error:  # Boundary: an outside service.
        return f"Error: the search did not run: {error}"
    if answer.get("error"):
        return f"Error: the search service said: {str(answer['error'].get('message', answer['error']))[:300]}"
    message = (answer.get("choices") or [{}])[0].get("message") or {}
    found: dict[str, tuple[str, str]] = {}
    for note in message.get("annotations") or []:
        cited = note.get("url_citation") or {}
        if cited.get("url") and cited["url"] not in found:
            found[cited["url"]] = (" ".join(str(cited.get("title") or "").split()), " ".join(str(cited.get("content") or "").split()))
    if not found:
        return "No results."
    return "\n\n".join(
        f"{index}. {title or address}\n{address}" + (f"\n{snippet[:SNIPPET_CHARS]}" if snippet else "")
        for index, (address, (title, snippet)) in enumerate(found.items(), 1)
    )


@tool
def web_search(query: str) -> str:
    """Search the web. Returns the top results: title, address and a short extract of each. Read a result in full
    with fetch_url."""
    return search_web(query)


def search_tools() -> list[Any]:
    """The agent's web search. Anthropic's own models search on Anthropic's servers. Any other model gets a search
    tool of the same name that runs through OpenRouter, when there is a key for it."""
    if hosted_search():
        return [WEB_SEARCH]
    return [web_search] if settings.openrouter_api_key else []
