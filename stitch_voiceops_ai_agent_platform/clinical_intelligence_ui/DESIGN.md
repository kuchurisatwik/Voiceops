---
name: Clinical Intelligence UI
colors:
  surface: '#f8f9ff'
  surface-dim: '#cbdbf5'
  surface-bright: '#f8f9ff'
  surface-container-lowest: '#ffffff'
  surface-container-low: '#eff4ff'
  surface-container: '#e5eeff'
  surface-container-high: '#dce9ff'
  surface-container-highest: '#d3e4fe'
  on-surface: '#0b1c30'
  on-surface-variant: '#464555'
  inverse-surface: '#213145'
  inverse-on-surface: '#eaf1ff'
  outline: '#777587'
  outline-variant: '#c7c4d8'
  surface-tint: '#4d44e3'
  primary: '#3525cd'
  on-primary: '#ffffff'
  primary-container: '#4f46e5'
  on-primary-container: '#dad7ff'
  inverse-primary: '#c3c0ff'
  secondary: '#006a61'
  on-secondary: '#ffffff'
  secondary-container: '#86f2e4'
  on-secondary-container: '#006f66'
  tertiary: '#3130c0'
  on-tertiary: '#ffffff'
  tertiary-container: '#4b4dd8'
  on-tertiary-container: '#d9d8ff'
  error: '#ba1a1a'
  on-error: '#ffffff'
  error-container: '#ffdad6'
  on-error-container: '#93000a'
  primary-fixed: '#e2dfff'
  primary-fixed-dim: '#c3c0ff'
  on-primary-fixed: '#0f0069'
  on-primary-fixed-variant: '#3323cc'
  secondary-fixed: '#89f5e7'
  secondary-fixed-dim: '#6bd8cb'
  on-secondary-fixed: '#00201d'
  on-secondary-fixed-variant: '#005049'
  tertiary-fixed: '#e1e0ff'
  tertiary-fixed-dim: '#c0c1ff'
  on-tertiary-fixed: '#07006c'
  on-tertiary-fixed-variant: '#2f2ebe'
  background: '#f8f9ff'
  on-background: '#0b1c30'
  surface-variant: '#d3e4fe'
typography:
  display-lg:
    fontFamily: Inter
    fontSize: 36px
    fontWeight: '700'
    lineHeight: 44px
    letterSpacing: -0.02em
  headline-lg:
    fontFamily: Inter
    fontSize: 24px
    fontWeight: '600'
    lineHeight: 32px
    letterSpacing: -0.01em
  headline-md:
    fontFamily: Inter
    fontSize: 20px
    fontWeight: '600'
    lineHeight: 28px
  body-lg:
    fontFamily: Inter
    fontSize: 16px
    fontWeight: '400'
    lineHeight: 24px
  body-md:
    fontFamily: Inter
    fontSize: 14px
    fontWeight: '400'
    lineHeight: 20px
  label-md:
    fontFamily: Inter
    fontSize: 12px
    fontWeight: '500'
    lineHeight: 16px
    letterSpacing: 0.02em
  mono-sm:
    fontFamily: jetbrainsMono
    fontSize: 12px
    fontWeight: '400'
    lineHeight: 16px
rounded:
  sm: 0.25rem
  DEFAULT: 0.5rem
  md: 0.75rem
  lg: 1rem
  xl: 1.5rem
  full: 9999px
spacing:
  unit: 4px
  container-padding: 24px
  stack-gap: 16px
  section-margin: 32px
  sidebar-width: 280px
---

## Brand & Style

The design system is engineered for **VoiceOps**, a B2B SaaS platform operating at the intersection of healthcare and artificial intelligence. The brand personality is rooted in **Reliability, Clarity, and Precision**, essential for winning the trust of medical clinic owners and operations managers in the Indian market.

The visual style follows a **Modern Corporate** aesthetic, drawing inspiration from high-end technology leaders like Stripe and Vercel. It utilizes an "Atmospheric Surface" approach—employing subtle background tints, soft layered shadows, and generous whitespace to maintain a sense of calm even when displaying dense operational data. 

To ensure compliance with DPDP (India) and patient privacy standards, the UI uses "Secure Visual Cues," such as distinct iconography and muted background washes for sections containing Protected Health Information (PHI).

## Colors

This design system utilizes a foundation of **Deep Indigo (#4F46E5)** to represent stability and institutional authority. A **Teal (#0D9488)** accent is used for growth-oriented metrics and interactive elements that don't require the weight of the primary brand color.

The neutral palette is strictly professional, using Slate grays to prevent the interface from feeling "cold."
- **Surfaces:** Use `#FFFFFF` for primary cards and `#F8FAFC` for page backgrounds to create subtle contrast.
- **Borders:** Use a consistent `Slate-200` (#E2E8F0) for structural lines to maintain a lightweight feel.
- **Privacy Contexts:** Areas handling sensitive patient data should be wrapped in a very subtle `#F1F5F9` container with a "Locked" icon indicator to signify DPDP-compliant zones.

## Typography

The system relies exclusively on **Inter** for its neutral, highly legible characteristics, which are vital for a dashboard-heavy environment. 

- **Hierarchy:** Use `display-lg` only for top-level dashboard titles. `headline-md` is the standard for card titles.
- **Data Density:** For tabular data and log exports (common in voice operations), use `body-md` to maximize information per screen.
- **Technical Contexts:** Use **JetBrains Mono** for AI prompt configurations or raw log strings to distinguish machine-generated content from human UI.
- **Mobile scaling:** On mobile devices, `display-lg` should step down to 28px to prevent excessive wrapping in the vertical sidebar layout.

## Layout & Spacing

The layout follows a **Fixed Sidebar / Fluid Content** model. The sidebar remains at a constant `280px` to house the workspace switcher and primary navigation, while the main content area expands to fill the viewport.

- **Grid:** Use a 12-column grid for desktop views with `24px` gutters.
- **Rhythm:** All spacing is based on a `4px` baseline. Primary sections should be separated by `32px` (Space-8).
- **Responsive Behavior:** 
  - **Desktop (1280px+):** Full sidebar + content.
  - **Tablet (768px - 1279px):** Sidebar collapses to icons only (64px); margins reduce to 16px.
  - **Mobile (<768px):** Sidebar becomes a bottom navigation bar or a full-screen drawer; content uses a single-column stack.

## Elevation & Depth

This design system uses **Layered Tonal Surfaces** rather than heavy shadows to denote hierarchy.

- **Level 0 (Base):** `#F8FAFC` — used for the main background.
- **Level 1 (Card):** `#FFFFFF` with a 1px border (#E2E8F0) and a very soft 4px blur shadow at 2% opacity.
- **Level 2 (Active/Floating):** Used for dropdowns and workspace switchers. Increase shadow blur to 12px and opacity to 8% to create a distinct "lift."
- **Interactions:** Hover states on interactive cards should result in the border color shifting to the primary Indigo at 20% opacity, rather than a shadow increase. This keeps the B2B interface feeling snappy and systematic.

## Shapes

The shape language is defined by **Soft Geometric Precision**. 

- **Primary Radius:** `8px` (rounded-md) for buttons, input fields, and small components.
- **Container Radius:** `12px` (rounded-lg) for main dashboard cards and side panels.
- **Large Radius:** `24px` for "pill" tags or specialized "Patient Profile" badges.
- **Exceptions:** Checkboxes and radio buttons should maintain a strict `4px` radius to feel professional and aligned with the "Inter" typeface's geometric clarity.

## Components

### Buttons & Controls
- **Primary Button:** Solid Indigo (#4F46E5) with white text. Use `8px` radius. 
- **Secondary Button:** White background with `Slate-200` border. Text in `Slate-700`.
- **Workspace Switcher:** A specialized component at the top of the sidebar. It should include the clinic’s logo, name, and a "chevron-down" for account switching.

### Data Tables
- Use a "ghost" header style: `Label-md` text in `Slate-500` with a subtle bottom border.
- Row hover states are essential; use a `#F1F5F9` background fill.
- Action items (Edit/View) should be hidden until row hover to reduce visual noise.

### Cards & Side Panels
- **Dashboard Cards:** Must include a standard `16px` internal padding. 
- **Side Panels (Drawers):** Used for viewing specific call transcripts or patient details. These slide in from the right, covering 40% of the screen, utilizing a heavy backdrop blur (12px) on the main content.

### Inputs
- **Search:** A prominent search bar in the top navigation is required for finding patient records or specific AI call logs.
- **Status Chips:** Use high-contrast colors with low-opacity backgrounds (e.g., Success Green text on 10% Green background) for "Completed," "In-Progress," or "Failed" call statuses.