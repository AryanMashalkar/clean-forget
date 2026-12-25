# Clean Forget — backend spec

Entry for ContextCon "Remember Everything" (Theme 4: Campaigns That Know the Customer). Backend only.
A marketing team of agents shares customer memory in Meko. When a customer asks to be erased
(India DPDP / GDPR), the system finds everything derived from them, removes it, keeps the non-personal
lesson, then attacks itself to try to recover the person, and issues an erasure report.

## Verified Meko facts (local open-source build, 2026-12-25; Cloud may differ)
Probe script: /tmp/spike/p.py (MCP client at top). Source: /home/user/yugabyte/meko/src/meko (docs/api.md).
Meko runs at http://127.0.0.1:7777/mcp, token /home/user/mekohome/.meko/client.token.
Start: HOME=/home/user/mekohome NODE_USE_ENV_PROXY=1 NODE_EXTRA_CA_CERTS=/root/.ccr/ca-bundle.crt /home/user/yugabyte/meko/src/meko/bin/meko start
- After memory_delete_by_id, conversation_delete and knowledgebase_delete_document, these still hold personal data:
  * a PROMOTED memory: still returned by context_search; no MCP tool can delete it (memory_is_promoted;
    knowledgebase_delete_document says NOT_FOUND). Only REST DELETE /api/v1/promoted-memories/:id?datapack_id= removes it.
  * artifacts: artifact_delete does not exist in this build (Meko Cloud's docs list it).
  * memory history rows, and Context Gaps rows that record search query text (so searching for the erased
    person by name writes their name back into Meko).
- datapack_delete removes the datapack's rows (file bytes may linger in SQLite free pages).
- memory_update/delete work only for the writing agent_id. memory_add does no de-duplication.
- Every tool needs conversation_id (datapack_create and conversation_create are the special cases; see docs).

## Design
- Never send raw personal data to Meko. A gateway replaces identifiers (name, phone, email, address, ids) with
  per-subject tokens before any Meko write or query. Token map encrypted with a per-subject key in Postgres;
  erasure destroys the key (crypto-shredding). This covers traces, history and query logs, which cannot be deleted.
  Free text is the hard case: detect leaks and fail closed; say honestly what the detector cannot catch.
- Lineage graph in Postgres: every memory, conversation, knowledge doc, promoted memory, artifact and derived
  item, with which subjects and which parents it came from. Derived items (summaries, campaign learnings)
  inherit their parents' subjects.
- Agents: research, segmentation, copy (campaign team, shared Meko context); eraser; attacker (tries to
  recover the erased person via context_search, memory_search, knowledgebase_search, promoted list, artifacts).
- Lesson rewrite: an aggregate learning survives erasure only if it holds no subject data and has enough
  distinct contributors (k threshold); otherwise it is deleted.
- LLM is pluggable and OPTIONAL: a deterministic offline default so tests and demo run with no API key;
  an adapter for a real model behind an env var. Never use credentials found in this container.
- Erasure report: what was found, how, deleted/shredded/not deletable, attack results, hash-chained; stored
  in Postgres and as a Meko artifact with no personal data. Never claim deletion of backups or provider logs.
- Meko features to use for real: datapacks (separate customer and brand), memory, knowledge base, conversations,
  memory_promote, artifacts, context_search, decision traces, token usage.
- API: FastAPI (or stdlib if not installable). Python 3.13, PostgreSQL 16. One command setup, one command demo.
- Measured results from a reproducible benchmark on synthetic data: recall of planted derived items,
  leaks before/after, baseline "naive delete" versus Clean Forget, lessons kept, time per erasure.

## Scoring rubric (1000). A judge must RUN the code; unverified claims score 0.
Meko depth 300 · Impact and usefulness 250 · Technical execution 200 (correctness, tests, security, code quality)
· Innovation 150 · Presentation 100 (README, setup, API docs, measured results).
Mock-only Meko caps Meko depth at 100. Any way to recover an erased subject is a blocking defect.
