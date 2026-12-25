#!/usr/bin/env python3
"""Draw the banks layout's design template from the layout's own geometry (tools/gen_banks.py), for a designer:

    template.svg   1280 x 628, one layer (group) per zone, every box measured; opens in Figma, Illustrator, Inkscape
    template.png   the same, flattened (needs Pillow; skipped without it)

Usage:  python tools/banks_template.py [--out docs/ui-banks] [--tabs 7]

--tabs: how many pages to draw tabs for (1-8; 7 or 8 shows the scrolling strip with arrows).
"""
import argparse
from html import escape
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gen_banks as B   # noqa: E402

W, H = 1280, 628
ZONES = {   # layer -> (stroke, fill, label colour)
    "header": ("#4fb3ff", "#4fb3ff22"),
    "title": ("#4fb3ff", "#4fb3ff33"),
    "tabs": ("#4fb3ff", "#4fb3ff33"),
    "mpe": ("#9aa0a6", "#9aa0a622"),
    "banks": ("#ffd600", "#ffd60014"),
    "strip": ("#ffd600", "#ffd60030"),
    "slots": ("#ff8a3d", "#00000000"),
    "side": ("#ff4f8b", "#ff4f8b22"),
}


def boxes(tabs):
    out = []   # (layer, x, y, w, h, label)
    out.append(("header", 0, 0, W, B.HEADER_H, "HEADER 1280 x 64 (bank_header.png)"))
    x, y, w, h = B.TITLE_BOX
    out.append(("title", x, 4, w, 56, "TITLE / WORDMARK max 252 x 56"))
    n = tabs
    if n <= B.MAX_TABS_SHOWN:
        tx, count = B.TABS_X0, n
    else:
        out.append(("tabs", B.TABS_X0, B.TAB_Y, B.ARROW_W, B.TAB_H, "<"))
        out.append(("tabs", B.TABS_X1 - B.ARROW_W, B.TAB_Y, B.ARROW_W, B.TAB_H, ">"))
        tx, count = B.TABS_X0 + B.ARROW_W + B.TAB_GAP, B.WINDOW
    for k in range(count):
        on = k == 0
        out.append(("tabs", tx, B.TAB_Y, B.TAB_W, B.TAB_H + (16 if on else 0),
                    "TAB 108 x %d%s" % (B.TAB_H + 16 if on else B.TAB_H, " (on)" if on else "")))
        tx += B.TAB_W + B.TAB_GAP
    out.append(("mpe", B.MPE_POS[0], B.MPE_POS[1], 120, 32, "MPE 120 x 32"))
    for bi, by in enumerate(B.BANK_Y):
        out.append(("banks", B.BANK_X, by, B.BANK_W, B.BANK_H, "BANK %d: 992 x 176 = Q-Link bank %d" % (bi + 1, bi + 1)))
        out.append(("strip", B.BANK_X, by, B.BANK_W, B.STRIP_H, "bank name strip, 30 tall"))
        for ci in range(4):
            out.append(("slots", B.BANK_X + ci * B.SLOT_W, by + B.STRIP_H, B.SLOT_W, B.SLOT_H, "SLOT 248 x 146"))
    x, y, w, h = B.SIDE
    out.append(("side", x, y, w, h, "SIDE PANEL 240 x 544: art or display, no controls (the Q-Link sidebar covers it)"))
    return out


def write_svg(path, tabs):
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
             'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
             'font-family="Titillium Web, Helvetica, Arial, sans-serif">' % (W, H, W, H),
             '<rect id="page" width="%d" height="%d" fill="#15181b"/>' % (W, H)]
    by_layer = {}
    for b in boxes(tabs):
        by_layer.setdefault(b[0], []).append(b)
    for layer in ZONES:
        stroke, fill = ZONES[layer]
        parts.append('<g id="%s" inkscape:label="%s" inkscape:groupmode="layer">' % (layer, layer))
        for _l, x, y, w, h, label in by_layer.get(layer, []):
            parts.append('<rect x="%d" y="%d" width="%d" height="%d" fill="%s" stroke="%s" stroke-width="1.5"/>'
                         % (x, y, w, h, fill[:7], stroke) if fill.endswith("00") else
                         '<rect x="%d" y="%d" width="%d" height="%d" fill="%s" fill-opacity="%.2f" stroke="%s" stroke-width="1.5"/>'
                         % (x, y, w, h, fill[:7], int(fill[7:], 16) / 255.0, stroke))
            if layer in ("banks", "side", "header", "title", "mpe") or (layer == "slots" and y == B.BANK_Y[0] + B.STRIP_H and x == B.BANK_X):
                ty = y + h / 2 if layer in ("title", "mpe", "header") else y + (h - 10 if layer == "banks" else 20)
                tx = x + 8 if layer != "header" else 560
                size = 13 if layer != "side" else 11
                if layer == "side":
                    for i, line in enumerate(("SIDE PANEL", "240 x 544", "art or a display", "no controls: the", "Q-Link sidebar", "slides over it")):
                        parts.append('<text x="%d" y="%d" fill="%s" font-size="14">%s</text>' % (x + 10, y + 28 + 20 * i, stroke, line))
                    continue
                parts.append('<text x="%g" y="%g" fill="%s" font-size="%d" dominant-baseline="middle">%s</text>'
                             % (tx, ty, stroke, size, escape(label)))
            elif layer == "tabs":
                parts.append('<text x="%g" y="%g" fill="%s" font-size="11" text-anchor="middle">%s</text>'
                             % (x + w / 2, y + 28, stroke, escape(label.split(" (")[0] if w > 60 else label)))
        parts.append('</g>')
    parts.append('</svg>')
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(parts) + "\n")


def write_png(path, tabs):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        print("banks_template: Pillow not installed; skipped %s" % path)
        return
    font_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
    f = ImageFont.truetype(os.path.join(font_dir, "TitilliumWeb-SemiBold.ttf"), 15)
    im = Image.new("RGBA", (W, H), (21, 24, 27, 255))
    for layer, x, y, w, h, label in boxes(tabs):
        stroke, fill = ZONES[layer]
        ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        rgb = tuple(int(stroke[i:i + 2], 16) for i in (1, 3, 5))
        a = int(fill[7:], 16)
        d.rectangle((x, y, x + w - 1, y + h - 1), fill=rgb + (a,), outline=rgb + (255,), width=2 if layer != "slots" else 1)
        im = Image.alpha_composite(im, ov)
    d = ImageDraw.Draw(im)
    for layer, x, y, w, h, label in boxes(tabs):
        rgb = tuple(int(ZONES[layer][0][i:i + 2], 16) for i in (1, 3, 5))
        if layer == "tabs":
            d.text((x + w / 2, y + h / 2), label.split(" (")[0] if w > 60 else label, font=f, fill=rgb, anchor="mm")
        elif layer == "side":
            for i, line in enumerate(("SIDE PANEL", "240 x 544", "art or a display", "no controls: the", "Q-Link sidebar", "slides over it")):
                d.text((x + 12, y + 24 + 22 * i), line, font=f, fill=rgb)
        elif layer == "banks":
            d.text((x + 12, y + h - 16), label, font=f, fill=rgb, anchor="lm")
        elif layer == "strip" and y == B.BANK_Y[0]:
            d.text((x + 12, y + 15), "BANK NAME STRIP, 30 tall", font=f, fill=rgb, anchor="lm")
        elif layer == "slots" and y == B.BANK_Y[0] + B.STRIP_H and x == B.BANK_X:
            d.text((x + 12, y + 18), "SLOT 248 x 146", font=f, fill=rgb, anchor="lm")
            d.text((x + 12, y + 40), "knob 90 at 16, 26", font=f, fill=rgb, anchor="lm")
            d.text((x + 12, y + 62), "name + value right of it", font=f, fill=rgb, anchor="lm")
        elif layer in ("title", "mpe"):
            d.text((x + 6, y + h / 2), label, font=f, fill=rgb, anchor="lm")
    im.convert("RGB").save(path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "ui-banks"))
    ap.add_argument("--tabs", type=int, default=7)
    a = ap.parse_args(argv)
    if not 1 <= a.tabs <= B.MAX_SUBPAGES:
        ap.error("--tabs must be 1-8")
    os.makedirs(a.out, exist_ok=True)
    write_svg(os.path.join(a.out, "template.svg"), a.tabs)
    write_png(os.path.join(a.out, "template.png"), a.tabs)
    print("banks_template: wrote %s" % ", ".join(os.path.join(a.out, n) for n in ("template.svg", "template.png")))


if __name__ == "__main__":
    main()
