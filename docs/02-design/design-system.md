# Design System

- **Related:** [`ux-product-design.md`](ux-product-design.md), [`user-flows.md`](user-flows.md),
  [`../01-product/prd.md`](../01-product/prd.md)

The visual and interaction system for the VoiceOps control plane. The goal is a
professional, trustworthy enterprise SaaS product — clinics handle sensitive
health data, so the interface should feel calm, precise, and legible.

## Aesthetic

- **Professional enterprise SaaS.** Strong hierarchy, neutral surfaces, restrained
  accent colour, subtle borders, consistent spacing. Content and status first;
  decoration last.
- **Business-first.** Users configure goals, rules, knowledge, and tools without
  seeing STT/LLM/TTS/SIP internals unless they enter an advanced section.

## Colour

- **Primary: indigo.** Used for primary actions, active navigation, and focus
  states. Applied sparingly so it signals action, not decoration.
- **Neutrals** carry most surfaces (backgrounds, cards, borders, text).
- **Semantic colours** for status and outcomes (see badges below): success,
  warning, danger, and informational/neutral.
- **Light and dark themes** are both first-class. Define colours as tokens
  (e.g. `--color-primary`, `--color-surface`, `--color-danger`) that resolve per
  theme; components reference tokens, never raw hex values.
- Meet contrast requirements in both themes (see accessibility).

## Typography

- A clean, highly legible sans-serif UI typeface with a clear type scale
  (display / heading / body / caption).
- The typeface and fallbacks **must render Latin, Telugu, and Devanagari
  (Hindi) scripts** well; see India-language display below.
- Use tabular figures for numeric columns (duration, cost, counts) so tables align.

## Components

- **Cards** — group related configuration and status (agent cards, tool cards,
  KPI tiles). One purpose per card.
- **Tables** — dense operational data (calls, usage). Sortable, filterable,
  keyboard-navigable, with tabular figures and clear column headers.
- **Tabs** — segment a detail screen (Agent Detail: Overview / Configuration /
  Workflow / Tools / Knowledge / Calls / Analytics).
- **Side panels** — contextual detail or quick edit without leaving the list
  (e.g. inspect a turn, edit a tool).
- **Badges** — compact status/outcome indicators with consistent semantics:
  - **Status:** Active, Draft, Paused, Failed, Healthy, Degraded.
  - **Call outcomes:** Successful, Failed, Transferred, Abandoned (plus configured
    outcomes) — aligned with
    [`calls-monitoring.md`](../01-product/feature-specs/calls-monitoring.md) (FR-073).
  - **Ingestion:** Queued, Processing, Ready, Failed
    ([`knowledge-management.md`](../01-product/feature-specs/knowledge-management.md)).
  - Colour + text + icon together carry meaning (never colour alone).

## Interaction states

- Every interactive element has visible **hover**, **focus**, **active**, and
  **disabled** states.
- Every screen defines **loading**, **empty**, and **error** states (shared
  definition of done). Empty states explain the next step; errors identify the
  affected component (telephony / STT / LLM / TTS / tool / RAG / database).
- Destructive and high-risk actions use a distinct danger treatment and require
  explicit confirmation.

## Accessibility basics

- **Keyboard-first:** full keyboard navigation, logical focus order, visible focus
  rings.
- **Labels:** every form control has a persistent, programmatic label; errors are
  associated with their field.
- **Contrast:** meet WCAG AA contrast for text and essential UI in both themes.
  Full conformance requires manual testing with assistive technologies.
- **Semantics:** meaningful headings, landmarks, and table headers; status changes
  announced to screen readers.
- **Meaning beyond colour:** pair colour with text/icons on all badges and alerts.

## India-language display considerations

The product is India-first with Telugu, Hindi, Indian English, and code-switching
as first-class ([ADR-0001](../04-decisions/ADR-0001-language-scope.md)). The UI
must display all of these faithfully.

- **Script rendering.** Ensure fonts and fallbacks correctly render **Telugu** and
  **Devanagari (Hindi)** — including complex conjuncts and combining marks. Do not
  assume a Latin-only font stack.
- **Code-mixed text.** A single transcript turn may mix scripts (e.g. "Doctor
  gaaru available unnara today?"). Text runs, line-breaking, and copy/select must
  handle mixed Latin + Indic within one line without clipping or reordering.
- **Line height & spacing.** Indic scripts need adequate line height for stacked
  marks; give transcript and content views generous vertical rhythm.
- **Truncation.** Truncate on grapheme boundaries, never mid-cluster, so
  characters are never broken; prefer wrapping for transcripts.
- **Language tagging.** Tag text runs with their language where known (helps
  rendering, accessibility, and search) — the runtime records language per call
  and per turn (ADR-0001).
- **Numerals & currency.** Costs are in **INR**; format consistently with tabular
  figures.

## Consistency rules

- Components reference design tokens, not hard-coded values.
- Status/outcome semantics are defined once here and reused everywhere.
- The visual language stays consistent across all
  [screens](ux-product-design.md); new screens compose existing components rather
  than introducing new patterns.
