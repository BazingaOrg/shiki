---
name: verified-review
description: Run high-assurance verification, isolated concurrency checks, frozen QA + fresh read-only review cycles, or staged rollout checks. Use for security, auth, payment, migration, CI/toolchain, irreversible operations, or explicit independent review requests.
---

# High-Assurance Verification and Frozen Review

Use this workflow when a task requires independent verification, fresh read-only review, complex invariant checks, or staged release evidence beyond routine self-review.

## 1. Lock the Contract Before Implementation

Record before editing or auditing:
- Acceptance criteria and measurable outcome
- Allowed paths and explicitly protected paths (including pre-existing user changes)
- Base identity (`HEAD` commit or declared index/diff baseline) and dirty-tree context
- Required human gate (commit, push, PR, deployment, migration, payment, or deletion)

## 2. Isolate Both Files and Runtime

- Give concurrent writers separate Git worktrees with stable interfaces and explicit file ownership; serialize writes when isolation is unavailable.
- Isolate runtime resources too: ports, databases, caches, test fixtures, background services, and temporary files. Prefer disposable environments when shared state could conflict.
- Keep verification logs and artifacts outside the reviewed diff scope.
- Worktrees isolate files, not runtime state, and do not authorize commits or unrestricted installation. Integrate only authorized changes, then test the combined result.

## 3. Match Verification Depth to Risk

- **Recurring static defects**: Turn recurring, cross-cutting, statically detectable defect patterns into a lint or static check rather than a bespoke rule per isolated bug. Verify positive and negative cases.
- **Complex state, protocol, or concurrency logic**: Make states, transitions, and invariants explicit. When ordinary unit tests cannot cover rare transitions or interleavings, use property-based testing, model checking, or exhaustive transition tests in proportion to risk; investigate counterexamples against both the model and implementation.
- **Defined nonfunctional targets**: Measure under representative workloads and target-platform conditions, recording baseline, measurement conditions, and results. Do not invent new release gates without authorization.

## 4. Run Frozen Verification, Then Fresh Read-Only Review

1. **Freeze the candidate**: Capture the exact base and scoped diff. For uncommitted changes, verify in the workspace holding those changes and supply the exact scoped diff to the reviewer.
2. **Explicit verification pass**: Run the assigned checks to completion (directly with full captured output, or in an isolated subagent when log volume or separation warrants it) and record exact commands, exit codes, PASS/FAIL, and failing output without mixing edits into the verification pass.
3. **Fresh read-only review**: Start a new read-only subagent without prior conversation history (`reviewer` in Claude Code; built-in `research` in Antigravity). Pass original requirements, constraints, source paths, scoped diff, and verification evidence—never the implementer's conclusions as fact. Resume an existing subagent only for continuity. Require confirmed findings with `file:line`, trigger condition, impact, severity (`P0`–`P3`), and a reproduction or verification clue; keep unverified doubts and style preferences separate as non-blocking questions, and state explicitly that returning `PASS` / "No P0/P1 findings" is valid when no confirmed blocker exists.
4. **Scale review depth by blast radius, reversibility, and evidence**: Prioritize shared contracts, security boundaries, migrations, and user-visible failures over cosmetic preferences. Judge maintainability by structure and ease of change, regardless of how code was authored.
5. **Verify findings before fixing**: Because a read-only reviewer inspects statically without running tests, independently verify each reported defect (reproduce it or write a failing test) before editing code. Record unverified speculations without modifying code. If a fresh reviewer flags an intentional design as a bug, treat it as an undocumented-intent signal—add a concise comment or test when warranted instead of dismissing it only in chat.
6. **Enforce freeze, early-stop, and round limits**:
   - Do not edit or publish during review; stop on scope/base drift, unexpected writes, or unknown identity. Any candidate edit invalidates prior affected checks and review results.
   - Stop early as soon as a round yields no new confirmed blocking (`P0`/`P1`) findings (only style nits or optional suggestions remain). Cap review cycles at three rounds; from round two, inspect only the new diff, unresolved findings, and affected interactions, reopening unchanged areas only with new evidence.
   - After round three with unresolved blockers, stop and report the blockers; never convert failure into approval.

## 5. Stage External Rollouts with Recovery Evidence

- For external features, propose a rollout to the owner or willing early users before broad release, stating success criteria and a rollback path using existing distribution controls (do not add an unauthorized beta switch).
- Present concrete targets, effects, verification evidence, and recovery limits (especially when rollback requires more than reverting code) before requesting human approval.
