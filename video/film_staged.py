"""Films the staged assignment story on a scripted copy of the app (no agent, nothing real happens).

    uv run --directory agent python ../video/film_staged.py http://localhost:5199
"""

import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

FOOTAGE = Path(__file__).resolve().parent / "footage"
APP = sys.argv[1]
NOTE = "New on Brightspace: Problem Set 4, Fri Dec 11, 11:59 PM. Course: Operations Management."
moments: dict[str, float] = {}

folder = Path(tempfile.mkdtemp())
with sync_playwright() as play:
    browser = play.chromium.launch()
    context = browser.new_context(viewport={"width": 1600, "height": 900}, record_video_dir=str(folder),
                                  record_video_size={"width": 1600, "height": 900}, color_scheme="dark")
    page = context.new_page()
    t0 = time.time()
    mark = lambda name: moments.__setitem__(name, round(time.time() - t0, 2))
    page.goto(APP)
    box = page.get_by_placeholder("Ask Charm anything")
    box.wait_for()
    page.wait_for_timeout(800)
    box.fill("!note " + NOTE)
    box.press("Enter")
    mark("note")
    page.wait_for_timeout(5500)
    box.click()
    mark("typing")
    box.press_sequentially("Do it and submit it.", delay=55)
    box.press("Enter")
    mark("sent")
    approve = page.get_by_role("button", name="Approve")
    approve.wait_for(timeout=60_000)
    mark("approval")
    page.wait_for_timeout(1800)
    box_ = approve.bounding_box()
    page.mouse.move(box_["x"] + box_["width"] / 2, box_["y"] + box_["height"] / 2, steps=12)
    page.wait_for_timeout(400)
    approve.click()
    mark("approved")
    page.wait_for_timeout(6000)
    mark("done")
    context.close()
    browser.close()

shutil.move(str(next(folder.glob("*.webm"))), FOOTAGE / "staged.webm")
(FOOTAGE / "staged.json").write_text(json.dumps(moments, indent=1))
print(json.dumps(moments))
