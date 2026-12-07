"""A real browser the agent drives: one long-lived Chromium per process, with a saved profile so sign-ins last.
Each chat (LangGraph thread) works in its own tab, with its own control numbers, page text and approvals.

The product rule is to ask the user before send, pay, submit, delete or accept, and never before
reading, drafting or researching. A click has no name to go by, so:
- browser_click refuses a control that reads as final (see _page) and points at browser_confirm_action;
- browser_confirm_action is the only tool that presses one, and it is in BROWSER_NEEDS_APPROVAL;
- while no approved action is under way, requests that carry a final action are refused on the wire,
  so a control that was not recognised still cannot complete one.

In bypass mode (the user's switch) none of that holds back the agent, except a control that sends a
message or hands in coursework (see _page.hard_stop), and Enter in a text box on a messaging site.
"""

import asyncio
import base64
import contextlib
import json
import re
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag, urlsplit

from langchain.tools import tool
from langchain_core.runnables import RunnableConfig

from ..repo import fits_site, read_preferences, settings, vault_entries
from ._files import inside, shown
from ._net import Gatekeeper, refuse_url
from ._page import DESCRIBE_JS, FINAL_LABEL, SNAPSHOT_JS, final_request, hard_stop, messaging_site

BROWSER_TOOLS = [
    "browser_open",
    "browser_read",
    "browser_click",
    "browser_type",
    "browser_select",
    "browser_upload",
    "browser_back",
    "browser_wait",
    "browser_screenshot",
    "browser_confirm_action",
]
# The one tool that can pay, order, submit, send, delete or accept. It waits for the user.
BROWSER_NEEDS_APPROVAL = {"browser_confirm_action"}
# Evals record these instead of running them.
BROWSER_WRITES = {"browser_confirm_action"}

PAGE_CHARS = 4000  # Most page text one call returns. About 1,000 tokens.
CHANGE_CHARS = 2000  # Most text returned for what an action changed.
MAX_FRAMES = 12
GATE_SECONDS = 30  # How long an approved action may take to reach the site.
SIGN_IN_TIMEOUT = 900
MAX_TABS = 8  # Chats with a tab open at once. Past this the one used longest ago closes.

_SCRIPT_ARG = {"final": FINAL_LABEL}
# A password box as the page text shows it: [12 textbox password "Password"].
_PASSWORD_BOX = re.compile(r"\[\d+ textbox password\b")
# Whether a box the vault filled is still on the page with something in it. Such a page is never photographed.
_STILL_FILLED_JS = "(el) => el.isConnected && !!el.value"
# The heading the page text gives an embedded frame: --- embedded frame (accounts.example.com) ---
_FRAME_HEADING = re.compile(r"^--- embedded frame \((.*)\) ---$")
# Answers (vault entry id, "password" or "username", the address of the page the box is on) with the value.
Reveal = Callable[[str, str, str], str]

INSTALL = "The browser could not start. Install it once with: uv run --directory agent playwright install chromium"


def _chunk(text: str, offset: int, limit: int) -> tuple[str, int]:
    """One piece of a long text, cut at a line end, and where the next piece starts (0 when there is none)."""
    if offset >= len(text):
        return "", 0
    end = min(len(text), offset + limit)
    if end < len(text):
        line_end = text.rfind("\n", offset, end)
        if line_end > offset:
            end = line_end
    return text[offset:end].strip("\n"), end if end < len(text) else 0


def _more(text: str, following: int) -> str:
    left = len(text) - following
    return f'\n\n[{left} more characters. Continue with browser_read(offset={following}), or browser_read(find="...") to jump to something.]'


def _same_label(given: str, actual: str) -> bool:
    given, actual = " ".join(given.lower().split()), " ".join(actual.lower().split())
    return given == actual or (len(given) >= 3 and given in actual)


def _brief(error: BaseException) -> str:
    """One line of an error. Playwright appends a long call log."""
    lines = str(error).strip().splitlines()
    text = lines[0] if lines else type(error).__name__
    return text[:300]


def _bypassed() -> bool:
    return read_preferences().bypass


def _chat(config: RunnableConfig | None) -> str:
    """The chat a tool call belongs to: the LangGraph thread it runs in."""
    return str(((config or {}).get("configurable") or {}).get("thread_id") or "")


def launch_options(visible: bool) -> dict[str, Any]:
    """Which browser to start, from CHARM_AGENT_BROWSER, and whether it shows a window."""
    options: dict[str, Any] = {"headless": not visible}
    if "/" in settings.browser or "\\" in settings.browser:
        options["executable_path"] = settings.browser
    elif settings.browser:
        options["channel"] = settings.browser
    return options


class Browser:
    """The agent's browser. Starts on first use. profile=None keeps nothing: a throwaway profile with no sign-ins."""

    def __init__(self, profile: Path | None) -> None:
        self._profile = profile
        self._lock = asyncio.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._play: Any = None
        self._context: Any = None
        # Each chat's tab, by thread id, the one used longest ago first.
        self._tabs: dict[str, Tab] = {}
        self._temp: tempfile.TemporaryDirectory[str] | None = None
        # Looked up at call time, so the rule in force is always this module's refuse_url.
        self._gatekeeper = Gatekeeper(lambda url, resolve=True: refuse_url(url, resolve))
        self._hosts: dict[str, str | None] = {}
        self.signing_in = False
        self._window: Any = None  # The visible sign-in window, while it is open.

    # --- lifetime ---

    # Chromium forgets a cookie with no end date when it closes, and many sign-ins (a university
    # login among them) are exactly that. They are kept beside the profile and put back at the start.
    def _kept_cookies(self) -> Path | None:
        return self._profile / "charm-session-cookies.json" if self._profile else None

    async def _restore_cookies(self, context: Any) -> None:
        kept = self._kept_cookies()
        with contextlib.suppress(Exception):
            if kept and kept.is_file():
                await context.add_cookies(json.loads(kept.read_text()))

    def _keep_cookies(self, cookies: list[dict[str, Any]]) -> None:
        kept = self._kept_cookies()
        with contextlib.suppress(OSError):
            if kept:
                kept.write_text(json.dumps([cookie for cookie in cookies if cookie.get("expires", -1) == -1]))
                kept.chmod(0o600)

    async def _start(self) -> None:
        from playwright.async_api import async_playwright

        if self._profile is None:
            self._temp = tempfile.TemporaryDirectory(prefix="charm-browser-")
            folder = Path(self._temp.name)
        else:
            folder = self._profile
            folder.mkdir(parents=True, exist_ok=True)
        self._play = await async_playwright().start()
        try:
            self._context = await self._play.chromium.launch_persistent_context(
                str(folder),
                viewport={"width": 1280, "height": 800},
                # Everything goes through the gatekeeper, this machine's own addresses included.
                proxy={"server": await self._gatekeeper.start(), "bypass": "<-loopback>"},
                # A service worker would answer requests where the guard below cannot see them.
                service_workers="block",
                accept_downloads=False,
                **launch_options(settings.browser_visible),
            )
        except Exception as error:
            await self._play.stop()
            await self._gatekeeper.stop()
            self._play = None
            hint = INSTALL if "Executable doesn't exist" in str(error) else "Is another program using the same browser profile?"
            raise RuntimeError(f"{_brief(error)}. {hint}") from error
        await self._restore_cookies(self._context)
        await self._context.route("**/*", self._route)
        self._context.on("close", self._closed)
        if not self._context.pages:
            await self._context.new_page()

    def _adopt(self, tab: "Tab", page: Any) -> None:
        """A page joins a chat's tab and becomes the one its tools act on. So does each pop-up it opens."""
        tab.pages.append(page)
        page.on("dialog", lambda dialog: asyncio.ensure_future(tab._dialog(dialog)))
        page.on("popup", lambda popup: self._adopt(tab, popup))

    def _closed(self, *_: Any) -> None:
        self._context = None
        self._tabs = {}

    def _forget(self) -> None:
        self._play = self._context = None
        self._tabs = {}

    async def close(self) -> None:
        if self._loop is not asyncio.get_running_loop():
            self._forget()  # Started on another event loop, which is gone. Its browser went with it.
            return
        async with self._lock:
            await self._stop()

    async def _stop(self) -> None:
        context, play = self._context, self._play
        self._forget()
        with contextlib.suppress(Exception):
            if context:
                self._keep_cookies(await context.cookies())
                await context.close()
        with contextlib.suppress(Exception):
            if play:
                await play.stop()
        await self._gatekeeper.stop()
        if self._temp:
            self._temp.cleanup()
            self._temp = None

    async def _ready(self, chat: str) -> "Tab":
        """The chat's tab, opened on its first call. Opening one past MAX_TABS closes the one used longest ago."""
        if self.signing_in:
            raise RuntimeError("the browser is open in a window for the user to sign in. Try again when they have closed it")
        if self._context is None:
            await self._start()
        tab = self._tabs.pop(chat, None)
        if tab is None or tab.page is None:
            tab = Tab(self)
            while len(self._tabs) >= MAX_TABS:
                await self._tabs.pop(next(iter(self._tabs))).close()
            self._adopt(tab, await self._context.new_page())
        self._tabs[chat] = tab  # Last in the order: the one used most recently.
        return tab

    async def run(self, chat: str, action: str, *args: Any) -> Any:
        """Run one tool call in the chat's own tab. One at a time, and every failure comes back as text."""
        loop = asyncio.get_running_loop()
        if self._loop is not loop:
            self._forget()
            self._lock, self._loop = asyncio.Lock(), loop
        async with self._lock:
            try:
                tab = await self._ready(chat)
                return await getattr(tab, f"_do_{action}")(*args)
            except Exception as error:  # Boundary: a live web page can fail in any way.
                if "has been closed" in str(error):
                    if self._context is None:
                        self._forget()
                    else:
                        self._tabs.pop(chat, None)
                return f"Error: {_brief(error)}"

    async def check_confirm(self, chat: str, description: str, element: str, label: str, url: str) -> str:
        """Why a browser_confirm_action call cannot work as given, or "". Opens no tab: with none, no control exists."""
        if chat not in self._tabs and element.strip() and not url.strip():
            return "Error: no page is open in this chat, so there is no control to press. Open the page first."
        return await self.run(chat, "check_confirm", description, element, label, url)

    def page_url(self, chat: str) -> str:
        """The address of the page the chat's tab is on, or "" when it has none open."""
        tab = self._tabs.get(chat)
        return tab._page_url() if tab else ""

    async def sign_in(self, url: str = "") -> None:
        """Show the saved profile in a window so the person can sign in to sites. Returns when they close it."""
        from playwright.async_api import async_playwright

        if self._profile is None:
            raise RuntimeError("this browser keeps no profile to sign in to")
        refused = refuse_url(url) if url else None
        if refused:
            raise RuntimeError(f"cannot open {url}: {refused}")
        if self._loop is asyncio.get_running_loop():
            async with self._lock:
                await self._stop()  # One program at a time may hold a profile.
        self.signing_in = True
        self._profile.mkdir(parents=True, exist_ok=True)
        play = await async_playwright().start()
        try:
            context = await play.chromium.launch_persistent_context(str(self._profile), no_viewport=True, **launch_options(True))
            await self._restore_cookies(context)
            self._window = context
            closed = asyncio.Event()
            context.on("close", lambda *_: closed.set())
            page = context.pages[0] if context.pages else await context.new_page()
            # The window closing ends the sign-in. So does the last tab closing.
            context.on("page", lambda tab: tab.on("close", lambda *_: closed.set() if not context.pages else None))
            page.on("close", lambda *_: closed.set() if not context.pages else None)
            if url:
                with contextlib.suppress(Exception):
                    await page.goto(url)
            cookies: list[dict[str, Any]] = []
            deadline = time.monotonic() + SIGN_IN_TIMEOUT
            try:
                while not closed.is_set():
                    if time.monotonic() > deadline:
                        raise RuntimeError(f"the sign-in window was left open for {SIGN_IN_TIMEOUT // 60} minutes and was closed")
                    with contextlib.suppress(Exception):  # Read while the window is open: afterwards it is too late.
                        cookies = await context.cookies()
                    with contextlib.suppress(asyncio.TimeoutError):
                        await asyncio.wait_for(closed.wait(), 1.5)
            finally:
                self._keep_cookies(cookies)
                with contextlib.suppress(Exception):
                    await context.close()
        except Exception as error:
            if "Executable doesn't exist" in str(error):
                raise RuntimeError(INSTALL) from error
            raise
        finally:
            self.signing_in, self._window = False, None
            with contextlib.suppress(Exception):
                await play.stop()

    # --- the guard on the wire ---

    async def _refused(self, url: str) -> str | None:
        parts = urlsplit(url)
        if parts.scheme in ("data", "blob", "about"):
            return None
        key = f"{parts.scheme}://{parts.hostname}"
        if key not in self._hosts:
            if len(self._hosts) > 2000:
                self._hosts.clear()
            self._hosts[key] = await asyncio.to_thread(refuse_url, url)
        return self._hosts[key]

    def _tab_of(self, request: Any) -> "Tab | None":
        """The chat tab a request comes from. None for a page no chat owns: no approval of any chat covers it."""
        try:
            page = request.frame.page
        except Exception:  # A request with no page, such as a service worker's.
            return None
        return next((tab for tab in self._tabs.values() if page in tab.pages), None)

    async def _route(self, route: Any, request: Any) -> None:
        """Every request the browser makes passes here first."""
        try:
            url, navigation = request.url, request.is_navigation_request()
            tab = self._tab_of(request)
            why = await self._refused(url)
            if why:
                if navigation and tab:
                    tab._notes.append(f"Blocked {url[:200]}: {why}.")
                await route.abort("blockedbyclient")
                return
            if not (tab and tab._gate_open()) and not _bypassed():
                try:
                    body = request.post_data
                except Exception:  # Not text.
                    body = None
                why = final_request(request.method, url, body, navigation)
                if why and navigation and request.method == "POST" and tab and time.monotonic() < tab._login:
                    why = None
                if why:
                    if tab and request.resource_type not in ("ping", "image"):
                        tab._blocked.append((request.method, url, why))
                    await route.abort("blockedbyclient")
                    return
            await route.continue_()
        except Exception:  # The page went away mid-request.
            with contextlib.suppress(Exception):
                await route.abort()


class Tab:
    """One chat's place in the browser: its page and the pop-ups that page opened, the page as last shown to the
    model, and the approvals under way there. Requests from this tab pass only on this tab's approvals."""

    def __init__(self, browser: Browser) -> None:
        self._browser = browser
        self.pages: list[Any] = []  # The chat's page, then each pop-up it opened.
        self._next_ref = 1
        self._seen: tuple[str, list[str]] = ("", [])  # Address and lines of the page as last shown to the model.
        self._text = ""  # The whole of that page, for reading on from an offset.
        self._head = ""
        self._gate = 0.0  # Until this moment an approved action is under way and final requests pass.
        self._login = 0.0  # Until this moment a sign-in form may post.
        self._pressed = ""  # What the current action pressed, as a note names it. Empty when it pressed nothing.
        # The password boxes the vault filled, each with its frame and that frame's address at the time, while any
        # may still hold a value.
        self._filled: list[tuple[Any, Any, str]] = []
        self._blocked: list[tuple[str, str, str]] = []  # (method, address, why) of each request held back.
        self._notes: list[str] = []

    @property
    def page(self) -> Any:
        """The page the tools act on: the newest of this tab's pages still open, or None."""
        return next((page for page in reversed(self.pages) if not page.is_closed()), None)

    @property
    def _page(self) -> Any:
        page = self.page
        if page is None:
            raise RuntimeError("this chat's page has been closed")
        return page

    async def close(self) -> None:
        for page in self.pages:
            with contextlib.suppress(Exception):
                await page.close()

    def _gate_open(self) -> bool:
        return time.monotonic() < self._gate

    def _page_url(self) -> str:
        page = self.page
        return page.url if page is not None else ""

    def _bypass_stop(self, label: str) -> str | None:
        """Why bypass mode does not cover pressing this control, or None if it does."""
        if not read_preferences().bypass:
            return "bypass mode is off"
        return hard_stop(label, self._page_url())

    def _shut_gate(self) -> None:
        self._gate = self._login = 0.0
        self._pressed = ""
        self._blocked.clear()

    async def _refused(self, url: str) -> str | None:
        return await self._browser._refused(url)

    async def _dialog(self, dialog: Any) -> None:
        """Pages ask "are you sure?" before deleting or leaving. Only an approved action says yes."""
        with contextlib.suppress(Exception):
            if dialog.type in ("alert", "beforeunload"):
                await dialog.accept()
                if dialog.type == "alert":
                    self._notes.append(f'The page said: "{dialog.message[:300]}"')
            elif self._gate_open() or _bypassed():
                await dialog.accept()
                self._notes.append(f'The page asked: "{dialog.message[:300]}" and was answered OK.')
            else:
                await dialog.dismiss()
                self._notes.append(
                    f'The page asked: "{dialog.message[:300]}" and was answered Cancel. Answering OK needs browser_confirm_action.'
                )

    def _take_notes(self) -> list[str]:
        notes = list(self._notes)
        refused = self._browser._gatekeeper.refused
        if refused:
            notes.append("Blocked: " + "; ".join(dict.fromkeys(refused)) + ".")
            refused.clear()
        if self._blocked:
            listed = "; ".join(dict.fromkeys(f"{method} {url.split('?')[0][:160]}: {why}" for method, url, why in self._blocked))
            if self._pressed:
                then = f" If the user asked for it, call browser_confirm_action for {self._pressed}."
            elif all(method == "GET" for method, _, _ in self._blocked):
                url = self._blocked[0][1][:500]
                then = f' If the user asked for it, call browser_confirm_action with url="{url}" and a description of what opening it does.'
            else:
                then = (
                    " No control was pressed: the page sent it by itself. Approving its address with browser_confirm_action"
                    " would only load that address again, without what the page sent, so do not. Tell the user what the"
                    " page tried to do: they can finish it in the Open browser window."
                )
            notes.append(f"Blocked and not sent: {listed}. That request would complete an action, which needs the user's approval.{then}")
        self._notes.clear()
        self._blocked.clear()
        return notes

    # --- reading the page ---

    async def _snapshot(self) -> tuple[str, str, list[str]]:
        page = self._page
        zones: dict[str, list[str]] = {"dialog": [], "main": [], "chrome": []}
        framed: list[str] = []
        title, url = "", page.url
        # A public page can redirect to this machine. Its content must not reach the model.
        refused = await self._refused(url) if url.startswith(("http", "file", "ftp")) else None
        if refused:
            with contextlib.suppress(Exception):
                await page.goto("about:blank")
            raise RuntimeError(f"the page led to {url[:200]}, and {refused}. It was closed")
        for index, frame in enumerate(page.frames[:MAX_FRAMES]):
            try:
                if index and not await (await frame.frame_element()).is_visible():
                    continue
                found = await asyncio.wait_for(frame.evaluate(SNAPSHOT_JS, {**_SCRIPT_ARG, "next": self._next_ref}), 10)
            except Exception:  # A frame can vanish or refuse scripts. The rest of the page still reads.
                continue
            self._next_ref = found["next"]
            if index == 0:
                title, url = found["title"], found["url"]
                for zone, text in found["lines"]:
                    zones[zone].append(text)
            elif found["lines"]:
                framed += [f"--- embedded frame ({urlsplit(frame.url).hostname or 'no address'}) ---", *(text for _, text in found["lines"])]
        lines: list[str] = []
        if zones["dialog"]:
            lines += ["--- dialog ---", *zones["dialog"], "--- page ---"]
        lines += zones["main"] + framed
        if zones["chrome"]:
            lines += ["--- site header, navigation and footer ---", *zones["chrome"]]
        lines = [line for index, line in enumerate(lines) if index == 0 or line != lines[index - 1]]
        self._seen, self._text, self._head = (url, lines), "\n".join(lines), f"{title}\n{url}"
        return title, url, lines

    def _shown(self, offset: int = 0) -> str:
        piece, following = _chunk(self._text, offset, PAGE_CHARS)
        if not piece:
            return f"{self._head}\n\n(no text{' past that offset' if offset else ' on this page'})"
        note = self._sign_in_note(self._text) if offset == 0 else ""
        return f"{self._head}\n\n{piece}" + (_more(self._text, following) if following else "") + note

    def _password_hosts(self) -> list[str]:
        """The sites whose password boxes are on the page. A box in an embedded frame belongs to the frame's site,
        which is the site the vault will release a value for."""
        page = (urlsplit(self._seen[0]).hostname or "").lower().rstrip(".")
        host, hosts = page, []
        for line in self._seen[1]:
            heading = _FRAME_HEADING.match(line)
            if heading:
                host = heading.group(1).lower().rstrip(".")
            elif line.startswith("--- "):
                host = page  # The page's own header or footer follows the frames.
            elif _PASSWORD_BOX.search(line) and host and host not in hosts:
                hosts.append(host)
        return hosts

    def _sign_in_note(self, text: str) -> str:
        """At a sign-in page, what the vault holds for the site, so the agent signs in or asks without being told."""
        if not _PASSWORD_BOX.search(text):
            return ""
        return "".join(self._host_note(host) for host in self._password_hosts())

    @staticmethod
    def _host_note(host: str) -> str:
        if "." not in host:
            return ""
        # Exact-site entries first: they are the likeliest match when one site has several.
        saved = sorted(
            (e for e in vault_entries() if e["kind"] == "password" and fits_site(e, f"https://{host}/")),
            key=lambda e: e["domain"] != host,
        )
        if saved:
            listed = "; ".join(
                f'"{e["label"]}" ({e["id"]}' + (f', username {e["username"]}' if e["username"] else "") + ")" for e in saved
            )
            return (
                f"\n\n[Sign-in page for {host}. Saved in the vault that may be used here: {listed}. If the task needs this"
                " sign-in, sign in now without asking: browser_fill_secret the username, then the password, then press"
                " the sign-in button.]"
            )
        return (
            f"\n\n[Sign-in page for {host}, and nothing is saved in the vault for it. If the task needs this sign-in,"
            f' call request_secret(label="{host} login", kind="password", domain="{host}") now, without asking first:'
            " the user gets a popup. Then sign in with browser_fill_secret.]"
        )

    async def _settle(self) -> None:
        await asyncio.sleep(0.25)  # Long enough for a click to start a page load.
        page = self._page
        with contextlib.suppress(Exception):
            await page.wait_for_load_state("domcontentloaded", timeout=10_000)
        with contextlib.suppress(Exception):
            await page.wait_for_load_state("networkidle", timeout=2_500)

    async def _after(self, did: str) -> str:
        """What an action changed: the new page if the address changed, otherwise only the new lines."""
        await self._settle()
        old_url, old_lines = self._seen
        _, url, lines = await self._snapshot()
        parts = [did, *self._take_notes()]
        if urldefrag(url)[0] != urldefrag(old_url)[0]:
            return "\n".join([*parts, "Now at: " + self._shown()])
        known = set(old_lines)
        fresh = "\n".join(line for line in lines if line not in known and not line.startswith("--- "))
        if not fresh:
            return "\n".join([*parts, "Nothing visible on the page changed."])
        piece, following = _chunk(fresh, 0, CHANGE_CHARS)
        tail = "\n[More changed than is shown. browser_read() returns the whole page.]" if following else ""
        return "\n".join([*parts, "New on the page:", piece + tail]) + self._sign_in_note(fresh)

    async def _find(self, element: str) -> Any:
        number = re.search(r"\d+", str(element))
        if not number:
            raise ValueError(f"{element!r} is not a control number. Use a number shown in square brackets on the page")
        for frame in self._page.frames:
            with contextlib.suppress(Exception):
                found = frame.locator(f'[data-charm-ref="{number.group(0)}"]')
                if await found.count():
                    return found.first
        raise ValueError(f"control [{number.group(0)}] is not on the page now. Call browser_read to see the page as it is")

    async def _describe(self, control: Any) -> dict[str, Any]:
        return await control.evaluate(DESCRIBE_JS, _SCRIPT_ARG)

    async def _press(self, control: Any) -> None:
        from playwright.async_api import TimeoutError as Timeout

        try:
            await control.click(timeout=6_000)
        except Timeout:
            await control.click(timeout=3_000, force=True)  # Covered by something. Press it anyway.

    @staticmethod
    def _refusal(element: str, info: dict[str, Any], reason: str) -> str:
        number = re.search(r"\d+", str(element)).group(0)  # type: ignore[union-attr]
        return (
            f'Not pressed: [{number}] "{info["label"][:80]}" is a final control ({reason}), and pressing it needs the'
            f' user\'s approval. Call browser_confirm_action(element="{number}", label=..., description=...) with its'
            " exact label and a plain description of what will happen. It asks the user by itself."
        )

    # --- the tools ---

    async def _do_open(self, url: str) -> str:
        url = url.strip()
        if "://" not in url:
            url = "https://" + url
        refused = await self._refused(url)
        if refused or urlsplit(url).scheme not in ("http", "https"):
            return f"Error: cannot open {url}: {refused or 'only http and https addresses are allowed'}."
        self._shut_gate()
        return await self._goto(url)

    async def _goto(self, url: str) -> str:
        try:
            try:
                await self._page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            except Exception as error:
                if "interrupted by another navigation" not in str(error):
                    raise
                await asyncio.sleep(0.5)  # The page was still leaving the last address. Once more.
                await self._page.goto(url, wait_until="domcontentloaded", timeout=30_000)
        except Exception as error:
            notes = self._take_notes()
            if notes:
                return "\n".join(["Not opened.", *notes])
            raise RuntimeError(f"could not open {url}: {_brief(error)}") from error
        await self._settle()
        await self._snapshot()
        return "\n".join([*self._take_notes(), self._shown()])

    async def _do_read(self, offset: int, find: str) -> str:
        if find:
            await self._snapshot()
            lines = self._seen[1]
            wanted = find.lower()
            hits = [index for index, line in enumerate(lines) if wanted in line.lower()]
            if not hits:
                return f'{self._head}\n\nNo line on the page contains "{find}".'
            keep = sorted({near for index in hits for near in range(max(0, index - 1), min(len(lines), index + 3))})
            piece, following = _chunk("\n".join(lines[index] for index in keep), 0, PAGE_CHARS)
            return f'{self._head}\n\nLines containing "{find}", with their neighbours:\n{piece}' + (
                "\n[More matches than shown. Use a longer find text.]" if following else ""
            )
        if offset <= 0 or not self._text:
            await self._snapshot()
        return "\n".join([*self._take_notes(), self._shown(max(0, offset))])

    async def _do_click(self, element: str) -> str:
        control = await self._find(element)
        info = await self._describe(control)
        bypass = bool(info["final"]) and self._bypass_stop(info["label"]) is None
        if info["final"] and not bypass:
            return self._refusal(element, info, info["final"])
        if info["disabled"]:
            return f'Error: [{element}] "{info["label"][:80]}" is disabled. Something else on the page has to be filled in or chosen first.'
        self._shut_gate()
        self._pressed = f'the control "{info["label"][:80]}"'
        if bypass:
            self._gate = time.monotonic() + GATE_SECONDS
        if info["login"]:
            self._login = time.monotonic() + GATE_SECONDS
        await self._press(control)
        return await self._after(f'Clicked "{info["label"][:80]}"' + (" (bypass mode: no approval needed)." if bypass else "."))

    async def _do_type(self, element: str, text: str, press_enter: bool) -> str:
        control = await self._find(element)
        info = await self._describe(control)
        if info["type"] == "password":
            return (
                f'Not typed: [{element}] is a password box. Passwords come only from the vault: use'
                " browser_fill_secret, or request_secret first if nothing is saved for this site."
            )
        self._shut_gate()
        if info["typed"]:  # A suggestion list only answers real key presses.
            await control.fill("", timeout=6_000)
            await control.press_sequentially(text, delay=25)
        else:
            await control.fill(text, timeout=6_000)
        did = f'Typed into "{info["label"][:80]}".'
        searching = info["type"] == "search" or "search" in info["label"].lower()
        # On a mail or chat site, Enter in a text box sends what was typed, often with no sign of it on the page.
        sends = press_enter and not searching and _bypassed() and messaging_site(self._page_url())
        if sends:
            info["enterFinal"] = "here Enter sends the message"
        # Enter here submits the form, so it counts as pressing its submit control: on a course site, that hands in.
        bypass = bool(info["enterFinal"]) and not sends and self._bypass_stop(f'submit {info["label"]} {text}') is None
        if press_enter and info["enterFinal"] and not bypass:
            did += (
                f" Enter was not pressed: here it would submit the form ({info['enterFinal']}), which needs the user's"
                " approval. Use browser_confirm_action on the form's submit control."
            )
        elif press_enter:
            self._pressed = "the form's submit control"
            if bypass:
                self._gate = time.monotonic() + GATE_SECONDS
            if info["login"]:
                self._login = time.monotonic() + GATE_SECONDS
            await control.press("Enter")
            did += " Pressed Enter."
        return await self._after(did)

    async def _do_select(self, element: str, option: str) -> str:
        control = await self._find(element)
        info = await self._describe(control)
        options: list[str] | None = info["options"]
        if options is None:
            return f"Error: [{element}] is not a dropdown list. Click it to open it, then click the option you want."
        wanted = " ".join(option.lower().split())
        lowered = [name.lower() for name in options]
        hits = [i for i, name in enumerate(lowered) if name == wanted]
        hits = hits or [i for i, name in enumerate(lowered) if name.startswith(wanted)] or [i for i, name in enumerate(lowered) if wanted in name]
        if len(hits) != 1 and not (hits and lowered[hits[0]] == wanted):
            listed = " | ".join(options[:60])
            return f'Error: {"no" if not hits else "more than one"} option matches "{option}". The options are: {listed}'
        self._shut_gate()
        await control.select_option(index=hits[0], timeout=6_000)
        return await self._after(f'Chose "{options[hits[0]]}" in "{info["label"][:80]}".')

    async def _do_upload(self, element: str, path: str) -> str:
        target = inside(path, must_exist=True)
        control = await self._find(element)
        info = await self._describe(control)
        self._shut_gate()
        if info["type"] == "file":
            await control.set_input_files(str(target), timeout=6_000)
        elif info["final"]:
            return self._refusal(element, info, info["final"])
        else:
            self._pressed = f'the control "{info["label"][:80]}"'
            async with self._page.expect_file_chooser(timeout=6_000) as chooser:
                await self._press(control)
            await (await chooser.value).set_files(str(target))
        return await self._after(f"Attached {shown(target)}.")

    async def _do_back(self) -> str:
        self._shut_gate()
        await self._page.go_back(wait_until="domcontentloaded", timeout=30_000)
        return await self._after("Went back.")

    async def _do_wait(self, seconds: float, text: str) -> str:
        seconds = min(max(seconds, 0.0), 30.0)
        did = f"Waited {seconds:g} seconds."
        if text:
            try:
                await self._page.get_by_text(text).first.wait_for(timeout=seconds * 1000)
                did = f'"{text}" is on the page.'
            except Exception:
                did = f'"{text}" did not appear within {seconds:g} seconds.'
        else:
            await asyncio.sleep(seconds)
        return await self._after(did)

    async def _secret_on_page(self) -> bool:
        """Whether a box the vault filled may still be on the screen with its value. Each box is checked itself,
        wherever it is: any frame, inside a shadow root. When a box cannot be checked, it counts as still there,
        unless its frame is gone or has since loaded another address: then the page on screen is a new one."""
        if not self._filled:
            return False
        await self._settle()  # A page still loading may show the old document.
        still = []
        for box, frame, address in self._filled:
            try:
                if await box.evaluate(_STILL_FILLED_JS):
                    still.append((box, frame, address))
            except Exception:
                if not frame.is_detached() and urldefrag(frame.url)[0] == urldefrag(address)[0]:
                    still.append((box, frame, address))  # Cannot tell. Assume the value is showing.
        self._filled = still
        return bool(still)

    async def _do_screenshot(self) -> Any:
        if await self._secret_on_page():
            return (
                "Error: no screenshot while a value from the vault is filled in on the page: the picture could show it."
                " Use browser_read, or take the screenshot once the sign-in is done."
            )
        picture = await self._page.screenshot(type="jpeg", quality=60, scale="css")
        if settings.model.startswith("anthropic:") or (":" not in settings.model and settings.model.startswith("claude")):
            return [
                {"type": "text", "text": f"The visible part of {self._page.url[:200]}"},
                {"type": "image", "base64": base64.b64encode(picture).decode(), "mime_type": "image/jpeg"},
            ]
        # Other model services take no pictures from a tool. Keep it where the user can open it.
        target = inside(f"/screenshots/page-{int(time.time())}.jpg")
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(picture)
        return f"This model cannot look at pictures from tools. The screenshot is saved for the user at {shown(target)}."

    async def _do_fill_secret(self, entry_id: str, element: str, field: str, reveal: Reveal) -> str:
        if field not in ("password", "username"):
            return 'Error: field must be "password" or "username".'
        control = await self._find(element)
        info = await self._describe(control)
        if field == "password" and info["type"] != "password":
            return f'Error: [{element}] "{info["label"][:80]}" is not a password box. A password goes only into one.'
        if field == "username" and (info["tag"] != "input" or info["type"] not in ("text", "email", "tel")):
            return f'Error: [{element}] "{info["label"][:80]}" is not a box for a username or email.'
        # The address of the document the box is in, which for a box in an embedded frame is the frame's own.
        address = await control.evaluate("(el) => el.ownerDocument.location.href")
        try:
            value = reveal(entry_id, field, address)
        except ValueError as error:  # The vault refused: wrong site, no such entry. The message holds no value.
            return f"Error: {error}"
        self._shut_gate()
        try:
            if field == "password":
                box = await control.element_handle(timeout=6_000)
                frame = await box.owner_frame()
                self._filled.append((box, frame, frame.url))
                await box.fill(value, timeout=6_000)
            else:
                await control.fill(value, timeout=6_000)
        except Exception:  # Its message could carry the value. Say only what failed.
            return f'Error: [{element}] could not be filled in. Call browser_read to see the page as it is.'
        finally:
            value = ""
        return await self._after(f'Filled the saved {field} into "{info["label"][:80]}".')

    async def _do_check_confirm(self, description: str, element: str, label: str, url: str) -> str:
        """Why a browser_confirm_action call cannot work as given, checked before the user is asked. "" if it can."""
        if bool(element.strip()) == bool(url.strip()):
            return "Error: give either element (with its label) or url, not both and not neither."
        if not description.strip():
            return "Error: give a description of exactly what will happen."
        if url.strip():
            refused = await self._refused(url.strip())
            return f"Error: cannot open {url}: {refused}." if refused else ""
        if not label.strip():
            return "Error: give the control's label exactly as the page shows it."
        info = await self._describe(await self._find(element))
        if not _same_label(label, info["label"]):
            return f'Error: [{element}] is labelled "{info["label"][:120]}", not "{label}". Call browser_read and try again.'
        return ""

    async def _do_confirm(self, description: str, element: str, label: str, url: str) -> str:
        if bool(element.strip()) == bool(url.strip()):
            return "Error: give either element (with its label) or url, not both and not neither."
        if url.strip():
            refused = await self._refused(url.strip())
            if refused:
                return f"Error: cannot open {url}: {refused}."
            self._shut_gate()
            self._gate = time.monotonic() + GATE_SECONDS
            return "Approved by the user. " + await self._goto(url.strip())
        control = await self._find(element)
        info = await self._describe(control)
        if not _same_label(label, info["label"]):
            return (
                f'Error: nothing was pressed. [{element}] is labelled "{info["label"][:120]}", not "{label}". The user'
                " approved a different control. Call again with the label exactly as the page shows it and a"
                " description that matches what this control does."
            )
        self._shut_gate()
        self._pressed = f'the control "{info["label"][:80]}"'
        self._gate = time.monotonic() + GATE_SECONDS
        await self._press(control)
        return await self._after(f'Approved by the user. Pressed "{info["label"][:80]}".')


_browser: Browser | None = None


def browser_page_url(chat: str) -> str:
    """The address of the page the chat's tab is on, or "" when it has none open."""
    return _browser.page_url(chat) if _browser else ""


async def browser_confirm_problem(chat: str, args: dict[str, Any]) -> str:
    """Why a browser_confirm_action call would fail, checked before the user is asked to approve it. "" if none."""
    given = [str(args.get(name) or "") for name in ("description", "element", "label", "url")]
    if _browser is None:
        if bool(given[1].strip()) == bool(given[3].strip()):
            return "Error: give either element (with its label) or url, not both and not neither."
        return "Error: the browser is not running. Open the page first." if given[1].strip() else ""
    return await _browser.check_confirm(chat, *given)


def browser_available() -> bool:
    try:
        import playwright  # noqa: F401
    except ImportError:
        return False
    return True


def browser_tools(saved_profile: bool = True) -> list[Any]:
    """The browser tools, over one browser for the whole process. saved_profile=False uses a throwaway profile:
    no sign-ins, nothing kept."""
    global _browser
    browser = _browser = Browser(settings.browser_profile if saved_profile else None)

    @tool
    async def browser_open(url: str, *, config: RunnableConfig) -> str:
        """Open a web address in the browser and return the page as text. Each control has a number in square
        brackets, like [12 button "Search"]: pass that number to the other browser tools."""
        return await browser.run(_chat(config), "open", url)

    @tool
    async def browser_read(offset: int = 0, find: str = "", *, config: RunnableConfig) -> str:
        """Read the current page again as text. offset continues a long page where the last call stopped. find
        returns only the lines that contain that text."""
        return await browser.run(_chat(config), "read", offset, find)

    @tool
    async def browser_click(element: str, *, config: RunnableConfig) -> str:
        """Click the control with this number. Refuses a control marked FINAL: that needs browser_confirm_action."""
        return await browser.run(_chat(config), "click", element)

    @tool
    async def browser_type(element: str, text: str, press_enter: bool = False, *, config: RunnableConfig) -> str:
        """Replace the text in a field. press_enter also presses Enter, for a search box."""
        return await browser.run(_chat(config), "type", element, text, press_enter)

    @tool
    async def browser_select(element: str, option: str, *, config: RunnableConfig) -> str:
        """Choose an option by its visible text in a dropdown the page shows as "select"."""
        return await browser.run(_chat(config), "select", element, option)

    @tool
    async def browser_upload(element: str, path: str, *, config: RunnableConfig) -> str:
        """Attach a file from the files folder (a path such as /resume.pdf) to a file control or an upload button."""
        return await browser.run(_chat(config), "upload", element, path)

    @tool
    async def browser_back(*, config: RunnableConfig) -> str:
        """Go back one page."""
        return await browser.run(_chat(config), "back")

    @tool
    async def browser_wait(seconds: float = 2, text: str = "", *, config: RunnableConfig) -> str:
        """Wait while the page loads or changes: this many seconds (30 at most), or until the given text appears."""
        return await browser.run(_chat(config), "wait", seconds, text)

    @tool
    async def browser_screenshot(*, config: RunnableConfig) -> Any:
        """Take a picture of the visible part of the page. Only when the text is not enough: a picture costs far more."""
        return await browser.run(_chat(config), "screenshot")

    @tool
    async def browser_confirm_action(description: str, element: str = "", label: str = "", url: str = "", *, config: RunnableConfig) -> str:
        """Press a FINAL control: pay, place an order, submit, send, delete, accept. Pauses for the user's approval.
        Give the control's number as element, its label exactly as the page shows it, and a plain description of
        exactly what will happen and to what (item, amount, recipient). To open a link that itself performs such
        an action, give url instead of element."""
        return await browser.run(_chat(config), "confirm", description, element, label, url)

    return [
        browser_open,
        browser_read,
        browser_click,
        browser_type,
        browser_select,
        browser_upload,
        browser_back,
        browser_wait,
        browser_screenshot,
        browser_confirm_action,
    ]


def browser_fill_tool(reveal: Reveal) -> Any:
    """The tool that types a saved vault value into the page. reveal holds the vault's rules: it gets the real
    address of the page the box is on and refuses any site but the one the entry was saved for."""

    @tool
    async def browser_fill_secret(entry_id: str, element: str, field: str = "password", *, config: RunnableConfig) -> str:
        """Type a value saved in the vault into a box on the current page, for signing in. entry_id is the vault
        entry (from the sign-in note on the page, list_secrets or request_secret). field is "username" or
        "password". It works only on the site the entry was saved for, and you never see the value. If nothing is
        saved for the site, call request_secret first."""
        if _browser is None:
            return "Error: the browser is not running. Open the sign-in page first."
        return await _browser.run(_chat(config), "fill_secret", entry_id, element, field, reveal)

    return browser_fill_secret


async def close_browser() -> None:
    global _browser
    browser, _browser = _browser, None
    if browser:
        await browser.close()


async def browser_sign_in(url: str = "") -> None:
    """Open the saved browser profile in a visible window and wait until the person closes it."""
    browser = _browser if _browser and _browser._profile else Browser(settings.browser_profile)
    await browser.sign_in(url)
