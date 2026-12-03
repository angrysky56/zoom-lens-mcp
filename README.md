# zoom-lens-mcp

An MCP server that lets Claude look at parts of a big local picture at full detail.

**Why:** a picture sent to Claude is shrunk so its long side is at most 1568 px
(2576 px on Claude 4.7 and later). A 6000x4000 photo keeps under 7% of its pixels
that way, so small text, part numbers, handwriting strokes and distant faces are
lost. This server cuts regions out of the _original_ file instead, so Claude can
zoom in like a person with a magnifying glass.

## Tools

| Tool                                             | What it does                                                                                                                                                                                                                         |
| ------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `image_info(path)`                               | Size of the picture and how much detail a whole view loses.                                                                                                                                                                          |
| `overview(path, cols?, rows?, grid?)`            | The whole picture, shrunk to fit, with a lettered grid (columns A, B, C… left to right; rows 1, 2, 3… top to bottom).                                                                                                                |
| `zoom(path, cell? \| x1,y1,x2,y2, units?, pad?)` | A region cut from the original, as large as allowed. Name it by grid cell (`"B3"`, or a range `"B3:D4"`) or by a box in pixels, 0–1 fractions, or percent. Cells get a 15% margin so things lying across a grid line are seen whole. |

Each picture comes back as a real MCP image block with a short note that says
where the region is in the original and how much it was enlarged or shrunk.
Phone-photo rotation (EXIF) is honoured; transparent areas are shown on white.

## Add it to Claude Desktop

Add this inside `"mcpServers"` in `~/.config/Claude/claude_desktop_config.json`,
then restart Claude Desktop:

```json
"zoom-lens": {
  "command": "uv",
  "args": ["--directory", "/home/ty/Repositories/ai_workspace/zoom-lens-mcp", "run", "zoom-lens-mcp"]
}
```

Claude Code: `claude mcp add zoom-lens -- uv --directory /home/ty/Repositories/ai_workspace/zoom-lens-mcp run zoom-lens-mcp`

Then ask, for example: "Use zoom-lens on ~/Pictures/board.jpg and read every part number."

## Settings (environment variables, all optional)

| Variable                | Default | Meaning                                                                                             |
| ----------------------- | ------- | --------------------------------------------------------------------------------------------------- |
| `ZOOM_LENS_MAX_SIDE`    | 1568    | Long side of returned pictures. 2576 suits Claude 4.7+ (more detail per zoom, about 3x the tokens). |
| `ZOOM_LENS_MAX_UPSCALE` | 4       | Largest enlargement of a small region.                                                              |
| `ZOOM_LENS_MAX_BYTES`   | 900000  | JPEG size cap per reply.                                                                            |
| `ZOOM_LENS_ROOTS`       | (none)  | `:`-separated folders; if set, only pictures inside them can be opened.                             |

## Tests

```
uv run pytest -q                                   # 9 tests, includes a real MCP stdio round trip
uv run python scripts/make_fine_detail_test.py BACKGROUND.jpg test-data   # blind hidden-code picture
uv run python scripts/peek.py IMAGE OUTDIR overview  # save what a tool would show
uv run python scripts/peek.py IMAGE OUTDIR zoom B3
```

### Results so far (2026-12-03)

- Blind test: 8 random 6-character codes, about 16 px tall, on a 6000x4000 picture
  (one run, reader: Claude Opus 5.5). Whole picture shrunk to 1568 px: 4 of 8 codes
  fully right (41 of 48 characters). Overview, then one zoomed cell per code: 8 of 8
  (48 of 48). The white label boxes were easy to _find_ in the shrunk view; zoom was
  needed to _read_ them.
- Robustness: 98 of 99 real pictures from ~/Pictures and svg-sight ran through
  info, overview and two zooms; each took 0.3 s or less. The one failure was a
  1x1-pixel screenshot, which gets a plain error message.
- Not yet tested: real photos above 2576 px (phone photos, scans), handwriting,
  circuit boards, and use inside Claude Desktop itself.

## Related tools checked first (2026-12-03)

- [Anthropic cookbook crop tool](https://platform.claude.com/cookbook/multimodal-crop-tool) — the same idea as a notebook for the API, not an MCP server. This server follows its approach (crop from the original, enlarge to the image budget).
- [image-tiler-mcp-server](https://github.com/keiver/image-tiler-mcp-server) — cuts a picture into fixed tiles and returns them in batches; no free-form zoom.
- [mcp-image-zoom](https://pypi.org/project/mcp-image-zoom/) — alpha, placeholder metadata, returns base64 text rather than an image block.
- [imagesorcery-mcp](https://pypi.org/project/imagesorcery-mcp/) — big toolkit (YOLO, CLIP, OCR) that writes crops to files instead of showing them.
