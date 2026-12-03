"""Image work for zoom-lens: load a picture once, then cut and scale pieces of it.

Why this exists: an image sent to Claude is shrunk so its long side is at most
about 1568 px (2576 px on Claude 4.7 and later). Fine detail in a big photo is
thrown away by that shrink. Here we cut a region out of the *original* file and
shrink (or enlarge) only that region, so Claude sees it at full detail.

Everything here is plain Pillow and has no MCP code, so it is easy to test.
"""

from __future__ import annotations

import io
import math
import os
import string
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

# Big scans and panoramas are legitimate here; Pillow's default bomb guard
# (about 179 megapixels) is raised, but not removed.
Image.MAX_IMAGE_PIXELS = 400_000_000

#: Long side, in pixels, of every picture we hand back. 1568 is safe for all
#: current Claude models; set ZOOM_LENS_MAX_SIDE=2576 for Claude 4.7 and later.
MAX_SIDE = int(os.environ.get("ZOOM_LENS_MAX_SIDE", "1568"))
#: Never enlarge a small crop more than this much (enlarging adds no detail,
#: it only makes small things easier for the model to look at).
MAX_UPSCALE = float(os.environ.get("ZOOM_LENS_MAX_UPSCALE", "4"))
#: Returned JPEGs are kept under this many bytes (some clients cap tool results near 1 MB).
MAX_BYTES = int(os.environ.get("ZOOM_LENS_MAX_BYTES", "900000"))
#: Optional list of folders (separated by ':') that pictures must live under.
ROOTS = [Path(p).expanduser().resolve() for p in os.environ.get("ZOOM_LENS_ROOTS", "").split(":") if p]

#: Extra margin around a zoomed grid cell, as a fraction of the cell size.
CELL_PAD = 0.15

LETTERS = string.ascii_uppercase


class LensError(ValueError):
    """A problem the caller can fix (bad path, bad box, ...). Shown to the model as-is."""


# --------------------------------------------------------------------------- loading


def resolve_path(path: str) -> Path:
    """Turn a user path (may start with ~) into an absolute file path, checking ROOTS."""
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise LensError(f"No such image file: {p}")
    if ROOTS and not any(p.is_relative_to(r) for r in ROOTS):
        raise LensError(f"{p} is outside the allowed folders: {', '.join(map(str, ROOTS))}")
    return p


@lru_cache(maxsize=4)
def _load_cached(path: str, mtime_ns: int, size: int) -> Image.Image:
    """Decode once and keep the last few pictures in memory (big files decode slowly)."""
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)  # phone photos: honour the rotation flag
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            rgba = im.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.getchannel("A"))
            return bg
        return im.convert("RGB")


def load(path: str) -> tuple[Path, Image.Image]:
    """Return the resolved path and the decoded, upright RGB picture."""
    p = resolve_path(path)
    st = p.stat()
    try:
        return p, _load_cached(str(p), st.st_mtime_ns, st.st_size)
    except Image.DecompressionBombError as e:
        raise LensError(f"Image is too large to open safely: {e}") from e
    except OSError as e:
        raise LensError(f"Could not read {p} as an image: {e}") from e


# --------------------------------------------------------------------------- geometry


@dataclass(frozen=True)
class Box:
    """A region of the original picture in pixels; right/bottom are exclusive."""

    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    def __str__(self) -> str:
        return f"x {self.left}-{self.right}, y {self.top}-{self.bottom} ({self.width}x{self.height} px)"


def fit_scale(w: int, h: int, max_side: int = MAX_SIDE) -> float:
    """Scale factor that makes the long side at most max_side (never above 1)."""
    return min(1.0, max_side / max(w, h))


def auto_grid(w: int, h: int, max_side: int = MAX_SIDE) -> tuple[int, int]:
    """Pick columns and rows for the overview grid.

    Each cell should be small enough to come back at (close to) full detail when
    zoomed alone, while the grid stays readable: at least 3 and at most 12 per side.
    """
    target = max_side / 2  # a cell this size can be zoomed and enlarged about 2x
    cols = min(12, max(3, math.ceil(w / target)))
    rows = min(12, max(3, math.ceil(h / target)))
    return cols, rows


def col_label(i: int) -> str:
    return LETTERS[i] if i < 26 else LETTERS[i // 26 - 1] + LETTERS[i % 26]


def cell_box(w: int, h: int, cols: int, rows: int, col: int, row: int) -> Box:
    """Pixel box of one grid cell (0-based col/row)."""
    return Box(
        left=round(col * w / cols),
        top=round(row * h / rows),
        right=round((col + 1) * w / cols),
        bottom=round((row + 1) * h / rows),
    )


def parse_cell(label: str, cols: int, rows: int) -> tuple[int, int]:
    """'B3' -> (1, 2). Letters are columns (left to right), numbers are rows (top to bottom)."""
    s = label.strip().upper()
    letters = s.rstrip("0123456789")
    digits = s[len(letters):]
    if not letters or not digits or not letters.isalpha():
        raise LensError(f"Cell '{label}' should look like B3 (column letter, row number).")
    col = 0
    for ch in letters:
        col = col * 26 + (ord(ch) - 64)
    col -= 1
    row = int(digits) - 1
    if not (0 <= col < cols and 0 <= row < rows):
        raise LensError(
            f"Cell '{label}' is outside the {cols}x{rows} grid (A1 to {col_label(cols - 1)}{rows})."
        )
    return col, row


def cells_box(spec: str, w: int, h: int, cols: int, rows: int) -> Box:
    """'B3' or a range 'B3:C4' -> the pixel box covering those cells."""
    parts = spec.split(":")
    if len(parts) > 2:
        raise LensError("Use one cell (B3) or a range of cells (B3:C4).")
    (c1, r1), (c2, r2) = parse_cell(parts[0], cols, rows), parse_cell(parts[-1], cols, rows)
    a = cell_box(w, h, cols, rows, min(c1, c2), min(r1, r2))
    b = cell_box(w, h, cols, rows, max(c1, c2), max(r1, r2))
    return Box(a.left, a.top, b.right, b.bottom)


def clamp_box(x1: float, y1: float, x2: float, y2: float, w: int, h: int, units: str = "px") -> Box:
    """Turn user numbers into a valid pixel box inside the picture.

    units: "px" (pixels of the original), "fraction" (0 to 1) or "percent" (0 to 100).
    Corners may be given in any order.
    """
    if units == "fraction":
        x1, x2, y1, y2 = x1 * w, x2 * w, y1 * h, y2 * h
    elif units == "percent":
        x1, x2, y1, y2 = x1 * w / 100, x2 * w / 100, y1 * h / 100, y2 * h / 100
    elif units != "px":
        raise LensError("units must be 'px', 'fraction' or 'percent'.")
    left, right = sorted((x1, x2))
    top, bottom = sorted((y1, y2))
    box = Box(
        max(0, math.floor(left)),
        max(0, math.floor(top)),
        min(w, math.ceil(right)),
        min(h, math.ceil(bottom)),
    )
    if box.width < 2 or box.height < 2:
        raise LensError(f"That region is empty or outside the {w}x{h} picture.")
    return box


def pad_box(box: Box, pad: float, w: int, h: int) -> Box:
    """Grow a box by a fraction of its size on every side (context around the target)."""
    if pad <= 0:
        return box
    dx, dy = box.width * pad, box.height * pad
    return clamp_box(box.left - dx, box.top - dy, box.right + dx, box.bottom + dy, w, h)


# --------------------------------------------------------------------------- output


def encode_jpeg(im: Image.Image, max_bytes: int = MAX_BYTES) -> bytes:
    """JPEG with full colour detail (no chroma subsampling), lowering quality only if too big."""
    for quality in (92, 85, 75, 65, 50):
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality, subsampling=0, optimize=True)
        if buf.tell() <= max_bytes:
            return buf.getvalue()
    return buf.getvalue()


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # very old Pillow
        return ImageFont.load_default()


def draw_grid(view: Image.Image, cols: int, rows: int) -> Image.Image:
    """Draw labelled grid lines on a (shrunk) view of the picture."""
    out = view.copy()
    d = ImageDraw.Draw(out)
    w, h = out.size
    fsize = max(12, min(28, min(w // cols, h // rows) // 6))
    font = _font(fsize)
    for i in range(1, cols):
        x = round(i * w / cols)
        d.line([(x, 0), (x, h)], fill=(0, 0, 0), width=3)
        d.line([(x, 0), (x, h)], fill=(255, 230, 0), width=1)
    for j in range(1, rows):
        y = round(j * h / rows)
        d.line([(0, y), (w, y)], fill=(0, 0, 0), width=3)
        d.line([(0, y), (w, y)], fill=(255, 230, 0), width=1)
    for i in range(cols):
        for j in range(rows):
            label = f"{col_label(i)}{j + 1}"
            x, y = round(i * w / cols) + 3, round(j * h / rows) + 3
            l, t, r, b = d.textbbox((x, y), label, font=font)
            d.rectangle([l - 2, t - 2, r + 2, b + 2], fill=(0, 0, 0))
            d.text((x, y), label, fill=(255, 230, 0), font=font)
    return out


@dataclass
class View:
    """A picture to hand back, plus the plain-words note that goes with it."""

    jpeg: bytes
    note: str


def describe(path: str) -> dict:
    """Facts about the picture and how much detail a normal look at it loses."""
    p, im = load(path)
    w, h = im.size
    s = fit_scale(w, h)
    cols, rows = auto_grid(w, h)
    return {
        "path": str(p),
        "width": w,
        "height": h,
        "megapixels": round(w * h / 1e6, 2),
        "file_bytes": p.stat().st_size,
        "max_side_returned": MAX_SIDE,
        "whole_picture_shown_at": f"{round(w * s)}x{round(h * s)}",
        "detail_kept_in_whole_view_percent": round(100 * s * s, 1),
        "suggested_grid": f"{cols}x{rows}",
        "advice": (
            "Small enough to see whole; zoom only enlarges."
            if s >= 1
            else "Fine detail is lost in a whole view. Call overview, then zoom into cells."
        ),
    }


def overview(path: str, cols: int | None = None, rows: int | None = None, grid: bool = True) -> View:
    """The whole picture, shrunk to fit, with a lettered grid to point at regions."""
    p, im = load(path)
    w, h = im.size
    if cols is None or rows is None:
        ac, ar = auto_grid(w, h)
        cols, rows = cols or ac, rows or ar
    if not (1 <= cols <= 52 and 1 <= rows <= 52):
        raise LensError("cols and rows must be between 1 and 52.")
    s = fit_scale(w, h)
    view = im.resize((max(1, round(w * s)), max(1, round(h * s))), Image.Resampling.LANCZOS) if s < 1 else im
    if grid:
        view = draw_grid(view, cols, rows)
    cw, ch = w / cols, h / rows
    note = (
        f"{p.name}: original {w}x{h} px, shown at {view.width}x{view.height} "
        f"({round(100 * s * s, 1)}% of the pixels).\n"
        + (
            f"Grid {cols} columns (A-{col_label(cols - 1)}) x {rows} rows (1-{rows}); "
            f"each cell is about {cw:.0f}x{ch:.0f} original px. Columns run left to right, rows top to bottom.\n"
            f"To look closer call zoom with cell='B3' or a range like 'B3:C4' "
            f"(pass cols={cols}, rows={rows} if you changed them), or with a pixel box x1,y1,x2,y2."
            if grid
            else "To look closer call zoom with a pixel box x1,y1,x2,y2 in original pixels."
        )
    )
    return View(encode_jpeg(view), note)


def zoom(
    path: str,
    x1: float | None = None,
    y1: float | None = None,
    x2: float | None = None,
    y2: float | None = None,
    units: str = "px",
    cell: str | None = None,
    cols: int | None = None,
    rows: int | None = None,
    pad: float | None = None,
) -> View:
    """Cut a region from the original picture and return it as large as allowed."""
    p, im = load(path)
    w, h = im.size
    if cell:
        if cols is None or rows is None:
            ac, ar = auto_grid(w, h)
            cols, rows = cols or ac, rows or ar
        box = cells_box(cell, w, h, cols, rows)
    elif None not in (x1, y1, x2, y2):
        box = clamp_box(x1, y1, x2, y2, w, h, units)  # type: ignore[arg-type]
    else:
        raise LensError("Give either cell (like 'B3') or all four of x1, y1, x2, y2.")
    if pad is None:
        # Cells get a 15% margin so things lying across a grid line are seen whole.
        pad = CELL_PAD if cell else 0.0
    box = pad_box(box, pad, w, h)
    crop = im.crop((box.left, box.top, box.right, box.bottom))
    s = min(MAX_SIDE / max(box.width, box.height), MAX_UPSCALE)
    if abs(s - 1) > 1e-3:
        crop = crop.resize(
            (max(1, round(box.width * s)), max(1, round(box.height * s))), Image.Resampling.LANCZOS
        )
    if s >= 1:
        detail = f"full detail, enlarged {s:.2f}x (1 original px = {s:.2f} shown px)"
    else:
        detail = (
            f"still shrunk to {s:.2f}x ({round(100 * s * s)}% of pixels) because the region is bigger than "
            f"{MAX_SIDE} px; zoom a smaller region for full detail"
        )
    where = f" (cell {cell.upper()})" if cell else ""
    note = (
        f"{p.name}: region {box}{where} of {w}x{h}, returned at {crop.width}x{crop.height}, {detail}.\n"
        f"To map a point in this view back to the original: "
        f"x = {box.left} + x_view / {s:.4f}, y = {box.top} + y_view / {s:.4f}."
    )
    return View(encode_jpeg(crop), note)
