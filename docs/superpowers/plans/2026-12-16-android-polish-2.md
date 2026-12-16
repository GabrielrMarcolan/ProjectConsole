# Android Polish 2 ("make it pretty") Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One consistent, cleaner modern look (GM's pick "B") across every phone screen, readable board overlays, and a theme
picker with the PC's 7 palettes applied when LSH is reopened. Test build 0.13.0 (no GitHub release).

**Architecture:** `src/theme.ts` builds its tokens once at startup from the saved palette name (`SecureStore.getItem`, sync), so
every screen's existing `StyleSheet.create` keeps working. Shared look lives in `src/ui/` (kit, header, states, meter, chips,
toast, banner). Screens are swept to use them; game-semantic colours (board, map, research branches) stay fixed.

**Tech Stack:** Expo SDK 58, RN 0.88, TypeScript, expo-router, zustand, jest-expo, expo-secure-store (already a dependency).

**Spec:** `docs/superpowers/specs/2026-12-16-android-polish-2-design.md`

**Versions:** phone **0.13.0**, versionCode one above 0.12.1's; API_LEVEL stays **11**; PC untouched.

## Global Constraints

- Visual only: no game rule on the phone, no API change (API 11), no PC change, wording stays the PC's.
- No new dependency and no native change (no `prebuild --clean`); no bundled font.
- Commits: `add: v0.13.0 <what>` / `fix: v0.13.0 <what>`, commit as the user, NO Co-Authored-By line, no push (controller pushes).
- Tests never touch the live DB (localhost:5432, cloudhost.tail138cf8.ts.net), `%LOCALAPPDATA%\LSHDataBank(-dev)`, ports
  5432/5440/5450/5470 or Credential Manager.
- `npx jest` and `npx tsc --noEmit` pass at the end of every task (run in `android-app/`).
- Game-semantic colours stay fixed literals where they are: `src/battle/format.ts`, `src/battle/gm.ts`, `src/map/format.ts`,
  `src/research/format.ts`, `src/ui/icons.ts`, board/map drawing in `BoardCanvas.tsx` / `MapCanvas.tsx`. All other UI chrome
  colours come from `theme.ts`.
- Old token names keep working (`colors.green` = accent, `colors.amber` = warning, `colors.blue` = info, `colors.panel`,
  `colors.line`, `colors.bg`, `colors.text`, `colors.muted`, `colors.error`) so untouched code still compiles.
- Kit components show all-caps labels in sentence case (`displayLabel`); data (names, titles of things, messages) is never
  re-cased.

## Review Focus

1. **Narrow phone (360 dp) and Android font scale 1.3×:** long character/game names and long button labels wrap or ellipsize;
   headers, rows and pill buttons grow instead of clipping (no fixed heights around text).
2. **Every palette, especially Monochrome (near-white accent) and Amber:** text on the accent fill is readable (page colour on
   accent), muted text readable on cards — pinned by the contrast test in Task 1.
3. **Saved theme missing, unknown, or SecureStore throwing at startup:** Classic Green, app starts — pinned in Task 1.
4. **Meter with max 0 / missing / current > max / negative:** clamps 0..1, no NaN width, no crash — pinned in Task 2.
5. **Text over a bright map/board image:** labels keep a dark translucent backing and stay readable — checked in Task 4 review
   and the README-DEV "what to look at" list.

---

### Task 1: Theme tokens and palettes

**Files:**
- Create: `android-app/src/palettes.ts`
- Modify: `android-app/src/theme.ts`
- Test: `android-app/__tests__/theme.test.ts`

**Interfaces:**
- Produces:
  - `type PaletteName = 'Classic Green' | 'Amber Terminal' | 'Ice Blue' | 'Violet Neon' | 'Cyberpunk' | 'Ruby Phosphor' | 'Monochrome'`
  - `PALETTES: Record<PaletteName, { bg; panel; accent; text; muted; line; button }>` — values copied verbatim from `THEMES` in
    `ProjectConsole/app/qt_app.py` (line ~237); `PALETTE_NAMES: PaletteName[]` in that order.
  - `buildColors(p) ` → colors object with: `bg, card (= panel), cardHigh (= button), line, text, muted, accent, onAccent (= bg),
    warning '#ffd54a', error '#ff6b6b', info '#1687d9', success (= accent), overlay 'rgba(5,8,6,0.78)'` plus the old aliases
    `green (= accent), amber (= warning), blue (= info), panel (= card)`.
  - `THEME_KEY = 'lsh_theme'`; `loadThemeName(): PaletteName` (sync `SecureStore.getItem`, any error/unknown → `'Classic Green'`);
    `saveThemeName(name: PaletteName): void` (sync `SecureStore.setItem`); `currentThemeName: PaletteName` (read once at load).
  - `colors` (built from the saved palette at module load), `font = { mono: 'monospace' }`,
    `spacing = { xs: 4, sm: 8, md: 12, lg: 16, xl: 24, xxl: 32 }`, `radius = { sm: 8, md: 10, lg: 14, pill: 999 }`,
    `type = { title: 24, heading: 18, body: 15, small: 13, caption: 12 }`, `contrast(a: string, b: string): number` (WCAG ratio).

- [ ] **Step 1: Write the failing tests** (`__tests__/theme.test.ts`, mock `expo-secure-store` with `getItem`/`setItem` over a Map)
  - `PALETTES['Classic Green']` equals `{ bg: '#070b09', panel: '#0d1511', accent: '#54f5a1', text: '#d9e7de', muted: '#91a99b', line: '#20372a', button: '#111e17' }`; `PALETTE_NAMES.length === 7`.
  - `buildColors(PALETTES['Monochrome']).onAccent === '#08090a'` and `.green === .accent`.
  - for every palette: `contrast(accent, onAccent) >= 4.5`, `contrast(text, card) >= 7`, `contrast(muted, card) >= 4.5`.
  - `loadThemeName()` → `'Classic Green'` when nothing stored, when `'Nope'` stored, and when `getItem` throws; returns `'Ice Blue'` after `saveThemeName('Ice Blue')`.
- [ ] **Step 2: Run `npx jest __tests__/theme.test.ts`** — FAIL (module not found).
- [ ] **Step 3: Implement** `palettes.ts` and the new `theme.ts` per Interfaces. If a palette fails a contrast line, adjust only
  the phone's derived token (e.g. a lighter `muted` for that palette) and note it in a comment — never change the PC values table.
- [ ] **Step 4: Run `npx jest` and `npx tsc --noEmit`** — all PASS (old aliases keep every screen compiling).
- [ ] **Step 5: Commit** `add: v0.13.0 theme tokens and palettes`.

---

### Task 2: Shared components (look B)

**Files:**
- Modify: `android-app/src/ui/kit.tsx`, `ScreenHeader.tsx`, `Toast.tsx`, `Banner.tsx`, `Stepper.tsx`, `MessageBubble.tsx`,
  `ComingInStage.tsx`, `android-app/src/app/(tabs)/_layout.tsx` (tab bar only)
- Create: `android-app/src/ui/look.ts` (pure helpers), `android-app/src/ui/Meter.tsx`, `android-app/src/ui/States.tsx`,
  `android-app/src/ui/Chip.tsx`
- Test: `android-app/__tests__/look.test.ts`

**Interfaces:**
- Consumes: Task 1 `colors`, `spacing`, `radius`, `type`, `font`.
- Produces (later tasks use exactly these):
  - `look.ts`: `displayLabel(s: string): string` — all-caps input (letters all uppercase) → sentence case keeping the acronyms
    `GM, HP, LSH, PC, BP, ID, QR, SAN, XP, AP, DM, OK, URL, PIN, API, NPC, D&D`; mixed-case input returned unchanged.
    `meterFraction(current: unknown, max: unknown): number` — numbers only, clamps to 0..1, max ≤ 0 / NaN / non-number → 0.
    `meterColor(f: number): string` — accent ≥ 0.5, warning ≥ 0.25, else error.
  - `kit.tsx` (keep existing exports and props, restyle): `Screen`, `Title`, `Body`, `Muted`, `Row`, `Field` (focus border
    accent), `Button` (pill; `kind: 'primary' | 'secondary' | 'danger' | 'plain'`, default `'primary'`, label via
    `displayLabel`, `minHeight: 48`, optional `small?: boolean`); new `Card({ children, style? })`,
    `SectionLabel({ children })`, `ListRow({ title, subtitle?, right?, onPress?, chevron? })` (min height 48, rows in a Card
    separated by hairlines via `ListRow` `first?` / `last?` or a `List` wrapper — implementer's choice, one way only).
  - `ScreenHeader({ title, onBack?, subtitle?, right? })` — "‹ Back" line, big title (`type.title`) under it.
  - `Meter({ label, current, max, color? })` — label, "current / max" text, bar from `meterFraction`.
  - `States.tsx`: `LoadingState({ text? })` (ActivityIndicator in accent), `EmptyState({ title, body?, action? })`,
    `ErrorState({ message, onRetry? })`; `action = { label, onPress }`.
  - `Chip({ label, color?, selected?, onPress? })` — rounded pill, tinted border/text.
  - Toast/Banner: rounded card (`radius.lg`) with a 4 px coloured left edge (error red, notice accent, banner info blue);
    behaviour, timers and texts unchanged.

- [ ] **Step 1: Write the failing tests** (`__tests__/look.test.ts`)
  - `displayLabel('SIGN OUT') === 'Sign out'`, `displayLabel('OPEN GM AREA') === 'Open GM area'`, `displayLabel('ROLL HP') === 'Roll HP'`,
    `displayLabel('Kael Voss') === 'Kael Voss'`, `displayLabel('') === ''`, `displayLabel('BACK') === 'Back'`, `displayLabel('123') === '123'`.
  - `meterFraction(32, 40) === 0.8`, `(50, 40) === 1`, `(-3, 40) === 0`, `(5, 0) === 0`, `(5, undefined) === 0`, `('5', 10) === 0`, `(NaN, 10) === 0`.
  - `meterColor(0.8) === colors.accent`, `meterColor(0.3) === colors.warning`, `meterColor(0.1) === colors.error`.
- [ ] **Step 2: Run `npx jest __tests__/look.test.ts`** — FAIL.
- [ ] **Step 3: Implement** `look.ts`, then the components per Interfaces; tab bar: `backgroundColor: colors.card`, no top border
  line (`borderTopWidth: 0`, `elevation: 0`), accent active tint, muted inactive.
- [ ] **Step 4: Run `npx jest` and `npx tsc --noEmit`** — all PASS (existing toast/banner/feedback tests unchanged).
- [ ] **Step 5: Commit** `add: v0.13.0 shared look components`.

---

### Task 3: Player screens sweep

**Files (modify):** `android-app/src/app/index.tsx`, `join.tsx`, `login.tsx`, `notifications.tsx`, `research.tsx`,
`squads.tsx`, `storage.tsx`, `arsenal.tsx`, `audit.tsx`, `src/app/(tabs)/*.tsx` (ficha, mapa, batalha, chat, mais),
`src/app/ficha/**`, `src/app/chat/**`, `src/app/documents/**`, `src/battle/Panels.tsx`, `src/map/OperationPanel.tsx`,
`src/map/PlotPanel.tsx`, other non-GM components they render.
- Test: `android-app/__tests__/lookSweep.test.ts`

**Interfaces:**
- Consumes: Task 2 components and helpers exactly as named there.

- [ ] **Step 1: Write the failing guard test** (`__tests__/lookSweep.test.ts`, reads files with `fs`): no file under `src/app/`
  (excluding `src/app/gm/**`, which Task 4 does) contains a `#rrggbb` / `#rgb` literal; no file under `src/app/` defines its own
  back button (`label="BACK"`) instead of `ScreenHeader`.
- [ ] **Step 2: Run it** — FAIL (lists offending files).
- [ ] **Step 3: Sweep each screen:** `ScreenHeader` on every pushed screen; lists → `Card` + `ListRow`; sections → `SectionLabel`;
  loading/empty/error text → `LoadingState` / `EmptyState` / `ErrorState`; `Meter` on the ficha and the battle "me" box wherever
  both current and max are already shown (no new numbers); condition/status tags → `Chip`; chrome hex → theme tokens (the
  condition chip orange `#ffb36b` becomes `colors.warning` only if it is UI chrome, otherwise a named constant in the owning
  `format.ts`); fix cramped layouts (consistent `spacing.lg` page padding, `gap` instead of ad-hoc margins). Keep every handler,
  prop, text and test ID as is.
- [ ] **Step 4: Run `npx jest` and `npx tsc --noEmit`** — all PASS.
- [ ] **Step 5: Commit** `add: v0.13.0 player screens look`.

---

### Task 4: GM screens, board overlays, theme picker

**Files (modify):** `android-app/src/app/gm/**`, `src/battle/GmBattleShell.tsx`, `GmPanels.tsx`, `SessionEditor.tsx`,
`AttackShapeForm.tsx`, `src/map/GmMapScreen.tsx`, `GmPlotSheet.tsx`, `src/battle/BoardCanvas.tsx`, `src/map/MapCanvas.tsx`
(overlay text only), `src/app/(tabs)/mais.tsx` (Theme section)
- Test: extend `android-app/__tests__/lookSweep.test.ts`; extend `__tests__/theme.test.ts`

**Interfaces:**
- Consumes: Task 1 `PALETTES`, `PALETTE_NAMES`, `currentThemeName`, `saveThemeName`; Task 2 components.

- [ ] **Step 1: Write the failing tests**
  - `lookSweep.test.ts`: drop the `src/app/gm/**` exclusion.
  - `theme.test.ts`: `themePickerNote(current, picked)` returns `''` when equal and `'Close and reopen LSH to apply.'` otherwise
    (export it from `theme.ts`).
- [ ] **Step 2: Run them** — FAIL.
- [ ] **Step 3: Implement**
  - GM screens: same sweep rules as Task 3.
  - Board overlays: every text drawn over the board/map image (token names, HP/turn labels, cell coordinates, plot labels) gets a
    rounded `colors.overlay` backing and ≥ 12 sp text; board/team/terrain colours unchanged.
  - Mais "Theme" section: `SectionLabel` "Theme", a row of 7 round swatches (accent on bg, selected ringed), the palette name
    under the selected one, `themePickerNote` shown after a pick; `saveThemeName` on press.
- [ ] **Step 4: Run `npx jest` and `npx tsc --noEmit`** — all PASS.
- [ ] **Step 5: Commit** `add: v0.13.0 GM screens, board overlays, theme picker`.

---

### Task 5 (controller): final review and test build

- [ ] Opus final review of the whole change against the spec and Review Focus; one fix wave if needed.
- [ ] `package.json`/`app.json` version 0.13.0 + versionCode +1; mirror to `C:\nb\lsh-android`, patch `android/app/build.gradle`,
  `assembleRelease` (arm64-v8a) in the background; verify the debug cert SHA-256 `fac61745…033b9c`.
- [ ] `teste/LSH-Android-0.13.0.apk` (`git rm` the old one); QR (segno) in `dist/`; README, README-DEV (polish 2 checklist with
  "what to look at"), STATUS; rulings appended to `android-rulings.md`; push both repos. No GitHub release.
