# AGENTS.md

**Thunder-Art** is a personal art portfolio web application. The frontend lives
in `thunder-web/` (React 19, Vite 8, TypeScript 5.9, Tailwind CSS v4, Framer
Motion, React Router 7; Netlify config at `thunder-web/netlify.toml`).

## Commands (run from repository root)

- `npm run dev` — Start local Vite dev server (`http://localhost:5173`)
- `npm run lint` / `npm run lint:fix` — Run ESLint across `thunder-web`
- `npm run format:check` / `npm run format` — Check or apply Prettier formatting
- `npm test` — Run Vitest unit tests (`happy-dom`)
- `npm run build` — Build production bundle with Vite
- `npm run test:e2e` — Run Playwright Chromium E2E tests (auto-starts or reuses port 5173)

## Verification & Standards

- Run `npm run lint`, `npm test`, and `npm run build` before finishing code changes. For UI, layout, routing, styling, or animation changes, also run `npm run test:e2e` and follow `.agents/skills/ui-verify/SKILL.md`.
- Formatting is enforced on commit via Husky + `lint-staged` (Prettier).
- Never commit `.env` files, credentials, private keys, or API tokens (enforced in CI by TruffleHog, Trivy, and CodeQL).
- When pausing an unfinished multi-step task, leave a concise handoff (goal, completed work, failing checks/blockers, and exact next step) in a local handoff note or your final response so the next session starts clean.
