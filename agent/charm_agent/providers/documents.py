"""Documents in the agent's files folder: read a PDF, write a PDF from Markdown or HTML, draw a chart.

Every path is confined to the files folder, the same way the built-in file tools are.
"""

import base64
import io
import mimetypes
import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from langchain.tools import tool

from ._files import inside, shown
from .browser import INSTALL, launch_options

READ_CHARS = 12_000  # Most PDF text one call returns. About 3,000 tokens.
_PAPER = {"letter": "Letter", "a4": "A4"}

# Print styling for Markdown. HTML sources bring their own.
_STYLE = """
@page { margin: 0.75in; }
body { font: 11pt/1.45 "Helvetica Neue", Helvetica, Arial, sans-serif; color: #191919; margin: 0; }
h1 { font-size: 20pt; margin: 0 0 6pt; } h2 { font-size: 14pt; margin: 14pt 0 4pt; } h3 { font-size: 12pt; margin: 10pt 0 3pt; }
h1, h2, h3 { line-height: 1.2; break-after: avoid; }
p, ul, ol { margin: 0 0 6pt; } ul, ol { padding-left: 18pt; } li { margin: 0 0 2pt; }
table { border-collapse: collapse; margin: 6pt 0; } th, td { border: 0.5pt solid #c2c2c2; padding: 3pt 6pt; text-align: left; }
code, pre { font: 9.5pt/1.35 Menlo, Consolas, monospace; } pre { background: #f4f4f4; padding: 6pt; white-space: pre-wrap; }
img { max-width: 100%; } hr { border: 0; border-top: 0.5pt solid #c2c2c2; margin: 10pt 0; }
a { color: inherit; } blockquote { margin: 6pt 0; padding-left: 10pt; border-left: 2pt solid #c2c2c2; color: #666666; }
math[display="block"] { margin: 6pt 0; }
"""


# --- reading a PDF ---


def _wanted(pages: str, count: int) -> list[int]:
    """Page numbers, from 1, named by a range such as "2-5", "1,3,7-" or "" for all."""
    if not pages.strip():
        return list(range(1, count + 1))
    chosen: list[int] = []
    for part in pages.replace(" ", "").split(","):
        found = re.fullmatch(r"(\d*)(-?)(\d*)", part)
        if not found or not (found.group(1) or found.group(3)):
            raise ValueError(f'{pages!r} is not a page range. Write it like "3", "2-5" or "1,4-"')
        first = int(found.group(1) or 1)
        last = int(found.group(3)) if found.group(3) else (count if found.group(2) else first)
        chosen += range(max(first, 1), min(last, count) + 1)
    if not chosen:
        raise ValueError(f"the document has {count} pages; {pages!r} names none of them")
    return list(dict.fromkeys(chosen))


def _open_pdf(source: Any) -> Any:
    from pypdf import PdfReader

    reader = PdfReader(source)
    if reader.is_encrypted and not reader.decrypt(""):
        raise ValueError("the PDF is locked with a password")
    return reader


def _page_text(reader: Any, number: int) -> str:
    text = (reader.pages[number - 1].extract_text() or "").strip()
    return text or "(no text on this page: it may be a scan or a picture)"


def pdf_text(raw: bytes) -> str:
    """All the text of a PDF held in memory, page by page."""
    reader = _open_pdf(io.BytesIO(raw))
    return "\n\n".join(f"--- page {number} of {len(reader.pages)} ---\n{_page_text(reader, number)}" for number in range(1, len(reader.pages) + 1))


@tool
def read_pdf(path: str, pages: str = "") -> str:
    """Read the text of a PDF in the files folder. pages picks a range such as "3", "2-5" or "1,4-"; leave it empty
    to start at the first page. A long document stops early and says how to continue."""
    try:
        target = inside(path, must_exist=True)
        reader = _open_pdf(target)
        count = len(reader.pages)
        parts = [f"{shown(target)}: {count} page{'s' if count != 1 else ''}"]
        used = 0
        for number in _wanted(pages, count):
            text = _page_text(reader, number)
            if used and used + len(text) > READ_CHARS:
                parts.append(f'[Stopped before page {number} to keep this short. Continue with read_pdf(path, pages="{number}-").]')
                break
            if len(text) > READ_CHARS:
                text = text[:READ_CHARS] + f"\n[Page {number} is longer than fits. The rest of it was left out.]"
            parts.append(f"--- page {number} ---\n{text}")
            used += len(text)
        return "\n\n".join(parts)
    except Exception as error:  # Boundary: any file a user may hand over.
        return f"Error: {error}"


# --- writing a PDF ---

_CODE = re.compile(r"(```.*?```|~~~.*?~~~|`[^`\n]+`)", re.DOTALL)
_MATH = re.compile(
    r"\$\$(?P<block>.+?)\$\$|\\\[(?P<bracket>.+?)\\\]|\\\((?P<paren>.+?)\\\)"
    # $x$ between words. Not "$5 and $10": the opening sign is followed by no space, the closing one by no digit.
    r"|(?<![\\$\w])\$(?!\s)(?P<inline>[^$\n]+?)(?<![\s\\])\$(?![\w$])",
    re.DOTALL,
)


def _with_math(text: str) -> tuple[str, list[str]]:
    """Swap LaTeX math in Markdown for markers, and return the MathML each marker stands for.
    Chromium draws MathML itself, so no script or network is needed."""
    from latex2mathml.converter import convert

    held: list[str] = []

    def swap(found: re.Match[str]) -> str:
        block = found.group("block") or found.group("bracket")
        source = block or found.group("paren") or found.group("inline")
        try:
            held.append(convert(source.strip(), display="block" if block else "inline"))
        except Exception:  # Not LaTeX after all. Leave the text as written.
            return found.group(0)
        return f"@@charm-math-{len(held) - 1}@@"

    pieces = _CODE.split(text)  # Odd pieces are code. Dollar signs there are not math.
    return "".join(piece if index % 2 else _MATH.sub(swap, piece) for index, piece in enumerate(pieces)), held


def _markdown_page(text: str) -> str:
    import markdown

    marked, held = _with_math(text)
    body = markdown.markdown(marked, extensions=["tables", "fenced_code", "sane_lists", "attr_list", "md_in_html"])
    body = re.sub(r"@@charm-math-(\d+)@@", lambda found: held[int(found.group(1))], body)
    return f'<!doctype html><html><head><meta charset="utf-8"><style>{_STYLE}</style></head><body>{body}</body></html>'


def _embed_images(page: str, folder: Path) -> tuple[str, list[str]]:
    """Put each picture the page names into the page itself, so nothing is loaded while printing."""
    missing: list[str] = []

    def swap(found: re.Match[str]) -> str:
        address = found.group(3)
        if address.startswith("data:"):
            return found.group(0)
        if re.match(r"[a-z][a-z0-9+.-]*:", address, re.IGNORECASE):
            missing.append(f"{address} (only pictures in the files folder can be used)")
            return found.group(0)
        try:
            # "/chart.png" is from the top of the folder. "chart.png" sits beside the document.
            address = unquote(address)
            target = inside(address if address.startswith("/") else shown(folder / address), must_exist=True)
        except ValueError:
            missing.append(f"{address} (no such file in the files folder)")
            return found.group(0)
        kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        return f"{found.group(1)}{found.group(2)}data:{kind};base64,{base64.b64encode(target.read_bytes()).decode()}{found.group(2)}"

    return re.sub(r"""(<img\b[^>]*?\bsrc\s*=\s*)(["'])(.*?)\2""", swap, page, flags=re.IGNORECASE | re.DOTALL), missing


async def _print(page_html: str, paper: str) -> bytes:
    """HTML to PDF in a throwaway Chromium with scripts off and the network cut."""
    from playwright.async_api import async_playwright

    async with async_playwright() as play:
        try:
            chromium = await play.chromium.launch(**launch_options(False))
        except Exception as error:
            raise RuntimeError(INSTALL if "Executable doesn't exist" in str(error) else str(error).splitlines()[0]) from error
        try:
            context = await chromium.new_context(java_script_enabled=False, offline=True)
            await context.route("**/*", lambda route: route.abort())
            page = await context.new_page()
            await page.set_content(page_html, wait_until="load")
            return await page.pdf(format=_PAPER[paper], print_background=True, prefer_css_page_size=True)
        finally:
            await chromium.close()


@tool
async def write_pdf(source: str, output: str = "", paper: str = "letter") -> str:
    """Turn a Markdown (.md) or HTML (.html) file in the files folder into a PDF there. Pictures the file names
    (Markdown ![](chart.png), HTML <img src="chart.png">) are embedded if they are in the files folder. Markdown may
    hold LaTeX math as $x^2$ and $$...$$. For exact layout, such as a one-page résumé, write HTML with its own CSS.
    output defaults to the source's name with .pdf. paper is "letter" or "a4". Reports the page count."""
    try:
        origin = inside(source, must_exist=True)
        target = inside(output) if output.strip() else origin.with_suffix(".pdf")
        if target.suffix.lower() != ".pdf":
            raise ValueError("the output must end in .pdf")
        if paper.lower() not in _PAPER:
            raise ValueError('paper must be "letter" or "a4"')
        text = origin.read_text(encoding="utf-8", errors="replace")
        if origin.suffix.lower() in (".html", ".htm"):
            page = text if "<html" in text[:2000].lower() else f'<!doctype html><html><head><meta charset="utf-8"></head><body>{text}</body></html>'
        elif origin.suffix.lower() in (".md", ".markdown", ".txt"):
            page = _markdown_page(text)
        else:
            raise ValueError("the source must be a .md or .html file")
        page, missing = _embed_images(page, origin.parent)
        made = await _print(page, paper.lower())
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(made)
        count = len(_open_pdf(io.BytesIO(made)).pages)
        said = f"Wrote {shown(target)}: {count} page{'s' if count != 1 else ''}, {max(1, len(made) // 1024)} KB."
        if missing:
            said += " Left out: " + "; ".join(missing) + "."
        return said
    except Exception as error:  # Boundary: any document the model may write.
        return f"Error: {error}"


# --- drawing a chart ---

# Eight series colours in a fixed order, checked for colour-blind separation on a white page. Never cycled.
_SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
_INK, _QUIET, _GRID, _AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"


def _number(label: str) -> float | None:
    try:
        return float(label.replace(",", ""))
    except ValueError:
        return None


@tool
def make_chart(
    output: str,
    kind: str,
    labels: list[str],
    series: dict[str, list[float]],
    title: str = "",
    x_label: str = "",
    y_label: str = "",
) -> str:
    """Draw a line or bar chart from a small table of numbers and save it as a picture in the files folder.
    kind is "line" or "bar". labels are the values along the bottom, in order. series maps each line's or bar
    group's name to its numbers, one per label: {"Revenue": [1, 2, 3]}. output ends in .png or .svg."""
    try:
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure

        target = inside(output)
        if target.suffix.lower() not in (".png", ".svg"):
            raise ValueError("the output must end in .png or .svg")
        if kind not in ("line", "bar"):
            raise ValueError('kind must be "line" or "bar"')
        if not labels or not series:
            raise ValueError("give at least one label and one series")
        if len(series) > len(_SERIES):
            raise ValueError(f"at most {len(_SERIES)} series fit one chart. Combine the smallest or draw two charts")
        for name, values in series.items():
            if len(values) != len(labels):
                raise ValueError(f'series "{name}" has {len(values)} numbers for {len(labels)} labels')

        figure = Figure(figsize=(6.4, 4.0), dpi=200, layout="constrained", facecolor="white")
        FigureCanvasAgg(figure)
        axes = figure.subplots()
        places = list(range(len(labels)))
        if kind == "line":
            numbers = [_number(str(label)) for label in labels]
            numeric = all(number is not None for number in numbers)
            across = numbers if numeric else places
            for color, (name, values) in zip(_SERIES, series.items()):
                axes.plot(across, values, color=color, linewidth=2, marker="o", markersize=5, markeredgecolor="white", markeredgewidth=1, label=name)
            if not numeric:
                axes.set_xticks(places, [str(label) for label in labels])
        else:
            width = min(0.8 / len(series), 0.5)  # Thin bars: a single series does not fill the plot.
            for index, (color, (name, values)) in enumerate(zip(_SERIES, series.items())):
                offset = (index - (len(series) - 1) / 2) * width
                axes.bar([place + offset for place in places], values, width=width * 0.92, color=color, label=name)
            axes.set_xticks(places, [str(label) for label in labels])
            axes.axhline(0, color=_AXIS, linewidth=0.8)
        if max(len(str(label)) for label in labels) * len(labels) > 70:
            axes.tick_params(axis="x", labelrotation=35)
            for tick in axes.get_xticklabels():
                tick.set_horizontalalignment("right")
        for side in ("top", "right", "left"):
            axes.spines[side].set_visible(False)
        axes.spines["bottom"].set_color(_AXIS)
        axes.grid(axis="y", color=_GRID, linewidth=0.8)
        axes.set_axisbelow(True)
        axes.tick_params(colors=_QUIET, length=0, labelsize=9)
        if title:
            axes.set_title(title, color=_INK, fontsize=12, fontweight="bold", loc="left", pad=10)
        if x_label:
            axes.set_xlabel(x_label, color=_QUIET, fontsize=9)
        if y_label:
            axes.set_ylabel(y_label, color=_QUIET, fontsize=9)
        if len(series) > 1:  # One series is named by the title. Two or more need a key.
            axes.legend(frameon=False, fontsize=9, labelcolor=_INK, loc="best")
        target.parent.mkdir(parents=True, exist_ok=True)
        figure.savefig(target)
        return f"Wrote {shown(target)}: a {kind} chart of {len(series)} series over {len(labels)} points. Use it in a document as ![{title or 'chart'}]({shown(target)})."
    except Exception as error:  # Boundary: any numbers the model may pass.
        return f"Error: {error}"


def document_tools() -> list[Any]:
    return [read_pdf, write_pdf, make_chart]
