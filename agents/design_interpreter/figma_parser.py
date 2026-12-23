"""Turn raw Figma JSON into a compact, exact description of the design.

No LLM here: colors, sizes and text are read, never guessed. Figma files are
mostly noise for our purpose, so each node keeps only what affects the page.
"""
import json
import re
from collections import Counter

FRAMES = {"FRAME", "COMPONENT", "INSTANCE", "COMPONENT_SET"}


class DesignError(ValueError):
    pass


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def find_pages(data: dict) -> list[dict]:
    """Every visible top-level frame is a page of the site.

    Accepts a REST API file, or a single document, canvas or frame as exported
    by a plugin.
    """
    root = data.get("document", data)
    if not isinstance(root, dict) or "type" not in root:
        raise DesignError("This is not Figma JSON: no document found.")
    if root["type"] in FRAMES:
        return [root]

    found = []

    def walk(node: dict) -> None:
        for child in node.get("children") or []:
            if child.get("visible") is False:
                continue
            if child.get("type") in FRAMES:
                found.append(child)
            elif child.get("type") in ("CANVAS", "SECTION"):
                walk(child)

    walk(root)
    if not found:
        raise DesignError("The design has no visible frames. Put each page in its own top-level frame.")
    return found


def color(paint: dict) -> str:
    rgba = paint.get("color") or {}
    r, g, b = (round(rgba.get(k, 0) * 255) for k in "rgb")
    alpha = rgba.get("a", 1) * paint.get("opacity", 1)
    value = f"#{r:02x}{g:02x}{b:02x}"
    return value if alpha > 0.995 else value + f"{round(alpha * 255):02x}"


def _paint(paints: list | None) -> str | None:
    """The topmost visible fill, as CSS. 'image' for a picture."""
    for paint in reversed(paints or []):
        if paint.get("visible") is False:
            continue
        kind = paint.get("type", "")
        if kind == "SOLID":
            return color(paint)
        if kind == "IMAGE":
            return "image"
        if kind.startswith("GRADIENT"):
            stops = [color({"color": s["color"]}) for s in paint.get("gradientStops", [])]
            shape = "radial" if kind == "GRADIENT_RADIAL" else "linear"
            return f"{shape}-gradient({', '.join(stops)})"
    return None


def _num(value: float) -> int | float:
    return int(value) if float(value).is_integer() else round(value, 1)


def _padding(node: dict) -> list | None:
    sides = [_num(node.get(f"padding{s}", 0)) for s in ("Top", "Right", "Bottom", "Left")]
    return sides if any(sides) else None


def _shadow(node: dict) -> str | None:
    for effect in node.get("effects") or []:
        if effect.get("type") == "DROP_SHADOW" and effect.get("visible", True):
            offset = effect.get("offset") or {}
            return f"{_num(offset.get('x', 0))}px {_num(offset.get('y', 0))}px {_num(effect.get('radius', 0))}px {color(effect)}"
    return None


def compact(node: dict, parent_box: dict | None = None) -> dict:
    box = node.get("absoluteBoundingBox") or {}
    out: dict = {"id": node.get("id", ""), "type": node.get("type", "").lower(), "name": node.get("name", "")}
    if box:
        out["w"], out["h"] = _num(round(box["width"], 1)), _num(round(box["height"], 1))

    layout = node.get("layoutMode")
    if layout in ("HORIZONTAL", "VERTICAL"):
        out["layout"] = "row" if layout == "HORIZONTAL" else "column"
        out["gap"] = _num(node.get("itemSpacing", 0)) or None
        out["justify"] = node.get("primaryAxisAlignItems", "").lower() or None
        out["align"] = node.get("counterAxisAlignItems", "").lower() or None
    out["padding"] = _padding(node)
    if box and parent_box:  # position only matters where the parent has no auto layout
        out["x"], out["y"] = _num(round(box["x"] - parent_box["x"], 1)), _num(round(box["y"] - parent_box["y"], 1))

    fill = _paint(node.get("fills"))
    if node.get("type") == "TEXT":
        style = node.get("style") or {}
        out["text"] = node.get("characters", "")
        out["color"] = fill
        out["font"] = style.get("fontFamily")
        out["size"] = style.get("fontSize")
        out["weight"] = style.get("fontWeight")
        out["line"] = _num(round(style["lineHeightPx"], 1)) if style.get("lineHeightPx") else None
        out["text_align"] = style.get("textAlignHorizontal", "").lower() or None
    else:
        out["bg"] = fill
    if stroke := _paint(node.get("strokes")):
        out["border"] = f"{_num(node.get('strokeWeight', 1))}px {stroke}"
    out["radius"] = node.get("cornerRadius") or node.get("rectangleCornerRadii")
    out["shadow"] = _shadow(node)
    if node.get("opacity", 1) < 1:
        out["opacity"] = round(node["opacity"], 2)

    children = [c for c in node.get("children") or [] if c.get("visible") is not False]
    # An icon is dozens of vector paths. Its size and color are enough.
    if children and all(c.get("type") in ("VECTOR", "BOOLEAN_OPERATION", "LINE", "STAR", "ELLIPSE") for c in children):
        out["type"] = "icon"
        out["bg"] = _paint(children[0].get("fills")) or _paint(children[0].get("strokes"))
        children = []
    if children:
        own_box = box if box and layout not in ("HORIZONTAL", "VERTICAL") else None
        out["children"] = [compact(c, own_box) for c in children]
    return {k: v for k, v in out.items() if v not in (None, "", [])}


def walk(tree: dict):
    yield tree
    for child in tree.get("children", []):
        yield from walk(child)


def texts(tree: dict) -> list[str]:
    return [n["text"].strip() for n in walk(tree) if n.get("text", "").strip()]


def styles(trees: list[dict]) -> dict:
    colors, fonts, sizes, spacing, radii = (Counter() for _ in range(5))
    for tree in trees:
        for node in walk(tree):
            for key in ("bg", "color"):
                if str(node.get(key, "")).startswith("#"):
                    colors[node[key]] += 1
            if node.get("font"):
                fonts[node["font"]] += 1
                sizes[node.get("size")] += 1
            if node.get("gap"):
                spacing[node["gap"]] += 1
            spacing.update(p for p in node.get("padding", []) if p)
            if isinstance(node.get("radius"), (int, float)):
                radii[node["radius"]] += 1
    top = lambda counter, n: [value for value, _ in counter.most_common(n)]  # noqa: E731
    return {
        "colors": top(colors, 16), "fonts": top(fonts, 4), "font_sizes": sorted(s for s in top(sizes, 10) if s),
        "spacing": sorted(top(spacing, 10)), "radii": sorted(top(radii, 6)),
    }


def repeated_components(trees: list[dict]) -> list[dict]:
    """Figma component instances, which are strong hints for React components."""
    counts = Counter(n["name"] for t in trees for n in walk(t) if n["type"] == "instance")
    return [{"name": name, "uses": uses} for name, uses in counts.most_common(30)]


def images(trees: list[dict], limit: int = 30) -> list[dict]:
    return [n for t in trees for n in walk(t) if n.get("bg") == "image" and not n.get("children")][:limit]


def prune(tree: dict, max_chars: int) -> dict:
    """Shrink a tree to fit a prompt by removing the deepest levels first.

    The result is always valid and complete at the levels it keeps, unlike JSON
    cut off at a character limit.
    """

    def cut(node: dict, depth: int) -> dict:
        kids = node.get("children")
        if not kids:
            return node
        if depth == 0:
            rest = {k: v for k, v in node.items() if k != "children"}
            inside = " | ".join(texts(node))[:300]
            return {**rest, "contains": inside} if inside else rest
        return {**node, "children": [cut(c, depth - 1) for c in kids]}

    for depth in range(24, 0, -1):
        smaller = cut(tree, depth)
        if len(json.dumps(smaller)) <= max_chars:
            return smaller
    return cut(tree, 0)
