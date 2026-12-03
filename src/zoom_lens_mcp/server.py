"""MCP server: three tools that let Claude inspect big local pictures piece by piece.

Run with `uv run zoom-lens-mcp` (stdio). See README.md for client setup.
"""

from __future__ import annotations

from typing import Literal

from mcp.server.mcpserver import Image, MCPServer

from . import lens

server = MCPServer(
    "zoom-lens",
    instructions=(
        "Pictures sent to you are shrunk to about 1568 px on the long side, so small text, "
        "part numbers, handwriting strokes and faces in big pictures get lost. With a local "
        "image path: call image_info, then overview (a shrunk view with a lettered grid), "
        "then zoom into the cells or pixel boxes you need. Zoom crops come from the original "
        "file, so they keep full detail. Do not guess at small detail you cannot see: zoom."
    ),
)


def _reply(view: lens.View) -> list:
    """A text note followed by the picture, as two MCP content blocks."""
    return [view.note, Image(data=view.jpeg, format="jpeg")]


@server.tool(structured_output=False)
def image_info(path: str) -> str:
    """Size of a local picture and how much detail a normal (whole) look at it would lose.

    path: absolute path to an image file on this computer (~ allowed).
    """
    try:
        info = lens.describe(path)
    except lens.LensError as e:
        return f"Error: {e}"
    return "\n".join(f"{k}: {v}" for k, v in info.items())


@server.tool(structured_output=False)
def overview(path: str, cols: int | None = None, rows: int | None = None, grid: bool = True) -> list | str:
    """Whole picture, shrunk to fit, with a lettered grid (columns A, B, C... left to right;
    rows 1, 2, 3... top to bottom) so you can name the region to zoom into.

    path: absolute path to an image file. cols/rows: grid size (default picks cells that
    zoom at full detail). grid: false for a clean view without lines.
    """
    try:
        return _reply(lens.overview(path, cols, rows, grid))
    except lens.LensError as e:
        return f"Error: {e}"


@server.tool(structured_output=False)
def zoom(
    path: str,
    cell: str | None = None,
    x1: float | None = None,
    y1: float | None = None,
    x2: float | None = None,
    y2: float | None = None,
    units: Literal["px", "fraction", "percent"] = "px",
    pad: float | None = None,
    cols: int | None = None,
    rows: int | None = None,
) -> list | str:
    """Crop a region from the ORIGINAL full-resolution picture and show it as large as allowed.

    Name the region either by grid cell from overview (cell='B3', or a range 'B3:D4'),
    or by a box x1,y1 (one corner) to x2,y2 (opposite corner) in original pixels
    (units='px', default), 0-1 fractions of the size, or percent.
    pad: extra context around the region as a fraction of its size (0.2 = 20% each side).
    Default: 0.15 for cells (so things crossing a grid line are seen whole), 0 for boxes.
    cols/rows: only if you passed non-default ones to overview.
    A region wider or taller than about 1568 px is still shrunk; zoom smaller to see
    finer detail. Small regions are enlarged (up to 4x) to make them easier to read.
    """
    try:
        return _reply(lens.zoom(path, x1, y1, x2, y2, units, cell, cols, rows, pad))
    except lens.LensError as e:
        return f"Error: {e}"


def main() -> None:
    """Console entry point: serve over stdio."""
    server.run()


if __name__ == "__main__":
    main()
