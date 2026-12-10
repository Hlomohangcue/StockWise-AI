# Phase 8 Review — Field-Level Validation and Accessibility

**Date:** 2026-12-08
**Scope:** Product create/edit and stock-operation validation feedback, assistive-technology associations, keyboard focus, and regressions to existing inventory guards/workflows.

## Review findings

- Product client validation covers required SKU/name/unit/prices, category length, decimal price syntax/precision/range, and nonnegative whole-number planning fields. Errors are keyed by field and shown adjacent to controls.
- Stock validation covers required positive quantities, adjustment target including zero, up to three decimal places, required adjustment reason, and reason/reference length. The product is supplied by the details route; the operation form has no product selector.
- Inputs preserve their existing accessible labels and native required/input-mode semantics. Each field message has a unique ID and is referenced by `aria-describedby`; `aria-invalid` is present only while an error remains. Submission focuses the first invalid field. Correcting a field revalidates and clears its error when valid.
- Recognized backend 422 field prefixes map to their input. Unknown details remain in a general alert; server field errors also remain in a summary. Stock-operation 422 returns from review to the editable form with entered values retained. Uncertain outcomes still use provider-backed persisted guards and disable operations until reconciliation.
- CSS supplies visible keyboard focus and inline error text that does not rely on color alone. Automated tests assert associations, focus, error correction, and preserved stock-operation behavior. Browser/screen-reader testing was not performed.

## Verification observed

- `frontend`: `node_modules/.bin/vitest.cmd run --configLoader runner` — exit 0; 90 tests passed across 3 files.
- `frontend`: `npm.cmd run lint` — exit 0; no Oxlint diagnostics.
- `frontend`: `node_modules/.bin/vite.cmd build --configLoader runner` — exit 0; 59 modules transformed and production bundles emitted.
- Repository: `git diff --check -- frontend docs/codex-evidence` — exit 0 after this document was added; Git emitted only LF-to-CRLF normalization warnings for modified Markdown (T-018d).

An initial focused selection had 3 failures due repeated summary/inline text matching and stock 422 errors remaining in the review-only display. Tests now assert both visible messages and the panel returns to the editable form for 422 correction. The corrected focused selection passed; the App tests passed 66 and the full frontend suite passed 90. API behavior was mocked; no live backend, browser E2E, or database was used.

## Disposition

Field-level validation and keyboard/accessibility affordances are implemented in the approved frontend scope. Screen-reader and real-browser behavior remains unverified. Phase 1–7 evidence and release status are preserved.
