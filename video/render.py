"""Renders the demo video: every frame of compose.html, then music, into charm-demo.mp4.

    uv run --directory agent python ../video/render.py          # full video
    uv run --directory agent python ../video/render.py 23 30    # only seconds 23 to 30, for checking

Footage goes in video/footage/ under the names in timeline.json. Any .mov or .mp4 there is converted to
.webm first (the renderer's browser cannot play H.264). A missing clip shows as a labeled empty slot.
Without footage/music.mp3 a plain 120 BPM click track stands in, so cuts can be checked against the beat.
"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
FOOTAGE = HERE / "footage"


def convert_footage() -> None:
    for source in [*FOOTAGE.glob("*.mov"), *FOOTAGE.glob("*.mp4")]:
        if source.name == "music.mp4":
            continue
        target = source.with_suffix(".webm")
        if not target.exists() or target.stat().st_mtime < source.stat().st_mtime:
            print(f"converting {source.name}")
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(source), "-an", "-vf", "scale=1600:-2",
                            "-c:v", "libvpx-vp9", "-b:v", "6M", "-row-mt", "1", "-deadline", "realtime", "-cpu-used", "8",
                            str(target)], check=True)


def click_track(path: Path, seconds: float) -> None:
    kick = "0.9*sin(2*PI*55*t)*exp(-18*mod(t,0.5))"
    hat = "0.15*(random(0)*2-1)*exp(-60*mod(t+0.25,0.5))"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    f"aevalsrc='{kick}+{hat}':s=44100:d={seconds}", str(path)], check=True)


def main() -> None:
    timeline = json.loads((HERE / "timeline.json").read_text())
    fps, total = timeline["fps"], timeline["shots"][-1]["end"]
    start, end = (float(sys.argv[1]), float(sys.argv[2])) if len(sys.argv) == 3 else (0.0, float(total))
    convert_footage()
    have = sorted(p.name for p in FOOTAGE.glob("*.webm"))
    frames = Path(tempfile.mkdtemp(prefix="charm-frames-"))
    count = round((end - start) * fps)
    with sync_playwright() as play:
        browser = play.chromium.launch(args=["--allow-file-access-from-files", "--autoplay-policy=no-user-gesture-required"])
        page = browser.new_page(viewport={"width": timeline["width"], "height": timeline["height"]})
        page.goto((HERE / "compose.html").as_uri())
        page.evaluate("([tl, have]) => setup(tl, have)", [timeline, have])
        page.evaluate("document.fonts.ready")
        for i in range(count):
            page.evaluate("(t) => render(t)", start + i / fps)
            page.screenshot(path=str(frames / f"{i:05d}.png"))
            if i % fps == 0:
                print(f"  {start + i / fps:5.1f}s", end="\r", flush=True)
        browser.close()

    music = next((m for m in (FOOTAGE / "music.mp3", FOOTAGE / "music.wav") if m.exists()), None)
    if music is None:
        music = frames / "click.wav"
        click_track(music, total)
    out = HERE / ("charm-demo.mp4" if (start, end) == (0.0, float(total)) else f"check-{start:g}-{end:g}.mp4")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-framerate", str(fps), "-i", str(frames / "%05d.png"),
                    "-ss", str(start), "-t", str(end - start), "-i", str(music),
                    "-af", f"afade=t=out:st={end - start - 0.6}:d=0.6",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16", "-c:a", "aac", "-b:a", "192k", "-shortest", str(out)],
                   check=True)
    shutil.rmtree(frames)
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
