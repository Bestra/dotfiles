"""Reusable Excalidraw-style SVG + PNG diagram builder.

Generates hand-drawn-style architecture and briefing diagrams using Chalkboard SE
and sketchy Bezier paths, then renders PNG via rsvg-convert.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import html
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any, Iterable, Sequence

FONT = "Chalkboard SE, Chalkboard, Comic Sans MS, sans-serif"

PALETTE: dict[str, str] = {
    "bg": "#fffefa",
    "card": "#ffffff",
    "white": "#ffffff",
    "ink": "#263548",
    "mute": "#586579",
    "blue": "#2862a5",
    "blue_fill": "#e9f2fc",
    "red": "#b74543",
    "red_fill": "#fcebea",
    "green": "#237a57",
    "green_fill": "#e8f5ee",
    "purple": "#6a4bb0",
    "purple_fill": "#f1ecfb",
    "orange": "#b0661c",
    "orange_fill": "#fdf1e1",
    "grey": "#6b7686",
    "grey_fill": "#f2f3f5",
    "teal": "#1f7a7a",
    "teal_fill": "#e6f5f5",
    "yellow": "#9a7314",
    "yellow_fill": "#fdf6dc",
}

TONES: dict[str, tuple[str, str]] = {
    "blue": (PALETTE["blue"], PALETTE["blue_fill"]),
    "red": (PALETTE["red"], PALETTE["red_fill"]),
    "green": (PALETTE["green"], PALETTE["green_fill"]),
    "purple": (PALETTE["purple"], PALETTE["purple_fill"]),
    "orange": (PALETTE["orange"], PALETTE["orange_fill"]),
    "grey": (PALETTE["grey"], PALETTE["grey_fill"]),
    "teal": (PALETTE["teal"], PALETTE["teal_fill"]),
    "yellow": (PALETTE["yellow"], PALETTE["yellow_fill"]),
    "white": (PALETTE["grey"], PALETTE["white"]),
    "ink": (PALETTE["ink"], PALETTE["white"]),
}


def resolve_color(name: str) -> str:
    return PALETTE.get(name, name)


def resolve_tone(tone: str, fill: str | None = None, stroke: str | None = None) -> tuple[str, str]:
    default_stroke, default_fill = TONES.get(tone, (resolve_color(tone), PALETTE["white"]))
    return (
        resolve_color(stroke) if stroke is not None else default_stroke,
        resolve_color(fill) if fill is not None else default_fill,
    )


def estimate_text_width(text: str, size: float, bold: bool = False) -> float:
    """Conservative width estimate for Chalkboard SE to prevent card overflow."""
    factor = 0.57 if bold else 0.53
    wide = sum(1 for ch in text if ch in "MWQO@%#")
    narrow = sum(1 for ch in text if ch in "ilI1.,:;'|! ")
    effective = len(text) + 0.28 * wide - 0.32 * narrow
    return max(0.0, effective * size * factor)


def wrap_text(text: str, max_width: float, size: float, bold: bool = False) -> list[str]:
    """Word-wrap text to fit within max_width pixels, preserving explicit newlines."""
    if max_width <= 0:
        return text.splitlines() or [""]
    out: list[str] = []
    for para in text.split("\n"):
        if not para.strip():
            out.append("")
            continue
        indent = ""
        stripped = para.lstrip(" ")
        leading_spaces = len(para) - len(stripped)
        if stripped.startswith("• "):
            indent = " " * leading_spaces + "  "
        elif leading_spaces > 0:
            indent = " " * leading_spaces

        words = stripped.split(" ")
        current = (" " * leading_spaces) + words[0]
        for word in words[1:]:
            candidate = f"{current} {word}"
            if estimate_text_width(candidate, size, bold) <= max_width:
                current = candidate
            else:
                out.append(current)
                current = indent + word
        out.append(current)
    return out


@dataclass
class Box:
    """Axis-aligned bounding box with edge anchor helpers."""

    x: float
    y: float
    w: float
    h: float

    @property
    def left(self) -> float:
        return self.x

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def top(self) -> float:
        return self.y

    @property
    def bottom(self) -> float:
        return self.y + self.h

    @property
    def cx(self) -> float:
        return self.x + self.w / 2.0

    @property
    def cy(self) -> float:
        return self.y + self.h / 2.0

    def at(self, fx: float, fy: float) -> tuple[float, float]:
        return (self.x + self.w * fx, self.y + self.h * fy)

    def left_mid(self, dy: float = 0.0) -> tuple[float, float]:
        return (self.x, self.cy + dy)

    def right_mid(self, dy: float = 0.0) -> tuple[float, float]:
        return (self.right, self.cy + dy)

    def top_mid(self, dx: float = 0.0) -> tuple[float, float]:
        return (self.cx + dx, self.y)

    def bottom_mid(self, dx: float = 0.0) -> tuple[float, float]:
        return (self.cx + dx, self.bottom)


@dataclass
class _ZoneFrame:
    placeholder_idx: int
    box: Box
    stroke: str
    fill: str
    dash: bool
    r: float
    sw: float
    pad_bottom: float
    content_bottom: float


def _sketch_rect_path(x: float, y: float, w: float, h: float, r: float = 18.0) -> str:
    r = min(r, w / 2.0, h / 2.0)
    return (
        f"M {x + r:.1f} {y:.1f} "
        f"C {x + w * 0.38:.1f} {y - 2:.1f} {x + w * 0.72:.1f} {y + 1.5:.1f} {x + w - r:.1f} {y:.1f} "
        f"Q {x + w:.1f} {y:.1f} {x + w:.1f} {y + r:.1f} "
        f"L {x + w - 1:.1f} {y + h - r:.1f} "
        f"Q {x + w:.1f} {y + h:.1f} {x + w - r:.1f} {y + h:.1f} "
        f"C {x + w * 0.62:.1f} {y + h + 1.5:.1f} {x + w * 0.28:.1f} {y + h - 1.5:.1f} {x + r:.1f} {y + h:.1f} "
        f"Q {x:.1f} {y + h:.1f} {x:.1f} {y + h - r:.1f} "
        f"L {x + 1:.1f} {y + r:.1f} "
        f"Q {x:.1f} {y:.1f} {x + r:.1f} {y:.1f} Z"
    )


def _rect_svg(x: float, y: float, w: float, h: float, stroke: str, fill: str, dash: bool, r: float, sw: float) -> str:
    d = _sketch_rect_path(x, y, w, h, r=r)
    da = ' stroke-dasharray="11 8"' if dash else ""
    parts = [f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{da}/>']
    if not dash:
        parts.append(
            f'<path d="{d}" fill="none" stroke="{stroke}" stroke-width="1" '
            f'opacity=".2" transform="translate(1.3 -1)"/>'
        )
    return "\n".join(parts)


def _parse_line_spec(item: Any, default_size: float) -> dict[str, Any]:
    if isinstance(item, str):
        return {"text": item, "size": default_size, "weight": 400, "color": "ink", "gap": 0.0}
    if isinstance(item, tuple):
        text = item[0]
        style = item[1] if len(item) > 1 else ""
        spec = {"text": text, "size": default_size, "weight": 400, "color": "ink", "gap": 0.0}
        tokens = style.split() if isinstance(style, str) else []
        for tok in tokens:
            if tok == "bold":
                spec["weight"] = 700
            elif tok == "small":
                spec["size"] = max(14, default_size - 2)
            elif tok == "large":
                spec["size"] = default_size + 2
            elif tok == "gap":
                spec["gap"] = 10.0
            elif tok == "bullet":
                if not spec["text"].startswith("• "):
                    spec["text"] = "• " + spec["text"]
            elif tok == "code":
                spec["weight"] = 700
                spec["size"] = max(15, default_size - 2)
                if spec["color"] == "ink":
                    spec["color"] = "purple"
            elif tok in PALETTE or tok.startswith("#"):
                spec["color"] = tok
        return spec
    if isinstance(item, dict):
        return {
            "text": item.get("text", ""),
            "size": item.get("size", default_size),
            "weight": item.get("weight", 700 if item.get("bold") else 400),
            "color": item.get("color", "ink"),
            "gap": float(item.get("gap", 0.0)),
        }
    return {"text": str(item), "size": default_size, "weight": 400, "color": "ink", "gap": 0.0}


class Diagram:
    """Excalidraw-style diagram canvas with auto-wrapping, auto-sizing, and PNG export."""

    def __init__(self, width: int = 1920, height: int | None = None, bg: str = "bg", margin: int = 60):
        self.width = int(width)
        self.fixed_height = int(height) if height is not None else None
        self.bg = resolve_color(bg)
        self.margin = int(margin)
        self._elements: list[str] = []
        self._zones: list[_ZoneFrame] = []
        self._warnings: list[str] = []
        self._max_y: float = 0.0
        self._max_x: float = 0.0

    def _track(self, x2: float, y2: float) -> None:
        if x2 > self._max_x:
            self._max_x = x2
        if y2 > self._max_y:
            self._max_y = y2
        for z in self._zones:
            if y2 > z.content_bottom:
                z.content_bottom = y2
        if x2 > self.width - 10:
            self._warnings.append(f"Element extends near/past right edge (x={x2:.0f} > width={self.width})")
        if self.fixed_height is not None and y2 > self.fixed_height - 10:
            self._warnings.append(f"Element extends near/past bottom edge (y={y2:.0f} > height={self.fixed_height})")

    def text(
        self,
        x: float,
        y: float,
        s: str,
        size: float = 22,
        weight: int = 400,
        color: str = "ink",
        anchor: str = "start",
    ) -> float:
        col = resolve_color(color)
        self._elements.append(
            f'<text x="{x:.1f}" y="{y:.1f}" font-family="{FONT}" '
            f'font-size="{size:g}" font-weight="{weight}" fill="{col}" '
            f'text-anchor="{anchor}">{html.escape(s)}</text>'
        )
        est_w = estimate_text_width(s, size, bold=(weight >= 600))
        right_x = x + est_w if anchor == "start" else (x + est_w / 2 if anchor == "middle" else x)
        self._track(right_x, y + size * 0.3)
        return y + size * 1.35

    def header(self, title: str, subtitle: str | None = None, x: float | None = None, y: float = 76) -> float:
        tx = self.margin + 10 if x is None else x
        max_w = self.width - tx - self.margin
        cur_y = y
        for line in wrap_text(title, max_w, 42, bold=True):
            self.text(tx, cur_y, line, size=42, weight=700, color="ink")
            cur_y += 50
        if subtitle:
            cur_y -= 4
            for line in wrap_text(subtitle, max_w, 24, bold=False):
                self.text(tx + 2, cur_y, line, size=24, weight=400, color="mute")
                cur_y += 32
        return cur_y + 12

    def check(self, x: float, y: float, color: str = "green", scale: float = 1.0) -> None:
        col = resolve_color(color)
        s = scale
        self._elements.append(
            f'<path d="M {x - 12 * s:.1f} {y:.1f} L {x - 3 * s:.1f} {y + 10 * s:.1f} '
            f'L {x + 14 * s:.1f} {y - 12 * s:.1f}" fill="none" stroke="{col}" '
            f'stroke-width="{4.5 * s:.1f}" stroke-linecap="round" stroke-linejoin="round"/>'
        )
        self._track(x + 16 * s, y + 12 * s)

    def xmark(self, x: float, y: float, color: str = "red", scale: float = 1.0) -> None:
        col = resolve_color(color)
        s = scale
        self._elements.append(
            f'<path d="M {x - 12 * s:.1f} {y - 12 * s:.1f} L {x + 12 * s:.1f} {y + 12 * s:.1f} '
            f'M {x + 12 * s:.1f} {y - 12 * s:.1f} L {x - 12 * s:.1f} {y + 12 * s:.1f}" '
            f'stroke="{col}" stroke-width="{4.5 * s:.1f}" stroke-linecap="round"/>'
        )
        self._track(x + 14 * s, y + 14 * s)

    def rect(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        tone: str = "blue",
        fill: str | None = None,
        stroke: str | None = None,
        dash: bool = False,
        r: float = 18.0,
        sw: float = 3.0,
    ) -> Box:
        st, fl = resolve_tone(tone, fill=fill, stroke=stroke)
        self._elements.append(_rect_svg(x, y, w, h, st, fl, dash, r, sw))
        b = Box(x, y, w, h)
        self._track(b.right, b.bottom)
        return b

    def card(
        self,
        x: float,
        y: float,
        w: float,
        title: str | None = None,
        lines: Sequence[Any] = (),
        tone: str = "blue",
        fill: str | None = None,
        stroke: str | None = None,
        h: float | None = None,
        pad: float = 24.0,
        title_size: float = 23.0,
        body_size: float = 20.0,
        icon: str | None = None,
        icon_pos: str = "top-right",
        dash: bool = False,
        r: float = 18.0,
        sw: float = 3.0,
    ) -> Box:
        """Draw a sketchy card with auto-wrapped title + body lines and optional auto-height."""
        st, fl = resolve_tone(tone, fill=fill, stroke=stroke)
        left_pad = pad + (42.0 if icon and icon_pos == "left" else 0.0)
        right_pad = pad
        title_right_reserve = 42.0 if icon and icon_pos == "top-right" else 0.0

        text_x = x + left_pad
        body_max_w = max(40.0, w - left_pad - right_pad)
        title_max_w = max(40.0, w - left_pad - right_pad - title_right_reserve)

        wrapped_title = wrap_text(title, title_max_w, title_size, bold=True) if title else []
        rendered_lines: list[tuple[str, dict[str, Any]]] = []
        for item in lines:
            spec = _parse_line_spec(item, body_size)
            if spec["text"] == "":
                rendered_lines.append(("", spec))
                continue
            bold = spec["weight"] >= 600
            for idx, wl in enumerate(wrap_text(spec["text"], body_max_w, spec["size"], bold=bold)):
                line_spec = dict(spec)
                if idx > 0:
                    line_spec["gap"] = 0.0
                rendered_lines.append((wl, line_spec))

        # Compute natural content height.
        cur_y = y + pad
        title_positions: list[tuple[float, str]] = []
        if wrapped_title:
            cur_y += title_size * 0.85
            for idx, tl in enumerate(wrapped_title):
                if idx > 0:
                    cur_y += title_size * 1.25
                title_positions.append((cur_y, tl))
            if rendered_lines:
                cur_y += 14.0

        body_positions: list[tuple[float, str, dict[str, Any]]] = []
        for idx, (bl, spec) in enumerate(rendered_lines):
            if bl == "":
                cur_y += spec["size"] * 0.65
                continue
            cur_y += spec["gap"]
            step = spec["size"] * (1.2 if idx == 0 and not wrapped_title else 1.42)
            cur_y += step
            body_positions.append((cur_y, bl, spec))

        natural_h = (cur_y - y) + pad + 4.0
        final_h = float(h) if h is not None else max(natural_h, 72.0)
        if h is not None and natural_h > h + 6.0:
            label = title or (lines[0] if lines else "card")
            self._warnings.append(
                f"Card '{label}' content needs ~{natural_h:.0f}px height, fixed h={h:.0f}px may clip."
            )

        # Draw card background first, then text + icon.
        box = self.rect(x, y, w, final_h, tone=tone, fill=fl, stroke=st, dash=dash, r=r, sw=sw)

        for ty, tl in title_positions:
            self.text(text_x, ty, tl, size=title_size, weight=700, color=st)

        for by, bl, spec in body_positions:
            self.text(text_x, by, bl, size=spec["size"], weight=spec["weight"], color=spec["color"])

        if icon == "check":
            if icon_pos == "left":
                self.check(x + pad + 12, y + pad + title_size * 0.55)
            else:
                self.check(x + w - pad - 12, y + pad + title_size * 0.55)
        elif icon == "x":
            if icon_pos == "left":
                self.xmark(x + pad + 12, y + pad + title_size * 0.55)
            else:
                self.xmark(x + w - pad - 12, y + pad + title_size * 0.55)

        return box

    @contextmanager
    def zone(
        self,
        x: float,
        y: float,
        w: float,
        title: str | None = None,
        subtitle: str | None = None,
        tone: str = "green",
        fill: str | None = None,
        stroke: str | None = None,
        dash: bool = True,
        h: float | None = None,
        pad: float = 28.0,
        title_size: float = 25.0,
        r: float = 18.0,
        sw: float = 3.0,
    ):
        """Context manager for a dashed container that auto-sizes behind its children."""
        st, fl = resolve_tone(tone, fill=fill, stroke=stroke)
        placeholder_idx = len(self._elements)
        self._elements.append("")  # replaced on exit

        cur_y = y + pad
        if title:
            cur_y += title_size * 0.85
            for idx, line in enumerate(wrap_text(title, w - pad * 2, title_size, bold=True)):
                if idx > 0:
                    cur_y += title_size * 1.25
                self.text(x + pad, cur_y, line, size=title_size, weight=700, color=st)
            cur_y += 10.0
        if subtitle:
            cur_y += 22.0
            for idx, line in enumerate(wrap_text(subtitle, w - pad * 2, 21, bold=False)):
                if idx > 0:
                    cur_y += 28.0
                self.text(x + pad, cur_y, line, size=21, weight=400, color="mute")
            cur_y += 12.0

        box = Box(x, y, w, float(h) if h is not None else 0.0)
        frame = _ZoneFrame(
            placeholder_idx=placeholder_idx,
            box=box,
            stroke=st,
            fill=fl,
            dash=dash,
            r=r,
            sw=sw,
            pad_bottom=pad,
            content_bottom=cur_y,
        )
        self._zones.append(frame)
        # Expose inner starting y via attribute on box for convenience.
        box.content_y = cur_y + 12.0  # type: ignore[attr-defined]
        box.inner_x = x + pad  # type: ignore[attr-defined]
        box.inner_w = w - pad * 2  # type: ignore[attr-defined]
        try:
            yield box
        finally:
            self._zones.pop()
            natural_h = (frame.content_bottom - y) + frame.pad_bottom
            final_h = float(h) if h is not None else max(natural_h, 100.0)
            if h is not None and natural_h > h + 6.0:
                self._warnings.append(
                    f"Zone '{title or 'unnamed'}' content needs ~{natural_h:.0f}px height, fixed h={h:.0f}px may clip."
                )
            box.h = final_h
            self._elements[placeholder_idx] = _rect_svg(x, y, w, final_h, st, fl, dash, r, sw)
            self._track(box.right, box.bottom)

    def arrow(
        self,
        p1: tuple[float, float],
        p2: tuple[float, float],
        tone: str = "ink",
        dash: bool = False,
        label: str | None = None,
        label_below: str | None = None,
        label_pos: float = 0.5,
        label_size: float = 18.0,
        waypoints: Sequence[tuple[float, float]] = (),
        sw: float = 3.5,
    ) -> None:
        """Draw a straight or multi-segment arrow with optional labels above and below."""
        pts = [p1, *waypoints, p2]
        col = resolve_color(tone)
        d = "M " + " L ".join(f"{a:.1f} {b:.1f}" for a, b in pts)
        da = ' stroke-dasharray="9 7"' if dash else ""
        self._elements.append(
            f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{sw}" '
            f'stroke-linecap="round" stroke-linejoin="round"{da}/>'
        )
        (x1, y1), (x2, y2) = pts[-2], pts[-1]
        ang = math.atan2(y2 - y1, x2 - x1)
        head_len = 16.0
        for s in (0.45, -0.45):
            a = ang + math.pi + s
            hx = x2 + head_len * math.cos(a)
            hy = y2 + head_len * math.sin(a)
            self._elements.append(
                f'<path d="M {hx:.1f} {hy:.1f} L {x2:.1f} {y2:.1f}" '
                f'stroke="{col}" stroke-width="{sw}" stroke-linecap="round"/>'
            )

        for px, py in pts:
            self._track(px, py)

        # Place labels along the primary segment (or middle segment if waypoints exist).
        seg_idx = max(0, (len(pts) - 1) // 2)
        sx1, sy1 = pts[seg_idx]
        sx2, sy2 = pts[seg_idx + 1]
        mx = sx1 + (sx2 - sx1) * label_pos
        my = sy1 + (sy2 - sy1) * label_pos

        if label:
            lines = label.split("\n")
            base_y = my - 14 - (len(lines) - 1) * (label_size + 5)
            for idx, line in enumerate(lines):
                self.text(
                    mx,
                    base_y + idx * (label_size + 5),
                    line,
                    size=label_size,
                    weight=700,
                    color=col if idx == 0 else "ink",
                    anchor="middle",
                )
        if label_below:
            lines = label_below.split("\n")
            for idx, line in enumerate(lines):
                self.text(
                    mx,
                    my + 26 + idx * (label_size + 4),
                    line,
                    size=max(15, label_size - 1),
                    weight=400,
                    color="mute",
                    anchor="middle",
                )

    def callout(
        self,
        x: float,
        y: float,
        text: str,
        tone: str = "green",
        icon: str | None = None,
        size: float = 21.0,
        max_width: float | None = None,
    ) -> float:
        col = resolve_color(tone)
        tx = x
        if icon == "check":
            self.check(x + 12, y - 6, color=col)
            tx = x + 38
        elif icon == "x":
            self.xmark(x + 12, y - 6, color=col)
            tx = x + 38

        mw = max_width if max_width is not None else (self.width - tx - self.margin)
        cur_y = y
        for idx, line in enumerate(wrap_text(text, mw, size, bold=True)):
            if idx > 0:
                cur_y += size * 1.35
            self.text(tx, cur_y, line, size=size, weight=700, color=col)
        return cur_y + size * 0.6

    def pill(self, x: float, y: float, text: str, tone: str = "blue", size: float = 17.0) -> Box:
        st, fl = resolve_tone(tone)
        w = estimate_text_width(text, size, bold=True) + 28.0
        h = size + 16.0
        box = self.rect(x, y, w, h, tone=tone, fill=fl, stroke=st, r=h / 2.0, sw=2.5)
        self.text(box.cx, y + size + 3.0, text, size=size, weight=700, color=st, anchor="middle")
        return box

    def footer(self, sources: str | Iterable[str], y: float | None = None, size: float = 18.0) -> float:
        text = sources if isinstance(sources, str) else "; ".join(sources)
        if not text.lower().startswith("sources:"):
            text = f"Sources: {text}"
        fy = (self._max_y + 44.0) if y is None else y
        x = self.margin + 10
        max_w = self.width - x - self.margin
        cur_y = fy
        for idx, line in enumerate(wrap_text(text, max_w, size, bold=False)):
            if idx > 0:
                cur_y += size * 1.45
            self.text(x, cur_y, line, size=size, weight=400, color="mute")
        return cur_y

    def to_svg(self) -> str:
        final_h = self.fixed_height if self.fixed_height is not None else max(400, int(math.ceil(self._max_y + self.margin)))
        body = "\n".join(el for el in self._elements if el)
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width}" height="{final_h}" '
            f'viewBox="0 0 {self.width} {final_h}">'
            f'<rect width="100%" height="100%" fill="{self.bg}"/>\n'
            f"{body}\n"
            f"</svg>\n"
        )

    def render(self, out_dir: str | Path, slug: str, zoom: float = 1.0) -> tuple[Path, Path]:
        """Write <slug>.svg and render <slug>.png via rsvg-convert. Prints paths and any warnings."""
        out_path = Path(out_dir)
        out_path.mkdir(parents=True, exist_ok=True)
        svg_path = out_path / f"{slug}.svg"
        png_path = out_path / f"{slug}.png"

        svg_path.write_text(self.to_svg(), encoding="utf-8")

        rsvg = shutil.which("rsvg-convert") or "/opt/homebrew/bin/rsvg-convert"
        if not os.path.exists(rsvg):
            raise FileNotFoundError("rsvg-convert not found. Install librsvg and add rsvg-convert to PATH.")

        cmd = [rsvg, f"--background-color={self.bg}", "-o", str(png_path), str(svg_path)]
        if zoom != 1.0:
            cmd.insert(1, f"--zoom={zoom:g}")
        subprocess.run(cmd, check=True)

        for w in self._warnings:
            print(f"WARNING: {w}", file=sys.stderr)

        print(f"SVG: {svg_path}")
        print(f"PNG: {png_path}")
        return svg_path, png_path
