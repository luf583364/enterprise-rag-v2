# LF Phase 2 implementation plan

1. Add failing V3 Analysis tests for exactly-two-month comparison, exact
   Decimal arithmetic, four-place HALF_UP percentage, zero baseline, and
   rejection of mixed metric/source/status/unit or incomplete months.
2. Generalize the existing V3 registered-formula validation and Analysis
   coordinator; do not add fields or schema versions.
3. Project comparison calculations through existing AnalysisOutputV2,
   DeliveryPlanV2, and AnswerViewV2 with two-place ordinary display.
4. Implement the approved ReportSnapshotV3 freeze closure and the two fixed
   report builders, then adapt them to the existing ReportRenderModel.
5. Prove HTML/PDF/XLSX/CSV use the same render-input hash and frozen analysis
   reference; do not add persistence, Outbox, or external-send behavior.
6. Replace ordinary-user limitation/citation technical strings with safe
   business presentation while leaving administrator Trace unchanged.
7. Run focused backend/frontend/renderer regressions, configuration sync, and
   diff checks. Stop without starting DA-9.
