# Everstead icon and system tray (approved Dec 6, 2026; built Dec 8–9)

## Icon
- Design: a honey-gold sun rising over a white horizon line, on Everstead's blue.
- Files in `assets/icons/`:
  - `everstead.svg` and `everstead-{16,22,24,32,48,64,128,256,512}.png`: the full-colour app
    icon (window, taskbar, app menu, .desktop file, About).
  - `everstead-symbolic.svg` (+ PNGs): one-colour tray icon, for dark or light top bars
    (recolour the grey to the panel's text colour where the desktop supports symbolic
    icons).

## Tray behaviour (decisions)
1. Closing the window keeps Everstead running in the tray. The first time, a note
   **inside Everstead's window** says "Everstead will keep running near the clock.
   Right-click its icon to quit." with an OK button, and the window hides only after it
   is closed (Dec 9: a desktop notification alone was missed on a test PC; it can
   also be hidden by Do Not Disturb). It counts as seen once closed, and isn't shown
   again. Quit is in the tray menu (and in Settings).
2. Start at login: **off** by default; a switch in Settings (writes/removes an autostart
   `.desktop` file in `~/.config/autostart`).
3. Attention dot: when Health has anything marked "Needs attention", the tray icon shows
   a small dot; "Check my PC" in the menu opens Health (and so does a left-click on
   desktops that pass it on). The dot clears when nothing needs
   attention.

## Tray menu
Open Everstead · Check my PC (Health) · Explain an error · Quit Everstead.
"Open Everstead" is always first.

**Left-click depends on the desktop.** On Zorin OS (its AppIndicator top bar, and
Ubuntu's), a left-click opens the same menu as a right-click, so "Open Everstead" is one
more click (decided acceptable, Dec 9). Desktops that pass the click on to the
app (for example KDE, Cinnamon's own applet) open Everstead directly, or Health when the
dot is showing. Don't promise left-click behaviour in help text or reports.

## Notes
- Qt's QSystemTrayIcon uses StatusNotifierItem on Linux; Zorin's top bar supports it
  (AppIndicator support built in). If no tray is available (some desktops), Everstead
  says so once and closing the window quits as before.
- While in the tray, Everstead keeps its background work light: Health re-checks on its
  normal schedule, nothing new is started, and nothing is sent anywhere.
- Tray/autostart specifics differ by desktop: keep them in `horizon/system/`.
