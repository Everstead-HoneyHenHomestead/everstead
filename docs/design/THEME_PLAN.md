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

0.6.54 (Jan 1, 2027): Light follows Zorin OS 18's own theme (ZorinBlue-Light:
window `#eaf0f6`, cards white, text `#123354`, sidebars `#dae2ea` / `#e2e9f0`, Zorin's
blue), adjusted for readability: captions, links, the accent and control borders are
darker shades, so all text is at least 4.5:1 and controls at least 3:1, with the
picture on and off. `good`, `warning` and `danger` stay as they were. New `chosen` /
`chosenText`: chosen choice buttons (Settings, Home's strong chips), solid blue with
white text, apart from `selection` (selected rows, highlighted text), so tick boxes and
focus rings on a selected row stay visible. Preview: `docs/zorin-colors-preview/`.

| Name | Colour |
|---|---|
| `background` | `#eaf0f6` |
| `surface` | `#ffffff` |
| `surfaceHover` | `#f6f7f8` |
| `text` | `#123354` |
| `textStrong` | `#123354` |
| `muted` | `#3d5873` |
| `secondary` | `#3d5873` |
| `accent` | `#085c86` |
| `accentStrong` | `#064564` |
| `border` | `#dbe0e5` |
| `borderStrong` | `#94a3b2` |
| `focus` | `#085c86` |
| `selection` | `#b9e4fa` |
| `selectionText` | `#123354` |
| `subtle` | `#dae2ea` |
| `subtleAlt` | `#e2e9f0` |
| `panel` | `#dae2ea` |
| `panelBorder` | `#dbe0e5` |
| `rowHover` | `#f6f7f8` |
| `rowSelected` | `#c4e9fb` |
| `divider` | `#edf0f2` |
| `input` | `#eceff1` |
| `good` | `#24603b` |
| `warning` | `#7a500c` |
| `danger` | `#a33636` |
| `controlBorder` | `#3d5873` |
| `controlFill` | `#085c86` |
| `controlTick` | `#ffffff` |
| `focusRing` | `#064564` |
| `chosen` | `#085c86` |
| `chosenText` | `#ffffff` |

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
| `chosen` | `#35527a` |
| `chosenText` | `#f2f6fb` |

0.6.54: `chosen` / `chosenText` are the same as `selection` / `selectionText`, so Dark
looks exactly as before.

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
