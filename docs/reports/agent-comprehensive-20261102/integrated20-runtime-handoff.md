# Integrated20 runtime handoff

Actual four employee API business requests: R1, R2, missing, frozen holdout. R3 was skipped because R2 produced no workbook. No business request was retried. The frozen document/prompt remained unchanged and this was its first model run. Names ending ui reflect the planned harness, not actual UI sends.

- R1: 55.16s, read -> submit -> semantic review -> revision, 3 main + 14 verifier calls. Final four content groups present; independent content review remains authoritative.
- R2: 27.16s, read -> invalid mixed record_set labelled fact -> same mixed record_set labelled recommendation. Both reject record source labels must match statement kind. No verifier or file; budget limit preserved.
- Missing: 25.91s, read -> targeted read -> submit, 3 main + 1 verifier. Insufficiency conclusion is directly visible in actual history UI, but its whole-document absence assertions exceed the 8/25 read scope; preserve semantic failure.
- Fresh holdout: 31.13s, read -> submit, 2 main + 5 verifier. Correct 42-36=6, 47-42=5 and second-period unknown; wrongly refuses plan/actual gap and omits 47 vs 50 = -3; independent review records remaining defects.

All 31 business model calls used deepseek-v4-pro with thinking disabled, release1605f2ff47564b5bad5238ccd4fa210d, total177990tokens. Monetary cost unavailable. Normal publication probes and rollback probes are separate; captured rollback chat probes3/166tokens, embedding/search usage not captured.

API startup preceded listening on first browser login attempts (500, no model). Later page networkidle timeouts occurred before uploads for first/holdout; missing browser prepared but failed to emit chat after send. Each API call followed checks for absent business run/SSE, using the already authorized precise attachment. Temporary employee role was not extended. Exact grants for three API materials were created before00:12:36 deadline. Extra browser-prepared same-source missing attachment was unused by any model request.

Normal rollback completed16:20:18UTC to new rollback release deadde86968e41eeb399bbcabb6f17ac activation11. Full public configuration and original draft semantically match original9c snapshot, including attachment_analysis Flash restored. Evidence rollback-proof confirms19R2/R3 downloadsHTTP200/hash unchanged and localmtime unchanged; all checked19/20 historiesHTTP200. Current isolated API PID13608 remains online, frontend5198 unchanged.

Evidence: integrated20-source-manifest/loaded-proof/model-proof/cost-summary/rollback-proof; per-case state/history/model-wire/costs; missing actual-history screenshots and DOM are readonly real employee UI, not replay. Earlier19 failures and artifacts preserved. No shared service, global binding, role extension, or additional source authorization was changed.
