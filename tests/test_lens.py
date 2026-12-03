"""Tests for the pure image helpers and for the server over a real MCP stdio connection."""

from __future__ import annotations

import base64
import io
import sys

import anyio
import pytest
from PIL import Image

from zoom_lens_mcp import lens


@pytest.fixture
def big(tmp_path):
    """A 4000x3000 picture: left half red, right half blue, one green 10x10 dot at (3005, 2005)."""
    im = Image.new("RGB", (4000, 3000), (200, 0, 0))
    im.paste((0, 0, 200), (2000, 0, 4000, 3000))
    im.paste((0, 220, 0), (3000, 2000, 3010, 2010))
    p = tmp_path / "big.png"
    im.save(p)
    return str(p)


def _decode(jpeg: bytes) -> Image.Image:
    return Image.open(io.BytesIO(jpeg)).convert("RGB")


def test_parse_cell_and_ranges():
    assert lens.parse_cell("a1", 5, 5) == (0, 0)
    assert lens.parse_cell("C4", 5, 5) == (2, 3)
    with pytest.raises(lens.LensError):
        lens.parse_cell("F1", 5, 5)
    with pytest.raises(lens.LensError):
        lens.parse_cell("3B", 5, 5)
    b = lens.cells_box("B2:C3", 100, 100, 4, 4)
    assert (b.left, b.top, b.right, b.bottom) == (25, 25, 75, 75)
    assert lens.col_label(26) == "AA"


def test_clamp_units_and_order():
    b = lens.clamp_box(0.75, 0.5, 0.25, 0.0, 400, 200, "fraction")
    assert (b.left, b.top, b.right, b.bottom) == (100, 0, 300, 100)
    b = lens.clamp_box(-50, -50, 5000, 5000, 400, 200)
    assert (b.width, b.height) == (400, 200)
    with pytest.raises(lens.LensError):
        lens.clamp_box(500, 500, 600, 600, 400, 200)


def test_auto_grid_bounds():
    assert lens.auto_grid(1024, 1024) == (3, 3)
    cols, rows = lens.auto_grid(8000, 2000)
    assert cols <= 12 and rows >= 3


def test_overview_fits_and_describe(big):
    v = lens.overview(big)
    im = _decode(v.jpeg)
    assert max(im.size) == lens.MAX_SIDE
    info = lens.describe(big)
    assert info["width"] == 4000 and info["detail_kept_in_whole_view_percent"] < 20


def test_zoom_hits_the_right_pixels(big):
    # A box around the green dot, enlarged: the centre of the view must be green.
    v = lens.zoom(big, 2990, 1990, 3020, 2020)
    im = _decode(v.jpeg)
    r, g, b = im.getpixel((im.width // 2, im.height // 2))
    assert g > 150 and r < 80 and b < 80
    assert "enlarged 4.00x" in v.note  # 30 px box capped at 4x
    # A cell on the left is red, on the right is blue.
    left = _decode(lens.zoom(big, cell="A1", pad=0).jpeg).getpixel((5, 5))
    right = _decode(lens.zoom(big, cell="A1", cols=1, rows=1).jpeg)  # whole picture
    assert left[0] > 150 and left[2] < 60
    assert max(right.size) == lens.MAX_SIDE


def test_errors_are_friendly(tmp_path):
    with pytest.raises(lens.LensError, match="No such image"):
        lens.load(str(tmp_path / "nope.png"))
    bad = tmp_path / "bad.png"
    bad.write_text("not an image")
    with pytest.raises(lens.LensError, match="Could not read"):
        lens.load(str(bad))


def test_exif_rotation_is_honoured(tmp_path):
    im = Image.new("RGB", (300, 100), (10, 10, 10))
    exif = Image.Exif()
    exif[0x0112] = 6  # "rotate 90 degrees clockwise to display"
    p = tmp_path / "rot.jpg"
    im.save(p, exif=exif)
    _, loaded = lens.load(str(p))
    assert loaded.size == (100, 300)


def test_mcp_stdio_round_trip(big):
    """Start the real server as a subprocess and call it like Claude Desktop would."""
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    async def run():
        params = StdioServerParameters(command=sys.executable, args=["-m", "zoom_lens_mcp.server"])
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as s:
                await s.initialize()
                names = {t.name for t in (await s.list_tools()).tools}
                assert names == {"image_info", "overview", "zoom"}
                res = await s.call_tool("zoom", {"path": big, "cell": "B2"})
                kinds = [c.type for c in res.content]
                assert kinds == ["text", "image"]
                img = res.content[1]
                assert img.mime_type == "image/jpeg"
                assert _decode(base64.b64decode(img.data)).width > 0
                err = await s.call_tool("zoom", {"path": big})
                assert "Error" in err.content[0].text

    anyio.run(run)


def test_cell_zoom_has_margin(big):
    v = lens.zoom(big, cell="B2")  # 4000x3000 auto grid 6x4: cell 667x750 plus 15% margin
    assert "x 567-1433" in v.note
