# NEXT_ACTIONS (ordered) — resume here

Every feasible local task in the build brief has been executed and verified (see `BUILD_STATE.md`, `FINAL_REPORT.md`).
What remains needs an external dependency or an owner decision:

1. **Model API key** (Anthropic and/or OpenAI) → set in `.env`, restart, re-run `python -m omnibrain.evals.run --suite all`.
   This unblocks live planning/synthesis, LLM critic (CRT-001 blocked cases) and judgement suites (needs an LLM judge too).
2. **Reviewer answer keys** for judgement suites (LEG-001 contract + key, ENG-001 repo snapshot + hidden tests, PRD-001, PPL-001, …)
   and an **owner-written retrieval gold set** (Table 197: 200–500 real questions per collection).
3. **OAuth apps / tokens** for Google Workspace, Zoho Books, Google Ads (developer token), Meta, HubSpot → Integrations screen.
4. **Web search key** (Brave or Tavily) for source acquisition (14.3).
5. **OIDC provider** (optional second login method).
6. **Docker-capable machine** (WSL2 or Linux) → `docker compose up --build`; push to GitHub to run `.github/workflows/ci.yml`.
7. **Owner approval + AWS account** for billable infrastructure (`infra/terraform`) and any production deployment.
8. Accessibility audit (axe / manual WCAG 2.2 AA pass) of the 19 screens — can be done locally; not yet run.
9. Optional hardening: cross-encoder reranker, LLM entailment check for citations, cloud secrets-manager vault backend.
