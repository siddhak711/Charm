"""Films opening Report issue on the staged app copy and typing one line of feedback (not sent).

    uv run --directory agent python ../video/film_report.py http://localhost:5199
"""

import shutil
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

FOOTAGE = Path(__file__).resolve().parent / "footage"
folder = Path(tempfile.mkdtemp())
with sync_playwright() as play:
    browser = play.chromium.launch()
    context = browser.new_context(viewport={"width": 1600, "height": 900}, record_video_dir=str(folder),
                                  record_video_size={"width": 1600, "height": 900}, color_scheme="dark")
    page = context.new_page()
    page.goto(sys.argv[1])
    box = page.get_by_placeholder("Ask Charm anything")
    box.fill("!note New on Brightspace: Problem Set 4, Fri Dec 11, 11:59 PM. Course: Operations Management.")
    box.press("Enter")
    page.wait_for_timeout(5000)
    button = page.get_by_text("Report issue").first
    spot = button.bounding_box()
    page.mouse.move(spot["x"] + spot["width"] / 2, spot["y"] + spot["height"] / 2, steps=15)
    page.wait_for_timeout(300)
    button.click()
    page.wait_for_timeout(700)
    page.locator("textarea.text-input").first.press_sequentially("It skipped question 4 on the problem set.", delay=40)
    page.wait_for_timeout(1500)
    context.close()
    browser.close()
shutil.move(str(next(folder.glob("*.webm"))), FOOTAGE / "report.webm")
print("filmed report.webm")
