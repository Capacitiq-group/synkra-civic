# ADR-001: Repurpose the synkra-civic repository for the Civic platform

- **Status:** Accepted
- **Date:** 2026-12-16
- **Deciders:** Synkra engineering
- **Related PR:** PR-001 (`feat/001-monorepo-restructure`)

## Context

This repository previously hosted "Synkra Business Utilities": a stateless,
no-account FastAPI service offering free tools (QR generator, image/file
compressors and converters, background remover, CSV cleaner, email signature
generator, invoice/quotation/purchase-order/receipt generators). It described
itself as an acquisition/SEO layer for Synkra and documented PocketBase
instances via the `synkra-os` repository.

The product direction has changed: Synkra is building a **multi-tenant
civic platform** (resident issue reporting, municipal staff case management,
field operations, dashboards, SLA-driven workflows). The utilities service is
not that product, and its architecture (stateless, no accounts, no database)
contradicts the platform's requirements (tenancy, identity, audit, case
aggregate, evidence storage).

We decided to **reuse this repository** (rather than create a new one) and
restructure it as the Synkra Civic monorepo, keeping only the utilities code
that the platform can genuinely reuse.

## Decision

1. The repository is repurposed as the Synkra Civic monorepo with the
   structure in the root `README.md` (apps/backend, three web apps, shared
   packages, infra, docs).
2. The old utilities API is deleted. The full keep/move/delete classification
   is recorded in the PR-001 description; the summary below is authoritative.
3. PocketBase references and the `synkra-os` architecture pointer are removed.
   Civic will own its identity and data (see ADR-002).
4. Reusable utilities move to `packages/shared-python` (package
   `synkra_shared`), refactored from request handlers into pure library
   functions with new tests.

### Kept (moved into `packages/shared-python`)

| Kept code | Old location | New location |
| --- | --- | --- |
| Image compression (JPEG/WEBP quality, PNG compress level) | `backend/app/routers/image_compress.py` (handler logic) | `synkra_shared/imaging.py` |
| Image conversion (JPEG/PNG/WEBP) | `backend/app/routers/image_convert.py` (handler logic) | `synkra_shared/imaging.py` |
| Resize / thumbnail (aspect-preserving, no upscale) | — (was implicit; now an explicit, tested helper) | `synkra_shared/imaging.py` |
| QR payload building (URL/email/phone/WhatsApp/WiFi/vCard), PNG/SVG rendering, centre-logo compositing | `backend/app/routers/qr.py` (handler logic) | `synkra_shared/qr.py` |
| SSRF-guarded remote fetch | `backend/app/core/safe_fetch.py` | `synkra_shared/safe_fetch.py` |

### Deleted, and why

| Deleted | Reason |
| --- | --- |
| `routers/invoice.py`, `quotation.py`, `purchase_order.py`, `receipt.py`, `core/documents/*` | Invoice/quote generators — product line retired; the document renderer was template-specific, not a generic PDF helper |
| All other routers (background remove, CSV clean, email signature, file compress/convert) and `main.py`, `config.py` | Stateless utility endpoints and their wiring — not part of the civic product |
| PDF compression and PDF→images helpers (PyMuPDF-based) | **AGPL-3.0 dependency.** PyMuPDF (fitz) is AGPL-3.0; this repository must not carry AGPL dependencies (ground rule 2). No acceptable-licence replacement provides equivalent image downsampling/rasterisation, so the functions are deleted rather than vendored on a non-compliant stack. A generic PDF helper may be re-implemented later from scratch on an allowed licence (e.g. pypdf, BSD) if a concrete need appears. |
| `core/security.py` (upload validation), `core/cleanup.py`, `core/ratelimit.py` | Endpoint-level concerns of the old API; the platform will handle upload validation, temp files and rate limiting differently |
| Old `README.md`, `docs/API.md`, `.env.example`, `backend/Dockerfile`, `backend/docker-compose.yml`, `requirements.txt` | Described/configured the retired service; replaced by the new monorepo docs (fresh `.env.example` arrives with PR-002) |

## Consequences

- The utilities product has no code home anymore; if it is ever revived it
  gets its own repository (it cannot share this tree).
- `packages/shared-python` starts with zero AGPL/unknown licences: Pillow
  (MIT-CMU), qrcode (MIT), httpx (BSD-3-Clause).
- Every later PR adds features **only** on top of this clean structure, and
  the licence allow-list (MIT, BSD, Apache-2.0, PostgreSQL Licence, ISC) is
  enforced in review per the PR template.
