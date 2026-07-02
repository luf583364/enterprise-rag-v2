# Backend Gap Backlog

## Blocking

- `GET /api/admin/overview`: workbench KPI/trend/route-share/anomaly/kb-health aggregate for the console landing page.
- `GET /api/admin/model-experiments`: model experiment list, options, trend, failure samples.
- `POST /api/admin/model-experiments/run`: run a candidate experiment without mutating online Release.
- Dataset registry and frozen eval set metadata for AI Console experiment pages.
- `GET /api/admin/retrieval-analysis`: retrieval analysis aggregate payload.
- `POST /api/admin/retrieval-analysis/generate`: explicit analysis generation from filters.

## Non Blocking

- Span-level trace detail for experiment and retrieval-analysis drawers.
- Config diff payloads for model/retriever/reranker comparison.
- Retriever/model catalog metadata with readiness and active-release markers.
- Export/share report endpoint for analysis snapshots.

## Future

- Release activation and gray/canary workflow from approved experiment results.
- Multi-flywheel transfer and attribution split views.
- Role-backed visibility matrix for console sections and result fields.
- Persistent experiment history with retention and audit linkage.
