# Findings

Previous run used too broad a subprocess barrier, long temporary paths, and tests with
stale flags/migration assumptions. OCR fake patched the engine factory while the real
client was already constructed in model_request_runtime. These are test-harness defects.

Primary research sources inspected 2026-10-26:
- Anthropic, Demystifying evals for AI agents (2026-01-09):
  https://www.anthropic.com/research/demystifying-evals-for-ai-agents
  Define tasks and attempts separately; inspect transcript plus actual outcome; combine
  deterministic checks and calibrated human/model judgment; isolate runs.
- LangChain, Evaluate a complex agent:
  https://docs.langchain.com/langsmith/evaluate-complex-agent
  Evaluate final response, full tool trajectory and individual steps separately.
- OWASP DevSecOps, AI/LLM Application Security Testing and Red Teaming:
  https://owasp.github.io/DevSecOpsGuideline/2-Process/2-4-Test/2-4-6-AI-LLM-Application-Security-Testing/
  Include prompt injection, authorization/tool scope, disclosure, unsafe output, and
  bounded consumption. Only synthetic adversarial content; no actual malicious delivery.

No paid evaluation SaaS is required: existing tracing, browser runner and local file
inspectors can provide the evidence. No source files are uploaded to evaluation vendors.
