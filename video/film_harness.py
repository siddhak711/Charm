"""Films the Harness tab of the running app, one clip per loop step, into video/footage/.

    uv run --directory agent python ../video/film_harness.py [discover replay propose promote]

Only opens and scrolls; it never presses Discover issues or anything else that runs the loop.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

FOOTAGE = Path(__file__).resolve().parent / "footage"
URL = os.environ.get("CHARM_URL", "http://localhost:5173") + "/#harness"
SIZE = {"width": 1600, "height": 900}


def glide_to(page: Page, text, offset: int, ms: int) -> None:
    """Scrolls smoothly until the first element starting with `text` sits `offset` px from the top."""
    target = page.get_by_text(text).first
    delta = target.evaluate("(e) => e.getBoundingClientRect().top") - offset
    steps = max(1, ms // 33)
    for i in range(steps):
        page.mouse.wheel(0, delta / steps)
        page.wait_for_timeout(33)


def open_step(page: Page, name: str) -> None:
    page.get_by_text(name, exact=True).first.click()


def film(play, name: str, moves) -> None:
    folder = Path(tempfile.mkdtemp())
    browser = play.chromium.launch()
    context = browser.new_context(viewport=SIZE, record_video_dir=str(folder), record_video_size=SIZE, color_scheme="dark")
    page = context.new_page()
    page.goto(URL)
    page.get_by_text("Self-improvement loop").wait_for()
    page.wait_for_timeout(1500)
    moves(page)
    page.wait_for_timeout(1500)
    context.close()
    browser.close()
    raw = next(folder.glob("*.webm"))
    # Drop the page load, re-encode at a quality the renderer can zoom into.
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", "1.4", "-i", str(raw), "-c:v", "libvpx-vp9", "-b:v", "8M",
                    "-deadline", "realtime", "-cpu-used", "8", str(FOOTAGE / f"{name}.webm")], check=True)
    shutil.rmtree(folder)
    print(f"filmed {name}.webm")


def discover(page: Page) -> None:
    glide_to(page, "Self-improvement loop", 60, 600)
    open_step(page, "Discover")
    page.wait_for_timeout(600)
    glide_to(page, "I007", 300, 900)
    page.wait_for_timeout(800)
    glide_to(page, "I040", 700, 3500)


def replay(page: Page) -> None:
    glide_to(page, "Self-improvement loop", 60, 600)
    open_step(page, "Replay")
    page.wait_for_timeout(800)
    glide_to(page, "Replay", 180, 2500)


def propose(page: Page) -> None:
    glide_to(page, "Self-improvement loop", 60, 600)
    open_step(page, "Promote")
    page.wait_for_timeout(600)
    glide_to(page, re.compile(r"^v4 12/"), 160, 2200)


def promote(page: Page) -> None:
    page.wait_for_timeout(1500)


with sync_playwright() as play:
    FOOTAGE.mkdir(exist_ok=True)
    shots = {"discover": discover, "replay": replay, "propose": propose, "promote": promote}
    for name in sys.argv[1:] or shots:
        film(play, name, shots[name])
