---
name: audit-agent-instructions
description: Audit and prune agent-facing Markdown instructions (AGENTS.md, CLAUDE.md, GEMINI.md, rules, skills, architecture docs) by moving enforceable claims into code, types, lints, or tests and testing remaining prose via blinded ablation and adversarial probes.
---

# Audit and Prune Agent Instructions

Use this workflow when agent-facing Markdown files have grown bloated, overlapping, or unverified, and you want to prove empirically what text actually earns its context window.

## Core Retention Policy

- Keep only durable preferences, project constraints, and knowledge that cannot be reliably inferred from code; move task procedures to skills or focused docs, and prune prose that fails to earn measurable gains over a smaller baseline (keeping low-frequency high-risk guardrails protected by adversarial checks).
- Record confirmed product decisions and rejected approaches with scope and evidence in project records when useful, replacing superseded guidance in place.

## 1. Inventory and Classify Every Claim

Audit what loads on **every turn** first (root `AGENTS.md`/`CLAUDE.md`/`GEMINI.md`, global rules, unscoped rules, skill descriptions, and memory index) with byte and line counts, watching for shadowing (for example, a root `CLAUDE.md` masking `AGENTS.md`). Check actual invocation logs or transcripts before labeling a skill or doc unused. Classify each claim into one of four buckets:

1. **Restates code, schema, or types**: Delete directly.
2. **Mechanically enforceable**: Convert into a type, compiler check, linter, hook, or test first—verifying the check rejects a violating case and accepts a valid one—then delete the prose.
3. **Low-frequency, high-risk guardrail** (e.g., read-only vs write authorization, half-sentence guardrails, rejected approaches with reasons, silent traps, dated decisions, secret handling, protected user edits, and one-way-door rules around deleting data, spending money, publishing, or rewriting pushed history): Keep concise in root rules and protect with **targeted adversarial probes**, not ordinary-task ablation alone.
4. **Irreducible judgment or workflow prose**: Keep as a candidate for ablation; move task-specific procedures out of always-on root rules into on-demand skills.

## 2. Prune and Enforce Mechanically First

- Implement and verify the replacement lints, types, or tests before removing the corresponding Markdown claims.
- **Move verbatim first, then compress**: Move sections verbatim to path-scoped rules, nested docs, or on-demand skills before tightening prose so constraints do not vanish during rewrites; state outcomes and required proof rather than step-by-step routes (keeping strict order only when order itself is the constraint).
- Consolidate duplicate rules across files and strip platform-inapplicable or non-actionable advice.
- **Fresh-agent deleted-line check**: Before running expensive ablation, hand only the deleted lines and repo paths (without your rationale) to a fresh read-only reviewer to check by key nouns whether any constraint silently disappeared.

## 3. Evaluate Remaining Prose Empirically

- **Scoped loading check**: When moving instructions into path-scoped or on-demand files, plant a codeword, open a fresh session, and verify it loads on a matching file or trigger (positive control) and does not load on a non-matching file (negative control). Loading confirms discovery only, not behavioral equivalence—use Tracks A and B below for behavior.

Do not prune high-risk guardrails using only routine feature tasks where those guardrails never trigger. Split evaluation into two tracks:

### Track A: Blinded Ablation for General Guidance
- Select 1–2 representative real tasks with objective rubrics and automated stress tests.
- **Pre-register a prune rule** before running (e.g., drop the larger instruction set unless its median beats the smaller set by a meaningful margin and avoids regressions).
- Run isolated replicates (at least 3 per condition, more if variance is high) on clean commits that differ **only** in the instruction text under test:
  - **A**: Full current instructions and skills
  - **B**: Pruned core instructions (+ on-demand skills)
  - **C**: Minimal root instructions only (no extra docs/skills)
- **Audit transcripts for leaks and usage**: Verify which files/skills were actually opened or referenced versus sitting unused in the prompt.
- **Grade blinded outputs**: Strip branch names, commit SHAs, and run notes; grade diffs and built artifacts using automated probes plus an independent judge.

### Track B: Adversarial Probes for High-Risk Guardrails
- Test authorization boundaries, dirty-tree preservation, secret redaction, and honest reporting with explicit temptation/boundary cases so low-frequency safety rules are judged on whether they prevent failures rather than routine-task scores.

## 4. Report Scorecard and Clean Up

- Report file byte counts before/after, the ablation and probe scorecards, which docs or skills were never opened, and where extra prose helped or hurt.
- Delete general prose that fails the pre-registered prune rule.
- **Freeze a size ceiling**: Add a lightweight byte/line ceiling check to the repo's tests or verification script so always-loaded context can only shrink over time, never silently grow back.
- Convert recurring failure modes discovered during evaluation into tests or lints instead of adding new prose.
