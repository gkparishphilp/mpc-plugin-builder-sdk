#!/usr/bin/env python3
"""The banks layout: one standard touch page for every plugin, generated from ui.json with "layout": "banks".

    0..64     header: the plugin's name (or a wordmark picture), the page tabs, the MPE button
    76..620   up to three banks of four controls, one Q-Link bank each, as horizontal rows (992 x 176)
    1024..    a side panel (240 x 544) for a picture or a display, never for controls: the MPC's Q-Link sidebar
              slides in over it

Every page is a sub-page of the first function key, and the tabs in the header switch between them through the
MPC's CurrentSubTab handle (the way the MPE button opens the MPE page). A function key holds at most 8 sub-pages,
so a plugin has at most 8 pages on it. With up to 7, the MPE page of an MPE instrument is one more sub-page, opened by the
MPE button; with 8 there is no room for it there, so it gets the next function key to itself. A plugin that needs more
pages puts a group of them on the second function key ("key": 2 on those pages): each key's pages have their own tabs,
because nothing on a page can switch to another key's. Up to 6 tabs fit the header; with 7 or 8 it shows 5 around
the current page and arrows to step to the next and previous page.

Rules this layout enforces (docs/ui-banks.md):
- a bank is one related set of at most four controls; a page has at most three banks
- every parameter is on a page, unless ui.json names it in "internal" (saved, automatable, never shown)
- widgets: "knob" for anything dialled, "switch" for 2-4 choices, "menu" for longer lists, "hold" for an on/off that is
  on only while a finger is on it (a throw, a momentary brake), "tap" for an on/off whose every change does
  something (add a layer, reseed); nothing else

gen_ui.py calls generate() when ui.json has "layout": "banks"; the rest of gen_ui's ui.json keys keep their meaning
where they apply ("kit", "style", "pages[].background", "pages[].art", "mpe": false).
"""
import json
import os
import shutil

import sys

# gen_ui.py usually runs as a script: use that copy of it (its UiError is the one its main() catches), not a second one.
_main = sys.modules.get("__main__")
if _main is not None and hasattr(_main, "UiError") and hasattr(_main, "build_qlinks"):
    G = _main
else:
    import gen_ui as G
obj, entry, label_data, button_data = G.obj, G.entry, G.label_data, G.button_data
hit_button, action, component_definition, fail = G.hit_button, G.action, G.component_definition, G.fail

# --------------------------------------------------------------------------------------------
# Geometry (the 1280 x 628 page; y 0 is 110 px down the MPC screen)
# --------------------------------------------------------------------------------------------
HEADER_H = 64
TITLE_BOX = (20, 0, 252, HEADER_H)          # the plugin's name, or its wordmark picture (at most 252 x 56)
TABS_X0, TABS_X1 = 288, 1008                # the tab strip
TAB_W, TAB_H, TAB_GAP, TAB_Y = 108, 48, 8, 8
ARROW_W = 48                                # the touch minimum (docs/ui-design.md)
MAX_TABS_SHOWN = 6                          # all of them, up to this many
WINDOW = 5                                  # beyond it, this many around the current page, with arrows
MPE_POS = (1124, 16)                        # the MPE button (120 x 32) at the right of the header
BANK_X, BANK_W, BANK_H = 16, 992, 176
BANK_Y = (76, 260, 444)
STRIP_H = 30                                # the bank's title strip
SLOT_W, SLOT_H = 248, 146                   # four across a bank, under its title strip
SIDE = (1024, 76, 240, 544)
QLINK_PAD = 3
MAX_BANKS = 3
MAX_PER_BANK = 4
MAX_SUBPAGES = 8                            # sub-pages per function key on the MPC
MAX_KEYS = 4                                # function keys the pages may use

WIDGETS = ("knob", "switch", "menu", "hold", "tap", "empty")
CONTROL_KEYS = ("param", "widget", "visibleWhen", "polarity", "liveText")
BANK_KEYS = ("name", "controls")
PAGE_KEYS = ("name", "banks", "background", "side", "art", "key")
UI_KEYS = ("layout", "pages", "style", "kit", "header", "background", "side", "internal", "mpe")
HEADER_KEYS = ("title", "image")

KNOB = 90                                   # the kit's knob film strip
SEG_W = {2: 105, 3: 68, 4: 49}              # make_ui_kit.BANK_SEGMENTS
SEG_GAP, SEG_Y, SEG_H = 6, 50, 56
MENU_BOX = (16, 30, 216, 84)
HOLD_BOX = (16, 48, 216, 80)


class Control:
    def __init__(self, widget, param=None, visible=None, polarity="auto", live=False):
        self.widget, self.param, self.visible, self.polarity = widget, param, visible, polarity
        self.live = live                        # its value names change while it runs: never write them into the page

    @property
    def bipolar(self):
        if self.polarity in ("bipolar", "unipolar"):
            return self.polarity == "bipolar"
        return self.param is not None and self.param.looks_bipolar

    @property
    def definition(self):
        if self.widget == "switch":
            return "bswitch%d" % len(self.param.choices)
        if self.widget == "menu":
            return "bmenu"
        if self.widget == "hold":
            return "bhold"
        if self.widget == "tap":
            return "btap"
        return ("bknobBi" if self.bipolar else "bknobUni") + ("Menu" if self.param.is_discrete and not self.live else "")


class Bank:
    def __init__(self, name, controls):
        self.name, self.controls = name, controls


class Page:
    def __init__(self, name, banks, background="", side="", art=(), key=0):
        self.name, self.banks, self.background, self.side, self.art = name, banks, background, side, list(art)
        self.key = key                          # its function key, from 0

    @property
    def controls(self):
        return [c for b in self.banks for c in b.controls]


# --------------------------------------------------------------------------------------------
# ui.json
# --------------------------------------------------------------------------------------------
SEG_CHARS = {2: 10, 3: 6, 4: 4}             # the longest choice label a segment of each width holds at 22 px bold


def fits_switch(p):
    n = len(p.choices or ())
    return 2 <= n <= 4 and max(len(c) for c in p.choices) <= SEG_CHARS[n]


def default_widget(p):
    if p.is_discrete:
        return "switch" if fits_switch(p) else "menu"
    return "knob"


def parse_control(spec, table, where):
    if spec == "empty" or spec is None:
        return Control("empty")
    if isinstance(spec, str):
        spec = {"param": spec}
    if not isinstance(spec, dict):
        fail(where, 'each control must be a parameter name, "empty", or an object like {"param": "Cutoff"}')
    G.check_keys(where, spec, CONTROL_KEYS)
    widget = spec.get("widget")
    if widget == "empty":
        return Control("empty")
    if "param" not in spec:
        fail(where, 'a control needs "param" (use "empty" for a blank slot)')
    p = table.lookup(spec["param"], where)
    live = spec.get("liveText", False)
    if not isinstance(live, bool):
        fail(where, '"liveText" must be true or false')
    if p.worded_number:
        # A number with words for its values. The plugin publishes no list of them, so a menu or switch would be empty in a
        # host that asks for one (grovr). It becomes a knob showing the plugin's own text.
        if widget is None:
            live = True
        elif widget in ("menu", "switch"):
            print('gen_banks.py: note: %s: "%s" is a number with words for its values, drawn as a %s as ui.json asks. It works on '
                  'the MPC, but does nothing in a host that asks the plugin for the list (grovr). Fine for files the plugin '
                  'finds itself; otherwise declare it with choiceParam().' % (where, p.name, widget), file=sys.stderr)
    widget = widget or ("knob" if live else default_widget(p))
    if live and widget != "knob":
        fail(where, '"liveText" is for a "knob": a %s shows a fixed list of names.' % widget)
    if widget not in WIDGETS:
        hint = {"fader": 'Use "knob": in the banks layout everything that is dialled is a knob.',
                "slider": 'Use "knob": the generic slider is not part of the banks layout.',
                "text": "A bank's name is its heading; there are no text slots."}.get(widget, "")
        fail(where, '"widget" must be one of %s, got %s' % (", ".join('"%s"' % w for w in WIDGETS), json.dumps(widget)), hint)
    if widget == "switch":
        if not p.is_discrete or not 2 <= len(p.choices) <= 4:
            fail(where, '"switch" needs a bool or a choice with 2-4 choices; "%s" is %s.'
                 % (p.name, "kind " + p.kind if not p.is_discrete else "%d choices" % len(p.choices)),
                 'Use "menu" for longer lists and "knob" for continuous parameters.')
        if not fits_switch(p):
            fail(where, '"%s" has a choice label too long for a %d-way switch (at most %d characters each): %s.'
                 % (p.name, len(p.choices), SEG_CHARS[len(p.choices)], ", ".join('"%s"' % c for c in p.choices)),
                 'Use "menu", or leave "widget" out and the layout picks it.')
    # (An on/off whose text does not depend on its value, such as "3 layers", is described as continuous: let it by.)
    if widget == "tap" and p.is_discrete and len(p.choices) != 2:
        fail(where, '"tap" needs an on/off parameter; "%s" is not one.' % p.name,
             "Every tap flips the parameter, and the plugin acts on the change, whichever way it goes.")
    if widget == "hold" and (not p.is_discrete or len(p.choices) != 2):
        fail(where, '"hold" needs an on/off parameter; "%s" is not one.' % p.name,
             "A hold button is On while a finger is on it and goes back to the parameter's default when it lifts.")
    if widget == "menu" and not p.is_discrete:
        fail(where, '"menu" needs a choice parameter; "%s" is kind "%s". Use "knob".' % (p.name, p.kind))
    polarity = spec.get("polarity", "auto")
    if polarity not in G.POLARITIES:
        fail(where, '"polarity" must be one of %s' % ", ".join('"%s"' % x for x in G.POLARITIES))
    visible = G.parse_visible_when(spec["visibleWhen"], table, where) if "visibleWhen" in spec else None
    return Control(widget, p, visible, polarity, live)


def picture(value, where, what):
    if value in (None, ""):
        return ""
    if not isinstance(value, str):
        fail(where, '"%s" must be a PNG file name in the project\'s assets/ folder' % what)
    return os.path.basename(value)


def load(data, path, table, mpe_spec):
    G.check_keys(path, data, UI_KEYS)
    style = dict(G.DEFAULT_STYLE)
    if "style" in data:
        G.check_keys(path + ' "style"', data["style"], tuple(G.DEFAULT_STYLE))
        style.update({k: v.lower() for k, v in data["style"].items()})
    kit = G.parse_kit(data.get("kit", "mpc-red"), path, "accent" in data.get("style", {}), style)

    header = data.get("header", {})
    if not isinstance(header, dict):
        fail(path, '"header" must be an object like {"title": "Cuttlefish"} or {"image": "wordmark.png"}')
    G.check_keys(path + ' "header"', header, HEADER_KEYS)

    pages_spec = data.get("pages")
    if not isinstance(pages_spec, list) or not pages_spec:
        fail(path, '"pages" must be a non-empty array of pages ({"name": "OSC", "banks": [...]})')
    mpe_on = mpe_spec is not None and data.get("mpe", True) is not False

    pages = []
    for pi, ps in enumerate(pages_spec):
        where = "%s pages[%d]" % (path, pi)
        if not isinstance(ps, dict):
            fail(where, 'a page is an object like {"name": "OSC", "banks": [...]}')
        G.check_keys(where, ps, PAGE_KEYS)
        name = ps.get("name")
        if not isinstance(name, str) or not name:
            fail(where, '"name" (the tab label) is required')
        if len(name) > 8:
            fail(where, 'tab name "%s" is longer than 8 characters' % name)
        key = ps.get("key", 1)
        last = pages[-1].key + 1 if pages else 1
        if not isinstance(key, int) or isinstance(key, bool) or not 1 <= key <= MAX_KEYS:
            fail(where, '"key" is the function key the page is on, 1 to %d' % MAX_KEYS)
        if key not in ((last, last + 1) if pages else (1,)):
            fail(where, '"key": %d after a page on key %d. The first pages are on key 1, and a group moves on one key at a time.'
                 % (key, last))
        banks_spec = ps.get("banks")
        if not isinstance(banks_spec, list) or not banks_spec:
            fail(where, '"banks" must be a non-empty array of banks ({"name": "Filter", "controls": [...]})')
        if len(banks_spec) > MAX_BANKS:
            fail(where, "%d banks; a page has at most %d. Move a bank to another page." % (len(banks_spec), MAX_BANKS))
        banks = []
        for bi, bs in enumerate(banks_spec):
            bw = "%s.banks[%d]" % (where, bi)
            if not isinstance(bs, dict):
                fail(bw, 'a bank is an object like {"name": "Filter", "controls": ["Cutoff", "Reso", "Drive", "Env Amt"]}')
            G.check_keys(bw, bs, BANK_KEYS)
            bname = bs.get("name")
            if not isinstance(bname, str) or not bname:
                fail(bw, '"name" (the heading of this set of controls) is required')
            cs = bs.get("controls")
            if not isinstance(cs, list) or not cs:
                fail(bw, '"controls" must be a non-empty array')
            if len(cs) > MAX_PER_BANK:
                fail(bw, '%d controls; a bank is one Q-Link bank of %d. Split "%s" into two banks.' % (len(cs), MAX_PER_BANK, bname))
            controls = [parse_control(c, table, "%s.controls[%d]" % (bw, ci)) for ci, c in enumerate(cs)]
            if all(c.widget == "empty" for c in controls):
                fail(bw, "has no controls")
            banks.append(Bank(bname, controls + [Control("empty")] * (MAX_PER_BANK - len(controls))))
        art = [G.parse_art(a, table, "%s.art[%d]" % (where, ai)) for ai, a in enumerate(ps.get("art", []))]
        pages.append(Page(name, banks, picture(ps.get("background", data.get("background")), where, "background"),
                          picture(ps.get("side", data.get("side")), where, "side"), art, key - 1))
    for group in key_groups(pages):
        if len(group) > MAX_SUBPAGES:
            fail(path, "%d pages on function key %d; it holds at most %d." % (len(group), group[0].key + 1, MAX_SUBPAGES),
                 'Merge pages (a page holds three banks of four), or give the last group of them "key": %d.' % (group[0].key + 2))

    # Every parameter is on a page, or declared internal.
    internal = data.get("internal", [])
    if not isinstance(internal, list):
        fail(path, '"internal" must be an array of parameter names')
    hidden = {table.lookup(n, path + ' "internal"').index for n in internal}
    placed = {}
    for pg in pages:
        for c in pg.controls:
            if c.param is not None:
                if c.param.index in placed and c.visible is None:
                    print('gen_ui: WARNING: "%s" is on page "%s" and page "%s"; give each control one home.'
                          % (c.param.name, placed[c.param.index], pg.name))
                placed.setdefault(c.param.index, pg.name)
    mpe_params = {p.index for p in mpe_spec.params} if mpe_spec is not None else set()
    both = sorted(hidden & set(placed))
    if both:
        names = {p.index: p.name for p in table.params}
        fail(path, '"internal" lists %s, which %s on a page.' % (", ".join('"%s"' % names[i] for i in both),
                                                                    "is" if len(both) == 1 else "are"))
    missing = [p for p in table.params if p.index not in placed and p.index not in hidden and p.index not in mpe_params]
    if missing:
        fail(path, "%d parameter%s on no page: %s." % (len(missing), " is" if len(missing) == 1 else "s are",
                                                       ", ".join('"%s"' % p.name for p in missing)),
             "Every parameter belongs to a bank on some page. A parameter users should never touch goes in "
             '"internal": [...] (still saved and automatable, never shown, in the MPC or any other host).')
    return pages, style, kit, header, mpe_on


# --------------------------------------------------------------------------------------------
# Components
# --------------------------------------------------------------------------------------------
def show(name, type_, data, bounds, remap=()):
    return entry(name, type_, data, bounds, "No", "Show", "Always", remap)


def image(name, img, bounds, remap=()):
    return show(name, "Image", obj(("version", 2), ("imageType", "Regular"), ("colour", "0"), ("image", img)), bounds, remap)


def text(name, txt, bounds, height, colour, weight="Regular", just="left verticallyCentred"):
    # A Label draws only while its handle is valid; Parameter 0 exists in every plugin.
    return show(name, "Label", label_data("Text", colour, height, just, txt, weight), bounds, remap=[("Data", "Parameter 0")])


def definitions(style, used, menu_overlay="menu overlay"):
    acc, txt, muted = style["accent"], style["text"], style["muted"]
    q_link = action("Mouse Down", "Q-Link", "Data", "")
    focus = G.focus_child(style, (SLOT_W, SLOT_H))
    defs = []
    for name in used:
        if name.startswith("bknob"):
            bip = "Bi" in name
            overlay = menu_overlay if name.endswith("Menu") else ("knob overlay bipolar" if bip else "knob overlay")
            strip = "knob_bi.png" if bip else "knob_uni.png"
            ky = (SLOT_H - KNOB) // 2 - 2
            tx = 16 + KNOB + 12
            kids = [focus,
                    show("knob", "Knob", G.knob_filmstrip_data(strip, 127), "16 %d %d %d" % (ky, KNOB, KNOB)),
                    show("name", "Label", label_data("Name", muted, 24.0, "left", None, "Bold"), "%d 28 %d 34" % (tx, SLOT_W - tx - 6)),
                    show("value", "Label", label_data("Value", txt, 32.0), "%d 64 %d 44" % (tx, SLOT_W - tx - 6))]
            defs.append((name, component_definition(G.control_actions(overlay), kids, "00000000")))
        elif name.startswith("bswitch"):
            n = int(name[7:])
            w = SEG_W[n]
            kids = [focus, show("name", "Label", label_data("Name", muted, 24.0, "left", None, "Bold"), "16 8 216 34")]
            for i in range(n):
                kids.append(show("seg %d" % i, "Button", button_data("bank_seg%d_on.png" % n, "bank_seg%d_off.png" % n, i, n),
                                 "%d %d %d %d" % (16 + i * (w + SEG_GAP), SEG_Y, w, SEG_H)))
            defs.append((name, component_definition([q_link], kids, "00000000")))
        elif name == "bmenu":
            x, y, w, h = MENU_BOX
            kids = [focus, image("box", "bank_menu.png", "%d %d %d %d" % MENU_BOX),
                    show("name", "Label", label_data("Name", muted, 22.0, "left", None, "Bold"), "%d %d %d 30" % (x + 16, y + 6, w - 32)),
                    show("value", "Label", label_data("Value", txt, 30.0), "%d %d %d 42" % (x + 16, y + 36, w - 60))]
            acts = [q_link, action("Mouse Down", "Show Overlay", "Data", menu_overlay),
                    action("Enter Pressed", "Show Overlay", "Data", menu_overlay)]
            defs.append((name, component_definition(acts, kids, "00000000")))
        elif name == "bhold":
            kids = [focus, show("name", "Label", label_data("Name", muted, 24.0, "left", None, "Bold"), "16 8 216 34"),
                    show("button", "Button", button_data("bank_hold_on.png", "bank_hold_off.png", 1, 2), "%d %d %d %d" % HOLD_BOX)]
            defs.append((name, component_definition([q_link], kids, "00000000")))
        elif name == "btap":
            # One picture for both states: the parameter flips on every tap, and neither value means "on".
            kids = [focus, show("name", "Label", label_data("Name", muted, 24.0, "left", None, "Bold"), "16 8 216 34"),
                    image("button", "bank_tap.png", "%d %d %d %d" % HOLD_BOX)]
            defs.append((name, component_definition([q_link], kids, "00000000")))
    return defs


def tab_strip(pages, current, n_sub, style):
    """The header's tabs for page `current`: each page draws its own strip, so the window of tabs follows the page."""
    n = len(pages)
    out = []
    if n <= MAX_TABS_SHOWN:
        first, count, x = 0, n, TABS_X0
    else:
        first = max(0, min(current - WINDOW // 2, n - WINDOW))
        count, x = WINDOW, TABS_X0 + ARROW_W + TAB_GAP
        for side, target, ax in (("left", current - 1, TABS_X0), ("right", current + 1, TABS_X1 - ARROW_W)):
            ok = 0 <= target < n
            b = "%d %d %d %d" % (ax, TAB_Y, ARROW_W, TAB_H)
            out.append(image("tab arrow %s" % side, "bank_arrow_%s%s.png" % (side, "" if ok else "_off"), b))
            if ok:
                out.append(hit_button("tab arrow %s tap" % side, target, n_sub, b, remap=[("Data", "CurrentSubTab")]))
    for k in range(first, first + count):
        on = k == current
        h = TAB_H + 16 if on else TAB_H
        b = "%d %d %d %d" % (x, TAB_Y, TAB_W, h)
        out.append(image("tab %d" % k, "bank_tab_%s.png" % ("on" if on else "off"), b))
        out.append(text("tab %d name" % k, pages[k].name, "%d %d %d %d" % (x, TAB_Y, TAB_W, TAB_H), 24.0,
                        style["text"] if on else style["muted"], "Bold", "horizontallyCentred verticallyCentred"))
        if not on:
            out.append(hit_button("tab %d tap" % k, k, n_sub, b, remap=[("Data", "CurrentSubTab")]))
        x += TAB_W + TAB_GAP
    return out


def key_groups(pages):
    """The pages of each function key, in order."""
    return [[p for p in pages if p.key == k] for k in range(pages[-1].key + 1)]


def mpe_place(pages):
    """(function key, sub-page) of the MPE page: after the pages of the first key with room, else on a key of its own."""
    groups = key_groups(pages)
    for k, group in enumerate(groups):
        if len(group) < MAX_SUBPAGES:
            return k, len(group)
    return len(groups), 0


def page_children(pages, pi, n_sub, style, header, title, mpe):
    """Page `pi` of one function key's `pages`. `mpe`: only when the MPE page is on that key, the one its button can open."""
    page = pages[pi]
    kids = []
    if page.side:
        kids.append(image("side", page.side, "%d %d %d %d" % SIDE))
    kids += [G.art_entry(i, a) for i, a in enumerate(page.art)]
    kids.append(image("header", "bank_header.png", "0 0 1280 %d" % HEADER_H))
    if header.get("image"):
        kids.append(image("wordmark", os.path.basename(header["image"]), "%d 4 %d 56" % (TITLE_BOX[0], TITLE_BOX[2])))
    else:
        kids.append(text("title", header.get("title") or title, "%d %d %d %d" % TITLE_BOX, 40.0, style["text"], "Bold"))
    kids += tab_strip(pages, pi, n_sub, style)
    for bi, bank in enumerate(page.banks):
        y = BANK_Y[bi]
        kids.append(image("bank %d" % bi, "bank_panel.png", "%d %d %d %d" % (BANK_X, y, BANK_W, BANK_H)))
        kids.append(text("bank %d name" % bi, bank.name.upper(), "%d %d 600 %d" % (BANK_X + 16, y, STRIP_H), 24.0,
                         style["accent"], "Bold"))
        for ci, c in enumerate(bank.controls):
            if c.widget == "empty":
                continue
            sx, sy = BANK_X + ci * SLOT_W, y + STRIP_H
            inv = None
            if c.visible:
                vp, idx = c.visible
                inv = ["IndexedEnabling/%d/%d/%s" % (idx, len(vp.choices), vp.handle)]
            kids.append(entry(c.param.name, c.definition, obj(("version", 1), ("handleName", "Data")),
                              "%d %d %d %d" % (sx, sy, SLOT_W, SLOT_H), "Yes", "Hide", "Always",
                              remap=[("Data", c.param.handle)], invalidating=inv))
            if c.widget == "switch":
                n = len(c.param.choices)
                w = SEG_W[n]
                segs = ["%d %d %d %d" % (sx + 16 + i * (w + SEG_GAP), sy + SEG_Y, w, SEG_H) for i in range(n)]
                for i, choice in enumerate(c.param.choices):
                    kids.append(entry("%s seg %d" % (c.param.name, i), "Label",
                                      label_data("Text", style["text"], 22.0, "horizontallyCentred verticallyCentred", choice, "Bold"),
                                      segs[i], "No", "Hide", "Always", remap=[("Data", c.param.handle)], invalidating=inv))
                for i in range(n):
                    kids.append(hit_button("%s seg %d tap" % (c.param.name, i), i, n, segs[i],
                                           remap=[("Data", c.param.handle)], invalidating=inv, show_invalid="Hide"))
            elif c.widget == "tap":
                hx, hy, hw, hh = HOLD_BOX
                b = "%d %d %d %d" % (sx + hx, sy + hy, hw, hh)
                kids.append(entry("%s caption" % c.param.name, "Label",
                                  label_data("Text", style["text"], 28.0, "horizontallyCentred verticallyCentred", "TAP", "Bold"),
                                  b, "No", "Hide", "Always", remap=[("Data", c.param.handle)], invalidating=inv))
                kids.append(hit_button("%s tap" % c.param.name, 1, 1, b,
                                       remap=[("Data", c.param.handle)], invalidating=inv, show_invalid="Hide"))
            elif c.widget == "hold":
                # The tap goes through ResetOnGestureEnd: On while the finger is down, back to the default when it lifts.
                # The Q-Link drives the parameter itself, so turning the knob latches it.
                hx, hy, hw, hh = HOLD_BOX
                b = "%d %d %d %d" % (sx + hx, sy + hy, hw, hh)
                kids.append(entry("%s caption" % c.param.name, "Label",
                                  label_data("Text", style["text"], 28.0, "horizontallyCentred verticallyCentred", "HOLD", "Bold"),
                                  b, "No", "Hide", "Always", remap=[("Data", c.param.handle)], invalidating=inv))
                kids.append(hit_button("%s hold" % c.param.name, 1, 2, b,
                                       remap=[("Data", "ResetOnGestureEnd/" + c.param.handle)], invalidating=inv, show_invalid="Hide"))
    if mpe:
        kids += G.mpe_button_entries(mpe, style, MPE_POS, sub=len(pages), n_subtabs=n_sub)
    return kids


def qlink_rects(page):
    out = []
    for bi, bank in enumerate(page.banks):
        if any(c.param is not None for c in bank.controls):
            out.append("%d %d %d %d" % (BANK_X - QLINK_PAD, BANK_Y[bi] - QLINK_PAD, BANK_W + 2 * QLINK_PAD, BANK_H + 2 * QLINK_PAD))
    return out


def build_tui(pages, params, style, header, title, mpe):
    groups = key_groups(pages)
    mpe_key, mpe_sub = mpe_place(pages) if mpe else (-1, 0)
    used = []
    for pg in pages:
        for c in pg.controls:
            if c.param is not None and c.definition not in used:
                used.append(c.definition)
    defs = definitions(style, used)
    if mpe:
        defs += G.mpe_definitions(style, mpe)
    defs.append(("knob overlay", G.overlay_component("KnobOverlay", G.knob_overlay_data(False), style["background"])))
    defs.append(("knob overlay bipolar", G.overlay_component("KnobOverlay", G.knob_overlay_data(True), style["background"])))
    defs.append(("menu overlay", G.overlay_component("MenuOverlay", G.menu_overlay_data(), style["background"])))

    referenced = {}
    for pg in pages:
        for c in pg.controls:
            for p in ([c.param] if c.param is not None else []) + ([c.visible[0]] if c.visible else []):
                referenced[p.index] = p
    live = {c.param.index for pg in pages for c in pg.controls if c.live}
    strings = {i: list(p.choices) for i, p in referenced.items() if p.is_discrete and i not in live}
    if mpe:
        strings.update(G.mpe_replacements(mpe))
    replacements = [obj(("key", "Parameter %d" % i), ("value", v)) for i, v in sorted(strings.items())]

    tabs = []
    for pg in pages:
        group = groups[pg.key]
        pi, here = group.index(pg), mpe if pg.key == mpe_key else None
        kids = page_children(group, pi, len(group) + (1 if here else 0), style, header, title, here)
        tabs.append(obj(("version", 1), ("tabName", pg.name), ("fnKeyIndex", pg.key), ("fnKeySubIndex", pi),
                        ("componentDefinition", component_definition([], kids, style["background"], bg_image=pg.background)),
                        ("qlinkBoundsData", qlink_rects(pg))))
    if mpe:
        n_sub = mpe_sub + 1
        kids, rects, _q = G.mpe_tab(mpe, style, n_sub)
        if mpe_sub == 0:                        # on its own: nothing to go back to, the first function key returns to the pages
            back = G.mpe_nav(n_sub)
            kids = [k for k in kids if k not in back]
        tabs.append(obj(("version", 1), ("tabName", G.MPE_TAB_NAME), ("fnKeyIndex", mpe_key), ("fnKeySubIndex", mpe_sub),
                        ("componentDefinition", component_definition([], kids, style["background"])),
                        ("qlinkBoundsData", rects)))
    page_data = obj(
        ("version", 1),
        ("componentDefinitions", obj(("version", 2), ("importFiles", []),
                                     ("localComponentDefinitions", [obj(("key", k), ("value", v)) for k, v in defs]))),
        ("replacementStrings", replacements),
        ("info", obj(("version", 1), ("type", "CompleteDescription"))),
        ("tabs", tabs))
    return obj(("pageData", page_data))


def build_qlinks(pages, params, mpe):
    entries = []
    for pg in pages:
        pi = key_groups(pages)[pg.key].index(pg)
        assigned = {}
        for bi, bank in enumerate(pg.banks):
            for ci, c in enumerate(bank.controls):
                if c.param is not None:
                    assigned[G.slot_qlink(bi, ci)] = c.param.index
        qmap = G.Obj(("Q-Link %d" % q, assigned.get(q, -1)) for q in range(1, 17))
        entries.append(obj(("Tab", pg.key + 1), ("SubTab", pi + 1), ("Bank Direction", "RowTopDown"), ("Q-Links", qmap)))
    if mpe:
        _c, _r, q = G.mpe_tab(mpe, {"accent": "0", "text": "0", "background": "0", "muted": "0"})
        qmap = G.Obj(("Q-Link %d" % n, q[n].index if n in q else -1) for n in range(1, 17))
        key, sub = mpe_place(pages)
        entries.append(obj(("Tab", key + 1), ("SubTab", sub + 1), ("Bank Direction", "Column"), ("Q-Links", qmap)))
    first16 = sorted(p.index for p in params)[:16]
    program = G.Obj(("Q-Link %d" % (q + 1), first16[q] if q < len(first16) else -1) for q in range(16))
    return obj(("version", 4),
               ("info", obj(("version", 1), ("type", "CompleteDescription"))),
               ("Screen Mode Q-Links", obj(("version", 4), ("map", entries))),
               ("Program Mode Q-Links", program))


def plugin_title(out_dir):
    """The plugin's name from the output folder "<Manufacturer> - VST - <Name>/Plugin Skins"."""
    folder = os.path.basename(os.path.dirname(os.path.abspath(out_dir)))
    return folder.split(" - VST - ", 1)[1] if " - VST - " in folder else ""


def generate(data, ui_path, params, table, mpe_spec, out_dir, assets_dir=None, quiet=False, kit_cache=None):
    import make_ui_kit
    pages, style, kit, header, mpe_on = load(data, ui_path, table, mpe_spec)
    mpe = mpe_spec if mpe_on else None
    if assets_dir:
        wanted = [(pg.name, "background", pg.background) for pg in pages] + [(pg.name, "side", pg.side) for pg in pages]
        wanted += [(pg.name, "art", a.image) for pg in pages for a in pg.art]
        if header.get("image"):
            wanted.append(("header", "image", os.path.basename(header["image"])))
        for where, what, f in sorted(set(wanted)):
            if f and not os.path.isfile(os.path.join(assets_dir, f)):
                print('gen_ui: WARNING: %s %s "%s" not found in %s; it will be missing on the MPC.' % (where, what, f, assets_dir))
    os.makedirs(out_dir, exist_ok=True)
    extra = list(make_ui_kit.BANK_ASSETS) + (list(make_ui_kit.MPE_ASSETS) if mpe else [])
    kit_dir, _assets = G.kit_dir_for(kit, kit_cache, out_dir, extra)
    tui = build_tui(pages, params, style, header, plugin_title(out_dir), mpe)
    qlinks = build_qlinks(pages, params, mpe)
    shipped = G.referenced_images(tui, set()) | G.desktop_images(assets_dir)
    if os.path.abspath(kit_dir) != os.path.abspath(out_dir):
        for img in sorted(shipped):
            src = os.path.join(kit_dir, img)
            if os.path.isfile(src):
                shutil.copy2(src, os.path.join(out_dir, img))
    else:
        for f in os.listdir(out_dir):
            if f.endswith(".png") and f not in shipped and os.path.isfile(os.path.join(kit_dir, f)):
                os.remove(os.path.join(out_dir, f))
        if os.path.isfile(os.path.join(out_dir, "kit.json")):
            os.remove(os.path.join(out_dir, "kit.json"))
    tui_path, q_path = os.path.join(out_dir, "TUI.json"), os.path.join(out_dir, "Q-Links.json")
    with open(tui_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(G.dump_json(tui) + "\n")
    with open(q_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(G.dump_json(qlinks) + "\n")
    if not quiet:
        n = sum(1 for pg in pages for c in pg.controls if c.param is not None)
        print("gen_ui: wrote %s and %s (banks layout: %d page%s on %d function key%s, %d controls%s, kit %s)"
              % (tui_path, q_path, len(pages), "" if len(pages) == 1 else "s", pages[-1].key + 1, "" if pages[-1].key == 0 else "s", n,
                 ", MPE page" if mpe else "", kit["theme"]))
    return tui_path, q_path
