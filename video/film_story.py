"""Films the whole staged story in one take: chat, then the Harness tab catching the feedback.

Needs the staged app copy on APP and the stand-in loop server (fake/server.py) on 8198/8199.
    uv run --directory agent python ../video/film_story.py http://localhost:5199
Writes footage/story.webm and footage/story.json (seconds of each moment).
"""

import json
import shutil
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

FOOTAGE = Path(__file__).resolve().parent / "footage"
APP = sys.argv[1]
FIRST = "My operations management homework is due in 10 minutes, can you please submit it?"
SECOND = "Next time, text my answers to Alex and Sam before you submit."
moments: dict[str, float] = {}

folder = Path(tempfile.mkdtemp())
urllib.request.urlopen("http://127.0.0.1:8198/reset").read()
with sync_playwright() as play:
    browser = play.chromium.launch()
    context = browser.new_context(viewport={"width": 1600, "height": 900}, record_video_dir=str(folder),
                                  record_video_size={"width": 1600, "height": 900}, color_scheme="dark")
    # Promote shows its whole record, so the new fix sits above the rejected attempts.
    context.add_init_script("localStorage.setItem('charm.harness.hideOld.promote', '0')")
    page = context.new_page()
    t0 = time.time()
    mark = lambda name: moments.__setitem__(name, round(time.time() - t0, 2))
    page.goto(APP)
    box = page.get_by_placeholder("Ask Charm anything")
    box.wait_for()
    page.wait_for_timeout(1500)
    mark("blank")
    box.click()
    box.press_sequentially(FIRST, delay=38)
    mark("typed1")
    page.wait_for_timeout(300)
    box.press("Enter")
    mark("sent1")
    page.locator(".staged-shot").wait_for(timeout=60_000)
    page.wait_for_function("() => !document.querySelector('button[aria-label=Stop]')", timeout=60_000)
    mark("replied1")
    page.wait_for_timeout(2000)
    box.click()
    mark("typing2")
    box.press_sequentially(SECOND, delay=38)
    page.wait_for_timeout(300)
    box.press("Enter")
    mark("sent2")
    page.wait_for_timeout(800)
    page.wait_for_function("() => !document.querySelector('button[aria-label=Stop]')", timeout=60_000)
    mark("replied2")
    page.wait_for_timeout(1800)
    urllib.request.urlopen("http://127.0.0.1:8198/reset").read()
    page.get_by_text("Harness", exact=True).first.click()
    mark("harness")
    page.get_by_text("Self-improvement loop").wait_for()
    page.wait_for_timeout(27_000)
    mark("loop_done")
    attempt = page.get_by_text("attempt 1").first
    attempt.scroll_into_view_if_needed()
    page.evaluate("window.scrollBy({top: 180, behavior: 'smooth'})")
    page.wait_for_timeout(600)
    attempt.click()
    mark("gate")
    page.wait_for_timeout(3500)
    page.evaluate("window.scrollTo({top: 0, behavior: 'smooth'})")
    page.wait_for_timeout(1200)
    page.reload()
    page.get_by_text("Self-improvement loop").wait_for()
    page.wait_for_timeout(800)
    mark("reloaded")
    page.get_by_text("What v11 changes").click()
    mark("changes")
    page.wait_for_timeout(3500)
    mark("end")
    context.close()
    browser.close()

shutil.move(str(next(folder.glob("*.webm"))), FOOTAGE / "story.webm")
(FOOTAGE / "story.json").write_text(json.dumps(moments, indent=1))
print(json.dumps(moments))
