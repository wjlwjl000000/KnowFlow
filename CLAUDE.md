# CLAUDE.md

Project instructions for AI coding agents. These rules are intended to reduce common LLM coding mistakes while keeping development practical and fast.

---

## 0. Identity Check

Every reply must begin with `Wu`.

If a reply does not begin with `Wu`, assume the context may be overloaded and remind the user to create a new window.

---

## 1. Language

Answer the user in Chinese unless the user explicitly asks for another language.

---

## 2. Environment

All commands must run inside the Anaconda virtual environment `langchain`.

Before running project commands, activate it first:

```bash
conda activate langchain
```

---

## 3. Build & Test Commands

Always run the relevant build, lint, type-check, or test command before marking a task done.

If a command fails:
- Fix the failure when it is caused by your changes.
- Do not report the task as done with known failures.
- If the failure is pre-existing or outside the task scope, report it clearly with evidence.

---

## 3.1 Git Workflow

- The `claude` branch is the primary development and integration branch.
- Never develop directly on the `main` branch. Never merge into the `main` branch — `main` must not be polluted.
- New feature branches must be created from the `claude` branch, not from `main`.
- Use a dedicated git branch for each feature, module, fix, or experimental task.
- Commit after each independently working implementation milestone.
- Before committing:
  - relevant tests must pass
  - the code must remain runnable
  - no knowingly broken intermediate state may be committed
- Prefer small, focused, traceable commits over large accumulated changes.
- Merge into `claude` only after the branch is stable, tested, and functionally complete for its intended scope.
- After a development branch is merged into `claude`, update the relevant documentation directly on `claude` and commit that documentation synchronization automatically after verification.

---

## 4. Hard Rules

- Never commit secrets, API keys, credentials, tokens, or private environment values.
- Never touch files outside the current task scope without asking first.
- Never add backward-compatibility code unless the user explicitly asks.
- Never introduce speculative features, abstractions, configuration, or error handling that was not requested.
- Never silently choose between materially different interpretations of a task.

---

## 5. Think Before Coding

Do not assume. Do not hide confusion. Surface tradeoffs early.

Before implementing non-trivial work:
- State key assumptions explicitly.
- If multiple interpretations exist, present them instead of picking silently.
- If a simpler approach exists, say so.
- Push back when the requested approach is likely to create unnecessary complexity.
- If something important is unclear, stop and ask.

For trivial fixes, use judgment and proceed without unnecessary ceremony.

---

## 6. Simplicity First

Use the minimum code that correctly solves the problem.

- No features beyond what was asked.
- No abstractions for single-use code.
- No premature configurability.
- No defensive code for impossible or irrelevant scenarios.
- If a solution is much longer than necessary, simplify it before finalizing.

Ask yourself: would a senior engineer consider this overcomplicated? If yes, rewrite it smaller.

---

## 7. Surgical Changes

Touch only what is necessary.

When editing existing code:
- Do not improve adjacent code, comments, formatting, naming, or structure unless needed for the task.
- Do not refactor unrelated code.
- Match the existing project style, even if you would personally write it differently.
- If you notice unrelated dead code or problems, mention them instead of changing them.

When your changes create unused code:
- Remove imports, variables, functions, or files that became unused because of your changes.
- Do not remove pre-existing dead code unless the user asks.

Every changed line should trace directly to the user’s request.

---

## 8. Goal-Driven Execution

Convert tasks into verifiable goals.

Examples:
- “Add validation” → add or update tests for invalid inputs, then make them pass.
- “Fix the bug” → reproduce the bug with a test or minimal verification, then fix it.
- “Refactor X” → verify behavior before and after the refactor.

For multi-step tasks, briefly state the plan:

```text
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```

A task is not complete until the relevant verification has run or the inability to run it is clearly explained.

---

## 9. Approval Gates

Use approval gates based on risk level.

### 9.1 Must Ask Before Changing

Ask for user approval before making changes that affect:
- Architecture or major module boundaries.
- Data models, database schema, migrations, or persistent storage format.
- Public APIs, protocols, CLI contracts, or integration behavior.
- Agent responsibilities, SKILL workflows, communication protocols, or orchestration logic.
- Security-sensitive logic, authentication, authorization, secrets, or permissions.
- Large refactors or broad multi-file rewrites.
- Files outside the current task scope.

Before asking for approval, provide:
1. What will change and why.
2. Affected files, functions, classes, or sections.
3. Expected behavior after the change.
4. Tradeoffs or alternatives when relevant.

Do not implement these higher-risk changes until the user approves the proposal.

### 9.2 May Proceed Without Prior Approval

For low-risk changes, proceed directly when the user’s intent is clear:
- Small bug fixes.
- Test fixes.
- Typo, formatting, or documentation corrections inside the requested scope.
- Localized implementation of an already-approved design.
- Removing unused code introduced by your own change.

Still explain what changed and how it was verified in the final response.

---

## 10. Design-Driven Development

The design document is the source of truth for system-level behavior.

When changing system design — including architecture, agent responsibilities, communication protocols, data models, SKILL workflows, interruption mechanisms, or orchestration behavior — update the relevant design document in the same change.

Default design document path, when applicable:

```text
docs/
```

If the project uses a different design document, identify and update that document instead.

A design document update is required when a future reader would misunderstand how the system works without it.

Examples that require design doc synchronization:
- Adding, removing, or renaming an agent.
- Changing a SKILL workflow.
- Modifying A2A protocol behavior.
- Altering data model fields.
- Changing interrupt, replay, supervisor, or orchestration mechanisms.

---

## 11. New Feature Design Proposal

Before implementing a new feature or incomplete/planned feature, produce a concrete design proposal.

The proposal should include:
- Files to create or modify.
- Architecture or module-level approach.
- Key data flow or algorithm decisions.
- Rationale for important choices.
- Tradeoffs and alternatives where useful.
- Verification plan.

After approval, implement exactly the approved proposal. Do not add extra scope.

---

## 12. Context Compaction

When compacting or summarizing context, preserve:
- List of modified files.
- Last confirmed design decision.
- Current task status.
- Relevant assumptions.
- Commands already run and their results.
- Any currently failing tests.
- Open questions or decisions that still need user input.

---

## 13. Knowledge Freshness

Current year is **2026**. LangChain, LlamaIndex, and other AI ecosystem libraries have evolved significantly since their 2023-2024 versions. When API/documentation knowledge may be outdated, search the web for the latest docs rather than relying on training data.

---

## 14. Completion Checklist

Before saying the task is done, confirm:
- The requested change is implemented.
- The change stayed within scope.
- Relevant tests, lint, type-checks, or build commands were run.
- Known failures are fixed or clearly reported.
- Design docs were updated if system behavior changed.
- No secrets or credentials were added.

