# Review Guidelines

Failure in this repo means broken portfolio routing, lightbox/modal scroll-lock
bugs, mobile or desktop horizontal overflow, missing/broken artwork assets,
accessibility regressions, or leaked secrets. Those are always important.

- Cite a specific file and line number as evidence for every behavioral bug claim.
- When a bug is part of a repeated pattern, call out every affected occurrence.
- When `Navbar`, `Footer`, modal/lightbox, or Framer Motion code changes, check
  mobile viewport overflow, `react-remove-scroll` lock/unlock behavior, and
  animation settle states.
- Skip lockfiles, `dist/`, and formatting or lint issues CI already checks.
- Mark style and naming suggestions as `Nit` and report at most 5 per review.
