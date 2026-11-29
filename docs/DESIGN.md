---
version: alpha
name: AFF4-L Coverage Lab
description: >-
  Visual identity for a forensic test bench that shows which verifier detects
  which metadata mutation in an AFF4-L v1.0 Alpha evidence container. Concrete
  gray surfaces, black ink, one orange signal, wide squared numerals, engraved
  hairlines and dot matrices that always encode data.
colors:
  primary: "#000000"
  on-primary: "#FFFFFF"
  secondary: "#595957"
  tertiary: "#F38A00"
  neutral: "#DFDDD9"
  graphite: "#767674"
  ash: "#BDBDBB"
  hairline-light: "#F8F7F3"
  hairline-dark: "#D2D0CB"
typography:
  display-xl:
    fontFamily: Anybody
    fontSize: 168px
    fontWeight: 800
    lineHeight: 0.86
    letterSpacing: -0.02em
    fontVariation: "'wdth' 150"
  display-lg:
    fontFamily: Anybody
    fontSize: 88px
    fontWeight: 800
    lineHeight: 0.9
    letterSpacing: -0.02em
    fontVariation: "'wdth' 150"
  display-md:
    fontFamily: Anybody
    fontSize: 44px
    fontWeight: 700
    lineHeight: 1
    letterSpacing: -0.01em
    fontVariation: "'wdth' 150"
  headline-lg:
    fontFamily: Anybody
    fontSize: 28px
    fontWeight: 500
    lineHeight: 1.2
    fontVariation: "'wdth' 125"
  headline-md:
    fontFamily: Anybody
    fontSize: 20px
    fontWeight: 500
    lineHeight: 1.25
    fontVariation: "'wdth' 125"
  body-md:
    fontFamily: Anybody
    fontSize: 15px
    fontWeight: 400
    lineHeight: 1.5
    fontVariation: "'wdth' 110"
  body-sm:
    fontFamily: Anybody
    fontSize: 13px
    fontWeight: 400
    lineHeight: 1.45
    fontVariation: "'wdth' 110"
  label-md:
    fontFamily: Anybody
    fontSize: 13px
    fontWeight: 500
    lineHeight: 1
    letterSpacing: 0.01em
    fontVariation: "'wdth' 125"
  label-sm:
    fontFamily: Anybody
    fontSize: 11px
    fontWeight: 400
    lineHeight: 1
    letterSpacing: 0.02em
    fontVariation: "'wdth' 125"
  code-md:
    fontFamily: Martian Mono
    fontSize: 12px
    fontWeight: 400
    lineHeight: 1.7
    fontVariation: "'wdth' 85"
  code-sm:
    fontFamily: Martian Mono
    fontSize: 11px
    fontWeight: 400
    lineHeight: 1.6
    fontVariation: "'wdth' 85"
  hash-lg:
    fontFamily: Martian Mono
    fontSize: 20px
    fontWeight: 600
    lineHeight: 1.2
    fontVariation: "'wdth' 112.5"
rounded:
  none: 0px
  full: 9999px
spacing:
  xs: 4px
  sm: 8px
  md: 16px
  lg: 24px
  xl: 40px
  xxl: 64px
  margin: 40px
  gutter: 24px
  columns: 12
  row-display: 96px
  row-compact: 44px
  bar: 88px
  sidebar: 248px
components:
  sidebar:
    backgroundColor: "{colors.neutral}"
    textColor: "{colors.primary}"
    typography: "{typography.label-md}"
    width: "{spacing.sidebar}"
  menu-bar:
    backgroundColor: "{colors.neutral}"
    textColor: "{colors.primary}"
    typography: "{typography.label-md}"
    height: "{spacing.bar}"
  nav-item:
    backgroundColor: "{colors.neutral}"
    textColor: "{colors.secondary}"
    typography: "{typography.label-md}"
  nav-item-active:
    backgroundColor: "{colors.neutral}"
    textColor: "{colors.primary}"
    typography: "{typography.label-md}"
  segmented-control:
    backgroundColor: "{colors.on-primary}"
    textColor: "{colors.primary}"
    typography: "{typography.label-md}"
    rounded: "{rounded.none}"
    height: 44px
  segmented-control-active:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.on-primary}"
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.on-primary}"
    typography: "{typography.label-md}"
    rounded: "{rounded.none}"
    height: 44px
    padding: 20px
  button-secondary:
    backgroundColor: "{colors.on-primary}"
    textColor: "{colors.primary}"
    typography: "{typography.label-md}"
    rounded: "{rounded.none}"
    height: 44px
    padding: 20px
  button-icon:
    backgroundColor: "{colors.on-primary}"
    textColor: "{colors.primary}"
    rounded: "{rounded.none}"
    size: 36px
  input-field:
    backgroundColor: "{colors.on-primary}"
    textColor: "{colors.primary}"
    typography: "{typography.code-md}"
    rounded: "{rounded.none}"
    height: 40px
    padding: 12px
  list-row:
    backgroundColor: "{colors.neutral}"
    textColor: "{colors.primary}"
    typography: "{typography.body-md}"
    height: "{spacing.row-display}"
  table-row:
    backgroundColor: "{colors.neutral}"
    textColor: "{colors.primary}"
    typography: "{typography.body-sm}"
    height: "{spacing.row-compact}"
  unit-label:
    backgroundColor: "{colors.neutral}"
    textColor: "{colors.secondary}"
    typography: "{typography.label-sm}"
  status-detected:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.on-primary}"
    rounded: "{rounded.full}"
    size: 20px
  status-missed:
    backgroundColor: "{colors.tertiary}"
    textColor: "{colors.primary}"
    rounded: "{rounded.full}"
    size: 20px
  status-error:
    backgroundColor: "{colors.on-primary}"
    textColor: "{colors.primary}"
    rounded: "{rounded.full}"
    size: 20px
  status-unsupported:
    backgroundColor: "{colors.neutral}"
    textColor: "{colors.secondary}"
    rounded: "{rounded.full}"
    size: 20px
  numeral-loud:
    textColor: "{colors.primary}"
    typography: "{typography.display-xl}"
  numeral-quiet:
    textColor: "{colors.graphite}"
    typography: "{typography.display-xl}"
  numeral-outline:
    textColor: "{colors.graphite}"
    typography: "{typography.display-xl}"
  run-strip-baseline:
    backgroundColor: "{colors.ash}"
    height: 2px
  hash-value:
    backgroundColor: "{colors.neutral}"
    textColor: "{colors.primary}"
    typography: "{typography.hash-lg}"
  code-viewer:
    backgroundColor: "{colors.neutral}"
    textColor: "{colors.primary}"
    typography: "{typography.code-md}"
  diff-line-changed:
    backgroundColor: "{colors.tertiary}"
    textColor: "{colors.primary}"
    typography: "{typography.code-md}"
  diff-line-original:
    backgroundColor: "{colors.on-primary}"
    textColor: "{colors.primary}"
    typography: "{typography.code-md}"
  divider:
    backgroundColor: "{colors.hairline-light}"
    height: 1px
  divider-shade:
    backgroundColor: "{colors.hairline-dark}"
    height: 1px
---

# AFF4-L Coverage Lab

## Overview

AFF4-L Coverage Lab is a test bench for digital forensics research. It builds
reference evidence containers, changes one metadata element at a time, runs
several verifiers against each changed container and records whether the
change was detected. The people reading it are a researcher and an examiner,
so the interface has to read like a measuring instrument: flat, exact and
quiet, with nothing that looks like marketing.

The look is a slab of cast concrete with black ink printed on it. Numbers are
the loudest thing on every screen and are set very wide and very heavy.
Everything else stays small and lowercase. There is exactly one color, an
orange signal, and it has exactly one meaning: this is where a verifier let a
change through, or where a digest or signature no longer holds. If nothing is
wrong, a screen is entirely gray, black and white.

Dots are the second motif. A dot is one fact: one bit of a digest, one run,
one cell of the coverage matrix. Dots are never decoration.

## Colors

Four working colors and five supporting tones. No red and no green anywhere,
so the interface cannot be read by hue alone.

- **Primary, ink (#000000):** All text that carries a value, the loudest
  numerals, filled status dots, primary buttons and the active segment of a
  segmented control. Pure black, not a tinted near-black.
- **On-primary, paper (#FFFFFF):** Text on ink, plus the few raised controls:
  the inactive segment, secondary buttons, icon buttons and input fields.
- **Secondary, label gray (#595957):** Captions, unit labels, inactive
  navigation and metadata. It is the lightest gray allowed for normal-size
  text on concrete.
- **Tertiary, signal (#F38A00):** The single accent. Used only as a fill or a
  mark for "Missed", "Mismatch" and "Invalid", with ink text on top. Never used as a text
  color and never used for decoration, branding or hover states.
- **Neutral, concrete (#DFDDD9):** The one surface. Every screen, panel and
  row sits on it.
- **Graphite (#767674):** Large marks only: the second tier of oversized
  numerals, the outline of third tier numerals, unset bits in a digest grid
  and the "Not supported" ring. Too light for normal-size text.
- **Ash (#BDBDBB):** Dotted baselines and disabled marks. Decorative weight;
  it never carries a value.
- **Hairline-light (#F8F7F3) and hairline-dark (#D2D0CB):** Always used as a
  pair, dark above light, to draw a line that looks engraved into the
  concrete.

## Typography

Two families. **Anybody** carries every word and every count, and its width
axis does the work that a second display family would normally do.
**Martian Mono** carries anything a person might need to compare character by
character.

- **Display (display-xl, display-lg, display-md):** Anybody at width 150 and
  weight 700 to 800. Counts, percentages and durations. Always tabular in
  intent: pad counts to two digits (06, 17, 28) so stacked numerals align.
- **Headlines (headline-lg, headline-md):** Anybody at width 125, weight 500.
  Container names, page titles and panel titles.
- **Body and labels (body-md, body-sm, label-md, label-sm):** Anybody at width
  110 to 125. Unit labels are lowercase and sit at the top right of the number
  they describe.
- **Code and hashes (code-md, code-sm, hash-lg):** Martian Mono. File names,
  digests, timestamps, Turtle source, commands and log output. Digests are
  lowercase hex in groups of four characters.

Use the font's own width axis. Never stretch or squash glyphs with a
transform. Use at most three weights on one screen.

## Layout

Navigation is a fixed sidebar on the left, 248px wide, on concrete, separated
from the content by the engraved hairline. From the top:
- The mark and product name, in an 88px row.
- The five workflow pages as numbered items, in the order the work is done:
  1 Containers, 2 Mutations, 3 Runs, 4 Coverage, 5 Diff.
- An engraved hairline.
- Method, then Account and Admin for signed-in users (Admin only for admins),
  or Sign in and Create account for visitors.
The sidebar holds no other controls.

The content to the right of the sidebar uses a fixed 12 column grid with a
40px outer margin and 24px gutters, designed for desktop widths from 1280px.
Below 1024px the sidebar is replaced by an 88px menu bar spanning the full
width: the mark and name on the left, a "Menu" button on the right. The button
opens the same navigation as a drawer that pushes the content down.

Content is built from full-width rows separated by engraved hairlines rather
than from cards. Two row heights exist: 96px for rows that end in a display
value or a digest, and 44px for dense tables. Spacing follows a 4px scale (4,
8, 16, 24, 40, 64). Text aligns left, numerals and digests align right, unit
labels hang at the top right of their row.

Each screen has one loud region where display numerals live, and it is placed
on the right so the eye lands on names first and the verdict second.

## Elevation & Depth

Completely flat. No shadows, no blur, no gradients, no overlays with
transparency. Separation comes from three things only: the engraved hairline
pair, the jump from concrete to paper on controls that can be pressed, and the
jump from label gray to ink. A drawer or expanded row pushes content down
instead of floating above it.

## Shapes

Every rectangle has square corners: panels, buttons, inputs, segments, table
cells and diff lines. The only round shape is the dot, used for status marks,
digest grids, run markers and the active navigation marker. Icon strokes are
1.5px and squared. Dotted lines use round dots on an even pitch.

## Motion & Micro-interaction

Motion confirms an action and then stops. Segments, dots and buttons change
state in 120ms with `ease-out`. An expanded row or drawer opens in 240ms with
`cubic-bezier(0.2, 0, 0, 1)` and closes in 160ms with
`cubic-bezier(0.3, 0, 1, 1)`. When a run finishes, its dot in the matrix
fills once. Nothing loops, nothing pulses and the signal color never blinks.
With `prefers-reduced-motion`, every change is instant.

## Voice & Content Strategy

- **Tone of voice:** Exact, plain and neutral. The interface reports what was
  measured and never judges a verifier. "Missed" is a result, not a failure of
  the tool's authors. No exclamation marks.
- **Capitalization:** Sentence case for titles, buttons and navigation.
  Lowercase for unit labels (runs, detected, missed, ms). File names and
  digests keep their original case.
- **Terminology:** "container" (never "image" or "archive"), "verifier" (never
  "tool" or "scanner"), "mutation" (never "attack" or "tampering"), "run" for
  one verifier executed once on one mutated container, "member" for a file
  inside a container. The four results are always "Detected", "Missed",
  "Error" and "Not supported". A digest comparison is "Match" or "Mismatch". A
  signature or certificate chain is "Valid" or "Invalid".
- **Button and action labels:** A verb and its object: "Run mutation",
  "Export CSV", "Re-run", "Open diff", "Add container". The label stays the
  same in the confirmation that follows.
- **Empty, loading, and error states:** An empty page says what belongs there
  and offers the action that fills it, for example "No runs yet. Run a
  mutation to see results here." An error names the step that failed and the
  exit code, then offers "Re-run".
- **Numbers, dates, and units:** Timestamps as `YYYY-MM-DD HH:MM:SS` in 24
  hour time. Durations with a space before the unit (`412 ms`, `1.8 s`).
  Counts padded to two digits in display sizes. Percentages without decimals.
  Sizes in binary units with one decimal (`4.2 MB`).

## Components

- **Sidebar:** Mark, product name, the five numbered workflow items, a
  hairline, then the account items (Layout). Each workflow item shows its step
  number in code-sm label gray before the label. The active page is ink with a
  6px ink dot after the label; the others are label gray. Every item is at
  least 44px tall.
- **Menu bar:** Below 1024px only: mark, product name and a secondary "Menu"
  button that opens the sidebar's items as a drawer.
- **Segmented control:** Two or three square segments that touch. Active is
  ink with paper text, inactive is paper with ink text. Used for the hash
  algorithm and the signature form. It sits in the header of the pages whose
  content it changes, under a visible label ("Hash algorithm", "Signature
  form"), never in the navigation.
- **Buttons:** Primary is an ink rectangle with paper text, one per screen.
  Secondary is paper with ink text. The icon button is a 36px paper square
  with a plus or an arrow drawn in ink.
- **Display row:** A 96px row with a small gray label above a name on the
  left, and a display value or digest on the right with its unit label at the
  top right. Rows are separated by the engraved hairline.
- **Status mark:** A 20px dot, always followed or accompanied by its word.
  Detected is a solid ink dot. Missed is a solid signal dot with an ink
  center. Error is a paper dot with an ink ring and a diagonal bar. Not
  supported is an empty graphite ring. The four differ in shape, not only in
  color.
- **Coverage matrix:** Mutations as rows, verifiers as columns, one status
  mark per cell at 28px. Row and column headers are text; the cells never
  contain text.
- **Tonal numeral stack:** Three stacked display-xl counts that grow in
  presence from context to verdict: outlined in graphite with no fill, solid
  graphite, solid ink. The ink count is always the figure the reader should
  act on, and each count repeats in normal text elsewhere on the screen.
- **Digest grid:** A SHA-256 digest drawn as a 16 by 16 grid of dots, one dot
  per bit: a 7px ink dot for 1 and a 3px graphite dot for 0. When two digests
  are compared, bits that differ are drawn as 7px signal dots on the second
  grid.
- **Run strip:** A dotted ash baseline with one mark per run in time order,
  using the status marks at 14px.
- **Code viewer and diff:** Martian Mono on concrete with gray line numbers.
  In a diff, the original line sits on paper and the changed line on signal,
  both with ink text.
- **Input field:** A paper rectangle with ink text in Martian Mono and a gray
  label above it.

## Do's and Don'ts

- Do keep the signal color for "Missed", "Mismatch" and "Invalid" only.
- Do pair every status mark with its word at least once per view.
- Do set every digest, file name and timestamp in Martian Mono.
- Do draw dividers as the dark and light hairline pair.
- Do repeat any value shown in graphite somewhere in ink or label gray.
- Don't use signal as a text color; its contrast on concrete is too low.
- Don't use red, green, gradients, shadows, blur or rounded rectangles.
- Don't add dots, grids or dotted lines that do not stand for data.
- Don't write labels in all caps or stretch type with a transform.
- Don't place more than one primary button or one tonal numeral stack on a
  screen.
