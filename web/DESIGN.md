---
# Machine-readable head of this guide. Without it the detector locates DESIGN.md, finds no
# frontmatter, and silently skips its four design-system rules — palette, type family,
# radius and type ramp went unchecked for every scan. The values below are read straight
# from :root in web/src/index.css; if you change a token there, change it here.
typography:
  body:
    fontFamily: "IBM Plex Sans"
  mono:
    fontFamily: "JetBrains Mono"
colors:
  bg: "#020203"
  bg-sidebar: "#040405"
  panel: "#08080a"
  bg-inset: "#0f0f12"
  input-bg: "#0f0f12"
  border: "#26262a"
  border-strong: "#323237"
  text: "#ededee"
  text-2: "#9d9da7"
  text-3: "#7f7f8a"
  accent: "#5b9cf6"
  accent-violet: "#8a8af2"
  accent-blue: "#5b9cf6"
  accent-teal: "#2dd4bf"
  accent-green: "#43cf8e"
  accent-amber: "#e0a458"
  accent-rose: "#f2728a"
  primary-bg: "#ededee"
  primary-fg: "#18181b"
  primary-hover: "#ffffff"
  ok: "#43cf8e"
  danger: "#ff6369"
  warn: "#e3a13a"
  info: "#5fc4f2"
  neutral: "#9d9da7"
  dc-bg: "#313338"
  dc-head: "#f2f3f5"
  dc-text: "#dbdee1"
  dc-muted: "#949ba4"
  dc-hash: "#80848e"
  dc-brand: "#5865f2"
  dc-brand-hover: "#4752e0"
  # Code-preview syntax tokens, documented under "Content — InlineCode, CodeBlock…".
  syntax-string: "#7fd1a0"
  syntax-keyword: "#b69cff"
  syntax-number: "#e0a458"
rounded:
  # The four surface radii. Modals and callouts; buttons, inputs and nav items; tags and chips;
  # and the pill.
  card: "16px"
  control: "12px"
  chip: "8px"
  pill: "999px"
  # Sub-chip radii. The prose rule under "Verify before shipping" already allows these
  # ("raw 0, 50%, ≤6px chips excepted") and design-lint.mjs enforces exactly that — they are
  # the small square-ish corners on dots, meters, slot chips and syntax pills, where 8px
  # would read as a lozenge rather than a corner.
  micro-6: "6px"
  micro-5: "5px"
  micro-4: "4px"
  micro-3: "3px"
  micro-2: "2px"
---
# Olisar — Design Guide

A dark-only design system for **Olisar**, a self-hosted AI Discord bot configured from a private admin console. The aesthetic is calm, near-monochrome, hairline-bordered — in the spirit of Resend's dashboard — with one fixed accent on a flat near-black ground and no ambient decoration behind it.

**How to use this file:** drop it in your repo (e.g. `DESIGN.md` or `.claude/DESIGN.md`). Paste the **Design tokens** block into your global CSS, wire up the two fonts and the icon set, then build UI with the **Component recipes** below. Everything is plain CSS custom properties + HTML/JSX — no framework required.

---

## Brand & voice

- **Audience:** an operator who knows what they're doing. The tool respects their time and their data.
- **Voice:** second person ("you"), plainspoken, lightly opinionated. Say *what* a setting does and *why* in one breath, no hedging.
- **Tone:** calm, competent, a little dry. Never oversell, never exclaim, never apologize performatively. Warnings are direct and specific.
- **Casing:** **sentence case everywhere** — page titles, section titles, buttons, labels. The only uppercase is the small tracked eyebrow/section-label treatment.
- **Mechanics:** settings = a terse **label** + a one-sentence **description** with a concrete consequence. Slash commands and code in mono with a leading slash (`/ask`, `/forget-me`). Numbers are concrete ("seen 7×", "12,481 messages"). Em-dash glosses in options ("both — read & talk").
- **No emoji** in the UI chrome, ever. No unicode-as-icon.

### Writing UI copy

The heading does the work. A description earns its place only when it says something the heading can't.

- **Cut a description that restates its heading.** "Desktop app — settings for the Olisar desktop application" is one fact written twice; ship the heading alone. Same for section hints that just list the fields beneath them.
- **Cut mechanism the reader can't act on.** No "checks GitHub Releases for a new version", no "applies live, no restart needed" — if a restart were needed, the UI would say so. Describe the consequence, not the implementation.
- **Delete, don't compress.** If trimming a sentence leaves nothing a user would act on, remove the sentence. Shortening slop still ships slop.
- **Em dashes only where a human would use one.** A genuine aside (`Admins who sign in — locally or remotely — write to that database live`) or an option gloss (`both — read & talk`). Never as a stand-in for a colon, period, or comma: `Saved — live now` is just **Saved**; `Careful — you have unsaved changes.` is **You have unsaved changes.**
- **Status text states, it doesn't scold or hedge.** What happened, then the next step if there is one. No "Careful —", no "Please note", no apology.
- **Plain words over house jargon** anywhere a server admin reads: "how sure it has to be" over "minimum classifier confidence", "hits its limit" over "returns a 429", "someone else's code" over "third-party code". Keep precise terminology in the SDK reference, where the reader is a developer.
- **US spelling** throughout — behavior, customize, analyze.

---

## Design tokens

Paste into your global stylesheet. Dark-only (`color-scheme: dark`).

```css
:root {
  color-scheme: dark;

  /* Surfaces (darkest → lightest). Near-black ground; overlays sit a hair above it
     and are read by their BORDER, not by fill contrast — they blend into the bg.
     Page content sits on the ground itself: see Section. */
  --bg: #020203;            /* app background */
  --bg-sidebar: #040405;    /* sidebar / nav rail */
  --panel: #08080a;         /* modal, menu and popover surface */
  --bg-inset: #0f0f12;      /* inset wells: inputs, chips, code */
  --input-bg: #0f0f12;

  /* Borders — the hairlines do the structural work */
  --border: #26262a;
  --border-strong: #323237; /* controls, dividers */

  /* Text ramp */
  --text: #ededee;          /* primary */
  --text-2: #9d9da7;        /* secondary */
  --text-3: #7f7f8a;        /* tertiary / muted / placeholders */
  /* Size --text-3 against the LIGHTEST ground it lands on, not the darkest. It carries
     placeholders, eyebrows, axis labels and hints — all body-size text, none of it eligible
     for the 3:1 large-text allowance. The earlier #6a6a73 measured 3.87:1 on --bg and
     3.57:1 on --bg-inset, an AA failure everywhere it was used; #7f7f8a measures 5.09 on
     --bg, 4.70 on --bg-inset, and 4.7 on the marketing site's lighter #08080a ground. */

  /* The one accent. FIXED, not a user preference — colour is load-bearing here: it carries
     links, the focus ring, the toggle "on" track, meters and the primary chart series, and a
     free pick that landed near --ok / --warn / --danger made an enabled toggle read as an
     error state. One accent, chosen once, is the system. */
  --accent: #5b9cf6;
  --accent-soft: rgba(91, 156, 246, 0.16);

  /* Chart series palette (.us0–.us5). Distinct hues for CATEGORICAL data only — never UI
     state, which is what the semantic tokens below are. */
  --accent-violet: #8a8af2; --accent-blue: #5b9cf6;
  --accent-teal: #2dd4bf;   --accent-green: #43cf8e; --accent-amber: #e0a458;
  --accent-rose: #f2728a;

  /* "Primary" action surface — a bright neutral, NOT the accent. One per view. */
  --primary-bg: #ededee;
  --primary-fg: #18181b;
  --primary-hover: #ffffff;

  /* Semantic states — base / -soft (fill) / -border (edge). */
  --ok: #43cf8e;     --ok-soft: rgba(67,207,142,.14);    --ok-border: rgba(67,207,142,.34);
  --danger: #ff6369; --danger-soft: rgba(255,99,105,.13); --danger-border: rgba(255,99,105,.34);
  --warn: #e3a13a;   --warn-soft: rgba(227,161,58,.14);   --warn-border: rgba(227,161,58,.34);
  /* Sky, not the accent's periwinkle. These two were byte-identical — survivable while the
     accent was switchable, permanent once it wasn't, and an info badge beside an accent
     element is a distinction the UI relies on. ΔE 32 apart; 7.9:1 on --panel. */
  --info: #5fc4f2;   --info-soft: rgba(95,196,242,.14);   --info-border: rgba(95,196,242,.34);
  --neutral: #9d9da7;--neutral-soft: rgba(157,157,167,.12);--neutral-border: rgba(157,157,167,.28);
  /* Aliases */
  --success: var(--ok); --error: var(--danger); --warning: var(--warn);

  /* Discord's own chrome, for the surfaces that SIMULATE it (the Command replies preview).
     Deliberately off-palette and quarantined behind a --dc- prefix: this is a picture of
     another product, and approximating it in Olisar's greys would make the preview a lie.
     Never use these anywhere the console is speaking as itself. */
  --dc-bg: #313338;      --dc-head: #f2f3f5;   --dc-text: #dbdee1;
  --dc-muted: #949ba4;   --dc-hash: #80848e;   --dc-brand: #5865f2;

  /* Type */
  --font-sans: "IBM Plex Sans", system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  --font-mono: "JetBrains Mono", ui-monospace, "SF Mono", Menlo, monospace;

  /* Radii — generously rounded */
  --radius: 16px;       /* modals, callouts, toasts */
  --radius-sm: 12px;    /* buttons, inputs, nav items */
  --radius-xs: 8px;     /* tags, chips */
  --radius-pill: 999px; /* badges, toggles */

  /* Elevation — flat by default; only floating surfaces lift */
  --shadow-card: none;
  --shadow-pop: 0 8px 28px rgba(0,0,0,.5);
  --shadow-modal: 0 24px 70px rgba(0,0,0,.5);
  /* Focus. Two rings, not one: a gap in the page ground, then the accent. A single
     accent-soft ring measures 1.20-1.25:1 against every ground in the system — the floor
     is 3:1 (WCAG 1.4.11 / 2.4.11) — and it is invisible on --primary-bg (a near-white
     surface), which every primary button is: solid accent on #ededee measures 2.38:1, and
     accent-soft is 16% of it. The gap ring is what makes the accent readable on a light
     control; the accent ring is what makes it readable on a dark one. */
  --ring: 0 0 0 2px var(--bg), 0 0 0 4px var(--accent);

  /* Interface size. Everything here is px — 34px controls, a 244px rail, chart geometry —
     so there is no single font-size to turn up. `zoom` scales the whole coordinate system
     instead, which is what the browser's own Cmd +/− does. Operator-switchable at runtime. */
  --ui-scale: 1.1;
  zoom: var(--ui-scale);
  --vh: calc(100vh / var(--ui-scale));
  --vw: calc(100vw / var(--ui-scale));
  --dvh: calc(100dvh / var(--ui-scale));

  /* Motion — quiet and quick. --ease-out is the default for every transition; bare `ease`
     is the browser's own curve and reads visibly slower off the mark on the same move, so
     the two side by side look like two systems. Route .12/.16/.3s through the tokens. */
  --ease-out: cubic-bezier(0.2, 0.9, 0.3, 1);
  /* Icon cross-fades only (see Button & IconButton). Flatter in, harder out. */
  --ease-icon: cubic-bezier(0.2, 0, 0, 1);
  /* The rail's foot sheet only (see "Foot sheet"). iOS's sheet curve: fast off the mark,
     long settle, so a sheet let go mid-drag looks thrown rather than played. */
  --ease-sheet: cubic-bezier(0.32, 0.72, 0, 1);
  /* The memory replay's narration only (see "The memory replay"): a slot easing to the
     height of its new words, in and out alike, so the column under it never lurches. */
  --ease-narr: cubic-bezier(0.45, 0, 0.25, 1);
  --dur-fast: .12s;  --dur-mid: .16s;  --dur-slow: .3s;

  /* Raster images only. User art on a near-black ground has no edge of its own: a dark
     avatar dissolves into the surface, a light one bleeds past where it stops. Pure white
     at 10% — never a tinted neutral, which picks up the surface and reads as dirt. */
  --img-edge: oklch(1 0 0 / 0.1);
}
```

### Why the accent is not a preference

An earlier version shipped a swatch grid plus a free-form `<input type="color">` writing
`--accent` at runtime. Don't rebuild it. The accent is not decoration — it carries links, the
focus ring, the toggle "on" track, meters and the primary chart series — so a picker is a
control that can break the interface's ability to signal:

- A pick near `--ok`, `--warn` or `--danger` makes an **enabled toggle read as an error**. The
  old version clamped a too-dark pick up to 4.5:1 against `--bg`, and that clamp worked — but it
  solves contrast, and this collision is semantic. There is no arithmetic for "not green".
- Semantic tokens then have to be sized against a moving target. `--accent` and `--info` shipped
  **byte-identical** (`#5b9cf6`), so an info badge and an accent element were the same colour —
  survivable while the accent was a preference, permanent the moment it wasn't.
- The whole apparatus — presets, picker, clamp, contrast maths, a Reset, and a note explaining
  why the applied colour isn't the one that was picked — exists to let an operator restate a
  decision the design already made.

One accent, chosen once, sized against every ground it lands on, is the system. **Interface
size** is the only per-browser preference the console offers.

### Interface size

`--ui-scale` is the one per-browser preference, offered as 100% / 110% / 125% and defaulting to
**110%**. It is written to the root before first paint and persisted in `localStorage`, and it
needs no layout work, because `zoom` scales the coordinate system rather than any individual
value.

Three rules come with it:

**Never write a bare viewport unit.** They resolve against the *un-zoomed* viewport and are then
scaled, so `height: 100vh` renders `--ui-scale` taller than the window — at 1.1 that was 80px of
phantom scroll below the sidebar. Use `--vh` / `--vw` / `--dvh`, which divide the factor back out:

```css
.sidebar   { height: var(--vh); }                          /* not 100vh */
.some-modal{ width: min(560px, calc(var(--vw) * 0.94)); }  /* not 94vw  */
```
There is no exception. The rule used to carve one out for decorative shapes, on the grounds that
a 10% shift on a blurred blob is invisible — that decoration is gone, and an exemption nobody can
apply is just a hole for the next raw `100vh` to fall through.

**Correct DOM geometry only when it crosses into CSS.** `offsetWidth`, `offsetLeft` and
`ResizeObserver`'s `contentRect` are already element-local and scale-free — the Usage charts
measure with one and draw 1:1 with no adjustment at all. `getBoundingClientRect()` is *viewport*
px, so feeding it into a CSS `left`/`top` displaces the result by exactly the scale (the
delegated tooltip landed 104px off its target at 1.1). Divide by `uiScale()` at that boundary,
and scale any px constant you compare against a rect.

**Media queries do not zoom.** A breakpoint fires at a physical width while the layout inside it
is scaled, so at 1.1 the content sees `width / 1.1`. The breakpoints are content-driven and sit
well clear of common desktop widths, so this shifts *where* the collapse happens, never whether
it works — but pick new breakpoints against the effective width, not the raw one.

**Zoom puts edges between device pixels, and Chrome rounds each box on its own.** At 110% a 22px
box is 48.4 device pixels on a 2x screen and its 1px border is 2.2. Chrome rounds the box, each
thing inside it and every inline SVG to the pixel grid separately, and not always the same way,
so a child can land a device pixel higher in one box than in the next. Most of the console never
shows it. Anything that has to sit dead-center in a small outline does, and the **Badge** is sized
in whole device pixels for exactly that reason (`--dpr` on the root, kept current by
`watchPixelRatio()` in `theme.ts`).

---

## Base layer

```css
* { box-sizing: border-box; }
body {
  margin: 0; background: var(--bg); color: var(--text);
  font-family: var(--font-sans); font-size: 13.5px; line-height: 1.55;
  -webkit-font-smoothing: antialiased; text-rendering: optimizeLegibility;
  overflow-wrap: break-word;  /* a word too long for its line breaks instead of spilling */
}
a { color: var(--accent); text-decoration: none; }
a:hover { text-decoration: underline; }
h1, h2, h3 { margin: 0; font-weight: 600; letter-spacing: -0.014em; }
::selection { background: var(--accent-soft); }

/* The ground is flat. Two blurred accent-tinted blobs used to drift behind everything
   here; the console is a surface an operator keeps open for an hour at a time, and
   perpetual motion behind a settings form is a cost with no reader. Nothing is painted
   between --bg and the content. */

/* Slim floating scrollbars */
* { scrollbar-width: thin; scrollbar-color: var(--border-strong) transparent; }
::-webkit-scrollbar { width: 11px; height: 11px; }
::-webkit-scrollbar-thumb { background: var(--border-strong); background-clip: content-box; border: 3px solid transparent; border-radius: 999px; }
```

---

## Typography

**IBM Plex Sans** for the whole UI; **JetBrains Mono** for IDs, URLs, tags, slash commands, code, and numeric readouts.

```html
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400..700&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
```

Small, dense, admin proportions:

| Role | Size | Weight |
|---|---|---|
| Docs title | 26px | 600 / −0.02em |
| Page H1 | 22px | 600 |
| Modal / section title | 18px | 600 |
| Section title / brand | 15px | 600 |
| Body / inputs / buttons | 13.5px | 400 |
| Secondary / descriptions | 12.5px | 400 |
| Badge | 12px | 500 |
| Eyebrow / nav label | 11px | 600 uppercase, 0.04em |

Form **labels** sit at weight **550** (a hair above medium). Body line-height 1.55.

**11px is the floor, and the eyebrow is the only thing that lives there.** Every label,
category heading, status marker and axis tick in the console renders at 11px / 600 / 0.04em
uppercase — one treatment, not five. The console had drifted to 9px, 10px and 10.5px variants
of the same idea, some in monospace, which reads as a second type scale hiding under the
first. Two deliberate exceptions, both documented where they live: chart tick labels inside a
`role="img"` SVG (the values are also in the visually-hidden data table), and the 10px **APP**
badge in the **DiscordPreview**, which is a faithful reproduction of someone else's chrome.

Monospace is for **IDs, URLs, tags, slash commands, code, and numeric readouts** — not for
making a word look technical. "Community", "Games" and "Custom" are labels; they set in sans.

---

## Iconography

**One source of truth: the [Solar icon set](https://github.com/480-Design/Solar-Icon-Set).** No emoji, no unicode-as-icon.

- In a React app: `@solar-icons/react`.
- Anywhere (no build): Iconify — `<iconify-icon icon="solar:user-circle-linear"></iconify-icon>` via `https://code.iconify.design/iconify-icon/2.1.0/iconify-icon.min.js`.
- **Two weights by state:** `-linear` (outline) is idle; `-bold` (filled) marks the active item (e.g. the selected nav row swaps linear → bold). Render at 16–19px inline. The build drops Solar's other four weights to keep the script small (`iconWeightsPlugin` in `vite.config.ts`), and `design-lint` fails on one.

Common semantic names: `user-circle` (persona), `tuning-2` (behavior), `hashtag` (channels), `shield-keyhole` (access), `book-bookmark` (knowledge), `plug-circle` (extensions), `settings`, `power`, `magnifer` (search), `copy`, `trash-bin-minimalistic`, `check-circle`, `danger-triangle`, `info-circle`.

**One stroke weight per set.** Solar's `-linear` glyphs render at `stroke-width: 1.5`. A hand-rolled SVG at 2 sits beside them looking bolder for no reason — the `<select>` chevron did, in the same forms as the disclosure arrow. Match 1.5. The exceptions are `<CloseX>` and `<CheckMark>`, which stay at 2: a two-stroke × or ✓ carries a fraction of a full glyph's ink, so matching the number would make it optically lighter, not equal.

**Never nest a circled glyph in a circle.** Solar's `check-circle` already draws its own ring; set inside a filled disc it reads as a circle within a circle. Where a mark sits in a ring of its own (the Get started list), use the bare `<CheckMark>`.

**The one brand mark:** Discord's logo (`<DiscordLogo>`), filled in `currentColor`, and only on a Discord-blue `.btn-discord` that hands off to Discord, such as adding the bot to a server. Nowhere else, and never as a stand-in for a Solar glyph.

**Logo:** a rounded-square shield with a centered star (slate blue, navy star). Place it on `--bg`, `--bg-inset`, or `--accent-soft` tiles; don't recolor it. Brand surfaces (the website and the README) use the violet orb squircle (`docs/logo.png`) instead; the console keeps the shield.

### Raster images

Every `<img>` in the console — the logo, server icons, Discord avatars — carries a 1px inset edge:

```css
img.brand-logo, img.server-icon, .member-av img, .dcp-av img, .mp-who img.avatar {
  outline: 1px solid var(--img-edge); outline-offset: -1px;
}
```

`outline`, not `border`, so it costs no layout; the negative offset keeps the hairline inside the box and following the radius clip rather than boxing a circular avatar. Scope it to `img` — the tinted-initial fallbacks behind these classes are drawn chrome with a ground of their own, not art.

---

## Component recipes

Self-contained CSS + markup for the core set. Class names are illustrative — adapt to your conventions. All buttons/inputs share a **34px height**, the same radius, and the same border so they line up.

**The system has 35 components. Every one is covered below:**

| Group | Components |
|---|---|
| Buttons | **Button**, **IconButton** |
| Forms | **TextField**, **TextArea**, **Select**, **Toggle**, **Field**, **ServerAccess** |
| Data display | **Section**, **Badge**, **Tag**, **RoleChip**, **StatTile**, **DocTable**, **DataTable**, **ActivityLedger**, **ScrollFade** |
| Product surfaces | **DiscordPreview**, **DangerZone** |
| Feedback | **Callout**, **Spinner** |
| Overlays | **Dialog**, **Modal**, **SaveDock**, **ActionMenu**, **HoverCard**, **Toast**, **What's new** |
| Navigation | **NavItem**, **PageNav**, **Tabs**, **Avatar**, **Foot sheet** |
| Content | **InlineCode**, **CodeBlock**, **CopyField**, **Link** |

### Button & IconButton

```css
.btn { height: 34px; padding: 0 14px; display: inline-flex; align-items: center; justify-content: center; gap: 7px;
  font: inherit; font-weight: 550; font-size: 13px; white-space: nowrap; cursor: pointer;
  border: 1px solid var(--border-strong); border-radius: var(--radius-sm); background: var(--panel); color: var(--text);
  transition: background .12s, border-color .12s, transform .08s ease, box-shadow .12s ease; }
.btn:hover { background: var(--bg-inset); }
.btn:active:not(:disabled) { transform: scale(.97); }      /* subtle press */
.btn:focus-visible { outline: none; box-shadow: var(--ring); }
.btn:disabled { opacity: .55; cursor: not-allowed; }
.btn.primary  { background: var(--primary-bg); border-color: var(--primary-bg); color: var(--primary-fg); }
.btn.primary:hover { background: var(--primary-hover); border-color: var(--primary-hover); }
.btn.ghost    { background: transparent; border-color: transparent; color: var(--text-2); }
.btn.ghost:hover { background: var(--bg-inset); color: var(--text); }
.btn.danger   { color: var(--danger); }
.btn.danger:hover { background: var(--danger-soft); border-color: transparent; }
.btn.caution  { color: var(--warn); }                       /* softer/secondary destructive */
.btn.caution:hover { background: var(--warn-soft); border-color: transparent; }
.btn.sm { height: 28px; padding: 0 11px; font-size: 12.5px; }
```

Variants: **primary** (one bright CTA per view), **secondary** (the base hairline button), **ghost**, **danger** (red), **caution** (amber), and an **acting** state (disabled + a spinning ring) for "Saving…". Sizes `md` (34px) / `sm` (28px); optional leading icon.

**IconButton** — a 34×34 square (default ghost) for toolbar/row actions. On hover or keyboard focus it shows a **Tooltip** (below). Set a **confirm** behavior so that on click of a copy/confirm action the glyph swaps to a green `check-circle` briefly (pop animation), then reverts.

**Tooltips are for icon-only controls only.** The hover tooltip (`data-tip`, or a `title` the host migrates to one) exists to name a control that has no visible text label — i.e. an **IconButton**. Do **not** put `data-tip`/`title` on text buttons, selectors, tabs, or other labelled controls: their label already says what they do, so a tooltip is redundant noise. Add one to a labelled control only when explicitly asked.

**A tooltip is not a name.** `data-tip` is a styling hook with no accessibility semantics, and the tooltip host *removes* `title` on hover **and on focus** so the OS tooltip never doubles up — so a control named only by `title` loses its name the moment a keyboard user tabs to it. Every icon-only control carries an explicit `aria-label` as well:

```jsx
<button className="ghost icon-btn" data-tip="Export .olx" aria-label="Export extension">…</button>
```

The host sets `aria-label` from a stripped `title` as a backstop, but write it yourself: the backstop can only repeat the tooltip, and the two want different words — the tooltip is a hint (`Copy`), the label names the object (`Copy the public web address`).

**Tooltip** — a dark chip read by its hairline, like every overlay: `--panel` fill, a 1px `--border-strong` hairline, `--text`, `--radius-xs`, 11.5px/500, 5px 9px. The fill and the hairline are **one SVG path**, body and stem together (`tipPath()` in `overlays.tsx`), stroked half a pixel in so it sits where a 1px border would. Don't bring back a CSS border with a stem laid against it: two shapes rasterized separately only meet when they land on the same subpixel, and at 110% zoom they usually don't. The stem reaches 5px out and is 10px wide at the edge, with a sharp tip. It sits 8px from its trigger (10px beside the rail's buttons, `data-tip-side="right"`), above by default and below near the top of the window. It keeps 8px from the window's edge and slides its stem along to stay on the target, at least 14px from the ends, clear of the rounded corners. A shortcut goes in `data-tip-kbd="Esc"` and renders as a compact `kbd` chip.

The timing is adapted from React Bits' [Warm Tooltip](https://reactbits.dev/c/micro/warm-tooltip), with the whole console as one group and one shared delay. The first tooltip waits 400ms, then pops out of its trigger (from `scale(.94)`, 4px toward it and `blur(4px)`, over `--dur-mid`). While one is showing, and for 300ms after it closes, the next opens at once; from one still on screen it glides over (`--dur-slow`) and the labels swap with a 10px slide the way it moved. It starts closing 80ms after the pointer leaves or presses (enough to cross to a neighbor) and takes `--dur-fast`; a key, a scroll, or a keyboard-opened tooltip losing focus closes it at once. After a press it doesn't come back until the pointer leaves and returns. Keyboard focus shows it with no delay. Reduced motion keeps only the fade.

### CopyGlyph (copy → copied)

Every copy affordance in the console swaps one glyph for another. Both stay mounted and
cross-fade; nothing unmounts, so the *departure* is animated too.

```css
.copyglyph { position: relative; display: inline-grid; place-items: center; flex: none; }
.copyglyph > svg { grid-area: 1 / 1;
  transition: scale var(--dur-mid) var(--ease-icon), opacity var(--dur-mid) var(--ease-icon),
              filter var(--dur-mid) var(--ease-icon); }
.copyglyph > svg:last-child      { scale: .25; opacity: 0; filter: blur(4px); color: var(--ok); }
.copyglyph.on > svg:first-child  { scale: .25; opacity: 0; filter: blur(4px); }
.copyglyph.on > svg:last-child   { scale: 1;   opacity: 1; filter: blur(0); }
```

Both glyphs share one grid cell, so neither reflows the button. The values are fixed: `.25 → 1`
scale, `0 → 1` opacity, `4px → 0` blur — the blur is what keeps a 15px icon from looking like it
merely resized. **No overshoot.** The version this replaced ran `scale(.4) → 1.12 → 1`, and a
bounce is the one thing an icon transition should never have. Use `--ease-icon`, not
`--ease-out`: this is a swap in place, not travel. Under `prefers-reduced-motion` drop the scale
and blur and keep the opacity cross-fade — the colour and the glyph still change.

### TextField, TextArea & Select

`.input` = **TextField**, `.textarea` = **TextArea**, `.select` = **Select** (add a custom chevron via a background SVG; `appearance: none`).

```css
.input, .select, .textarea {
  width: 100%; box-sizing: border-box; background: var(--input-bg); color: var(--text);
  border: 1px solid var(--border-strong); border-radius: var(--radius-sm);
  font: inherit; font-size: 13.5px; outline: none; transition: border-color .12s, box-shadow .12s; }
.input, .select { height: 34px; padding: 0 12px; }
.textarea { padding: 8px 12px; min-height: 70px; line-height: 1.55; resize: vertical; }
.input:focus, .select:focus, .textarea:focus { border-color: var(--accent); box-shadow: var(--ring); }
::placeholder { color: var(--text-3); }
input.mono { font-family: var(--font-mono); font-size: 12.5px; }  /* tokens, keys, addresses */
input.mono::placeholder { font-family: var(--font-sans); font-size: 13.5px; }  /* the prompt stays a sentence */
```

### Toggle (pill switch)

```css
.toggle { display: inline-flex; align-items: center; gap: 11px; cursor: pointer; }
.toggle .track { width: 38px; height: 22px; border-radius: 99px; background: var(--border-strong); position: relative; transition: background var(--dur-mid) var(--ease-out); }
.toggle .knob { position: absolute; top: 2px; left: 2px; width: 18px; height: 18px; border-radius: 50%; background: #fff;
  transition: transform var(--dur-mid) var(--ease-out); }
.toggle.on .track { background: var(--accent); }
.toggle.on .knob { transform: translateX(16px); }   /* NOT left: 18px */
```

The knob travels on `transform`. `left` is a layout property, so animating it re-laid out
the track on every frame of every toggle — on the control a settings console is densest in.
The 16px is the trip, not the destination: 2px inset either end of a 38px track.

### Field (label + description + control)

The label, description, and control are three siblings — the label can't wrap the control, so
it has to **point at** it. Mint one id per field and wire all three; without it the control is
an unnamed edit box to a screen reader and clicking the label doesn't focus it.

```html
<div class="field">
  <label id="f1-label" for="f1">Name triggers</label>
  <div class="desc" id="f1-desc">Comma-separated. Including one addresses Olisar.</div>
  <input class="input" id="f1" aria-describedby="f1-desc" placeholder="olisar, oli">
</div>
```
```css
.field { margin-bottom: 17px; }
/* `.flabel` is the same treatment for a field whose body holds no focusable control (a
   read-only key box, a copy row) — a <label for> there would point at nothing. */
.field > label, .field > .flabel { display: block; font-weight: 550; font-size: 12.5px; margin-bottom: 6px; }
.field .desc { color: var(--text-2); font-size: 12px; margin: -3px 0 8px; line-height: 1.5; }
```

A **Toggle** is a `div[role=switch]`, so `for` can't reach it: give it `aria-labelledby` pointing
at the same label id. A toggle used **outside** a Field and without a visible `.lbl` must carry
its own `aria-label` — otherwise it announces as "switch, on" with no subject.

Inside a **Section** the same three siblings lay out as a settings row, label and description on the left and the control on the right. See Section.

A value the backend can check (a token, a secret, an API key) is checked as it's pasted, not by a
**Test** button beside it. The result is a **check line** under the input: a spinner while it
runs, then the success in `--ok` or the failure in `--danger`, with a **Try again** link only
when the check itself failed (an outage, not a wrong value). Anything that gates the next step
says what to do in the footer error, not in the check line.

On the API keys page the same line checks the saved key when nothing is typed, so it says
whether the key in use works, not only that one is set.

```css
.check-line { display: flex; align-items: center; gap: 6px; min-height: 20px; font-size: 13px; color: var(--text-2); }
.check-line.ok { color: var(--ok); }
.check-line.err { color: var(--danger); }
.onb .check-line { margin: -9px 0 16px; }         /* tucked up under a wizard field */
.key-status + .check-line { margin-top: 8px; }   /* under a key's Saved / Not set row */
```

A value that's **applied** rather than checked gets its button on the same line: the server
panel's replacement Tailscale key, whose button recreates the container on it and waits for the
answer, the device name under Settings → Remote access, whose **Rename** moves the console to a
new address, and the auth key the same pane asks for when no key is stored (a bot set up for this
machine alone), whose **Turn on** starts the funnel with it. The input takes the room and the button keeps its width. This isn't a Test button; the
press does the work, and what it found comes back as a toast. A press that breaks something people
rely on (the rename retires the old address) asks first, in a warning Dialog that names the result.

```css
.key-swap { display: flex; align-items: center; gap: 8px; }
.key-swap input { flex: 1; min-width: 0; }
.key-swap button { flex: none; }
```

### Choice groups (mode cards, segmented pickers)

A group of mutually exclusive cards is a **radiogroup**, not a row of clickable divs: `role="radiogroup"`
on the container with an `aria-label`, `role="radio"` + `aria-checked` on each card, roving `tabIndex`
(`0` on the selected one, `-1` on the rest), arrow keys to move, Space/Enter to pick. The same roving
pattern covers a `role="tablist"`, whose panel takes `role="tabpanel"` + `aria-labelledby`. Styling is
unchanged — `.mode-card.sel` and `.dev-tab.active` still carry the visual state.

The four hosting choices sit two by two at one height, this machine on top and a server below. They
go to one column once the wizard's column is 400px or less (a 1024px window, a phone).

### ServerAccess (reaching a server over SSH)

Address, user and port, how Olisar signs in, Check connection, and what the check found
(`serveraccess.tsx`). Every form that names a server uses it: the wizard's deploy step, Connect to
an existing server, the server panel's Reconnect, and Move bot. `useServerAccess()` holds the values
and the answer, `<ServerAccess>` draws them, and the form keeps its primary button.

```
Address
[ 192.168.1.20                      ]
> On a Mac or Windows PC, turn on SSH first
User                        Port
[ sam                     ] [ 22    ]
How Olisar signs in
[ Password | SSH key ]
[ Password for sam                  ]
Used once to add Olisar’s SSH key ...
[ Check connection ]  (v) Connected
Debian GNU/Linux 13 · x86-64 · 303 GB free
Deploying installs Docker and lets sam use it, which gives sam root-level control of the server.
```

| State | Shows |
|---|---|
| Checking | a spinner and "Checking…" beside the button. The button is `aria-disabled`, not `disabled`, so it keeps focus, and the form's primary waits |
| Ready | "Connected" beside the button, the machine on one line under it, then what will change there in `--text-2`, then anything to know about it first (`notes`), a line each. A Mac or Windows PC never mentions Docker |
| Needs the password | the choice switches to Password and the field takes focus. Asked for the first time it's plain text, since nothing is wrong yet; a password that was refused is an error, and shakes |
| Refused | the reason in `--danger`, then the command that fixes it in a CodeBlock titled "Run on the server" ("Or run on the server" beside a password). On Windows the title ends "as administrator" |
| Edited | the result goes the moment a field changes, and a check still running is ignored |

- **A refused deploy, connect or move shows the same way,** through `fail()`. Report a problem joins it only when there's no command or password that would fix it.
- **Pasting `sam@host:2222` or `ssh://sam@host:2222` into Address fills all three fields.** Typing it does the same on blur.
- **The result is a `role="status"` region, and nothing above it moves.** What's below it closes or opens the gap on a transform (`<Glide>` in onboarding.tsx).
- **The password stays in React state.** It never goes in a toast, a report's prefill, a log box, storage or a URL. `done()` clears it once the thing it was typed for has worked.
- **`kind="cloud"` is the short form:** the key to paste when creating the VM, its IP address, and "User and port" in a disclosure. It opens the password field only when the server asks for one.
- **The server can be a Mac, a Windows PC or Linux.** Nothing on the form names one of them as the default. `sshHelp` (Deploy and Move) adds the disclosure under Address on turning SSH on, which is off by default on the first two. It's `.srv-ssh`, 12px and unruled like a field's description, since it belongs to the field above it.
- **`folded`** puts the sign-in choice in a disclosure, for a server that most likely has the key (Reconnect).
- The SSH key choice asks for the server's system, Mac or Linux or Windows, because the command differs. A check that finds out sets it.
- The SSH key command names the server, so until the address and user are in, its CodeBlock says so in the command's place (`.off`: `--text-3`, no copy button) at the same height.

### First-run screens (setup, the server panel, sign-in)

Everything before the console shares one frame (`onboarding.tsx`): a 64px rail on the far left,
the screen in the left half, and on the right a faded 3D form, set partly off the window's edge,
that changes with what the screen is doing. The frame stays mounted from one of these screens to
the next, so finishing setup doesn't restart the form: App returns each screen inside the same
`<Onboarding>` element at the same place in the tree.

```
+------+----------------------------+----------------------------+
| logo |  ---- ---- ---- ---- ----  |                    .-''-.  |
|  *   |  Set up Olisar             |                  .'      '.|
|  =   |  A one-time setup to ...   |                 :   form   |
|      |  [ the step ]              |                  '.      .'|
|      |  [Continue]  Back          |                    '-..-'  |
+------+----------------------------+----------------------------+
  rail    .onb-pane (scrolls)          .onb-stage (measured only)
```

**The rail** holds the logo, then Settings, then the docs, each an IconButton whose tooltip opens
beside it (`data-tip-side="right"`), since above or below would cover its neighbor. The docs slide
out from behind the rail over the screen as the console's own Docs page (`<Docs embedded>`, which
leaves the address alone and prints `tab:` links as words, the way the docs site does). The docs
button turns into a left chevron that closes them, and Escape does too. Closed, the drawer stays
mounted and `inert`. On a phone the rail becomes a bar across the top.

**The screen** hangs from a fixed line (`--top`, 17% of the window, clamped) rather than centering,
so nothing above a field moves while the step under it grows. Past 760px of content the column
stops growing. A long step scrolls the half as one page, and whatever arrives at the bottom of it
(a refused Continue's reason, the deploy notice, a failure) is scrolled into view. The heading is
26px, the docs title's size; with two or more bots, the bot chip sits above it.

**The buttons sit straight under the step, primary first,** with the one other way out beside
it: Back, or on the first step, Connect to existing server. They are 38px, a size up from the
console's 34, as the sign-in screen's call to action is. On a phone the primary takes the width and
the other button sits under it. One primary button serves every step and both wizard screens, so
the button that was pressed is still there afterwards and Enter walks the whole wizard.

**A wrong value shakes its field** (`shake()` in onboarding.tsx) and marks it in the danger color
(`aria-invalid`) until it's edited: a token, secret or key that Discord or Google turns down, the
moment the answer arrives, and whichever field a refused Continue is about when the value is at
fault. A check that's still running, or couldn't reach Discord, isn't the value's fault and doesn't
shake. Under reduced motion the field stays still and its fill flashes instead. A refused Continue's
reason clears once it stops being the reason, so the next press says what's in the way now.

**The form is an ornament with a track of its own,** the rule the marketing site sets: it never
sits behind text. Its canvas is a fixed layer the size of the window, so the form can cross to the
middle for the final server screen, and a mask keeps the dust off the screen's half. Below 1000px
the layer is withheld (except on the final screen) and stops rendering, a hidden tab renders
nothing, and a slow GPU gets a smaller canvas and fewer particles instead of a stutter. Without
WebGL2 the screen takes the window. Each step has its form, and the form also follows what the
screen is waiting on: livelier while a check runs, a pulse when Discord, Tailscale or Google
confirms something, a shiver when a value is refused. On the server panel it's the server's state.
Under reduced motion everything runs at a third of the speed rather than stopping.

This is the one place the console draws moving decoration, and it earns it by being where nothing
is being configured: a wizard someone passes through once, and a status screen. The ground under
the console's own pages stays flat (see **Base layer**).

**Only what changed plays, and nothing plays on first paint.**

| | |
|---|---|
| Step | arrives from the side it was travelled to: 10px and a fade over `--dur-slow` |
| Screen | the wizard ↔ "Connect to an existing server", and the server panel ↔ Reconnect, move the same way; focus lands on the new screen's address field, or back on the button that opened it |
| Progress bar | one grid track per step of the longest hosting choice; the tracks past this choice's last step are `0fr`, so picking a choice grows or shrinks the bar at its end. A segment fills from the left going forward and empties back toward it going back |
| Arrivals | `.wiz-appear`, 3px and a fade. A check line keeps its `role="status"` element and replaces only the words inside it. A refused Continue replays its reason |
| Confirmations | what Discord or Tailscale just confirmed is a success Badge ("Added", "Live" beside the address), popped in with `.wiz-pop` |
| Handoff | setup finishing hands the half to the next screen (the server panel, or sign-in), which slides in as the next screen: the wizard calls `handOff()`, the arriving screen reads `useArrived()` |
| Gap | when something above the server panel's buttons goes (the redirect once it's listed, a hint), the buttons close the gap on a transform (`<Glide>`). The same goes for what's under a check's result on the deploy, connect and reconnect screens |

Under `prefers-reduced-motion` nothing travels: entrances only fade, and the bar fills by color
rather than by sweep.

#### The server panel

The panel a server deploy lands on (server.tsx) is the stats screen: the title with its status Badge
beside it, then status rows ruled like a settings section (Console, Server, Version, Uptime), then
whatever needs a look (a hint in the tone of its badge, the intents callout, the Tailscale key
swap), then the redirect URL to register, and the buttons: Open console, Stop or Start, Reconnect.
Unreachable is `danger`, except for a server whose address only works on its own network (the
status's `private`): this computer may just be on another one and the bot fine, so it's `warning`.
The redirect is only there until Discord lists it: it turns to Added, holds 1.35 seconds so that's
seen, and goes. What the final screen keeps (the title, the badge, the two buttons) is marked
`data-morph`; what it lets go of, `data-fade`. The bot chip above the title fades with those.

#### The final server screen

When the server runs healthy, Discord lists its console's address, and nothing else needs a look,
the stats screen folds away (brain.ts): the form moves to the middle of the window, the title,
status and the two buttons shrink into the top-left corner (with the uptime, and a settings button
whose dot means a new build of the app is waiting), and memories of what the bot has been doing
sit on one ring around the form. Anything that needs a look brings the stats screen back at once.
The change runs on one clock that can turn round partway; the corner's copies of the shared pieces
start exactly over the stats screen's and travel. Keyboard focus follows to the same control on the
other side, or to the heading when that one is disabled.

Each memory is a small sphere of the form's dust with its words set inside it, out of focus until
it's hovered or focused (which is also the keyboard cue, so memories draw no focus ring). They are
spaced on an ellipse with the same straight-line gap between neighbors' edges, and leave out the
stretch that would overlap the corner. Clicking one brings it to the middle with its context; a
back button at the sphere's upper left, or Escape, sends it home and returns focus to it. A long
memory never runs over that button: its heading sits beside it, only what's under the heading
scrolls, and at its tallest the text starts level with the button's top. The activity comes from the server (`/api/server/activity`, activity.ts), never includes a DM, and falls
back to Discord's default avatar for anyone without one. An animated avatar shows its first frame
and plays only while its memory is hovered or focused, or, opened, while the pointer is over it
(`animatedAvatar` in activity.ts). Without WebGL2 the memories get hairline rings.

Memory text follows the type floor: the mono footer ("/ask · 5m") is 11.5px `--text-3`, the
ActivityLedger's timestamp treatment, not a smaller size of its own.

#### The update screen

When the desktop app installs an update (updating.tsx, fed by desktop/updater.js), this frame
takes the whole window, opaque, at z-index 500, from whichever place started it: Settings, the
tray or a notification. The rail holds only the logo. Nothing on it is a setting, and the console
underneath is about to lose its backend, so none of it should look usable.

```
+------+----------------------------+----------------------------+
| logo |  Updating Olisar           |                    .-''-.  |
|      |  Olisar will close and ... |                  .'  ~~~~ '|
|      |  (/) Download v2.0.beta-5  61 of 158 MB     :  sweep   |
|      |      [=======-----------]  |                  '.      .'|
|      |  ( ) Unpack                |                    '-..-'  |
|      |  ( ) Shut down             |                            |
|      |  ( ) Restart               |                            |
|      |  [Cancel]                  |                            |
+------+----------------------------+----------------------------+
```

**Steps come from the shell,** because the platforms differ: macOS downloads, unpacks, shuts down
and restarts; Windows has no unpack, because its installer does that. Each row is the Get started
list's ring: empty while it waits, the spinner's accent arc while it runs, a bare check once done,
a bare × if it failed. The download carries a mono readout ("61 of 158 MB", then "158 MB") and the
progress bar under its name, indeterminate when the server sends no length.

**Only the download can be cancelled,** so Cancel is the one button while it runs and there are
none after it. A page with unsaved edits gets a warning callout during the download, while
Cancel can still get them back. A failure retitles the screen "Update failed", says the version
that's still running, marks the step that failed, and says what went wrong under it in
`--danger`: a sentence, with the system's own reason in brackets so it can still be quoted
("Couldn't reach GitHub (getaddrinfo ENOTFOUND …)."), selectable. Then: **Try again** (primary), **Download installer**, **Back to Olisar**
(ghost, and Escape).

**Everything else goes inert,** every child of `<body>` including portals that open later, and
it's restored as it was. The console's shortcuts listen on the document, where `inert` doesn't
reach, so the screen stops every keydown at `window` in the capture phase. A button's Enter and
Space are default actions and still work. Tab wraps inside the screen. Focus lands on the title
and returns to the Install button when the screen goes.

The form follows the steps with the server panel's readings: the updating sweep while it
downloads and unpacks, quieter while it shuts down, the stopped form as it restarts, the
unhealthy tremor (and a `reject()`) when it fails. After the restart the console toasts
"Updated to v…" once, unless the new version is a stable release with a **What's new** card,
which says it instead.

### The memory replay

A fullscreen walk through a server's history, featuring the form (`replay.tsx` for the overlay and
its three sheets, `replay-scene.ts` for everything that moves). It opens from the **Replay**
section on the Knowledge page, under the search index it reads, and it's the second place the
console draws moving decoration: like the first-run screens, nothing on it is a setting.
`design/memory-replay/` is the prototype it was built from, and the behavioral spec.

```
+--------------------------------------------------------------+
| Hollow Pines                                     [>]  [x]     |   HUD: name (replay only), autoplay, close
|                                                              |
|   March 14, 2021                        .-''-.     ( o )     |   narration beside the form; memories
|   Hollow Pines started on a                                  |   bud off the form as spheres
|   Sunday night.                       '-..-'                 |
|                                                              |
| ---------  ---------  ---------  ---------  ---------  ----- |   chapters along the bottom
+--------------------------------------------------------------+
```

**The overlay** is a portal at z-index 160: above dialogs (140), under toasts (200) and tooltips
(400). Like the update screen, every other child of `<body>` goes `inert` while it's open (the
toast viewport excepted, so a failure can still be dismissed), keydown is held at `window` in the
capture phase, and Tab wraps inside. Escape closes it from the sheets; in the replay it goes back
to Play, or closes an opened memory first. Focus returns to whatever opened it.

**Four stages, one form.** The start sheet, remembering and Play sit under the form (`.rp-under`,
hung from `--under-top`, which the scene sets), so the form doesn't move until the replay starts.
Each sheet has one primary button, at the first-run screens' 38px. The start sheet has no
settings: it says what's read and what it costs, and Start says what it would do when it can't
start cleanly (Start anyway, Watch it, or off with the reason in a note under it). Remembering is
four steps (`.rp-steps`, the breathing accent dot on the current one, a hollow grey one when it
stops) over a live line whose numbers climb rather than jump. When a step has nothing to count
(the pick, at the end of Reading), the line says what it's doing. The form never sits behind text:
the dust fades out above the sheets (`Framing.yb`, the mask's floor).

**The replay** is beats in chapters. Narration (`.rp-narr`) has four slots, title, body, extra and
foot; a slot whose words don't change between beats stays put, one that does fades out as the new
words fade in, and each slot eases its height on `--ease-narr`. A quote's full text is laid out
(hidden) before it types in, so the slot doesn't grow under it. Memories (`.rp-mem`) are spheres
of the form's dust with their words laid over them, out of focus until hovered or focused, with a
caption under the sphere for what opening it shows; opened, a memory comes to the middle, large,
and the rest step out to the edges, as on the final server screen. Their animated avatars hold
still until hovered the same way; the narration's quotes play theirs. Dust thrown across the window
(people arriving, the pick spreading) never crosses the narration, the HUD or the chapters. The
last beat puts every memory the replay showed on one ring, with the question set inside the form.

**User-written text is text.** Messages, names, server names and model-written lines are set as
text or escaped; names sit in `<bdi>`, messages take `dir="auto"`, and a quote over 220 characters
is cut at a word. A typing quote is heard once, whole (a visually-hidden copy, the typing itself
`aria-hidden`), and the arrivals scrubber's `aria-valuetext` changes by the month, not the frame.
Someone who has left, or can't be named, is "Someone" with a blank face.

**Units and widths.** Everything the scene positions is in layout px (window size ÷ `zoomOf()`),
and the narrow layout (words under the form, chapters without names) is a `.narrow` class the
scene sets below 900 layout px, not a media query, which would fire at the unzoomed width.

**Reduced motion slows, it doesn't stop:** the form runs at a third of the speed, thrown dust at
about 40%, quotes appear whole, and the words only fade. Without WebGL2 the memories get hairline
rings and the form one ring (`.no-form`).

### Skip link

Any surface with a nav rail ahead of its content opens with one. Offscreen until focused, then a
normal `--panel` chip at the top left:

```css
.skip-link { position: fixed; z-index: 300; top: 12px; left: 12px; padding: 9px 14px;
  border-radius: var(--radius-sm); background: var(--panel); border: 1px solid var(--border-strong);
  color: var(--text); font-size: 13px; font-weight: 550; text-decoration: none; box-shadow: var(--shadow-pop);
  transform: translateY(calc(-100% - 20px)); transition: transform var(--dur-mid) var(--ease-out); }
.skip-link:focus-visible { transform: none; outline: none; box-shadow: var(--ring), var(--shadow-pop); }
```

### Section (the flat group)

The console draws no cards. A group of settings is a **Section**: a hairline above it, its title in a 200px rail on the left, and its settings as rows beside it. The pages used to be cards whose inputs were themselves bordered boxes, and three levels of border read as clutter before they read as structure. Here the controls are the only things drawn.

```css
.section { container-type: inline-size; border-top: 1px solid var(--border); padding: 28px 0; position: relative; }
.section-grid { display: grid; grid-template-columns: 200px minmax(0, 1fr); column-gap: 40px; row-gap: 18px; }
.section-head { align-self: start; position: sticky; top: 24px; padding-top: 5px; }  /* on the first row's label line */
.section-head h2 { font-size: 15px; font-weight: 600; margin-bottom: 4px; }
.section-head .hint { color: var(--text-2); font-size: 12.5px; line-height: 1.5; }

/* A settings row: label and description on the left, a 300px control column on the right. */
.field-row { display: grid; grid-template-columns: minmax(0, 1fr) 300px; column-gap: 32px; padding: 16px 0; }
.field-row.wide { grid-template-columns: minmax(0, 1fr); }     /* control under its label */
.field-text { padding-top: 6px; }       /* the label's first line on the centre of a 34px control */
.field-text > label { font-size: 13.5px; font-weight: 550; }
.section-body > .field-row + .field-row { border-top: 1px solid var(--border); }
.section-body > * + * { margin-top: 16px; }                    /* everything else is spaced, not ruled */

.section.stacked .section-grid { grid-template-columns: minmax(0, 1fr); }   /* title above the body */
.section:hover, .section:focus-within { z-index: 1; }
@container (max-width: 860px) { .section-grid { grid-template-columns: minmax(0, 1fr); } }
@container (max-width: 560px) { .field-row { grid-template-columns: minmax(0, 1fr); } }
```
```jsx
<Section title="Engagement" hint="When and where Olisar joins the conversation.">
  <Field label="Reply in DMs"><Toggle value={on} onChange={set} /></Field>
  <Field wide label="System prompt" desc="…"><Area value={text} onChange={setText} /></Field>
</Section>
<Section stacked title="Requests over time" actions={<Segmented … />}>{chart}</Section>
```

- **Every Field placed directly in a Section is a row.** Switches, chip sets and segmented pickers sit at the right edge of the control column; inputs and selects fill it.
- **A switch in a row carries no text of its own.** The row label is its name, which means no two rows on a page can both be called "Enabled".
- **`wide`** puts the control under its label across the whole row: a textarea, an editor, a reply beside its Discord preview.
- **`plain`** is for a row holding several controls, such as a chip set or a pair of hour boxes. The row becomes a `role="group"` named by its label.
- **`Stack`** takes a compose form back to label-above-control. "Add a source" is one entry typed into two inputs side by side, not two settings.
- **`stacked`** puts the title above a full-width body. Use it for lists, tables and charts that need the width the rail would take. A railed section falls back to exactly this shape below 860px of its own width, so a page can mix the two.
- **`actions`** holds a control that acts on the whole group (a range picker, a refresh button): top right when stacked, under the hint in the rail.
- **Hairlines go between setting rows only.** A legend, a toolbar, a callout, or a list that rules its own rows is spaced by 16px. A line between a filter box and the list it filters cuts one control in two.
- **A collection is a list, not a card grid.** Members and the marketplace are rows under hairlines. A grid of cards makes each one as tall as its wordiest neighbour and draws a box around what is a name, a line of text and a button.
- **Two panes side by side are split by a vertical hairline** (the Extensions list and detail, Usage's "Left today" and "Replying with"), never two boxes with a gap between them.
- **The section title is an unnamed `<section>`'s `h2`.** A named section is a region landmark, and five or six regions a page is noise in the landmark list; the heading is the navigation stop.

Two things that will bite you if you rebuild it:

- **Query the container, not the viewport.** The rail's breakpoint is a container query because a media query fires at a physical width while the layout inside it is zoomed by `--ui-scale`. The section measures its own px, and the rail collapses in a narrow Extensions detail pane the same way it does on a phone.
- **Size containment makes each section a stacking context.** A popup that runs past a section's bottom edge (the "+N" roles card, a menu) would paint under the next section, so the section being hovered or focused rises above its siblings. Anything absolutely positioned inside a section depends on that rule.

### Badge

The status chip, built from the reference in `design/status-chips/` and moved onto the dark ground.
Render it with `<Badge>` from `ui.tsx`. Never hand-write a `<span className="badge">`: the glyph,
the tone and the spinner are the component's job, and a hand-rolled one drifts.

**Five tones, one meaning each.** The tone says how the thing stands; the words say what it is.

| Tone | Means | For example |
|---|---|---|
| `success` | Done, healthy, on | Running, Enabled, Saved, Indexed, Discord-verified |
| `info` | Working on it (always with the spinner), or something new | Starting…, Indexing…, Published, Update available |
| `warning` | Needs a look, and won't sort itself out | Offline, Stopped, Unpublished changes, Warned |
| `danger` | Failed, refused or blocked | Couldn't start, Unreachable, Yanked, Banned |
| `neutral` | A plain fact or a label | a category, where an extension came from, Current, Not set |

Don't reach for a sixth tone. A label that wants to stand out is still a label: the marketplace
publisher chip was violet and the user role chip was the accent, and now a verified publisher is
`success` and the rest are `neutral`. A state that doesn't fit one of the five is usually two
badges.

**Every badge has a glyph, or the spinner while `busy`.** The tone is never the only signal. Glyphs
come from `BadgeIcon` in `icons.tsx`, keyed by their Solar name, and only a Solar icon whose outline
is the r=10 circle on the 24-unit box can go there, because the badge fills that ring with a tinted
disc. `design/status-chips/circle-icons.html` lists every one that qualifies. This isn't a circled
glyph in a circle (see **Iconography**): the disc sits inside the glyph's own ring, so there is one
ring.

**The mark inside the ring has to be centered too.** Keep it within half a unit of the 24-unit
box's center, measured on the mark's bounding box. Several icons on that list fail: `pen-new-round`
draws its pen 1.8 units high and to the right, `smile-circle` puts the face 1.4 low, and the hands in
`history-2` and `clock-circle` pull up and right. In a 12px badge that is most of a pixel, and the
ring being perfectly centered doesn't save it: the badge reads as one whose icon is out of line.
Optical offsets that make a mark look centered are fine: `play-circle`'s triangle sits half a unit
right, and `danger-circle`'s "!" and `info-circle`'s "i" are balanced by their dots.

**The one exception is the marketplace's verified mark,** which uses Solar's `verified-check`, the
badge check, because a check in a seal is what "verified" looks like everywhere else. Its outline
is a scalloped seal, not the r=10 circle, so the round disc would poke out between the scallops.
It's tinted with its own outline filled instead: a copy of the glyph nested under it with the check
hidden (`SEAL_TINT` in `icons.tsx`). Nothing else gets a non-circle glyph.

The same glyph means the same thing everywhere:

| Glyph | Meaning |
|---|---|
| `check-circle` | Done or on |
| `verified-check` | A publisher Discord has verified (the one non-circle glyph; see below) |
| `close-circle` | Failed or refused |
| `danger-circle` | Needs attention |
| `minus-circle` | Absent or off: Not set, Not set up, Disabled |
| `play-circle`, `stop-circle` | Running, stopped |
| `menu-dots-circle` | Waiting in a queue |
| `slash-circle` | Withdrawn from the marketplace |
| `forbidden-circle` | Banned |
| `round-arrow-right-up`, `round-arrow-up` | Published, update available |
| `round-arrow-down` | Brought in from outside: Imported, From environment |
| `code-circle`, `text-circle` | Changed by you: an edited extension, a rewritten reply |
| `hashtag-circle` | A category |
| `user-circle` | A person made it, or a person's role |

**The spinner is Solar's `record`,** the bare ring every badge glyph is drawn on: a quarter of the
ring turning over a faint full copy of it. It has the glyphs' size and 1.5 stroke because it is
their ring. `SpinnerRing` in `icons.tsx`.

**Centered to the device pixel.** Measured on the rendered pixels, the ring used to sit up to a
device pixel above or below the pill's center at 110% (1.9 on a 3x screen), and the label as much
again, depending only on where on the page the badge landed. Three things put both back:

- The height is rounded to an even number of device pixels and the edge to a whole one, so every
  distance inside the pill is whole and rounds the same way as the pill's own edges.
- The glyph's SVG *is* the pill's round end: as tall as the badge, pulled out over the edge, with
  the 24-unit icon in the middle of a 44-unit view. The ring is centered by the SVG's geometry, so
  there is no layout offset of its own for Chrome to round. The disc and the spinner's track are
  drawn inside the same SVG.
- The badge has its own layer (`will-change: transform`), so the label rounds from the badge's
  corner rather than from wherever the page left it.

The ring is now exactly centered at 100%, 110% and 125%, on 1x, 2x and 3x screens, in Chrome and
in the desktop app's Electron 31 (Chromium 126). The one exception is 125% on a 3x screen, where
it's off by a constant half pixel. Don't give a badge a height, a border or an icon box of its
own: the rounding only holds while all three come from `--badge-h` and `--badge-bw`.

```css
.badge {
  --ink: var(--text-2);
  --badge-fill: color-mix(in srgb, var(--ink) 14%, var(--bg-inset));
  --badge-h: 22px;
  --badge-bw: 1px;
  display: inline-flex; align-items: center; flex: none;
  box-sizing: border-box; height: var(--badge-h); padding: 0 7px 0 0;
  border: var(--badge-bw) solid transparent; border-radius: var(--radius-pill);
  /* The edge is lit from above: brightest along the top, dimmest along the bottom. The fill
     has to be opaque, or the edge gradient under the padding box shows through it. */
  background:
    linear-gradient(var(--badge-fill), var(--badge-fill)) padding-box,
    linear-gradient(
      color-mix(in srgb, var(--ink) 52%, var(--bg-inset)),
      color-mix(in srgb, var(--ink) 34%, var(--bg-inset)) 50%,
      color-mix(in srgb, var(--ink) 22%, var(--bg-inset))
    ) border-box;
  color: var(--ink);
  font-family: var(--font-sans); font-size: 12px; font-weight: 500; line-height: 1;
  vertical-align: middle; white-space: nowrap;
  will-change: transform;   /* its own layer: the label rounds from the badge's corner */
}
/* Whole device pixels: an even number for the height, a whole one for the edge. */
@supports (height: round(nearest, 1px, 1px)) {
  .badge {
    --dpx: calc(1px / (var(--ui-scale) * var(--dpr, 1)));
    --badge-h: round(nearest, 22px, calc(2 * var(--dpx)));
    --badge-bw: max(var(--dpx), round(down, 1px, var(--dpx)));
  }
}
.badge.info    { --ink: var(--info); }
.badge.success { --ink: var(--ok); }
.badge.warning { --ink: var(--warn); }
.badge.danger  { --ink: var(--danger); }

/* The glyph's SVG is the pill's round end: badge-tall, pulled out over the edge, the 24-unit icon
   in a 44-unit view. That's 12px in a 22px badge with 4px clear on every side, and the negative
   right margin puts the label where a 12px icon and a 4px gap would. */
.badge-ic { flex: none; display: block;
  width: var(--badge-h); height: var(--badge-h); margin: calc(-1 * var(--badge-bw)); }
.badge-disc { fill: currentColor; opacity: 0.2; }

.ring-track { fill: none; stroke: currentColor; stroke-width: 1.5; opacity: 0.3; }
.ring-arc { animation: spin 0.8s linear infinite; }
.ring-arc > circle:last-child { stroke-dasharray: 15.71 47.12; stroke-linecap: round; }
@media (prefers-reduced-motion: reduce) { .ring-arc { animation-duration: 1.6s; } }
```
```jsx
// Badge renders this; the disc (and the spinner's track) go in as children, under Solar's glyph.
<span className="badge danger">
  <ForbiddenCircle className="badge-ic" viewBox="-10 -10 44 44" aria-hidden>
    <circle className="badge-disc" cx="12" cy="12" r="10" />
  </ForbiddenCircle>
  Banned
</span>
```
```jsx
<Badge tone="success" icon="check-circle">Saved</Badge>
<Badge tone="info" busy>Indexing…</Badge>
<Badge icon="hashtag-circle">{category}</Badge>
```

Badge text is sentence case and written the way it should read ("Published", not the API's
`published`). Every tone's text clears 4.5:1 on its own fill. A layout that needs badges to line
up sets a width on the badge from its parent (`.mem > .badge`, the re-index list's last column);
the badge itself has no size variants.

### Tag

A monospaced chip for a token the operator might type: a permission, a tool name, a slash command.
It carries no state, so it has no tone and no glyph.

```css
.tag { font-family: var(--font-mono); font-size: 11.5px; padding: 1px 7px; border-radius: 8px;
  background: var(--bg-inset); border: 1px solid var(--border); color: var(--text); }
```

### RoleChip

A Discord role, wearing **its own colour** — the way it reads in Discord's member list, so a role
is recognised rather than read. The API hands back the role's hex; set it as `--rc` inline and let
`color-mix` derive the fill and edge, so one variable drives the whole chip. An uncoloured role
(Discord returns `""`) falls back to the neutral ramp rather than inventing a hue.

```css
.rolechip { display: inline-flex; align-items: center; gap: 7px;
  padding: 2px 10px 2px 8px; border-radius: var(--radius-pill);
  /* Explicit, because a chip can sit inside a mono trigger and would inherit it. */
  font-family: var(--font-sans); font-size: 12.5px; font-weight: 550; color: var(--text);
  background: color-mix(in srgb, var(--rc) 12%, transparent);
  border: 1px solid color-mix(in srgb, var(--rc) 40%, transparent); }
.rolechip-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--rc); flex: none; }
.rolechip.plain { background: var(--bg-inset); border-color: var(--border); color: var(--text-2); }
.rolechip.plain .rolechip-dot { background: var(--text-3); }
```
```jsx
<span className="rolechip" style={{ '--rc': role.color || 'var(--text-3)' }}>
  <i className="rolechip-dot" /> {role.name}
</span>
```

**The colour is not the label.** A server can colour two roles identically, or none at all — the
name always ships beside the dot. The dot is redundant encoding, not the encoding.

### StatTile (metric) & Spinner

A single metric: an eyebrow, a big number, and a delta or caption under it. Several sit in one strip divided by vertical hairlines, not in boxed tiles; the four on Usage are one reading of today, and four borders said four unrelated things. The spinner is a minimal accent ring for quiet loading states; inside a badge, use the badge's own `busy` state instead (see **Badge**).

The big figure is **Plex Sans 600**, not mono: at 26px, and at the 60px of Usage's "Left today", mono's dotted zeros read as a code sample. Figures at reading size (tables, legends, axes) stay mono.

```css
.u-kpis { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); }
.u-kpi { padding: 4px 24px 6px; border-left: 1px solid var(--border); }
.u-kpi:first-child { border-left: 0; padding-left: 0; }
.u-big { font-size: 26px; font-weight: 600; letter-spacing: -0.025em; line-height: 1.1; }
.u-big s { text-decoration: none; color: var(--text-3); font-size: 17px; font-weight: 500; }  /* "/ 10" */
/* 2 × 2 below 780px of the page's own width, one column below 480px (container queries). */

.spinner { display: inline-block; width: 18px; height: 18px; border: 2px solid var(--border-strong);
  border-top-color: var(--accent); border-radius: 50%; animation: spin .7s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .spinner { animation-duration: 1.6s; } }
```

### Callout (Resend-style, no eyebrow)

A colored border + dark tinted fill + a left icon. Tones: `tip`→ok, `note`/`info`→accent, `warning`→warn, `danger`→danger.

The glyph follows the tone, never the message: `tip` takes `check`, `note`/`info` take `info`, `warning` and `danger` take `warn`, all 17px Bold. A callout whose tone changes with its state (checking, then failed) changes its glyph with it. While something is running, the glyph is a `.spinner` and the tone is `note`. A callout's own action goes under its text in `.callout-actions`, never beside it.

```css
.callout { display: flex; gap: 12px; align-items: flex-start; padding: 13px 15px; border-radius: var(--radius);
  font-size: 13.5px; line-height: 1.6;
  border: 1px solid color-mix(in srgb, var(--cc) 34%, transparent);
  background: color-mix(in srgb, var(--cc) 9%, var(--panel));
  color: color-mix(in srgb, var(--cc) 22%, var(--text)); }
.callout .ic { color: var(--cc); margin-top: 2px; }  /* centres the 17px glyph on the first line */
.callout-title { font-weight: 600; color: var(--text); margin-bottom: 3px; }
.callout-actions { margin-top: 10px; }
.callout a { color: var(--cc); text-decoration: underline; text-underline-offset: 2px; }
.callout .linklike { color: var(--cc); }  /* an inline action ("Set a PIN") reads as a link */
.callout.warning { --cc: var(--warn); }
.callout.danger  { --cc: var(--danger); }
.callout.note, .callout.info { --cc: var(--accent); }
.callout.tip     { --cc: var(--ok); }
```

### Toast (top-right stack)

Same tinting as the callout, with a filled-circle icon in the state colour. States: success / warning / danger / info / neutral.

The behaviour is Base UI's Toast (`@base-ui/react/toast`), mounted once by `<Overlays/>`; `toast()` feeds it. What that buys:

- The newest three stack in the top-right corner. Older ones shrink behind the newest, 10px apart, with their text hidden; a fourth pushes the oldest out of view (still mounted and inert) until a newer one leaves.
- Pointer over the stack, or keyboard focus in it, fans it out into a column and pauses every timer. So does the window losing focus, so nothing expires while the operator is in another app.
- A toast swipes away up or right, toward the nearest edges. Dragging the other way is damped and springs back.
- Escape closes the focused toast. F6 jumps into the stack from anywhere, including from inside an open dialog, and Tab walks the toasts. The Modal shell leaves keys pressed inside `.toast-viewport` alone for exactly that reason.
- It enters from above and leaves the same way (or off whichever edge it was swiped toward). Under reduced motion nothing travels: toasts fade in place, and the stack snaps between collapsed and fanned out.

**Failures do not expire.** `success`, `info` and `neutral` dismiss themselves after 5s of
unpaused time — a confirmation the operator missed costs nothing. `danger` and `warning` wait to
be dismissed, carry a close button, and set `user-select: text` (with `data-base-ui-swipe-ignore`
on the message, so a drag selects instead of swiping) so the message can be copied into a bug
report. A timed error is an error the operator was told about and then had taken away, and the one
thing they need from it — the exact wording — is the thing they were reading when it vanished.
Tone also picks the priority: the two that persist are `high` and announce as an alert, the rest
are `low` and announce politely.

**`toast(message, tone, opts?)` returns a `{ dismiss }` handle**, for work whose end the toast
can't predict. Options override the tone default:

- **`sticky`** — pin it open regardless of tone (long-running work).
- **`busy`** — spinner in place of the tone glyph: this toast is progress, not a verdict.
- **`action: { label, onClick }`** — a trailing `ghost` text button (34px, e.g. **Stop** on a
  marketplace publish). Firing it also dismisses the toast.
- **`durationMs`** — auto-dismiss delay; ignored when sticky.

An action toast shows no close ×; the action is the way out, and dismissing the only handle on
work still running would strand it. Priority stays keyed to the *tone*, so a pinned progress toast
announces politely rather than interrupting as an alert.

Base UI writes `--toast-index` (0 = newest), `--toast-height`, `--toast-offset-y` and the live
`--toast-swipe-movement-x/y` on each toast, and `--toast-frontmost-height` on the viewport. The
toasts are absolutely positioned inside a fixed, zero-height viewport:

```css
.toast-viewport { position: fixed; top: 24px; right: 24px; z-index: 200; width: min(380px, calc(var(--vw) - 48px)); }
.toast {
  --gap: 10px; --peek: 10px;
  --scale: calc(max(0, 1 - var(--toast-index) * 0.1)); --shrink: calc(1 - var(--scale));
  --height: var(--toast-frontmost-height, var(--toast-height));
  --offset-y: calc(var(--toast-offset-y) + var(--toast-index) * var(--gap) + var(--toast-swipe-movement-y));
  --rest: translateX(var(--toast-swipe-movement-x))
    translateY(calc(var(--toast-swipe-movement-y) + var(--toast-index) * var(--peek) + var(--shrink) * var(--height)))
    scale(var(--scale));
  position: absolute; top: 0; right: 0; width: 100%; height: var(--height); z-index: calc(1000 - var(--toast-index));
  border-radius: var(--radius); border: 1px solid var(--tc-border);
  background: color-mix(in srgb, var(--tc) 11%, var(--panel)); box-shadow: var(--shadow-pop);
  transform-origin: top center; transform: var(--rest);
  transition: transform .4s var(--ease-out), opacity var(--dur-slow) var(--ease-out), height var(--dur-mid) var(--ease-out); }
.toast[data-expanded] { --rest: translateX(var(--toast-swipe-movement-x)) translateY(var(--offset-y)); height: var(--toast-height); }
.toast[data-starting-style], .toast[data-ending-style] { transform: translateY(-150%); }
.toast[data-ending-style] { opacity: 0; }
.toast[data-limited] { opacity: 0; }
.toast::after { content: ''; position: absolute; bottom: 100%; left: 0; width: 100%; height: calc(var(--gap) + 1px); } /* keeps hover across the gaps */
.toast-content { display: flex; align-items: center; gap: 12px; padding: 13px 15px; overflow: hidden; }
.toast-content[data-behind] { opacity: 0; }
.toast-content[data-expanded] { opacity: 1; }
.toast .ic { color: var(--tc); }                        /* solar:check-circle-bold etc. */
.toast .toast-msg { margin: 0; flex: 1; min-width: 0; } /* long text wraps, action stays put */
.toast-action { flex: none; margin: -4px 0 -4px 4px; }  /* trailing ghost button */
.toast.success { --tc: var(--ok); --tc-border: var(--ok-border); }
.toast.danger  { --tc: var(--danger); --tc-border: var(--danger-border); }
.toast.warning { --tc: var(--warn); --tc-border: var(--warn-border); }
.toast.info    { --tc: var(--info); --tc-border: var(--info-border); }
```

### What's new (the card after a stable update)

The first time the desktop app opens on a new stable release, a card in the bottom-left corner
says what came with it (`whatsnew.tsx`): the release's 16:9 banner, two or three one-line points,
and **Full changelog ↗** to the release on GitHub. Each release's banner and points are files
in `web/src/whats-new/`, made with `scripts/whats_new.py` (see RELEASING.md), and a stable
release can't be tagged without them. A beta gets the "Updated to v…" toast instead.

```
+--------------------------------+
|                            [x] |
|        banner, 16:9            |
|                                |
+--------------------------------+
| What's new in v2.0             |
|  • one point                   |
|  • another                     |
| Full changelog ↗               |
+--------------------------------+
```

- **Shape.** 400px wide, `--panel`, a `--border-strong` hairline, `--radius`, `--shadow-modal`: it floats. The banner runs edge to edge with an `--img-edge` hairline under it (the card's border is its edge on the other three sides). The title is 15px/600, the points 13px `--text-2` behind 4px `--text-3` dots, the link 13px/550 in the accent.
- **The ×** is a ghost `sm` IconButton over the banner's upper-right corner, 8px in, with an 8px radius so its hover fill sits concentric in the card's 16px corner. It carries `data-tip="Close"` and its own `aria-label`.
- **It stays until the × closes it,** across restarts too: the shell keeps the release waiting in a `whats-new` file in the app's data folder and drops it when the card closes, or when the app moves to any other version first. Escape closes it while focus is inside. The link doesn't close it.
- **Right in the corner,** 24px in from the left and bottom edges, over the rail and its bot drawer's closed row until it's closed. At z-index 70 it's above the page, the rail, the Test chat button and the SaveDock.
- **Not a dialog.** It opens on its own, so it takes no focus and traps none; it's an `<aside>` named by its title, last in the tab order. It renders inside `#root`, so an open dialog makes it inert with the rest of the page and covers it, as the test chat drawer and the narrow-width rail do.
- **Motion.** It arrives 600ms after the page with its banner already decoded, on the Dialog's `modal-in`, and leaves on the shell's .14s exit. Reduced motion fades both ways.
- **Copy.** The points are the release's headline changes in a few words each, like `Stable and Beta release tracks`: one line apiece, no closing period. The banner's `alt` includes any words set in it.

### Overlays (Dialog / Modal / SaveDock / ActionMenu / HoverCard)

- **Dialog** (centered info+action): blurred backdrop `rgba(0,0,0,.55)` + `backdrop-filter: blur(3px)` fading in; the card (`--panel`, `--border-strong`, `--shadow-modal`) scales-and-lifts from `translateY(12px) scale(.96)` → `0/1` over `.22s var(--ease-out)`. Optional tinted icon tile (46px, `--radius` 15px) + footer actions. Close on backdrop click / Escape.
- **Move bot** (`.move-dialog`, a Dialog 500px wide with a form in it): hangs 8% from the top of the window instead of centering, so a check's result grows it downward and the field being typed in stays put. Past the window's height the fields scroll between the title and the buttons, and whatever arrives is scrolled into view.
- **Modal** (full-UI sheet): same backdrop; a `min(900px,94vw) × min(620px,90vh)` sheet with a header (title + close ×), a scrollable body (put a two-pane nav+content inside), and an optional footer.
- **SaveDock** (unsaved-changes bar): `position: fixed; bottom: 22px; left: 50%`; slides up from `translate(-50%,170%)` → `translate(-50%,0)` over `.3s var(--ease-out)`. Inner padding is `4px 4px 4px 18px` — 4 around the buttons so their `--radius-sm` corners sit concentric inside the dock's `--radius`, 18 of lead-in for the message. It owns the bottom corner when something else is already there, but **only where the two actually overlap**: the dock is centred over the content column and the test-chat FAB is pinned right, so the gap between them grows with the viewport (25px at 1100, 115px at 1280, 435px at 1920). Gate the dodge behind the breakpoint where they meet — a control that jumps 64px to avoid something nowhere near it is worse than the collision it was written for. A `--panel` pill, message + Reset/Save. It carries `role="status"`: "You have unsaved changes." → "Saved" → the failure text is the state machine the whole product is organised around, and it should be announced, not just drawn.
- **ActionMenu** (click-to-open dropdown anchored to a trigger): a `--panel` menu (`--border-strong`, `--shadow-pop`, `--radius-sm`) that pops in with a `.14s` fade + scale from the top (`translateY(-6px) scale(.97)` → `0/1`). Items are `7px 9px` rows with a leading icon, optional right-aligned mono shortcut, hover → `--bg-inset`; a `danger` item is `--danger` (hover `--danger-soft`); thin `--border` dividers and uppercase section labels. Closes on outside-click / Escape / select.
- **HoverCard** (expand-on-hover detail, e.g. a roles/members row): a `--panel` card (`--border-strong`, `--shadow-pop`, `--radius`) absolutely positioned above the trigger; fades + lifts in (`translateY(6px) scale(.98)` → `0/1`, `.15s`) **after a ~.18s delay**, closes immediately on leave. Make the trigger `tabindex=0` so `:focus-within` opens it too.

**Every overlay goes through one shell.** Hand-rolling the backdrop per call site is how a
system ends up with some dialogs that close on Escape and some that don't. The shell owns:

| | |
|---|---|
| Semantics | `role="dialog"`, `aria-modal="true"`, `aria-labelledby` on the card's own `<h2>`/`.confirm-title` (or `aria-label` when there's no visible title) |
| Focus | move to the first focusable on open — unless an `autoFocus` input already claimed it — trap Tab/Shift-Tab inside, and **return focus to the trigger** on close, after Enter or Space has come up |
| Escape | always closes, except while an irreversible action is in flight (`dismissable={false}` during a publish, a move, an install) |
| Backdrop | closes on **`mousedown` on the backdrop itself** — an `onClick` handler fires when a text selection starts inside the card and releases outside it, closing the dialog mid-drag |
| Exit | a `.14s` fade + `translateY(6px)` on the way out — softer and shorter than the `.22s` entrance, ease-out both directions |

**The exit belongs to the shell, not the caller.** Every overlay entered over `.22s` and left on
the frame it closed, because the *caller* owns the mounting (`{open && <Thing/>}`) and React
can't hold an unmount open from inside the child. Threading a `closing` flag out to all eleven
call sites — `SettingsModal` alone is rendered from five files — would put the same four lines
in five places and guarantee the sixth forgets. Instead the shell hands off its own corpse on
the way out: a frozen, `inert`, `aria-hidden` clone of the backdrop plays the exit and removes
itself. What a clone loses (handlers, focus) is what an exiting dialog shouldn't have anyway.

Two things that will bite you if you rebuild it:

- **Capture the node at mount, not in the cleanup.** React detaches object refs *before* it runs
  effect cleanups for a deleted tree, so `ref.current` is already `null` down there and the exit
  silently does nothing. This looked exactly like a broken keyframe.
- **Copy `scrollTop` into the clone.** A tall scrollable sheet that snaps to the top for its last
  140ms is a worse artifact than no animation at all.
- **Return focus after Enter or Space comes up.** Those keys click a button, and the keyup
  goes to whatever is focused when the key is released. Handing focus back to the trigger in
  the same turn gives it that click, and the dialog that just closed opens again.

The visual recipe above is unchanged; the shell only adds behaviour. A drawer that stays
mounted while closed (so it slides rather than pops) sets `inert` while hidden — `aria-hidden`
alone leaves its controls in the tab order, hidden from the screen reader that would name them.

**A modal makes the page behind it inert too.** `aria-modal` is a promise to assistive tech, not
an enforcement: without `inert` on the app root, the whole surface stays in the accessibility tree
and the skip link stays focusable behind the dialog. Render the overlay through a portal to
`document.body` so the root can be marked — a modal nested *inside* the element you are disabling
disables itself — and refcount the flag, because two stacked dialogs closing in sequence must not
re-enable the page under the one still open.

**So a dialog has to stack above everything it disables.** Anything in the app root that paints
over the backdrop is inert with the rest of the page: it covers the dialog and swallows the clicks
meant for it, and only Escape gets out. The backdrop sits at `z-index: 140`, above the narrow-width
rail (130) and its backdrop (120), which Settings opens from, and the test chat drawer (101). Only
what must stay usable over a dialog goes higher: toasts (200), the skip link (300), tooltips (400)
and the update screen (500).

### Guarding unsaved work

If the system's promise is "nothing is applied until you press Save", then every route out of a
dirty page has to honour it — **navigation included**. A tab switch, a server switch and a window
close each destroy edits silently otherwise, and the operator's only signal was a save bar that
disappeared with the page.

Keep the check in one place: a module-level registry that each editing hook registers its own
`isDirty` with on mount and drops on unmount, plus one `hasUnsavedChanges()` the shell consults.
Every page routing through the shared hook is then covered with no per-page code, and the guard
lives above the navigation rather than on the nav item — a deep link from a docs page calls the
same navigate function and must be gated by it, not around it. Pair it with `beforeunload` for the
one exit the app doesn't own. A failed save leaves the page dirty, which is correct: that is
exactly when leaving would cost the most.

### StepsDialog (the post-download popup)

> Retired from the site with the one-sheet landing page (2026-09): nothing ships this dialog now, and the Plex Serif it names is gone. Kept as the recipe to start from if the site brings a post-download handoff back; set its title in `--font-sans` 600 when it does.

Fires on the marketing site after a download click: a Dialog whose body is a short **numbered handoff** telling someone what to do with the file they just got. Wider radius (18px) than a console dialog, and a display-serif title — the marketing site adds **IBM Plex Serif** at 400 for headings; in-console, use `--font-sans` at 600 instead.

Plex Serif is the superfamily sibling of `--font-sans`, so the site reads as one type system rather than a pairing. It is wide and low-contrast with a large x-height (51.6 against a Garamond's 38.6 at the same size), which means display sizes run *smaller* in px than a high-contrast serif would while reading the same size or larger, and it holds at weight 400 on the near-black ground with no extra weight step. Track it tighter than you would a Garamond — the face is open to begin with. Pair it with a width-matched fallback (`local('Georgia')` at `size-adjust: 106.2%`; Georgia is a closer base than Times at 0.94x its width) so the headline does not reflow during swap.

```css
.dlg-back { position: fixed; inset: 0; z-index: 200; display: flex; align-items: center; justify-content: center;
  padding: 24px; background: rgba(6,6,9,.62); backdrop-filter: blur(4px);
  opacity: 0; transition: opacity .22s ease; }
.dlg-back.open { opacity: 1; }
.dlg-back[hidden] { display: none; }

.dlg { position: relative; width: min(520px, 100%); padding: 28px 28px 24px; border-radius: 18px;
  background: var(--panel); border: 1px solid var(--border-strong); box-shadow: var(--shadow-modal);
  opacity: 0; transform: translateY(14px) scale(.97);
  transition: transform .26s var(--ease-out), opacity .26s ease; }
.dlg-back.open .dlg { opacity: 1; transform: none; }
.dlg h3 { font-family: "IBM Plex Serif", Georgia, serif;   /* site-only; --font-sans/600 in-console */
  font-weight: 400; font-size: 31px; line-height: 1.12; margin: 2px 0 8px; }
.dlg .lede { color: var(--text-2); font-size: 14.5px; line-height: 1.6; }

/* Numbered steps — CSS counter in an accent-tinted disc, no list markers. */
.dlg-steps { list-style: none; margin: 20px 0 24px; padding: 0; counter-reset: dstep;
  display: flex; flex-direction: column; gap: 14px; }
.dlg-steps li { display: flex; gap: 13px; align-items: flex-start; }
.dlg-steps li::before { counter-increment: dstep; content: counter(dstep);
  flex: none; width: 24px; height: 24px; margin-top: 2px; border-radius: 50%;
  display: grid; place-items: center; font-family: var(--font-mono); font-size: 12px; font-weight: 600;
  color: var(--accent); background: var(--accent-soft);
  border: 1px solid color-mix(in srgb, var(--accent) 30%, transparent); }
.dlg-steps b { color: var(--text); font-weight: 600; }
.dlg-steps p { color: var(--text-2); font-size: 13.5px; line-height: 1.55; margin: 2px 0 0; }
.dlg-actions { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
```

**Behaviour.** Opens ~120ms after the click so it doesn't race the browser's own download chrome. Closes on backdrop click, the × , Escape, or the dismiss button; focus moves to the primary action on open and returns to the trigger on close. Steps are **tailored to the detected OS** by swapping each step's text.

**Copy rule.** A step exists only where that platform actually needs one. Windows carries an unsigned-installer warning; macOS has nothing to say at that point, so the step is *absent* there rather than padded with "open it normally" — per **[Writing UI copy](#writing-ui-copy)**, a step with no action in it is deleted, not shortened.

### Tabs

Three idioms: **underline** (hairline `border-bottom`, active item bold `--text` with a 2px foreground indicator that slides between tabs), **pill** (bordered `--panel` pills, active fills `--bg-inset`), **segmented** (enclosed control on `--bg-inset`, active raises a `--panel` chip with a faint shadow). Tabs take an optional leading icon and a trailing count chip.

**Segmented padding is 4px, and that number is arithmetic, not taste.** Outer radius minus padding equals inner radius: the shell is `--radius-sm` (12px) and the chip `--radius-xs` (8px), so the gap has to be 4. At 3px the chip's corner is tighter than the well around it, which is the single most common thing that makes a control look slightly wrong without anyone being able to say why. The same sum governs the ActionMenu (`--radius-sm` shell, 4px padding, `--radius-xs` rows) and the SaveDock (`--radius` shell, 4px padding, `--radius-sm` buttons).

### Navigation (NavItem / PageNav / Avatar)

- **NavItem** (sidebar row): `padding: 7px 10px; border-radius: var(--radius-sm); color: var(--text-2)`. Hover → `background: var(--bg-inset); color: var(--text)`. Active → same bg, `font-weight: 600`, icon swaps to `-bold`.
- **PageNav** ("On this page"): retired from Docs, which is two panes now (see **Documentation layout**). If a page index comes back somewhere: a header (list icon + label), a vertical rail (`border-left: 1px solid var(--border)`), items muted (`--text-3`) that brighten on hover; the active item is bold `--text` with a 2px foreground bar on the rail. One level of nesting via extra left padding.
- **Avatar**: rounded square (`object-fit: cover`), or a tinted initial — `background: var(--accent-soft); color: var(--accent); font-weight: 700`.

### Foot sheet (the rail's bottom drawer)

Bot power, the web link, who's signed in, and Settings / Log out live in an iOS-style sheet at the foot of the rail. Laid out in the rail they took a third of its height, and at 800px they pushed Settings and Log out below the fold. Closed, the sheet shows 49px (`--foot-peek`): a grabber, and under it a bolt in the nav's icon column, "Bot" in its label column, and the bot's status as a **Badge** at the end of the row. Tap it or drag it up for the rest. The seven closed rows that were tried are in `design/foot-sheet-status/`.

- **Shape.** `--panel`, a `--border` hairline on three sides, `--radius` top corners, inset 8px from the rail's edges. The body's 5px padding plus the border lands its content on the rail's 14px column. The grabber is a 36×5 pill in `--border-strong`, brightening to `--text-3` on hover and focus.
- **Layering.** The rail's content scrolls in `.sidebar-scroll`, which stops `--foot-peek` above the bottom, so the sheet stays put however far the rail is scrolled. The sheet sits in a layer over the whole rail that clips it (`overflow: clip`, not `hidden`, so nothing can scroll it into view) and lets pointers through everywhere but the sheet and an open scrim. Open, it rises over the nav, with `rgba(0,0,0,.45)` over the rest of the rail and an upward shadow, since it's floating now.
- **Power.** Only the operator gets the power button. Any other admin sees the same row with the button drawn as a status light (`.botpower.readonly`, not focusable, no hover), and the closed row's badge reads the same for everyone.
- **Badge.** `BOT_BADGE` in `App.tsx` maps each state `BotPower` reports onto the Badge table: `success` with `play-circle` for online, `info` with the spinner for starting, updating and stopping, `warning` with `danger-circle` for rate-limited and for a bot that can't reach Discord and is still trying, `warning` with `stop-circle` for switched off (the table has Offline as `warning`), `danger` with `close-circle` for refused, and `neutral` with `minus-circle` for unknown.
- **Updating.** Only a VM's own console sees it: `deploy/olisar-update.sh` leaves `updating.json` in the container's data directory for the length of a run, and `/api/bot/status` reports it as `updating: { to }`. It reads as Starting does. The backend drops out while the new container starts, and `BotPower` keeps its last answer through that, so the drawer says Updating until the new version answers.
- **Edge glow.** Closed, the sheet's edge takes the badge's color: a border brightest along the top and faded out down the sides by `--foot-peek`, a 5% tint, and a halo thrown up onto the rail at 45% alpha. It sits behind the head's content (`z-index: -1` in the sheet, which is `isolation: isolate`) and fades out as the sheet opens. A bot switched off, or a state nobody knows, gets none, so the edge only lights when there's something to say. While the bot starts, updates or stops, a stretch of the border lights up and runs back and forth along it, from the foot of one side, around both top corners, to the foot of the other, running out as it passes each end. It's a dash of an SVG stroke laid on the border's centerline (`--glow-path` and `--glow-len`, traced by FootSheet from the sheet's measured width and radius and re-traced on resize), so it is the line and bends with it. A soft shape moved along the edge reads as a blob however it's steered; the line doesn't. Three strokes share one position (`--trace`, a registered number animated 0 to 1): a 96px halo, 12px wide at 40% and blurred 6px, which is most of what you see, plus a faint 1px tail (18%) and core (32%) that keep it on the line. Kept dim and soft, a glow rather than a lit wire: it says the bot is busy, not that anything needs attention. Each pass takes 1.4s, easing in and out at the ends. While it's rate-limited, the glow breathes. Both ease in and out, since they oscillate. Under reduced motion the slide becomes a slow breath and the breath slows to 4.8s.
- **Motion.** `transform` only, `.42s var(--ease-sheet)`. Opening cross-fades the status row into the bot's card in the same place (the body is pulled up 26px under the grabber). Whichever is leaving goes first and fast; the one arriving waits `--dur-fast`, so they never sit on top of each other at half strength. Under reduced motion the sheet snaps, and the cross-fade is all that moves.
- **Drag.** Only the head drags (`touch-action: none`); the body holds the press-and-hold power button. The sheet follows the pointer 1:1 with transitions off, and past either end it gives like an iOS overscroll, damped to 24px at most. A `::after` in the sheet's color fills the gap under it when it's pulled past open. Letting go settles on whichever end the release velocity projects to, so a short flick opens it. A velocity sampled more than 80ms before release counts as zero. Divide pointer deltas by `uiScale()`: the pointer moves in window pixels, and the sheet is measured inside the zoomed root.
- **Dismiss.** Tap the head, tap the scrim, drag it down, or press Escape. Escape stops there, so the narrow-width rail (which also closes on Escape) stays open.
- **A11y.** The head is a `<button>` with `aria-expanded` and `aria-controls`. Its focus ring is inset on the whole head while closed and moves to the grabber while open, since the card covers the rest of the head. The body stays mounted and is `inert` while closed. Closing moves focus from the body back to the head *before* `inert` goes on, since `inert` would otherwise drop it on `<body>`.

### DocTable & DataTable

- **DocTable** (minimal): `border-collapse`, hairline `border-bottom` row rules, header in `--text` with a `--border-strong` underline, first column emphasized (`--text`), body `--text-2`. Generous 12px cell padding.
- **DataTable** (functional): a rounded `--panel` container; a toolbar with a search input (`magnifer` icon) and a row count; uppercase header cells on `--bg-sidebar`, click-to-sort with an accent arrow; rows hover to `--bg-inset`; right-aligned tabular-nums numerics; status pills via the Badge; per-row icon actions. Add a checkbox column (`accent-color: var(--accent)`) with select-all and a bulk-action toolbar (tinted `--accent-soft`) that replaces the search row while rows are selected.

### LineChart (usage/metrics)

Data-driven inline `<svg>` (no chart lib). The **Usage** page draws its charts this way. Recipe:
- **Series colours** come from the selectable accent hues, applied as a `color:` class (`.us0`=blue, `.us1`=teal, `.us2`=violet, `.us3`=amber, `.us4`=green, `.us5`=rose) so SVG shapes pick them up via `stroke="currentColor"` / `fill="currentColor"` — never hardcode chart hex (the design linter forbids it). One **primary** series draws heavier (`stroke-width 2.6`) with a flat translucent area fill (`fill-opacity .12`, no gradient — the system is flat).
- **Smooth lines** via a horizontal-midpoint cubic path (control x at the midpoint of each pair, y at the endpoints).
- **Grid + axes**: hairline baseline (`--border`), 1–2 dashed gridlines (`stroke-dasharray 2 6`), mono `--text-3` tick + day labels (strided when dense).
- **Limit line**: a dashed `--danger` rule (`stroke-opacity .55`, `stroke-dasharray 5 4`) with a small mono `--danger` caption — the rate-limit ceiling. Include one on any chart with a cap.
- **Endpoint tags**: a filled series-colour dot (`stroke: --panel`) at the last point with the value in mono beside it.
- **Meters/bars** (RPM, quota): an inset track (`--bg-inset`) with a `currentColor` fill; the fill turns `--warn` past ~75% of cap. Size a rounded fill with `clip-path: inset(0 calc(100% - var(--fill)) 0 0 round <radius>)`, never `scaleX`: scaling squashes the round end, so short fills come out square while long ones stay round. `.progress-fill` and Usage's legend bars both take `--fill`.
- **Quota meters on Usage fill with what's left, not what's used** (`.u-mini`: the accent, clipped in from the left by `--used`, with the cut rounded to match the far end). Every figure on that page is a "left" figure, and a fill that meant the opposite of the number beside it read wrong. They don't turn amber: falling back down the chain is normal, and the pace line under "Left today" is what warns. Quota Google took that Olisar never counted is hatched.
- **DonutChart** (composition, e.g. a member's breakdown): a `--bg-inset` track ring with per-segment arcs drawn as `<circle>` strokes (`stroke-linecap: round`, a small angular gap between segments), coloured **distinctly** by rank via the `.us*` hue classes (`currentColor`). A mono total sits in the centre; a legend below pairs a rounded-square colour chip with the label, value, and percent. Segment order matches the legend order.
- **Usage's By feature ring** shows the range's five busiest features largest first, then Other holding the rest, always last. Its hues go by position, not by feature (`.u-f0`–`.u-f5`: blue, amber, teal, rose, violet, `--text-3`), because that's the one order that clears the colorblind check for neighbors round the ring; the `.us*` rank palette put green beside rose, 4.5 apart under deuteranopia where the check wants 8. So a feature's hue can change with the range. The legend sits beside the ring with a bar per row, since bars carry the comparison a ring is bad at.
- **Bar chart** (requests per day): 4px rounded data ends, square at the baseline; past days `color-mix(--text-3 55%, --bg)`, today the accent, a day that ran out `color-mix(--warn 70%, --bg)`, under the same dashed `--danger` limit rule. Hover shows a `--panel` readout above the bar.

**Every chart ships its numbers twice.** A `role="img"` SVG with a summary label is a picture with
a caption — the values themselves are unreachable to a screen reader, and "requests per day" names
the chart without disclosing a single figure. Pair each chart with a visually-hidden `<table>`
carrying the same series:

```css
/* Off-screen for sighted users, present for assistive tech — `display:none` and
   `visibility:hidden` hide it from both. */
.visually-hidden { position: absolute; width: 1px; height: 1px; margin: -1px; padding: 0;
  overflow: hidden; clip-path: inset(50%); white-space: nowrap; border: 0; }
```

Put the class on a **wrapping `<div>`, never on the `<table>` itself**. A `display: table` box
treats `width: 1px` as a *minimum* and expands to fit its content, so the table clips nothing and
pushes the page sideways — an all-time usage series overflowed the viewport by 88px this way.

### DiscordPreview

Where a setting's output lands in Discord, **show it in Discord** — same chrome, same avatar, same
blurple **APP** badge — rather than printing the string on a grey line and asking the operator to
picture it. Command replies uses this: the message you are editing renders as the message the
server will actually see.

Discord's palette is quarantined behind the `--dc-*` tokens for exactly this reason: the surface is
a picture of another product, and rendering it in Olisar's greys would make the preview a lie. The
design linter rejects raw hex, and widening its allowlist would have licensed those five values
everywhere — a token block with a comment is the honest version.

```css
.dcp { background: var(--dc-bg); border-radius: var(--radius-sm); padding: 14px 16px; }
.dcp-msg { display: flex; gap: 15px; }
.dcp-av { width: 40px; height: 40px; border-radius: 50%; flex: none; overflow: hidden;
  background: var(--dc-brand); display: grid; place-items: center; color: #fff; font-weight: 600; }
.dcp-row { display: flex; align-items: baseline; gap: 9px; margin-bottom: 4px; flex-wrap: wrap; }
.dcp-name { font-weight: 600; font-size: 15px; color: var(--dc-head); min-width: 0; overflow-wrap: anywhere; }
/* The APP badge is what makes this read as Discord rather than as a generic chat. */
.dcp-tag { background: var(--dc-brand); color: #fff; font-size: 10px; font-weight: 600;
  padding: 2px 4px; border-radius: 4px; position: relative; top: -1px; }
.dcp-time { font-size: 11.5px; color: var(--dc-muted); }
.dcp-text { color: var(--dc-text); font-size: 14.5px; line-height: 1.5; white-space: pre-wrap; }
/* A {placeholder} is substituted at send time, so it is shown as a slot — not as literal
   text the reader would expect to appear in the message. */
.dcp-slot { font-family: var(--font-mono); font-size: .85em; padding: 1px 5px; border-radius: 3px;
  background: color-mix(in srgb, var(--dc-brand) 26%, transparent); color: #fff; }
.dcp-empty { color: var(--dc-muted); font-style: italic; }
```

**Preview the real thing.** Bot name from the persona, avatar from the running bot, the operator's
override text when set and the built-in default when not — a preview showing a placeholder identity
is a mock-up, and a mock-up answers no question the operator actually has.

### DangerZone

An irreversible action gets its own section at the **bottom of the page it belongs to**, below
everything. Placement is the argument: the control that wipes an index sits under the index it
wipes, where its scope is visible, not in a settings popup two levels away from anything it
affects.

```jsx
<Section tone="danger" title="Danger zone">
  <Field plain label="Clear memory" desc="Erases everything on this page… This can't be undone.">
    <button className="danger" onClick={clearMemory}>Clear memory</button>
  </Field>
</Section>
```
```css
/* Set apart from the sections above by one step more than their rhythm. Only the title is
   red: the hairline stays grey, and the weight belongs to the confirm dialog, which is where
   the decision is actually made. */
.section.danger { margin-top: 24px; }
.section.danger .section-head h2 { color: var(--danger); }
```

**Name the target in the dialog title**, not just in the body: "Clear everything Olisar knows about
*Ravenhold*". A confirm phrase (`requirePhrase`) proves intent but cannot prove the operator has
the right server selected — the switcher is elsewhere on screen, and that is the mistake the modal
structurally cannot catch.

### ActivityLedger

What was changed here, and when. A destructive action that confirms itself in a toast has left
**no record** three seconds later; if the backend already writes an audit row, reading it back is
the difference between an operator who can answer "did that run?" and one who cannot.

```css
.activity { display: flex; flex-direction: column; }
.act-row { display: grid; grid-template-columns: 116px minmax(0,1fr) auto; align-items: baseline;
  gap: 14px; padding: 9px 0; border-bottom: 1px solid var(--border); font-size: 13px; }
.act-row:last-child { border-bottom: 0; }
.act-when { font-family: var(--font-mono); font-size: 11.5px; color: var(--text-3); }
.act-row.destructive .act-what { color: var(--danger); }
/* The receipt — the counts the toast showed for 3.6s and then discarded. */
.act-receipt { display: block; color: var(--text-2); font-size: 12px; margin-top: 2px; }
.act-who { font-family: var(--font-mono); font-size: 11.5px; color: var(--text-3); justify-self: end; }
@media (max-width: 560px) {
  .act-row { grid-template-columns: minmax(0,1fr) auto; }
  .act-when { grid-column: 1 / -1; }
}
```

**Show what it replaced.** An entry that kept its old values (`before`: a persona or behavior
save, the PIN requirement, anything changed by asking the bot in chat) gets a **Details**
disclosure under its line, `.act-detail`, with each changed field's Before and After as an
eyebrow-tagged pair; one without shows its values alone. Long values scroll inside their row
and stay selectable, because an overwritten system prompt is copied back from here. A change
made from Discord chat says so on its own line, "Via Discord chat", in the receipt style.

Two copy rules. **Translate the action names** — a stored `set_channel_indexing` is an internal
identifier, and an operator reading their own history should not have to decode it. And **state
the log's real scope**: if the audit table has no per-server column, say the entries are
install-wide rather than rendering them under a server switcher that implies otherwise.

### ScrollFade (a capped list)

A list that shares a page with other sections stops growing after a set number of rows and scrolls from there: sources after 4, glossary facts after 8, activity after 10. `<ScrollFade rows={n}>` measures its children and sets the height, so the cap is a row count rather than a pixel height. Rows here run from one line to a stacked control group, and a fixed height would show three sources or twelve facts.

It stops partway into the first hidden row, so that row shows through the bottom fade. A cut that lands on a row boundary reads as the end of the list. Each edge fades only while there's more past it: the top stays sharp until you scroll.

```css
@property --fade-top { syntax: '<length>'; inherits: false; initial-value: 0px; }
@property --fade-bottom { syntax: '<length>'; inherits: false; initial-value: 0px; }
.scroll-fade {
  position: relative; overflow-y: auto; padding-inline: 4px; margin-inline: -4px;
  mask-image: linear-gradient(to bottom, transparent, black var(--fade-top), black calc(100% - var(--fade-bottom)), transparent);
  transition: --fade-top var(--dur-mid) var(--ease-out), --fade-bottom var(--dur-mid) var(--ease-out);
}
.scroll-fade.fade-top { --fade-top: 36px; }
.scroll-fade.fade-bottom { --fade-bottom: 36px; }
```

A mask, not a gradient overlay, so it works on any surface without knowing the colour behind it. The inline padding keeps focus rings inside the clip. Don't use it where the list is the whole view (the Activity pane in Settings runs full length).

### Content — InlineCode, CodeBlock, CopyField, Link

**InlineCode** — a monospaced chip for tokens/paths in running text; tone it to a semantic state when used inside a matching callout. **CodeBlock** — a titled preview with a filename header, a copy button, and light JS/TS syntax highlighting. `.off` is a stand-in for code that isn't ready: `--text-3`, no copy button. **CopyField** — a value in a `--bg-inset` box with a trailing copy button (divider `border-left`) that flips to a green `check-circle` on click (`boxed` for domains/keys, `bare`+`lg` for an editable-title look). **Link** — `default` (accent), `prose` (muted underline → white on hover), `subtle` (quiet foreground), `inherit` (takes the surrounding text colour — use inside callouts/toasts); `external` opens a new tab + appends a ↗ arrow.

```css
/* InlineCode — inline code chip */
.icode { font-family: var(--font-mono); font-size: .86em; padding: 1px 6px; border-radius: 6px;
  background: var(--bg-inset); border: 1px solid var(--border); color: var(--text); }
.icode.warn { color: var(--warn); background: var(--warn-soft); border-color: var(--warn-border); }  /* tone inside a callout */

/* CodeBlock — code preview block */
.codeblock { border: 1px solid var(--border); border-radius: var(--radius); background: var(--panel); overflow: hidden; }
.codeblock .head { display: flex; align-items: center; gap: 10px; padding: 10px 12px 10px 15px; border-bottom: 1px solid var(--border); }
.codeblock .file { font-family: var(--font-mono); font-size: 12.5px; color: var(--text-2); }
.codeblock pre { margin: 0; padding: 14px 16px; overflow-x: auto; font-family: var(--font-mono); font-size: 12.5px; line-height: 1.7; }
/* syntax: comment var(--text-3) · string #7fd1a0 · keyword #b69cff · fn/number #e0a458 */

/* CopyField — copyable value box */
.copy { display: inline-flex; align-items: stretch; height: 34px; overflow: hidden;
  border: 1px solid var(--border-strong); border-radius: var(--radius-sm); background: var(--bg-inset); }
.copy .val { display: inline-flex; align-items: center; padding: 0 12px; font-family: var(--font-mono); font-size: 12.5px; }
.copy .btn { width: 36px; display: grid; place-items: center; border: none; border-left: 1px solid var(--border);
  background: transparent; color: var(--text-3); cursor: pointer; }
.copy .btn.done { color: var(--ok); }   /* swaps to check-circle on click */

/* Link */
.link { color: var(--accent); }
.link:hover { text-decoration: underline; text-underline-offset: 2px; }
.link.prose { color: var(--text-2); text-decoration: underline; text-decoration-color: var(--text-3); text-underline-offset: 2px; }
.link.prose:hover { color: #fff; text-decoration-color: #fff; }
.link.subtle { color: var(--text); text-decoration: underline; text-decoration-color: var(--border-strong); }
.link.inherit { color: inherit; text-decoration: underline; text-decoration-color: color-mix(in srgb, currentColor 45%, transparent); }
```

**Confirm pattern** (shared by IconButton, CopyField, and CodeBlock's copy button): on click, briefly swap the glyph to a green `check-circle` with a small pop — `@keyframes pop { 0% { transform: scale(.4); opacity: 0 } 55% { transform: scale(1.12) } 100% { transform: scale(1); opacity: 1 } }`.

---

## Marketing site (site-only)

`docs/index.html` and `docs/docs.html` are standalone files with no build step, so they inline the tokens rather than importing them. The landing page uses the console's tokens on the console's own ground: `--bg: #020203`, `--panel: #08080a`, `--bg-inset: #0f0f12`, `--border: #26262a`, the console's four radii, its motion tokens, one `--accent` for links and focus, one bright-neutral primary button per view, and the quarantined `--dc-*` set for anything that pictures Discord. The site adds the lattice, display sizes, figure cells and the glass objects. Nothing else. There is no display face: headlines are IBM Plex Sans 600 at display sizes.

**The two pages keep one token block.** They are siblings linked from each other's nav, and a divergent ground shifts the page on navigation, so `docs.html` carries `index.html`'s `:root` block verbatim, the same self-hosted fonts and fallback face, and the landing page's nav (sticky there, since the docs are read at length).

**The docs page is the console's Docs page.** `docs/docs.html` is generated by `web/scripts/build-docs-site.mjs` from the same source as the console (`web/src/docs.tsx`, plus the Setup sections of DOCUMENTATION.md), and it renders the way the console does: two panes (no "On this page" rail), prose as wide as the tables, a 30px title, a 15px / 1.75 body with `##` as h2 and `###` as h3, the console's callouts (leading Solar icon, title only when given), tables, code blocks, nav buttons with a neutral active state, prev/next with arrow icons, and the "No section mentions …" search state. The generator ports the console's list handling, so numbered lists keep counting across an interruption. The docs panes render at the console's default 110% interface size (`zoom` on `.docs-shell` only, so the site nav keeps the landing page's size; the sticky offset and viewport heights inside divide the factor back out), dropping to 100% at 860px and below. The page's `<head>` is preserved between runs, so style changes go there; content changes go in `docs.tsx`, followed by `node web/scripts/build-docs-site.mjs`.

### Fonts

Both faces are self-hosted variable WOFF2 (`docs/fonts/plex-sans-var.woff2` at 400–700, `jetbrains-mono-var.woff2` at 400–500), subset by `unicode-range`, `font-display: swap`, with Plex Sans preloaded. Pair the webfont with a width-matched local stand-in so the headline doesn't reflow during swap. Measure the real face against the stand-in and set `size-adjust` to the ratio:

```css
@font-face { font-family: 'Plex Sans Fallback'; src: local('Arial'), local('Helvetica Neue'), local('Helvetica');
  size-adjust: 101.5%; ascent-override: 101%; descent-override: 27%; line-gap-override: 0%; }
--font-sans: 'IBM Plex Sans', 'Plex Sans Fallback', system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
```

### The lattice (one sheet)

The whole page is one sheet of hairlines, from the nav down to the footer, and every block is a grid of cells on those same lines. The sheet is `min(1200px, 100% - 2 * --gutter)` wide with `--gutter: clamp(16px, 5vw, 120px)`; `--gut` is the real distance from the sheet to the window edge. Lines are `--line: color-mix(in srgb, var(--border) 60%, var(--bg))`, 1px, a step fainter than the console's `--border` because they cover a whole page rather than one control, and nothing else draws structure: no boxes, no fills, no section backgrounds.

```css
.grid { display: grid; grid-template-columns: repeat(var(--cols), minmax(0, 1fr)); position: relative; }
.grid::before { /* the grid draws its own left edge */
  content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 1px; background: var(--line); }
.cell { position: relative; min-width: 0; --bl: 0px; --br: 0px; }
.cell::before { /* each cell draws its right edge… */
  content: ""; position: absolute; top: 0; bottom: 0; right: 0; width: 1px; background: var(--line); }
.cell::after {  /* …and its bottom edge, bled into the gutter at the sheet's edges */
  content: ""; position: absolute; bottom: 0; height: 1px;
  left: calc(-1 * var(--bl)); right: calc(-1 * var(--br));
  background: linear-gradient(90deg, transparent, var(--line) var(--bl), var(--line) calc(100% - var(--br)), transparent); }
```

A spanning cell is one cell, so it skips the lines inside it; that's how a figure takes two columns without a seam through it. A cell on the sheet's edge carries its bottom line out through the gutter, fading to the window, so the rows read as running the full width. Which cells are on the edge depends on the column count, so the markup says it per breakpoint: `data-e="l|r"` at four columns, `data-t="l|r"` at two, and at one column every cell bleeds both ways.

```css
@media (min-width: 1180px) { .cell[data-e~="l"] { --bl: var(--gut); } .cell[data-e~="r"] { --br: var(--gut); } }
@media (min-width: 720px) and (max-width: 1179px) { .cell[data-t~="l"] { --bl: var(--gut); } .cell[data-t~="r"] { --br: var(--gut); } }
@media (max-width: 719px) { .cell { --bl: var(--gut); --br: var(--gut); } }
```

**Columns: 4, 2, 1.** `--cols` is 4 from 1180px, 2 from 720px to 1179px, and 1 below 720px, where `--pad` drops from 28px to 22px. Placement is per breakpoint too: `--c` / `--r` place a cell on the four-column sheet, `--tc` on the two-column sheet, and one column is source order. Write the source order for one column first; it's the reading order everywhere.

**Bands are the seams.** Acts are separated by a band, an empty row of cells (`--band: 56px`, 32px at one column) whose verticals carry the columns through the gap. The band before the close is tall (168px, 124px at one column) so the closing glass mark can sit across its bottom line. The band between the hero and the grid is an open seam: 132px (88px at one column) with its verticals masked out through the middle third (`transparent 38%` to `62%`), so the hero and the grid read as one sheet with a breath in it, not a ruled gap. A band shows only as many cells as there are columns.

**The hero is on the sheet.** Its four column cells span both hero rows behind the copy and are masked `transparent 0 34%, #000 78%`, so the lines are absent behind the headline and resolve toward the conversation. The center line (the second column's right edge) is withheld at four columns because it would run straight through the Download button.

### Type sizes (site-only)

All IBM Plex Sans 600 unless noted; body text on the page is 15px / 1.55.

| Role | Size | Line / tracking | Measure |
|---|---|---|---|
| Hero display (h1) | `clamp(40px, 5.6vw, 80px)` | 1.02 / −0.036em, `text-wrap: balance` | 12.5em |
| Hero lede (400, `--text-2`) | `clamp(16px, 1.32vw, 18.5px)` | 1.55 | 34em |
| Close heading (h2, 400) | `clamp(40px, 5vw, 72px)` | 1.02 / −0.035em | 12em |
| Act heading (h2, 400) | `clamp(36px, 3.9vw, 56px)` | 1.02 / −0.034em | 7em |
| Cell title (h3) | 18px | 1.3 / −0.012em | |
| Cell body (400, `--text-2`) | 15px | 1.6, `text-wrap: pretty` | 34em |
| FAQ question (h3) | 16px | 1.4 / −0.01em | 15em |
| FAQ answer (400, `--text-2`) | 15px | 1.65 | full cell |
| Figure label | 11px | 600, 0.04em, uppercase, `--text-3` | |

**Measure in em, never ch.** IBM Plex Sans's zero is 1.33x its average advance (0.60em vs 0.4499em), so a `ch` value overstates the real line length by a third. Every max-width on site prose is in em.

### Cells

A text cell is bottom-aligned (`justify-content: flex-end`, `min-height: 230px` at four columns, none below) so a row of them shares a baseline region against the figure beside it. A text cell that has a docs page *is* the link: `.cell-link` covers the cell edge to edge (`inset: 0`) under the hairlines, with the up-right arrow in its top-right corner and an `aria-label` naming the destination. On hover the whole cell lifts to `rgb(255 255 255 / .03)`, the body text brightens a step and the arrow steps 2px toward its corner, as on Raycast's developer grid; focus draws an inset 2px accent ring around the cell. An act opens with a heading cell in the first column.

A short text cell (`.txt.short`) drops the 230px floor and sits at its text's height, with the 22px of extra top padding the narrower sheets give the arrow. It's for an act whose picture is below its row of text rather than beside it, like the console act.

### Figure cells

A figure is one cell, usually spanning two columns, holding one glass object and one real piece of the product on a faint dot field. The field is a grid of 1px dots at `rgb(255 255 255 / .13)`, fitted to its cell: the pitch is about 20px, adjusted per cell (`--px`, `--py`, set by a ResizeObserver) so the gap from a hairline to the nearest dot equals the gap between dots, and a `clip-path` inset of half a pitch keeps a dot row from landing on a hairline. It marks picture cells and appears nowhere else. An 11px label in the top-left names the console page the fragment comes from ("Knowledge", "Channels", "Behavior", "Setup", "Usage"; "In Discord" for a Discord fragment). It's `aria-hidden`, because the figure's `sr-only` figcaption describes the picture in full. It labels a picture; it never sits above a heading.

Glass and fragment overlap on purpose. The glass sits behind (z 1) at the top-left, `width: min(56%, 336px)`; the fragment sits in front (z 2) at the bottom-right, `width: min(58%, 344px)`, so the product reads as the subject and the glass as its sign. `.fig.flip` mirrors both, and alternating flips keeps an act's objects from stacking in one column. At two columns the pair pulls inward (glass `min(42%, 320px)` at 9%, fragment `min(50%, 344px)` at 10%); at one column they stack, a 176px glass overlapping the top of a full-width fragment by 38px.

Fragments are built from the console's own recipes, not drawn to look like them: the panel (`--panel`, `--border-strong`, 16px radius, `--shadow-pop`) with hairline-separated rows, Badge with the ring spinner, Toggle, the mode cards, the usage meters. A Discord fragment (the profile popout) uses `--dc-*` and nothing from the page. Fragments are `aria-hidden`; the figcaption carries the meaning.

### Glass objects

Blue-black 3D glass is the site's only ornament, and there's one material family: the Cedro Basic dark glass icon set (`docs/assets/icons/*.webp`, each cropped to the set's shared 1200px content square at +233+233 so every icon keeps the set's relative scale, then resized to 800px), plus the Olisar mark rendered as a glass object in Blender (`docs/assets/olisar-glass.webp`) and matched to the set side by side on `#020203`. One object per figure; the closing mark sits across the tall band's bottom line (260px, pulled up by half its height; 190px at one column). The console pane (below) is the one piece of glass outside that family, because it holds a real page rather than standing for one.

They're raster only, with `drop-shadow(0 26px 34px rgb(0 0 0 / .6))` as their one effect. Never imitate glass in CSS (no `backdrop-filter`, gradient or blur stand-ins), never mix in another icon set's 3D style, and never use a glass object as a UI icon; controls stay Solar. Every shipping raster carries a `.webp.json` provenance file next to it saying where it came from and how it was processed.

### The console pane

The console act ("The Olisar console") is a heading cell and three short text cells, one per console feature, above one cell spanning the sheet. That cell holds the console's Behavior page rendered on a slab of glass (`docs/assets/console/behavior-pane.webp`), tipped straight back 40°. It's the v2.0 poster's pane (`design/v2-poster/pane/`), clear and untinted, with the page running out to the slab's rounded edge. Don't color it: the only colors on it are the console's own.

The act's bottom line cuts the pane about two-thirds of the way down, so it reads as rising from behind the line. The cut is in the render: the image ends on the page's own divider between its Engagement and Proactivity groups, so that rule disappears into the act's line instead of doubling it, and no row of the page is sliced. The image is `min(92%, 1080px)` wide (100% at one column) under 64px of top padding (40px at one column). Its wrapper clips only the bottom (`clip-path: inset(-80px -80px 0 -80px)`), so it can rise from below the cut on arrival while its drop shadow still spreads. There's no dot field and no label: the pane is the picture, and the cell is its room.

### The hero conversation

The hero's picture is a Discord conversation written on the sheet, in the middle two columns at four columns and full width below. It uses Discord's message anatomy in the `--dc-*` tokens but sits on the page ground, not on `--dc-bg`: each message is a row between hairlines (`border-top: 1px solid var(--line)`, `13px 20px 13px 18px`), with a 40px round avatar (36px at one column; a tinted initial behind the image, which carries the `--img-edge` outline), the name at 15px 600 `--dc-head`, Discord's 11px `APP` badge on `--dc-brand`, the time at 12px `--dc-muted`, and the text at 15px / 1.45 `--dc-text`. Channel and mention chips mix `--dc-brand` at 30%; reactions are 26px pills with an 18px icon. A system row (a member joining) uses an `--ok` arrow in the avatar column.

The window fades, not the list: `.convo-window` carries a static mask (`transparent 0%, #000 50%`), so the oldest rows dissolve into the ground at a fixed height while the list slides up under it. Under the window, a 52px hairline footer holds the typing indicator and the caption ("Example conversation in #general"). There is no pause control, by the owner's call; playback pauses while the conversation is offscreen.

**One endless ring.** The script is a ring, not a sequence that fades and restarts. It opens on members talking among themselves (the transcript up to the item marked `data-start` is already on screen at load, topped up from the end of the previous lap if the window isn't full), and the first message that plays is the one that brings the bot in. After the last message the ring runs straight back into the first. Each item carries its time in minutes (`data-t`); every lap adds 250 minutes, so the clock only moves forward.

The authored transcript is the static, accessible version: it stays in the page as an ordered list, visible without JavaScript and read once by screen readers. When the script runs, it hides that list visually (`sr-only`) and plays an `aria-hidden` clone over it, so nobody is read a loop.

**Fit to the first viewport.** The newest message has to land on the first screen, so the stage height is what's left of the viewport: `clamp(300px, calc(100svh - 548px), 470px)` in CSS, refined by script from 720px up to `innerHeight - top - footer - 20`, clamped to 300–470px. Below 720px the CSS value stands (`clamp(300px, calc(100svh - 470px), 440px)`).

### Motion: lines first, then objects, then proof

Each block arrives in that order when 20% of it enters the viewport, using Motion (`docs/vendor/motion.js`, vendored 13.4.6) for springs and in-view, and CSS for the lines. The conversation's arrivals (a message sliding in, a reaction popping) use the Web Animations API directly instead: its first frame is applied before the first paint, where a Motion animation started in the same task lands a frame late and the finished state flashes once before the animation runs. Their slides use `composite: 'add'`, so a reaction landing mid-slide adds to the slide rather than snapping it. An element shown by the `hidden` attribute needs a `[hidden] { display: none }` rule wherever its class sets `display`, or it is never hidden at all.

1. Lines. Verticals scale from the top (`scaleY(0)` to none, 1s) and bottom lines from the center (`scaleX(0)` to none, 1.2s), both on `--ease-out` with a 70ms stagger per cell (`--i`).
2. Objects. Each glass object fades in over 0.6s and settles on a spring (from `y: 40, rotate: -6deg, scale: 0.92`; stiffness 120, damping 14, mass 1), starting at 0.28s plus 0.14s per object. The console pane fades in the same way and rises on the same spring from 60% of its height below the cut, with no turn or scale, at 0.28s.
3. Proof. Each fragment runs one demonstration by gaining a `.done` class at 1150ms (plus 260ms per fragment): each knowledge source swaps from Indexing to Indexed in turn (0.8s apart, `--d` on its `.swap`; the stagger applies only on the way in, so a replay resets at once), the toggle turns on, the meters fill, the profile's status dot and custom-status bubble pop in.

**The profile's face cycles.** The Discord profile's avatar steps through the faces listed in its `data-faces` attribute (files under `docs/assets/`, any that are missing are skipped) every 2.6s while it's on screen, cross-fading over 0.6s, and the banner takes each face's dominant color (the most common bucket of a 24px sample, mixed 78% into near-black), the way Discord derives a default banner. The conversation's bot avatar is Olisar's own round mark (`docs/assets/olisar-pfp.webp`). Each face is a whole bot: the list lives in a `<script type="application/json" id="bot-faces">` beside the figure, one entry per bot with its picture, name, tag, custom status and About me, and the profile's name, `name#tag` line, status bubble and bio change with the picture. The list is shuffled on every load. A bio renders like Discord's About me (`**bold**` and line breaks, everything else as text) and reserves four lines, so the card keeps its height. The bots, with their owners' own bios: Olisar, <-OMNIBOT->, 1n73rfac3, Everest, bob and ~kaguya~. The conversation's bot is Olisar. The faces are pictures of what a server shows, not the site's ornament, so they're never glass: Olisar's mark, then generic game-style art (a tactical-shooter agent, a sci-fi HUD, a wireframe globe, a friendly face) in `docs/assets/pfp/`, original rather than any game's characters. Every fragment's resting markup is its finished state, and the pre-demo state is written under `.js .frag:not(.done)`, so a page without script shows the result, not the setup.

**Three fragments are live.** The Channels figure's rows are real `<select>`s with the console's own mode labels, and the line under each is the console's per-row sentence, recomputed on change. The Behavior figure's switches are `role="switch"` buttons and its hourly cap a number field (1 to 60). The two are wired the way the bot is: with "Speak up on its own" off, the cap and quiet hours dim and disable, and no channel says it may chime in unprompted; quiet hours off hides its window. Neither has a demonstration, since a demo would fight the visitor's own settings. The Setup figure's hosting cards are a real radiogroup (`role="radiogroup"`, roving `tabIndex`, arrow keys, Space/Enter): picking one swaps the text cell beside it to that option's description (three `data-host-panel` blocks, `aria-live="polite"`) and points the cell's docs link at that option's page. It has no demonstration; local unshared hosting is selected at load, and without script that is the description shown.

On a fine pointer, hovering a figure runs its demonstration again (throttled to 2.5s) and tilts the glass up to 4° and 5° under `perspective(900px)`. The hero copy rises 14px and fades in, staggered 0.08s, 0.2s, 0.3s.

The page is complete without JavaScript. An inline `js` class arms the entrance states; if the module hasn't added `ready` within 3s, the class comes off and everything shows as it is. Print shows everything.

**Reduced motion slows, it doesn't delete.** Lines fade in over 1.4s linear instead of drawing; hero copy and glass fade (1.2s) without travel; the tilt is off; the conversation plays 1.5x slower, without the slide, each message fading over 0.9s; demonstrations still run, at 1400ms; the typing dots and badge spinner slow to 2.4s and 1.6s.

### Download

Every Download is a split button, and its halves press as one: the console's `scale(.97)` press would open a gap at the seam, so the pair scales together (`.98`) and the pressed half darkens. The main half points at `/releases/latest`, which never returns a pre-release or draft, so betas can't reach it; the chevron half (`aria-haspopup="menu"`) opens an ActionMenu listing each build with what it runs on: macOS, "Apple Silicon · macOS 13 or later", and Windows, "64-bit". The script asks the GitHub API for the latest release (cached in `sessionStorage` for an hour) and links the `-arm64.dmg` and `Setup*.exe` assets directly, in the menu and, on macOS or Windows, on the main half, which then reads "Download for macOS" or "Download for Windows"; the visitor's own build carries an `--ok` check in the menu. There's no requirement line under the button: the menu is where compatibility lives. Without script the chevron stays hidden and the button opens the release page. The menu opens on click or ArrowDown, moves on the arrows, and closes on Escape (focus back to the chevron), Tab, or a press outside; it pops in over 140ms (`translateY(-6px) scale(.97)` to rest). The hero copy sits at `z-index: 3` so the menu opens over the conversation. The nav's secondary Download follows the main link. The GitHub star count shows only from 25 stars.

### Decoration never shares space with text

An ornament gets its own room, or is withheld where the content needs it. On the current page that means the hero's lattice lines are masked out behind the headline and its center line is withheld above the button; glass objects sit in figure cells and overlap only the product fragment beside them, never prose; the closing mark sits on a band's line above the heading, not behind it.

---

## Documentation layout

A docs surface is two panes: the section nav and the article. There used to be a third, an "On this page" index on the right, and it was removed: the article's own headings do that job, and the rail's 212px was worth more as article. The mistake either way is letting the rails be the constants and the article be whatever they leave over.

**State the column; derive everything else from it.** Before this rule the console's docs
article was pure residue: 41 characters per line on a 900px window, 55 with a page index, 90
*without* one at the same size, 106 at 1680px. None of those were chosen, and the widest came
where the reader had the most screen.

```css
.docs-shell { grid-template-columns: 230px minmax(0, 1fr); }
/* The pane is capped for the widest reference table (~762px of content), and prose takes the
   same width, so a page's right edge is one line instead of prose stopping short of the
   tables under it. The cap is what keeps a line from running on at wide windows. */
.docs-content { padding: 44px 48px; max-width: 880px; min-width: 0; }
```

Prose used to hold a separate 580px measure inside that column; the owner had it run to the
tables' width instead. If a measure ever comes back, state it in `em`, not `ch` (see the measure
note under **Marketing site**: IBM Plex Sans's zero is 1.33× its average advance, so a `ch`
value overstates a real line by a third).

**Inline `<kbd>` is a key chip.** The one HTML tag the docs source uses, `<kbd>⌘K</kbd>`, renders
as the console's `kbd` chip (at `0.8em` inside docs text) in both renderers, the console's
Markdown and the site generator, instead of printing its tags.

**Read like documentation, not like a settings row.** The article body is 15px at a 1.75 line with 18px between paragraphs; `##` is 20px with 48px above it, `###` 16px with 32px; list items sit 8px apart; callouts, code and tables take 22–26px either side. At the 13.5px / 1.6 / 10px it had before, the Docs page was set like the settings pages around it, and a reader working through a section had no rest between blocks. Tables stay a step under the body at 13px because they are read across, not down. All of it is scoped to `.docs-content .doc`: the same `.doc` renders Markdown in test-chat replies and extension readmes, which want the compact rhythm.

**The nav yields at the width where it starts costing the column.** Below that it becomes a band above the article. Pick the breakpoint by solving for the measure, not by round numbers: the nav goes when its rail plus the app's own sidebar would push the article under ~65 characters. Verify by reading the realized
line length at each step rather than trusting the arithmetic — and remember media queries do
not zoom, so a breakpoint fires at `value / --ui-scale` of effective width.

**A prev/next row wraps.** Two neighbour titles are content, not a fixed pair. `display: flex`
with the default `nowrap` and `min-width: auto` let a long pair push the *document* sideways —
"Create your own" beside "Slash commands & flows" wants 363px, and in a 248px column that was
a real 74px horizontal page scroll. `flex-wrap: wrap` plus `min-width: 0` on the children.

```css
.docs-prevnext { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 12px; }
.docs-prevnext > button { min-width: 0; max-width: 100%; }
```

## Do / Don't

- **Do** structure a page with Sections: a hairline and a heading. **Don't** put a box around a group of settings, and never a box inside a box.
- **Do** reserve the accent for selection, links, focus, and active state — never as a fill for big surfaces.
- **Do** use one **primary** (bright-neutral) button per view; everything else is secondary/ghost.
- **Do** keep motion quiet (.12–.3s, ease-out), and always honour `prefers-reduced-motion` — by **slowing** motion, not deleting it. A spinner with `animation: none` is a static ring that tells the operator nothing; `animation-duration: 1.6s` still says "working".
- **Do** write the tokens: `var(--dur-fast|mid|slow)` and `var(--ease-out)`, not `.12s` and a bare `ease`. Bespoke durations are fine for bespoke moves (a .5s progress fill, a 1.4s press-and-hold) — it's the three canonical values drifting into literals that turns one motion system into twenty-eight.
- **Don't** animate a layout property. `left`, `top`, `width` and `bottom` re-lay out the page on every frame; `transform`, `translate`, `opacity` and `filter` composite on the GPU. The toggle knob travels on `transform`, the toast stack collapses and fans out on `transform`, and the test-chat FAB lifts on `translate` — `translate` specifically, because its `transform` is already spoken for by the press scale, and one property can't carry two jobs without the more specific rule silently eating the other. The setup card's height tween was the one exception, and it went with the card. The toast's height clamp is the exception now: each toast is absolutely positioned, so its height change lays out nothing but itself.
- **Don't** let a press scale go past `.96`. Below that it reads as a bounce rather than a press.
- **Do** give every `div` you attached an `onClick` to a `role`, a `tabIndex`, and a key handler in the same breath — or make it a `<button>`. This is the failure that recurs.
- **Don't** use emoji, bluish-purple gradients, drop shadows on anything that doesn't float, or Title Case headings.
- **Don't** introduce new hues — use the accent or a semantic state.
- **Don't** let a control be named by `title` alone — the tooltip host strips it on focus. See **Button & IconButton**.
- **Do** expect the bot's name to be long and unbreakable. The console calls the bot by its Discord name (`botName()`, up to 32 characters, often no spaces), so it lands in headings, labels, hints and buttons. The body's `break-word` covers text in a box of fixed width. A flex or grid item, or anything centered at its content's width, sizes to its longest word, so it needs `overflow-wrap: anywhere` on that element (see `.dcp-name`, `.mode-legend`, `.login h1`). Keep the name out of single-line rows that truncate, like the Get started steps. Test with `"W".repeat(32)` at 390px.

### Verify before shipping

The build gates on `npm run design-lint` — token use, the spacing scale, radius tokens, button
variants, no native `alert/confirm/prompt`. It cannot see any of the following, so check them
by hand on the surface you touched:

- Body-size text ≥ 4.5:1 **against the lightest ground it lands on**. `--text-2` and `--text-3` both clear it; anything you tint yourself may not.
- Focus visible on every interactive element, including the ones on `--primary-bg`.
- Tab through the whole surface: no control skipped, none trapped, nothing focusable inside a hidden container.
- Every icon-only control has an `aria-label`; every input has a label pointing at it; every switch has a subject.
- The shell at 375px, and the widest table or chart on the surface. Assert `documentElement.scrollWidth === clientWidth` — a visually-hidden `<table>` and an unclamped `min-width: auto` grid child both overflow silently.
- Every mutually exclusive group announces as one: `role="radiogroup"` + `role="radio"` + `aria-checked`, roving `tabIndex`, arrow keys. A styled `.sel` class is not a selected state.
- Leave a dirty page by every route you shipped — tab, server switcher, deep link, reload.
- Read the **realized** line length on a text surface, don't assume it. `scrollWidth` on a `overflow: visible` element is not an overflow oracle either — scroll the page and read `window.scrollX`.
- Reach every page with real data before calling it reviewed. A page the dev fixture can't populate is a page nobody looks at, and it is where the crash will be.
- Call hooks above the `if (loading) return <Spinner />`. A hook that only runs once data arrives changes the hook count between renders, which React treats as fatal — the page dies rather than degrades.
- Probe the element the style is actually on. A focus ring on `.toggle .track` reads as "no focus ring" if you measure `.toggle`, and `.focus()` from a script does not match `:focus-visible` at all — press a real Tab first.
- Break the backend and look again: a dead poll must not render as an idle one, and a failed action must leave something on screen.

---

*Provenance: distilled from the Olisar console front-end (`gcrft123/olisar`, `web/src`). For the full component library, specimen cards, and an interactive console recreation, see the Olisar Design System project this was exported from.*
