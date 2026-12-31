# The banks layout: one standard page for every plugin

Every plugin page has the same layout, from the same rules. The controls are in the middle of the page and the art
sits beside them. Pages hold rows of four controls, one row for each set of four hardware knobs. The tabs are the
same in every plugin and sit inside the page.

![The template](ui-banks/template.png)

`ui.json` with `"layout": "banks"` produces it (`tools/gen_banks.py`, called by `tools/gen_ui.py` during every build).
Start a project with it using `python tools/new_plugin.py "Name" --vendor "..." --layout banks`.

| | |
| --- | --- |
| [template.svg](ui-banks/template.svg) | Every zone measured, one layer each. Opens in Figma, Illustrator and Inkscape. Made by `tools/banks_template.py`. |
| [template.png](ui-banks/template.png) | The same, flattened. |
| [example-osc.png](ui-banks/example-osc.png), [example-fx.png](ui-banks/example-fx.png) | Two Cuttlefish pages in the layout, as `tools/preview_ui.py` draws them. |

## 1. The rules

1. **Controls come in banks of four, in rows.** A bank is one related set: an oscillator, a filter, an envelope, a
   delay. It is one Q-Link bank: on an MPC with 4 Q-Links the bank buttons step through the rows, and on one with 16
   the rows are the top three rows of knobs. If a set has fewer than four controls, leave the extra slots empty
   (`"empty"`). Don't fill them with unrelated controls.
2. **A page has at most three banks** (12 controls), and it is one task. Put more on another page.
3. **A function key holds at most 8 pages**, because the MPC allows 8 sub-pages per key. All pages are on the first key
   unless the plugin needs more, or is a synth: its MODS, MATRIX and FX pages always have `"key": 2` (`modfx.md`). Each
   key's pages have their own tabs, and the player changes group with the function keys. Keep pages that belong together on one key.
   The MPE page of an MPE instrument is one more sub-page, opened by the MPE button, on the first key with room. If
   every key is full it gets the next key to itself, and the header has no MPE button.
4. **Every parameter is on a page.** There is no "all controls" fallback in the MPC, grovr or any other host. A
   parameter that users should never touch is listed in `"internal"`: it is still saved and automatable, and it
   is never shown. A parameter on no page that is not in `"internal"` stops the build.
5. **Each kind of job gets one widget:**
   - `knob` for anything you dial in.
   - `switch` (segment buttons) for 2–4 short choices. Each label fits a segment: at most 10 characters for 2
     choices, 6 for 3, 4 for 4.
   - `menu` for anything longer.
   - `hold` for an on/off parameter that is on only while a finger is on it: a dub throw, a momentary brake. Turning
     its Q-Link latches it. Declare the parameter `saved = false`, so a project never loads with it held. The layout
     never picks this one for you.
   - `tap` for an on/off parameter where every change does something, whichever way it goes: add a layer, reseed a
     pattern. Each tap flips it, and so does turning its Q-Link past halfway. The layout never picks this one either.

   Leave `"widget"` out and the layout picks one by these rules. A number whose `formatValue()` text makes it read like a
   list ("3 frames") gets a knob: the plugin publishes no list for a menu. For a real list, declare a `choiceParam()`. Faders, generic sliders and text slots are not part
   of the layout.
6. **Art never takes control space.** It goes in the side panel (240 × 544) or in the page background, which sits
   behind translucent bank panels. The side panel holds no controls, because the MPC's Q-Link sidebar slides over
   it.
7. **Tabs are part of the page.** The header shows up to 6 tabs. With 7 or 8 it shows 5 around the current page
   and arrows to step through the rest. The active tab runs down into the page below it.

## 2. ui.json

```json
{
  "layout": "banks",
  "kit": { "theme": "cyan", "accent": "ff40e0d0" },
  "header": { "title": "Cuttlefish" },
  "background": "bg.png",
  "side": "side.png",
  "internal": ["Phase"],
  "pages": [
    { "name": "OSC", "banks": [
      { "name": "Oscillator 1", "controls": ["Table 1", "Morph 1", "Warp Mode 1", "Warp 1"] },
      { "name": "Oscillator 2", "controls": ["Table 2", "Morph 2", "Warp Mode 2", "Warp 2"] },
      { "name": "Tune", "controls": ["Oct 1", "Semi 1", { "param": "Fine 1", "polarity": "bipolar" }, "empty"] }
    ]},
    { "name": "FX", "side": "side_fx.png", "banks": [ ... ] }
  ]
}
```

| Key | Meaning |
| --- | --- |
| `layout` | `"banks"`. |
| `kit`, `style` | As in `ui-guide.md`: the colour theme and accent, and the text colours. |
| `header` | `{"title": "..."}` (the default is the plugin's name) or `{"image": "wordmark.png"}` (at most 252 × 56, from `assets/`). |
| `background` | A 1280 × 628 picture from `assets/` behind every page. Keep it dark or blurred, because controls sit over it. |
| `side` | A 240 × 544 picture from `assets/` for the side panel of every page. |
| `internal` | Parameters deliberately left off every page. |
| `pages[].name` | The tab label, at most 8 characters. |
| `pages[].key` | The function key the page is on, 1 (the default) to 4. Pages stay in order: the first ones on key 1, then a group on key 2. |
| `pages[].banks[]` | 1–3 banks: `{"name": "...", "controls": [...]}`, with 1–4 controls each. |
| `pages[].background`, `pages[].side`, `pages[].art` | Per-page overrides of the background and side panel, and pictures (`ui-guide.md`, "Pictures on a page"). |
| controls | A parameter name, `"empty"`, or `{"param": "...", "widget": "knob" \| "switch" \| "menu" \| "hold" \| "tap", "polarity": ..., "visibleWhen": ...}`. Add `"liveText": true` to a stepped parameter whose value names depend on another one (a Mode that means something else for each engine): it becomes a knob that shows the plugin's own text, instead of a menu with a fixed list. |
| `mpe` | `false` leaves out the MPE page of an MPE instrument. Otherwise the MPE button sits at the right of the header (with 8 pages on every key, the MPE page has a function key of its own instead). |

## 3. For the designer

The layout is fixed: the generator places everything. What you design is a set of pictures, and each must be made at
**exactly** the size listed, because the MPC never scales an image. Put them in the plugin's `assets/` folder. A
picture there replaces the generated one with the same name.

| File | Size | What it is |
| --- | --- | --- |
| `bg.png` (any name, set in `"background"`) | 1280 × 628 | The page backdrop. Dark, low detail, nothing important under the banks (x 16–1008, y 76–620). |
| `side.png` (any name, set in `"side"`) | 240 × 544 | The plugin's art: the creature, the machine, a display. One for all pages or one per page. |
| wordmark (set in `"header": {"image"}`) | at most 252 × 56 | The plugin's name as a logo, on the left of the header. |
| `bank_header.png` | 1280 × 64 | The header band, with its bottom edge line. |
| `bank_tab_on.png` | 108 × 64 | The current page's tab. Its bottom 16 px overlap the header's bottom edge, so it joins the page. |
| `bank_tab_off.png` | 108 × 48 | The other tabs. |
| `bank_arrow_left.png`, `bank_arrow_right.png`, `..._off.png` | 48 × 48 | The tab strip's arrows (7–8 pages), and their disabled look. |
| `bank_panel.png` | 992 × 176 | A bank: a translucent panel with a 30 px name strip at the top. The bank's name is drawn over the strip in the accent colour. |
| `knob_uni.png`, `knob_bi.png` | 90 × 90, 127 frames stacked vertically | The knob as a film strip, frame 0 at the minimum. `_bi` fills from the centre. |
| `bank_seg2_on/off.png`, `bank_seg3_...`, `bank_seg4_...` | 105, 68, 49 × 56 | Switch segments for 2, 3 and 4 choices. The labels are drawn over them. |
| `bank_hold_on.png`, `bank_hold_off.png` | 216 × 80 | The hold button, pressed and at rest. The word HOLD is drawn over it. |
| `bank_tap.png` | 216 × 80 | The tap button (one picture: neither value means "on"). The word TAP is drawn over it. |
| `bank_menu.png` | 216 × 84 | The menu box, with its chevron. The name and value are drawn over it. |

The text uses Titillium Web, in the kit's text and muted colours: names 24 px bold, values 32 px, tabs and bank names
24 px bold. Keep at least 4.5:1 contrast with whatever is behind the text.

To check a design, run a build, then `python tools/preview_ui.py plugins/<Name>`. That draws every page with the real
pictures and fonts.

## 4. What still needs checking on an MPC

- **The tab buttons.** They switch sub-pages through the MPC's `CurrentSubTab` handle. The MPE button already
  switches pages this way, but between 2 sub-pages rather than 8. A test plugin with 7 pages and the MPE page is
  the check.
- **The function key.** The pages are sub-pages of the first function key, or of the first two. The MPC labels that key with the current
  page's name, and pressing it steps to the next page.
- **The MPC desktop software and FL Studio.** Without a desktop layout they show the touch pages side by side. A
  desktop layout made from the same banks is the next step.
