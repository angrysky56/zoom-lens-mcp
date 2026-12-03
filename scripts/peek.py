"""Save what the tools would show, as files, for checking by eye.

    uv run python scripts/peek.py IMAGE OUT_DIR overview
    uv run python scripts/peek.py IMAGE OUT_DIR zoom B3        (a cell or range)
    uv run python scripts/peek.py IMAGE OUT_DIR zoom 100 200 600 500   (pixel box)
"""

from __future__ import annotations

import sys
from pathlib import Path

from zoom_lens_mcp import lens


def main(argv: list[str]) -> None:
    img, out, mode, *rest = argv
    out_dir = Path(out)
    out_dir.mkdir(parents=True, exist_ok=True)
    if mode == "overview":
        view, name = lens.overview(img), "overview"
    elif len(rest) == 1:
        view, name = lens.zoom(img, cell=rest[0]), f"zoom_{rest[0].replace(':', '-')}"
    else:
        x1, y1, x2, y2 = map(float, rest)
        view, name = lens.zoom(img, x1, y1, x2, y2), f"zoom_{'_'.join(rest)}"
    path = out_dir / f"{Path(img).stem}_{name}.jpg"
    path.write_bytes(view.jpeg)
    print(path)
    print(view.note)


if __name__ == "__main__":
    main(sys.argv[1:])
