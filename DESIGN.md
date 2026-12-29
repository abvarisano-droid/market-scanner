# Market Scanner Design System

Author: Ashton Capes-Varisano

Source of truth: [tokens.css](site/tokens.css), [style.css](site/style.css), [terminal.css](site/terminal.css), and [arb.css](site/arb.css). Every token in this document matches the checked-in CSS variables and rules verbatim. Do not invent parallel color variables, type scales, radii, or shadows.

## 1. Overview & Operation

Market Scanner operates in **dashboard mode**: calm, dense, and tabular.

- **Single accent rule**: Cyan (`--select`) has exactly one job: selection, keyboard focus, and the primary action button.
- **Neutral hierarchy**: Grays (`--bg`, `--surface`, `--surface-2`, `--text`, `--muted`, `--faint`) carry all layout structure, surfaces, and typographic hierarchy.
- **Semantic direction**: Green (`--pos`) and orange (`--neg`) indicate market direction and hit/miss state only, always paired with a sign, arrow, or text label so color is never the sole carrier of meaning.
- **Stale state**: Amber (`--warn`) is reserved strictly for stale data indicators and is always paired with words (for example, in `.asofbadge.stale` and `.stale-note`).
- **Scope**: These rules govern the main scanner SPA ([style.css](site/style.css)), the range terminal on Today and the Market view ([terminal.css](site/terminal.css)), and the merger arbitrage desk ([arb.css](site/arb.css)).

## 2. Visual Theme & Atmosphere

The visual tone is a quiet, dark quantitative desk. There is no glassmorphism, no neon glow, no drop-shadow elevation stack, and no decorative looping motion. The one exception is the range terminal on Today (section 7).

- **Flat layered elevation**: Depth is achieved through stepped dark surfaces (`--bg` -> `--surface` -> `--surface-2`) and crisp `1px` hairline borders (`--line`, `--line-strong`).
- **Sharp containment**: Cards, tables, strips, chart boxes, and replay stages use `var(--r-panel)` (`12px`). Controls, inputs, tabs, chips, and buttons use `var(--r-control)` (`8px`). Internal data bars and small tags use `4px`, `2px`, or `1px` only where tightly constrained inside data visualizations.
- **High information density without clutter**: Tables, KPI strips, and ticker grids present aligned monospace numerals inside generous outer panel padding (`16px` to `24px`) separated by `1px` horizontal rules.

## 3. Color Palette & Roles

All sheets read from `:root` in [tokens.css](site/tokens.css). No other stylesheet defines a brand or semantic color.

### Core Surfaces & Lines

| Token | Value | Role |
| --- | --- | --- |
| `--bg` | `#0b0d0e` | Page background, canvas/chart wells, search input fill, replay backdrop, primary button text on `--select` |
| `--surface` | `#111416` | Primary panel, card, table wrapper, sticky table ticker column, mobile bottom nav bar, merger arb side panel |
| `--surface-2` | `#171a1d` | Active nav/tab surface, hover state on pick rows, banner fill, tooltip surface, skeleton blocks, skip link |
| `--line` | `rgba(255,255,255,.08)` | Default `1px` hairline border for panels, table rows, sidebar rail divider, and internal rules |
| `--line-strong` | `rgba(255,255,255,.16)` | Interactive borders (inputs, ghost buttons, `.morelist`, tooltips, dashed empty states, banners) |

### Ink & Text Hierarchy

| Token | Value | Role |
| --- | --- | --- |
| `--text` | `#e6e9eb` | Primary headings, active nav labels, numeric values, chart primary line (`.cline`, `.mk-line.s1`), live tags |
| `--muted` | `#9ba2a8` | Secondary labels, table headers, notes, disclaimers, inactive nav links, metadata, captions |
| `--faint` | `#80878d` | Input placeholders, tertiary chart series (`.mk-line.s3`) |

### Accent & Semantic Colors

| Token | Value | Role |
| --- | --- | --- |
| `--select` | `#34e0d6` | Selection indicator (2px left rail bar on active nav/arb row), `:focus-visible` outline, primary `.btn` fill |
| `--pos` | `#5fd08a` | Positive direction, bullish chips/bars/headings, live status dot, hit rings in replay (always paired with sign/word) |
| `--neg` | `#ff7a45` | Negative direction, bearish chips/bars/headings, miss rings, risk-off regime heading (always paired with sign/word) |
| `--warn` | `#e8b34b` | Stale data badge and stale-note left border/emphasis only (always paired with words) |

### Selection & Chart-Only Neutrals

Used strictly inside text selection, SVG price/market charts, and high-contrast overrides:

| Value | Where Used | Purpose |
| --- | --- | --- |
| `rgba(52,224,214,.3)` | `::selection` | Text selection highlight (with `#fff` ink) |
| `#7d858b` | `.ct`, `.cref` | Chart tick labels and dashed reference line |
| `#14181b` | `.cg` | Subtle vertical/minor chart gridlines |
| `#1d2226` | `.cy`, `.cpan`, `.mk-grid` | Major chart gridlines and indicator panel border |
| `#2a3036` | `.cdiv`, `.mk-mid` | Dashed divider / midpoint reference lines |
| `#c9ced2` | `.cma1` | Primary moving average overlay stroke |
| `#8a9197` | `.cma2`, `.cbb`, `.cbbf`, `.crsib`, `.cmsig` | Secondary moving average, Bollinger band, RSI band, MACD signal |
| `#c9d3da` | `.tbtrack i` | Non-negative track-record horizontal bar fill |

### High-Contrast Mode Overrides (`prefers-contrast: more`)

| Token / Selector | Override | Purpose |
| --- | --- | --- |
| `--muted` | `#b8bec3` | Stronger secondary text legibility |
| `--line` | `rgba(255,255,255,.4)` | Higher-visibility hairline borders |
| `.why, .mx ul, .disc` | `#c6ccd0` | Elevated prose contrast for explanations and disclaimers |

## 4. Typography Rules

Typography uses native system stacks for zero webfont layout shift and instant rendering.

### Font Families

- **Sans (`--sans`)**: `ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif`
  Used for prose, headings, navigation, labels, chips, buttons, and table headers.
- **Mono (`--mono`)**: `ui-monospace,SFMono-Regular,Menlo,Consolas,"Liberation Mono",monospace`
  Used for tickers, ranks, scores, prices, percentages, KPIs, SVG chart axes, as-of timestamps, search inputs, and replay/terminal readouts.

### Type Scale & Weights

Enforced scale (documented in [style.css](site/style.css) and guarded by `tests/test_css_scale.py`):

- **Allowed sizes**: `12px`, `14px`, `16px`, `18px`, `20px`, `24px`, `30px`, `36px`, `48px`
- **Allowed weights**: `400` (regular) and `500` (medium). `b`, `strong`, `th`, headings, KPIs, and tickers use `500`. Never use `600`, `700`, or `800`.
- **Tabular numerals**: `body` and `.lg-num` set `font-variant-numeric: tabular-nums` so columns of figures never jitter horizontally when values change.

| Role | Size | Weight | Family | Line Height |
| --- | --- | --- | --- | --- |
| Market regime `h1` (desktop) | `48px` | `500` | `--sans` | `1` |
| Page `h1` (desktop) / `.hz .big` | `36px` | `500` | `--sans` / `--mono` | `1.15` / `1` |
| Page `h1` (mobile) / `.stat .v` / `.lg-num` / `.mk-tile b` | `30px` | `500` | `--sans` / `--mono` | `1.15` / `1` |
| Section `h2` (desktop) / `.stage .n` / `.cs b` / `.rgn` | `24px` | `500` | `--sans` / `--mono` | `1.2` / `1.1` |
| Section `h2` (mobile) / `.listhead h3` / `.lcard b` | `20px` | `500` | `--sans` | `1.2` |
| Brand wordmark / `.answerline` | `18px` | `500` / `400` | `--sans` | `1.5` |
| Card `h3` / `.lone` / search & filter inputs | `16px` | `500` / `400` | `--sans` / `--mono` | `1.3` / `1.5` |
| Body copy, nav links, table cells, buttons, disclaimers | `14px` | `400` / `500` | `--sans` / `--mono` | `1.5` / `1.2` |
| Labels, table headers, chips, tabs, timestamps, captions | `12px` | `400` / `500` | `--sans` / `--mono` | `1.4` |

### Line Measure & Wrapping

- Explanatory prose (`.lede`, `.disc`, `.how`, `.mx ul`, `.answerline`) caps at `60ch` to `70ch`.
- Chart captions (`.ccap`, `.mk-cap`) cap at `80ch` to `90ch`.
- Long reasons and notes apply `overflow-wrap: anywhere`.
- Do not use italic styling inside headings (`h1 em, h2 em { font-style: normal; color: inherit }`).

## 5. Component Stylings

### Navigation Shell

- **Desktop (`>= 900px`)**: Sticky left sidebar rail (`--rail: 216px`, narrowing to `200px` at `900px` to `1365px`), `border-right: 1px solid var(--line)`, links at `min-height: 48px`. Active link uses `--text` ink, `--surface-2` background, and `box-shadow: inset 2px 0 0 var(--select)`.
- **Mobile (`< 900px`)**: Fixed 5-column bottom tab bar on `--surface` with `border-top: 1px solid var(--line)` and `env(safe-area-inset-bottom)` padding. Links are `min-height: 56px`, stacked icon + `12px` label. Active tab swaps the indicator to `box-shadow: inset 0 2px 0 var(--select)`.

### Tables & Data Lists

- **Containers**: Wrapped in `.tw` inside `.twrap` with `background: var(--surface)`, `border: 1px solid var(--line)`, `border-radius: var(--r-panel)`, and `overflow-x: auto`.
- **Scroll affordance**: When horizontally scrollable, `.twrap.more` reveals `.swipe` helper copy and a `48px` right-edge fade mask (`linear-gradient(90deg, transparent, var(--surface) 85%)`).
- **Headers & rows**: `th` is `12px` `--muted` (`font-weight: 500`), `td` is `14px` with `height: 40px` (`48px` in `.arb`, `36px` in `#lttable`), `padding: 8px 12px`, `border-bottom: 1px solid var(--line)`. Last row removes its bottom border.
- **Sticky ticker column**: `td.stk` sticks to `left: 0` on `--surface` with `min-width: 150px` so identity stays anchored during horizontal scroll.
- **Numeric alignment**: Numeric cells use `td.num` with `--mono` font and `tabular-nums`. Right-align numeric columns in `.mk-table` and `.arb` (`td.r`, `th.r`).
- **Two-column picks (`.cols`)**: Bull and bear lists sit side by side above `760px` (`gap: 32px`). Each row shows rank, mono ticker, truncated company name, direction chip, horizontal score track (`4px` height), thesis, and bulleted reasons.
- **Merger arb table (`.arb`)**: Reserves `min-height: 624px` before data arrives (12 rows) for zero CLS. Sortable column headers are buttons with `min-height: 44px` and explicit `aria-sort` arrows.

### Filters, Tabs, Toggles & Inputs

- **Segmented tabs (`.tabs`)**: Inline flex bar with `4px` padding, `1px solid var(--line)`, and `var(--r-control)` radius. Selected tab (`[aria-selected=true]`) uses `--text`, `--surface-2`, and `box-shadow: inset 0 -2px 0 var(--text)`.
- **Filter toggles (`.tg`)**: Pill-free rounded controls (`var(--r-control)`), `min-height: 32px` on desktop and `44px` on mobile (`< 760px`). Unselected shows an outlined dot; `[aria-pressed=true]` fills the dot and highlights the border in `--text` on `--surface-2`.
- **Search & lookup inputs**: `background: var(--bg)`, `border: 1px solid var(--line-strong)`, `font: 16px var(--mono)` (or `--sans` inside `.lt`) to prevent iOS zoom on focus, `min-height: 44px`, placeholder in `--faint`.
- **Tooltips (`.info` + `.tip`)**: Circular `24px` help icon with an expanded `-12px` invisible hit target (`::after`), revealing a `--surface-2` popover on hover or keyboard focus.

### Buttons & Focus States

- **Primary (`.btn`)**: `background: var(--select)`, `color: #0b0d0e`, `border: 1px solid var(--select)`, `font: 500 14px/1.2 var(--sans)`, `border-radius: var(--r-control)`, `min-height: 40px` desktop (`44px` mobile).
- **Secondary / Ghost (`.btn.ghost`, `.more-btn`, `.sugg button`)**: Transparent background, `--text` ink, `1px solid var(--line-strong)` border, `--surface-2` on hover. `.more-btn` is always `min-height: 44px`.
- **Focus indicator**: Global `:where(a,button,input,select,textarea,summary,[tabindex]):focus-visible` uses `outline: 2px solid var(--select); outline-offset: 2px`. Scrollable containers (`.tw`, `.ixs`) and panels (`.arb-panel`) receive the same visible focus ring.

### 5 Data States

Every data view accounts for all five operational states without layout shifts:

1. **Loading**: Fixed-height skeleton blocks (`.skel`, `.skel-title`, `.skel-line`, `.skel-row`, `.kxskel`) using static `--surface-2` fills (no shimmering loops). Charts reserve height/aspect-ratio (`300px` mobile / `380px` desktop for canvas; `min-height: 624px` for `.arb`).
2. **Loaded / Fresh**: Neutral surface panels with `asofbadge` timestamp in `--muted` mono, tabular figures, and answer-first summary (`.answerline` + `.metrics`).
3. **Empty / Coming Soon**: Dashed border panel (`.empty` or `.soon` with `border: 1px dashed var(--line-strong)`), bold `--text` heading, concise `--muted` explanation, capped at `46ch` to `64ch`.
4. **Stale**: `.asofbadge.stale` and `.stale-note` highlight strictly in `--warn` (`#e8b34b`) with explicit words explaining the age/staleness and a `2px` left `--warn` border on `.stale-note`.
5. **Error / Banner Recovery**: Top `.banner` strip on `--surface-2` with `1px solid var(--line-strong)` bottom border, clear text copy, and an inline `.retry` button (`min-height: 48px`).

### Touch Targets

- On viewports `< 760px`, interactive controls expand to at least **`44px` high**: `.btn`, `.tab`, `.tg`, `.tgplay`, `.sugg button`, `.more-btn`, `a.tk`, `.how summary`, `.byix summary`, footer links, and `.arb-pick`.
- Small inline figure links (`a.fig`), `.info` help icons, `.rgbtn` replay buttons, and `.arb-u` icons expand their tap area with invisible `::after` pseudo-elements to hit the `44px` target without crowding the visual grid.

## 6. Layout & Spacing

### Spacing Scale

Strictly derived from the enforced scale in [style.css](site/style.css):

`4px` / `8px` / `12px` / `16px` / `24px` / `32px` / `48px` / `64px`

| Step | Typical Usage |
| --- | --- |
| `4px` | Nav gap, tab bar inner padding, tight inline icon/label gaps, badge padding |
| `8px` | Chip/button gaps, table cell vertical padding, tight vertical stacks, row element gaps |
| `12px` | Card metadata/form control gaps, compact panel padding (`.rgc`, `.sec`, `.tmhead`), KPI grid gaps |
| `16px` | Standard mobile gutter, card/tile/panel padding, section sub-gaps, default horizontal table cell spacing |
| `24px` | Desktop card padding (`.card`, `.arb-panel`, `.lhero`), search margins, grid gaps between pick columns |
| `32px` | Desktop page horizontal padding, major section gaps (`>= 760px` `.cols` and `.hzs`), tab strip top margin |
| `48px` | Vertical rhythm between top-level `section` blocks, `.heat`, `.mk-s`, `.arb-desk`, main bottom padding |
| `64px` | Mobile bottom safe-area clearance above the fixed nav bar (`calc(64px + 16px + env(safe-area-inset-bottom))`) |

### Breakpoints & Container Widths

| Breakpoint | Layout Behavior |
| --- | --- |
| `< 760px` | Mobile-first single column; `44px` touch targets enforced; bottom tab bar active; 2-column KPIs |
| `>= 760px` | `32px` page padding; `h1` `36px`, `h2` `24px`; 2-col `.cols`/`.stats`, 3-col `.hzs`/`.lcards`/`.fgrid`, 4-col `.v8kpis` |
| `>= 900px` | Desktop shell switches to CSS grid: `var(--rail) minmax(0, 1fr)` (`max-width: 1560px` centered with side hairlines) |
| `900px` to `1365px` | Compact rail (`--rail: 200px`), `24px` canvas horizontal padding |
| `>= 1500px` | Merger arb desk (`.arb-grid`) shows table beside sticky `380px` detail panel |
| `>= 1600px` | Main canvas widens to `1360px` |

## 7. Motion & Reduced-Motion

Motion is restrained, functional, and strictly non-looping.

- **Easing token**: `--ease: cubic-bezier(.2,.8,.2,1)`
- **Duration cap**: All UI transitions and animations are `<= 300ms`:
  - Press feedback (`.btn:active`, `.tab:active`, `.tg:active`, `.sec:active`): `120ms` (`transform: scale(.98)`)
  - View fade-in (`.fade`, `.cfang`, `.arb-panel.in`), bar growth (`.fill`), tooltip reveal (`.tip`), replay button hover (`.rgbtn`): `160ms` to `200ms`
  - Replay frame dim (`.rgf`): `300ms`
- **Composited properties only**: Animate `transform` and `opacity` (plus lightweight color/border hover transitions). Never animate width, height, padding, margin, or box-shadow on loops.
- **No page-entrance choreography**: Elements render immediately in final position to keep perceived speed instant and CLS at `0`.
- **No looping animations**: Status dots (`.dot`), skeletons (`.skel`), and logs do not pulse, shimmer, or bounce.
- **One moving moment: the range terminal (`terminal.js`)**. A canvas under the scan figures on Today. It is the only looping motion on the page, asked for by Ashton on 2026-12-29:
  - One cycle is `7400ms`: a linear `4800ms` sweep through 20 simulated trading days, a `1400ms` hold, a `1200ms` settle. Sway is at most `2px` and grows with distance from the last close, which never moves.
  - Every price and path is real scan or bootstrap output. The panel always shows "Illustrative motion, not market data", "Not investment advice" and the scan date with Fresh or Stale.
  - It loads after the page `load` event into a height reserved by `.tmhost`, has a pause button remembered while the page is open, and stops off screen and in a hidden tab. Reduced motion shows one still frame. Text and numbers around it never animate.
- **Reduced motion (`prefers-reduced-motion: reduce`)**:
  - Globally disables all animations and transitions (`animation: none!important; transition: none!important`).
  - Active button press swaps `transform: scale(.98)` for `transform: none; opacity: .75`.
  - `.desk-scan span` arrow nudge is gated inside `@media (prefers-reduced-motion: no-preference)`.

## 8. Accessibility & Mobile

- **Target viewports**: Design and verify every view at both **`390px` (mobile)** and **`1280px` (desktop)** with zero horizontal body overflow (`body { overflow-x: hidden }`).
- **Contrast ratios**:
  - Body text and primary numbers must meet **>= 4.5:1** contrast (`--text: #e6e9eb` on `--bg: #0b0d0e` and `--surface: #111416`, and `#0b0d0e` on `--select: #34e0d6`).
  - Secondary text (`--muted: #9ba2a8` on `--bg` and `--surface`) maintains readability well above 4.5:1; `prefers-contrast: more` boosts `--muted` to `#b8bec3` and `--line` to `rgba(255,255,255,.4)`.
  - Large headings, graphical chart lines, focus rings (`--select`), and interactive borders must meet **>= 3:1** non-text contrast.
- **Keyboard navigation**:
  - `.skip` link appears at `top: 16px` on focus so keyboard users jump straight to `#app`.
  - Every interactive element uses `:focus-visible` with a `2px solid var(--select)` outline offset by `2px`.
  - Sortable table headers, disclosure summaries (`details > summary`), and horizontal scroll containers are keyboard operable.
- **Screen readers**: `.sr` provides visually hidden accessible labels without removing content from the accessibility tree; semantic `aria-current`, `aria-selected`, `aria-pressed`, and `aria-sort` convey state changes.
- **Color independence**: Bull/bear, hit/miss, and stale states always pair color with words, signs (`+` / `-`), or arrows.
- **Mobile ergonomics**: `16px` minimum font size on form inputs avoids auto-zoom; `env(safe-area-inset-bottom)` protects bottom tab bar clearance; `44px` minimum hit targets apply on `< 760px`.
- **Print**: `@media print` restores `.top nav` to static flow and removes the shell grid/borders.

## 9. Do's & Don'ts (21-Point Unslop Checklist)

### Do

1. **Use exact `:root` tokens from `tokens.css`.** Every color, radius, font stack, and ease curve comes from the single token file.
2. **Keep cyan (`--select`) to one job.** Reserve it strictly for selection indicators, `:focus-visible` rings, and the primary `.btn`.
3. **Carry hierarchy with grays and hairlines.** Step surfaces (`--bg`, `--surface`, `--surface-2`) and `1px` borders (`--line`, `--line-strong`).
4. **Always pair semantic color with text or sign.** Green (`--pos`), orange (`--neg`), and amber (`--warn`) never communicate meaning alone.
5. **Use `tabular-nums` and `--mono` for data figures.** Keep columns vertically aligned during updates and sorting.
6. **Stick to the enforced spacing and type scales.** Spacing: `4/8/12/16/24/32/48/64`. Type: `12/14/16/18/20/24/30/36/48`.
7. **Use only weights `400` and `500`.** Size, spacing, and contrast establish emphasis cleanly.
8. **Reserve height for charts, tables, and KPIs.** Keep CLS at `0` before async data arrives.
9. **Design all 5 data states.** Loading, fresh, empty, stale (`--warn` + words), and error banner with retry.
10. **Enforce `44px` touch targets on mobile.** Expand small icon or inline links with invisible `::after` hit boxes when needed.
11. **Cap transitions at `<= 300ms` and honor `prefers-reduced-motion`.** Animate `transform` and `opacity` only.

### Don't

12. **Do not invent new color tokens or gradients.** Never add purple accents, rainbow charts, or neon glows.
13. **Do not use glassmorphism or heavy drop shadows.** No `backdrop-filter: blur(...)` or blurred outer card shadows.
14. **Do not add looping animations.** The range terminal is the only one. No pulsing dots, shimmering skeletons, rotating badges, or marquee tickers.
15. **Do not ship page-entrance choreography.** Never stagger-fade sections in on initial load.
16. **Do not use bold weights (`600`, `700`, `800`) or italic headings.** Let the restrained scale do the work.
17. **Do not use `--warn` for generic decoration.** `--warn` means stale data only, always with explicit words.
18. **Do not let inputs fall below `16px` on mobile.** Smaller sizes trigger unwanted browser zoom on focus.
19. **Do not hide horizontal table overflow silently.** Always show `.swipe` and the right-edge scroll cue on `.twrap.more`.
20. **Do not drop `:focus-visible` outlines.** Never write `outline: none` without replacing it with the `--select` ring.
21. **Do not forget author credit or plain punctuation.** Keep `"Ashton Capes-Varisano"` credit and avoid decorative em/en dashes across docs and copy.
