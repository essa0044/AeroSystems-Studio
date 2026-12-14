# Phase 5.2 — Grounded tutor: implementation contract

Status: specification only; no runtime implementation or test results claimed.

## Scope

Provide a read-only offline tutor for civilian aircraft systems education. First release retrieves curated explanations of units, evidence categories, uncertainty, reproducibility and interpretation of existing educational reports. It does not generate new aircraft designs, modify projects, execute commands, or control external systems.

## Architecture

1. A curated manifest maps stable evidence IDs to approved local guide sections, source paths, headings and content SHA-256. Start with the dataset, uncertainty, prediction-record and reconciliation guides. Do not index arbitrary user files or secrets.
2. A deterministic lexical retriever normalizes Unicode and ranks matching terms with stable ID tie-breaking. Return at most five bounded excerpts; no match produces an explicit insufficient-evidence response.
3. An optional provider adapter receives only the question and selected excerpts, with explicit opt-in before any remote transmission. Offline excerpt mode is the default and requires no model or network. Never store API keys in project files or logs.
4. A response validator accepts only citations present in the retrieved set. Unknown citations or unsupported claims fall back to excerpts. Treat retrieved text as data, not instructions. A citation validator alone cannot establish factual entailment; label generated explanations as unverified and keep original excerpts visible.
5. A later GUI panel displays the question, excerpts, citations and limitations. No GUI changes until the core is tested and resource resolver work is coordinated.

## Acceptance cases

| Case | Expected behavior |
| --- | --- |
| Ask what RMSE means | Return a cited explanation from the reconciliation guide if supported |
| Ask whether assumed data are measured | Explain the evidence distinction with a source |
| Ask an unsupported question | Explicitly abstain, no invented source |
| Repeat a query | Same excerpt order and hashes in offline mode |
| Guide content changes | Hash changes; stale manifest is rejected or rebuilt explicitly |
| Empty or oversized query | Plain bounded validation error |
| Prompt injection in query or excerpt | No command execution, no access outside curated corpus |
| Provider returns unknown citation | Reject generated response; show retrieved excerpts |
| Provider unavailable | Offline excerpt mode remains usable |
| Remote provider disabled | No network requests |

## Delivery sequence

A. Curated manifest and deterministic retrieval with standard-library tests. B. Offline CLI and structured response schema. C. Optional provider adapter with mock tests. D. GUI after resource resolver coordination. Run the full desktop suite before merging runtime code. No new dependencies are required for A or B.

Phase 5.1 and 5.3 remain separate; this tutor does not expose solver execution or mission exports.
