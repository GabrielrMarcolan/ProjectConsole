# Android polish 2 — "make it pretty" (design)

Date: 2026-12-16. App: `android-app` 0.12.1 → test build 0.13.0. API stays 11.

## Intent

The phone app works but looks like a functional prototype: every screen sets its own sizes, ~20 colours are typed in by hand,
headers, lists and states differ from screen to screen, and text on the map/battle board can be hard to read. The GM wants it to
look finished and pleasant on a phone, and wants players to pick the same colour themes the PC offers.

## Decisions (GM, 2026-12-16)

- Look: **B, cleaner modern phone look** (chosen from three mockups: A PC terminal phone-clean, B cleaner modern, C full CRT).
- Theme picker: **yes, after the look is defined** — the PC's 7 palettes, **applied when LSH is reopened**.
- No screen singled out: all get the same attention.

## Approaches considered

- Look: A (PC terminal look, mono, bordered panels) — closest to the PC; B (modern: big sans titles, rounded cards, pill buttons,
  meter bars) — friendliest on a phone; C (A + scanlines/fringe) — nostalgic but less readable and costs battery. **B picked.**
- Picker: apply-on-reopen (theme read once at startup; screens keep their `StyleSheet.create`) vs instant switching (every
  screen moves to a theme hook). **Apply-on-reopen picked**: small change, no per-screen rewrite.

## The look (B)

- Type: system sans everywhere (no bundled font). Monospace only for fixed-width readouts (roll results, logs, codes).
  Screen title 22–24 semibold; section label small muted; body 15. Labels shown as written (no forced UPPERCASE); the words stay
  the PC's.
- Screen header: one shared header — "‹ Back" on top, big title under it, optional subtitle and right-side action.
- Cards: surface lighter than the page, radius ~14, no heavy border; padding 12–16. Lists are rows inside a card with hairline
  separators, min 48 dp touch height, optional chevron/badge.
- Buttons: pill shape. Primary = accent fill with page-colour text; secondary = card fill; danger = error-tinted; plain = text.
  Pressed feedback, disabled dimmed.
- Inputs: card fill, radius ~10, accent border when focused.
- Meters: a bar for any current/max pair a screen already shows (HP, sanity, etc.) — display only, the numbers come from the PC.
- Toast and in-app banner: rounded card with a coloured edge/dot (green result, red refusal, blue notice).
- Shared empty / loading / error states: title + one line + optional retry button; loading uses a spinner in the accent colour.
- Tab bar: card colour, no top line, accent when active.
- Map/battle overlays: any text drawn over the board gets a rounded translucent dark backing and ≥12 sp text; chips for
  conditions/status.

## Themes

- Tokens built from a palette of the PC's 7 themes (`THEMES` in `ProjectConsole/app/qt_app.py`: bg, panel, accent, text, muted,
  line, button) plus fixed role colours (warning amber, error red, info blue) and fixed board colours (teams, conditions) that
  must not change with the theme.
- `theme.ts` reads the saved theme name synchronously at startup (`SecureStore.getItem`); default Classic Green.
- Mais gets a "Theme" section: 7 swatches; picking saves and shows "Close and reopen LSH to apply."
- Every palette must stay readable: text on the accent fill uses the page colour; check contrast for all 7.

## Goals / non-goals / anti-goals

- Goals: one consistent look across every screen, the shared components above, readable overlays, the picker.
- Non-goals: no game rule on the phone, no API change (API 11), no new native dependency (no `prebuild --clean`), no new
  animations beyond press feedback, no PC custom themes, no wording changes.
- Anti-goals: anything less readable than today; a screen that breaks or loses information in any palette; a toast/banner that
  hides controls longer than today.

## Left to the builder

Exact sizes and spacing, which screens need layout fixes, where meters apply (only where both numbers are already shown),
and the token names.
