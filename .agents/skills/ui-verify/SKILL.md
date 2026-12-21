---
name: ui-verify
description: >-
  Use this skill after modifying UI components, pages, styles, routing, or
  animations in Thunder-Art to run the Builder -> Critic verification loop
  (lint, unit tests, production build, Playwright E2E, and visual browser review).
---

# Thunder-Art UI Verification (Builder → Critic)

Run these gates sequentially from the repository root after any UI, layout,
styling, routing, or animation change. Do not report the task done until every
applicable gate passes or any remaining blocker is clearly documented.

## Steps

1. **Static & Unit Gate**
   Run from the repository root:

   ```bash
   npm run lint && npm test && npm run build
   ```

   Confirm ESLint reports no errors, all Vitest (`happy-dom`) tests pass, and
   the Vite production build succeeds cleanly.

2. **Automated E2E Gate**
   Run the Playwright Chromium suite (auto-starts or reuses `http://localhost:5173`):

   ```bash
   npm run test:e2e
   ```

   This verifies `thunder-web/e2e/homepage.spec.ts` and
   `thunder-web/e2e/ui-ux.spec.ts`.

3. **Independent Critic Pass** (for visual, layout, responsive, or animation changes)
   Ensure `npm run dev` is serving `http://localhost:5173` (start it in the
   background if it is not already running), then delegate to the `browser`
   subagent as an **independent, skeptical evaluator** (never self-grade UI work
   from code alone). Grade live rendered pages at both:
   - **Desktop** (`1440x900`)
   - **Mobile** (`390x844`)

   Pass/fail criteria:
   - Zero console errors, uncaught exceptions, failed network requests, or broken images.
   - No horizontal overflow or clipped/overlapping elements on desktop or mobile.
   - Real interactive flows work end-to-end (navigation, modals/lightboxes with `react-remove-scroll` scroll lock, keyboard dismiss/focus behavior, and Framer Motion transitions settling cleanly).
   - Visual polish, hierarchy, spacing, typography, and contrast match the existing Thunder-Art portfolio aesthetic.

4. **Fix & Re-verify**
   If any gate or critic check fails, fix the root cause and re-run the failing
   gate(s) (plus any affected checks) before finishing.

5. **Report**
   Summarize:
   - Exact commands executed and pass/fail status.
   - Desktop and mobile critic findings (or why the browser pass was skipped for non-visual changes).
   - Any fixes made during verification or remaining caveats.
