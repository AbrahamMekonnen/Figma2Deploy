"""A small two-page Figma file, in the shape of the REST API."""


def rgb(value: str) -> dict:
    return {k: int(value[i : i + 2], 16) / 255 for k, i in zip("rgb", (0, 2, 4))} | {"a": 1}


def solid(value: str) -> list:
    return [{"type": "SOLID", "color": rgb(value)}]


def box(x, y, w, h) -> dict:
    return {"x": x, "y": y, "width": w, "height": h}


def text(id, characters, size=16, weight=400, color="0f172a", at=(0, 0, 200, 24)) -> dict:
    return {
        "id": id, "type": "TEXT", "name": characters, "characters": characters, "fills": solid(color), "absoluteBoundingBox": box(*at),
        "style": {"fontFamily": "Inter", "fontSize": size, "fontWeight": weight, "lineHeightPx": size * 1.4, "textAlignHorizontal": "LEFT"},
    }


def frame(id, name, children, at, type="FRAME", layout="VERTICAL", fill=None, **extra) -> dict:
    return {
        "id": id, "type": type, "name": name, "children": children, "absoluteBoundingBox": box(*at), "layoutMode": layout,
        "fills": solid(fill) if fill else [], **extra,
    }


def navbar(prefix) -> dict:
    return frame(
        f"{prefix}:10", "Navbar", [text(f"{prefix}:11", "Beanhouse", 20, 700), text(f"{prefix}:12", "Menu"), text(f"{prefix}:13", "Home")],
        (0, 0, 1440, 72), type="INSTANCE", layout="HORIZONTAL", fill="ffffff", itemSpacing=24, paddingLeft=32, paddingRight=32,
    )


def card(id, name, price) -> dict:
    return frame(
        id, "Drink card", [text(id + "1", name, 18, 600), text(id + "2", price)], (0, 0, 320, 120), type="INSTANCE",
        fill="fef3c7", cornerRadius=12, paddingTop=24, paddingLeft=24, itemSpacing=8,
    )


def coffee_shop() -> dict:
    hero = frame(
        "1:20", "Hero",
        [
            text("1:21", "Coffee that's worth the walk", 48, 700, "ffffff"),
            {"id": "1:22", "type": "RECTANGLE", "name": "Photo", "absoluteBoundingBox": box(0, 0, 480, 320), "fills": [{"type": "IMAGE", "imageRef": "abc"}]},
            text("1:23", "secret draft", color="ff0000") | {"visible": False},
        ],
        (0, 72, 1440, 480), fill="78350f", itemSpacing=24,
    )
    contact = frame(
        "1:40", "Contact", [text("1:41", "Say hello", 24, 700), text("1:42", "Email"), text("1:43", "Message"), text("1:44", "Send")],
        (0, 552, 1440, 300), itemSpacing=12,
    )
    home = frame("1:1", "Home", [navbar(1), hero, contact], (0, 0, 1440, 900), fill="ffffff")
    drinks = frame("2:20", "Drinks", [card("2:3", "Espresso", "$3"), card("2:4", "Cortado", "$4")], (0, 72, 1440, 400), layout="HORIZONTAL", itemSpacing=24)
    menu = frame("2:1", "Menu page", [navbar(2), drinks], (1600, 0, 1440, 900), fill="ffffff")
    return {"name": "Beanhouse", "document": {"id": "0:0", "type": "DOCUMENT", "children": [{"id": "0:1", "type": "CANVAS", "name": "Page 1", "children": [home, menu]}]}}
