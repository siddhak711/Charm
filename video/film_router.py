"""Films the Router tab of the router experiment app into video/footage/router.webm.

    uv run --directory agent python ../video/film_router.py          # film
    uv run --directory agent python ../video/film_router.py stills   # screenshots only, for checking

The Router tab lives in the charm-router-experiment app (CHARM_ROUTER_URL, default localhost:5177), whose
loop server answers /router. The live calls there are the real inbox, so the filming browser only sees the
calls and reviewer findings listed below: real ones with nothing personal in them. Totals stay real.
The names of the companies the router was trained on are blurred wherever the page draws them.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import Page, Route, sync_playwright

HERE = Path(__file__).resolve().parent
FOOTAGE = HERE / "footage"
URL = os.environ.get("CHARM_ROUTER_URL", "http://localhost:5177") + "/#router"
LOOP = os.environ.get("CHARM_ROUTER_LOOP", "http://127.0.0.1:8142")
SIZE = {"width": 1600, "height": 900}

SHOWN_CALLS = [71, 64, 58, 63, 61, 17, 54, 53, 49, 43, 40, 37]
SHOWN_FINDINGS = [17, 7, 26, 10]
HIDDEN_NAMES = ["Trajectory", "Baseten"]

BLUR = """
(() => {
  const pattern = "(" + %s.join("|") + ")";
  const names = new RegExp(pattern, "gi");  // for split only; test with has, which keeps no state
  const has = new RegExp(pattern, "i");
  const style = document.createElement("style");
  style.textContent = ".co-blur{filter:blur(9px);display:inline-block}";
  const wrap = (node) => {
    if (!has.test(node.data) || node.parentElement?.closest(".co-blur,script,style")) return;
    const out = document.createDocumentFragment();
    node.data.split(names).forEach((part, i) => {
      if (!part) return;
      if (i %% 2) {
        const span = document.createElement("span");
        span.className = "co-blur";
        span.textContent = part;
        out.append(span);
      } else out.append(part);
    });
    node.replaceWith(out);
  };
  const sweep = (root) => {
    const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const found = [];
    while (walk.nextNode()) found.push(walk.currentNode);
    found.forEach(wrap);
  };
  new MutationObserver((changes) => {
    for (const c of changes) {
      if (c.type === "characterData") wrap(c.target);
      c.addedNodes.forEach((n) => (n.nodeType === 3 ? wrap(n) : n.nodeType === 1 && sweep(n)));
    }
  }).observe(document, { subtree: true, childList: true, characterData: true });
  document.addEventListener("DOMContentLoaded", () => { document.head.append(style); sweep(document.body); });
})();
""" % json.dumps(HIDDEN_NAMES)


def curated(query: str) -> bytes:
    state = json.load(urllib.request.urlopen(f"{LOOP}/router?{query}", timeout=10))
    calls = {c["note_id"]: c for c in state["calls"]}
    state["calls"] = [calls[i] for i in SHOWN_CALLS if i in calls]
    findings = {f["note_id"]: f for f in state["findings"]}
    state["findings"] = [findings[i] for i in SHOWN_FINDINGS if i in findings]
    missing = set(SHOWN_CALLS) - set(calls) | set(SHOWN_FINDINGS) - set(findings)
    if missing:
        print(f"note: not on the loop server any more: {sorted(missing)}")
    return json.dumps(state).encode()


def serve_router(route: Route) -> None:
    url = route.request.url
    if route.request.method != "GET":
        route.fulfill(status=204)  # Never change a label while filming.
        return
    route.fulfill(status=200, content_type="application/json", body=curated(url.split("?", 1)[1] if "?" in url else ""))


def open_page(play, record: Path | None):
    browser = play.chromium.launch()
    options = {"viewport": SIZE, "color_scheme": "dark"}
    if record:
        options |= {"record_video_dir": str(record), "record_video_size": SIZE}
    context = browser.new_context(**options)
    context.add_init_script(BLUR)
    context.route(lambda url: urlparse(url).path.endswith(("/router", "/router/label")), serve_router)
    page = context.new_page()
    page.goto(URL)
    page.get_by_text("Live calls").wait_for()
    page.wait_for_timeout(1500)
    if not page.get_by_text(f"latest {len(SHOWN_CALLS)}", exact=True).count():
        raise SystemExit("the page is not showing the curated calls; refusing to film the real inbox")
    page.mouse.move(SIZE["width"] / 2, SIZE["height"] / 2)
    check_blur(page)
    return browser, context, page


def check_blur(page: Page) -> None:
    leaks = page.evaluate(
        "(names) => { const t = []; const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);"
        " while (w.nextNode()) { const n = w.currentNode; if (new RegExp(names.join('|'), 'i').test(n.data)"
        " && !n.parentElement.closest('.co-blur')) t.push(n.data); } return t; }",
        HIDDEN_NAMES,
    )
    if leaks:
        raise SystemExit(f"unblurred company names on the page: {leaks}")


def glide_to(page: Page, text, offset: int, ms: int) -> None:
    target = page.get_by_text(text, exact=isinstance(text, str) and text in ("Reviewer", "Live calls", "Results by week")).first
    delta = target.evaluate("(e) => e.getBoundingClientRect().top") - offset
    steps = max(1, ms // 33)
    for _ in range(steps):
        page.mouse.wheel(0, delta / steps)
        page.wait_for_timeout(33)


def take(page: Page) -> None:
    page.wait_for_timeout(2500)  # 0: the Router heading, stats, label mix, first calls
    glide_to(page, "Live calls", 80, 2500)
    page.wait_for_timeout(2500)  # ~5s: the calls, the corrected ride receipt
    glide_to(page, "Reviewer", 60, 2500)
    page.wait_for_timeout(3000)  # ~10.5s: the reviewer's corrections
    glide_to(page, "Weekly training on", 60, 2500)
    page.wait_for_timeout(3000)  # ~16s: the five weekly steps
    glide_to(page, "Results by week", 60, 2500)
    page.wait_for_timeout(3500)  # ~22s: results by week


def stills(play) -> None:
    out = Path(tempfile.gettempdir()) / "router-stills"
    out.mkdir(exist_ok=True)
    browser, context, page = open_page(play, None)
    for i, text in enumerate([None, "Live calls", "Reviewer", "Weekly training on", "Results by week"]):
        if text:
            page.get_by_text(text, exact=text in ("Reviewer", "Live calls", "Results by week")).first.evaluate("(e) => document.querySelector('.scroll').scrollBy(0, e.getBoundingClientRect().top - 60)")
            page.wait_for_timeout(400)
        page.screenshot(path=str(out / f"{i}.png"))
    context.close()
    browser.close()
    print(f"stills in {out}")


def film(play) -> None:
    folder = Path(tempfile.mkdtemp())
    browser, context, page = open_page(play, folder)
    take(page)
    check_blur(page)  # Again after scrolling: nothing that rendered later may slip through.
    context.close()
    browser.close()
    raw = next(folder.glob("*.webm"))
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", "2.0", "-i", str(raw), "-c:v", "libvpx-vp9", "-b:v", "8M",
                    "-deadline", "realtime", "-cpu-used", "8", str(FOOTAGE / "router.webm")], check=True)
    shutil.rmtree(folder)
    print("filmed router.webm")


with sync_playwright() as play:
    FOOTAGE.mkdir(exist_ok=True)
    stills(play) if sys.argv[1:] == ["stills"] else film(play)
