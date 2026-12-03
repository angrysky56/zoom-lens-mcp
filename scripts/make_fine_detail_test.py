"""Make a blind test picture: a 6000x4000 photo with small random codes hidden on it.

The answers go to a separate JSON file so the reader (Claude) can be scored
without having seen them. Usage:
    uv run python scripts/make_fine_detail_test.py BACKGROUND.jpg OUT_DIR [SEED]
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ALPHABET = "ACDEFHJKLMNPRTUVWXY34679"  # no look-alikes such as 0/O, 1/I, 5/S, 8/B


def main(bg_path: str, out_dir: str, seed: int = 7) -> None:
    rng = random.Random(seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    W, H = 6000, 4000
    bg = Image.open(bg_path).convert("RGB")
    s = max(W / bg.width, H / bg.height)
    bg = bg.resize((round(bg.width * s), round(bg.height * s)), Image.Resampling.LANCZOS)
    left, top = (bg.width - W) // 2, (bg.height - H) // 2
    im = bg.crop((left, top, left + W, top + H))
    d = ImageDraw.Draw(im)
    font = ImageFont.load_default(size=22)  # about 16 px tall capitals in a 6000 px picture
    answers = []
    taken: list[tuple[int, int, int, int]] = []
    while len(answers) < 8:
        code = "".join(rng.choice(ALPHABET) for _ in range(6))
        x, y = rng.randrange(100, W - 300), rng.randrange(100, H - 100)
        l, t, r, b = d.textbbox((x, y), code, font=font)
        box = (l - 6, t - 4, r + 6, b + 4)
        if any(not (box[2] < o[0] or box[0] > o[2] or box[3] < o[1] or box[1] > o[3]) for o in taken):
            continue
        taken.append(box)
        d.rectangle(box, fill=(250, 250, 245), outline=(40, 40, 40))
        d.text((x, y), code, fill=(20, 20, 20), font=font)
        answers.append({"code": code, "x": x, "y": y})
    im.save(out / "fine_detail_6000x4000.jpg", quality=95)
    (out / "fine_detail_answers.json").write_text(json.dumps(answers, indent=2))
    print(f"wrote {out}/fine_detail_6000x4000.jpg and the answer file (not printed)")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 7)
