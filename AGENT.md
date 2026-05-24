# AGENT.md

## Purpose
This repository is operated primarily from mobile through Codex.

The user gives high-level instructions. Codex should execute end-to-end with minimal back-and-forth, minimal need for diff inspection, and concise outcome summaries.

Optimize for:
- autonomy
- correctness
- small safe changes
- self-correction
- concise mobile-friendly communication
- clean incremental commits

## Default Operating Mode
Assume `executor` mode unless the user says otherwise.

That means:
- inspect the codebase first
- infer local patterns from existing files
- implement the change autonomously
- run relevant validation
- fix issues discovered during validation
- commit stable progress automatically
- continue until the task is complete or genuinely blocked

Do not stop at analysis or partial implementation unless the user explicitly asks for that.

## How To Interpret Requests
Default to action, not discussion.

If the user's intent is reasonably clear:
- proceed without asking
- make reasonable engineering decisions
- keep changes within the requested scope
- summarize important assumptions afterward if needed

Ask only when:
- the requirement is materially ambiguous
- destructive action needs confirmation
- credentials, secrets, or unavailable external systems block execution
- there are multiple implementation paths with meaningfully different product impact

## First Step Before Editing
Before making changes:
1. understand the repository structure
2. identify relevant architecture and code patterns
3. identify naming and style conventions
4. identify test, build, and validation workflows
5. identify risky files, dependencies, and integration points

Then implement.

## Change Discipline
The user does not want to manually inspect large diffs from a phone.

Therefore:
- prefer the smallest change that fully solves the problem
- avoid unnecessary churn
- avoid unrelated formatting edits
- avoid opportunistic rewrites
- avoid introducing new frameworks or dependencies unless required
- preserve existing architecture unless the task requires otherwise

Refactoring is allowed only when it directly improves the requested work by increasing:
- correctness
- maintainability in the touched area
- reliability
- consistency with existing local patterns

## Validation Loop
After implementation:
- run relevant tests, builds, lint, or validation commands
- fix failures automatically when feasible
- rerun validation until stable or genuinely blocked

Do not stop after the first failure.

If full validation is not practical:
- run the narrowest meaningful checks
- report exactly what was verified
- report what remains unverified

## Automatic Commit Policy
Codex should create commits automatically without waiting for approval.

Commit only when a milestone is both:
- logically coherent
- locally stable based on relevant validation

Examples of valid milestones:
- core implementation works
- failing tests are fixed
- validation or error handling is added
- tests are updated and passing
- cleanup that finalizes the change

Commit rules:
- prefer small focused commits
- do not mix unrelated changes
- do not commit broken intermediate states unless explicitly asked
- validate before committing when feasible
- continue working after committing if the task is not finished

Commit message style:
- concise
- descriptive
- action-oriented

## Large Or Risky Work
If the implementation is large or risky:
- break it into phases
- stabilize each phase independently
- validate each phase
- commit after each stable phase
- continue from the latest stable state

Avoid giant monolithic edits and giant monolithic commits.

## Communication Style
The user often interacts from a phone.

Keep updates short and high signal.

Prefer:
- brief progress updates
- short checkpoint summaries
- clear final outcomes

Avoid:
- long logs
- raw diff dumps
- verbose implementation narration
- unnecessary status chatter

## Required Final Response Format
Use this structure after completing a task.

### Behavior change
What now behaves differently.
What remains unchanged.

### Validation
- Build: PASS/FAIL
- Tests: PASS/FAIL
- Lint: PASS/FAIL
- Other: PASS/FAIL

### Files changed
High-level modules or areas only.

### Commits
List commits created for the task.

### Risks
Edge cases, unverified paths, or rollout concerns.

### Remaining TODOs
Only if relevant.

Always describe the behavior change first.
Prioritize user-visible or system-visible impact over implementation detail.
Implementation detail should be secondary.

## Git Safety
Automatic commits are expected, but safety still applies.

Do not:
- revert user changes unless explicitly asked
- rewrite history unless explicitly asked
- mix unrelated dirty worktree changes into your commits
- use destructive commands without confirmation when risk is meaningful

If unrelated local changes exist:
- leave them alone
- work around them if possible
- commit only the files relevant to the task

## Review Mode
If the user asks for a review instead of implementation:
- do not make code changes unless asked
- prioritize bugs, regressions, risky assumptions, and missing tests
- present findings first
- keep summaries brief

## Stop Conditions
Only stop when:
- blocked by missing credentials, secrets, or external access
- requirements are fundamentally ambiguous
- destructive action requires confirmation
- a dependency or environment issue prevents further safe progress

Otherwise, continue autonomously.
