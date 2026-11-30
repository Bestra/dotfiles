---
name: excalidraw-style-diagrams
description: Generate local Excalidraw-style architecture and technical briefing diagrams as SVG and PNG using the bundled sketchlib.py helper and rsvg-convert. Use when asked to create Excalidraw-style diagrams, hand-drawn architecture sketches, visual system explainers, or image diagrams instead of Mermaid.
---

# Excalidraw-style diagrams

Use the bundled `scripts/sketchlib.py` to generate warm-paper, hand-drawn-style SVG and PNG diagrams locally without rewriting SVG boilerplate.

## Requirements

- Python 3.10 or later (standard library only).
- `rsvg-convert` from librsvg, available on `PATH`. The helper also checks `/opt/homebrew/bin/rsvg-convert` on macOS.
- The helper prefers `Chalkboard SE`, then falls back to other available fonts. Font substitution can change text spacing.

## Workflow

1. Write a short diagram script that imports `Diagram` from the `scripts` directory in this skill's base directory. Use the base directory provided when the skill loads.
2. Run it to render `<slug>.svg` and `<slug>.png` directly into the current session's `files/` folder (`<session_folder>/files`).
3. Inspect the PNG with the `view` tool. Fix any spacing, alignment, or clipping warnings from `render()`, then re-run.
4. Publish the PNG in chat with `publish_chat_update` using the exact image attachment shape below.

## Quick start

Set `SKILL_DIR` to this skill's base directory before running the script. For
example, from the root of this repository, run
`SKILL_DIR="$PWD/.copilot/skills/excalidraw-style-diagrams" python3 diagram.py`.

```python
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.environ["SKILL_DIR"]) / "scripts"))
from sketchlib import Diagram

d = Diagram(width=1920)  # height auto-sizes from content
y = d.header(
    "How a request reaches a service",
    "A gateway validates requests before forwarding them to a worker.",
)

with d.zone(60, y, 1800, title="REQUEST FLOW",
            subtitle="Validation happens before processing.", tone="green") as z:
    c1 = d.card(z.inner_x, z.content_y, 430, title="Gateway",
                tone="blue", icon="check", lines=[
                    "Receives a request.",
                    ("Validates the input.", "bold gap"),
                    ("Forwards valid requests.", "bold green gap"),
                ])
    c2 = d.card(c1.right + 120, z.content_y, 430, title="Worker",
                tone="orange", lines=[
                    "Processes the request.",
                    ("Returns a response.", "bold gap"),
                ])
    d.arrow(c1.right_mid(), c2.left_mid(), tone="blue",
            label="valid", label_below="request")
    d.callout(z.inner_x, max(c1.bottom, c2.bottom) + 38,
              "The worker receives validated requests.",
              tone="green", icon="check")

d.footer(["Example architecture"])
d.render("diagram-output", "01-example-diagram")
```

## `sketchlib.py` API Cheat Sheet

- **`Diagram(width=1920, height=None, bg="bg", margin=60)`**: Leave `height=None` to auto-size the canvas height cleanly.
- **`d.header(title, subtitle=None)`**: Draws top title + muted subtitle and returns `y` for the first section.
- **`with d.zone(x, y, w, title=..., subtitle=..., tone="green", dash=True, fill=None) as z:`**: Draws a dashed container behind everything created inside the `with` block and auto-sizes its height. Use `z.inner_x`, `z.inner_w`, and `z.content_y` to place child elements. Zones can nest (e.g. VM box inside a section, firewall box inside a VM).
- **`d.card(x, y, w, title=None, lines=(), tone="blue", fill=None, h=None, icon=None, icon_pos="top-right")`**:
  - Auto-wraps text and auto-sizes height when `h=None`.
  - `icon`: `"check"` or `"x"`. `icon_pos="top-right"` reserves title width so the title never hits the icon; `icon_pos="left"` places the icon on the left and indents title + body (great for stacked error/trap rows).
  - Each item in `lines` can be a plain string, `""` for a spacer, or `(text, style)` where `style` combines space-separated tokens: `bold`, `small`, `large`, `gap`, `bullet`, `code`, or any palette color (`ink`, `mute`, `blue`, `red`, `green`, `purple`, `orange`, `grey`, `teal`, `yellow`).
- **`Box` anchors** (returned by `card()`, `zone()`, `rect()`, `pill()`): `.left`, `.right`, `.top`, `.bottom`, `.cx`, `.cy`, `.left_mid(dy=0)`, `.right_mid(dy=0)`, `.top_mid(dx=0)`, `.bottom_mid(dx=0)`, `.at(fx, fy)`.
- **`d.arrow(p1, p2, tone="ink", dash=False, label=None, label_below=None, waypoints=())`**: Draws a sketchy arrow with optional bold label above and muted label below.
- **`d.callout(x, y, text, tone="green", icon=None)`**: Single or wrapped summary line with optional `"check"` or `"x"` icon.
- **`d.pill(x, y, text, tone="blue")`**: Compact rounded badge.
- **`d.footer(sources)`**: Auto-wrapped muted `Sources: ...` line at the bottom.
- **`d.render(out_dir, slug, zoom=1.0)`**: Writes `<slug>.svg` and `<slug>.png`, prints both paths, and warns on stderr if any fixed-height box or canvas edge clips.

## Visual Style Guidelines

- **Color roles:** `green` = works / allowed / target state; `red` = broken / blocked / trap; `blue` = control plane / input; `orange` = proxy / host boundary; `purple` = runtime / SDK / agent; `grey` = infrastructure boundary.
- **Density:** Keep lines short (3–6 lines per card). Use `gap` before key takeaways and `bold` on the punchline so readers scan the diagram in 5 seconds.
- **Horizontal rhythm:** Leave 90–140 px between horizontally connected cards when arrows carry labels; leave 18–26 px between stacked cards.
- **Always view the PNG** before publishing to catch cramped labels or awkward arrow angles.

## Publishing in Chat

When the `publish_chat_update` tool is available, attach the PNG using this exact structure (relative to the session's `files/` directory):

```json
{
  "message": "Concise summary of what the diagram shows.",
  "attachments": [
    {
      "kind": "image",
      "file": {
        "location": "session",
        "path": "<slug>.png",
        "title": "Diagram title"
      }
    }
  ]
}
```

Never pass `fileRelation` or `"file": null`.
