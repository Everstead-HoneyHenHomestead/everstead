# Theme update: blue Light and Dark (chosen Dec 3, 2026)

Status: **built Dec 4, 2026, waiting for a test.**
Picked from off-screen renders of Everstead's real Home and Health pages:
- Light: "D, deep blue" for Home, with the **"Health 5"** page background (a darker
  blue-grey behind white cards) on every other page.
- Dark: "Dark 1, a little lighter", in blue instead of green.

## Why

- The old Light theme looked washed out. The main cause was the 55% light veil over the
  picture plus see-through cards, not the green itself.
- The rule for Light pages other than Home: the **page background** must be darker;
  the cards stay white.
- The old Dark theme was a little too dark.

## Scenery numbers (`horizon/scenery.py`)

| Setting | Old | New Light | New Dark |
|---|---|---|---|
| Home veil (`HOME_TINT`) | 0.55 | **0.28** | **0.48** |
| Other pages veil (`PAGE_TINT`) | 0.90 | **0.86** | **0.88** |
| Card solidity (`CARD_OPACITY`) | 0.86 | **0.97** | **0.86** |

Light and Dark now need **their own** values, so these become per-theme settings. The
veil colour is the theme's `background` colour.

## Light colours (`ThemeManager.THEMES["Light"]`)

| Name | Colour |
|---|---|
| `background` | `#b3c3d8` |
| `surface` | `#ffffff` |
| `surfaceHover` | `#eef3f9` |
| `text` | `#0f1a29` |
| `textStrong` | `#14263d` |
| `muted` | `#2f3c4b` (was `#384859`, darkened for contrast) |
| `secondary` | `#2e3c4d` (was `#3d4f65`, darkened for contrast) |
| `accent` | `#1f5793` |
| `accentStrong` | `#143c69` (was `#17467a`, darkened for contrast) |
| `border` | `#c3d2e3` |
| `borderStrong` | `#8099b6` |
| `focus` | `#5687c0` |
| `selection` | `#a6c3e6` |
| `selectionText` | `#0f1a29` |
| `subtle` | `#cddcee` |
| `subtleAlt` | `#cfdbeb` |
| `panel` | `#dde6f1` |
| `panelBorder` | `#c9d7e8` |
| `rowHover` | `#e2ebf6` |
| `rowSelected` | `#cddcef` |
| `divider` | `#cfdae7` |
| `input` | `#e3ebf5` |
| `good` | `#24603b` |
| `warning` | `#7a500c` |
| `danger` | `#a33636` |
| `controlBorder` | `#4b607a` (tick boxes, radio buttons, switches: Dec 14) |
| `controlFill` | `#1f5793` |
| `controlTick` | `#ffffff` |
| `focusRing` | `#143c69` |

`muted` and `secondary` were darkened so the small grey text under page titles stays
readable on the darker page. While building, `muted`, `secondary` and `accentStrong`
were darkened a little more: with the picture on, the 0.86 veil over the darkest part
of the picture made them fall just short of 4.5:1.

## Dark colours (`ThemeManager.THEMES["Dark"]`)

| Name | Colour |
|---|---|
| `background` | `#1c2330` |
| `surface` | `#283245` |
| `surfaceHover` | `#313d53` |
| `text` | `#edf2f8` |
| `textStrong` | `#e2e9f3` |
| `muted` | `#afbbcb` (was `#a5b2c4`, lightened for contrast) |
| `secondary` | `#bcc7d6` |
| `accent` | `#8fb4e0` |
| `accentStrong` | `#a6c5ea` |
| `border` | `#43516a` |
| `borderStrong` | `#5d6e8a` |
| `focus` | `#7aa6dc` |
| `selection` | `#35527a` |
| `selectionText` | `#f2f6fb` |
| `subtle` | `#303c52` |
| `subtleAlt` | `#2c374b` |
| `panel` | `#242e3f` |
| `panelBorder` | `#43516a` |
| `rowHover` | `#313d53` |
| `rowSelected` | `#2f4566` |
| `divider` | `#3f4c63` |
| `input` | `#242e3f` |
| `good` | `#7fca99` (was `#6cc28a`, lightened for contrast) |
| `warning` | `#e3b25e` (was `#e0a84a`, lightened for contrast) |
| `danger` | `#f2a6a6` (was `#f09a9a`, lightened for contrast) |
| `controlBorder` | `#a3b4cc` (tick boxes, radio buttons, switches: Dec 14) |
| `controlFill` | `#8fb4e0` |
| `controlTick` | `#14263d` |
| `focusRing` | `#cfe2f8` |

While building, `muted`, `good`, `warning` and `danger` were lightened a little, same
hue: on a hovered card on Home, over the brightest part of the picture, they fell just
short of 4.5:1.

## Rules for the builder

- `good`, `warning` and `danger` keep their meaning: green = all good, amber = worth a
  look, red = problem. Don't turn them blue.
- Re-run the WCAG AA contrast checks for every text colour on both themes, with the
  picture on and off. Fix failures by adjusting the text colour, never by shrinking text.
- Text that sits directly on the page background (titles, subtitles, "Show details"
  links outside cards) must pass against `background`, not just against white cards.
- Render all pages in both themes and look at each one, as before.
