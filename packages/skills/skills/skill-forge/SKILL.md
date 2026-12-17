---
name: skill-forge
description: >
  Designs, authors, validates, and optimizes new Agent Skills from scratch. Use when creating
  a new skill, packaging a workflow as a skill, improving a skill's triggering accuracy, or
  evaluating whether a skill improves output quality. Covers the full lifecycle: DISCOVER,
  DESIGN, AUTHOR, VALIDATE, OPTIMIZE, DELIVER. Produces skills that follow the open
  SKILL.md format (YAML frontmatter + Markdown body, progressive disclosure, validation loops).
  EN triggers: /forge, create a skill, write a skill, build a skill, new skill, author a skill,
  package this as a skill, validate a skill, improve skill triggering, optimize skill description,
  evaluate skill quality.
  PT triggers: /forge, criar uma skill, escrever uma skill, construir uma skill, nova skill,
  empacotar como skill, validar skill, melhorar disparo, otimizar descrição de skill.
  Do NOT use for: discovering which existing skill to apply (use a dispatch/meta skill),
  planning feature implementation, or designing software architecture.
license: CC-BY-4.0
requires: python3
artifact-owner: project
script-tests: '{"scripts/validate.py": "--self-test"}'
metadata:
  version: 1.2.0
---

# skill-forge

## Overview

Meta-skill for creating new Agent Skills from scratch. Produces publishable, validated, trigger-tested skills that compose with the rest of the catalog.

```
DISCOVER → DESIGN → AUTHOR → VALIDATE → OPTIMIZE → DELIVER
```

Each phase has explicit exit criteria. Move sequentially. Do not skip to AUTHOR before completing DISCOVER and DESIGN — bad frontmatter is the most common reason skills misfire.

## When to Use

Use this workflow to package a repeated procedure, improve an existing skill's triggering, or test whether its instructions improve output.

## Critical rules (read before acting)

- **The open SKILL.md format is the source of truth.** This skill encodes the format rules (frontmatter schema, naming, progressive disclosure, folder layout). When in doubt, follow what this skill's own validator enforces — it is the single reference implementation.
- **The description field controls triggering.** It is the only thing the agent sees at startup. Write it last but treat it as the most important field. If triggering is wrong, nothing else matters.
- **Skills are for agents, not humans.** The `SKILL.md` body is agent instructions. Human-facing docs (README, changelogs) belong outside the skill folder.
- **Never fabricate domain knowledge.** Build skills from real expertise — your own run history, internal docs, runbooks, schemas, code review comments. Generic "best practices" skills have no edge.

---

## Phase 1: DISCOVER

**Goal:** Build a precise mental model of the skill before writing a single line.

Ask one cluster at a time (don't dump). Capture answers in your working memory; you'll reuse them in DESIGN.

### 1.1 What workflow are we packaging?

- What does the user do today, step by step?
- Where does it go wrong without the skill (inconsistency, forgotten steps, wasted re-explaining)?
- What is the "good output" they expect (specific, observable)?

### 1.2 Use cases

Nail down 2-3 concrete ones:

```
Use Case: [Name]
Trigger phrase: "user would say…"
Steps: 1. … 2. … 3. …
Tools: built-in or MCP
Success: [specific output or state]
```

If vague, offer examples to react to. Concrete > abstract.

### 1.3 Category

| Category | When to choose |
|---|---|
| Document & Asset Creation | Consistent output generation (reports, slides, code, diagrams) |
| Workflow Automation | Multi-step processes with methodology (planning, onboarding, deploys) |
| MCP Enhancement | Workflow guidance on top of MCP tool access |
| Domain Intelligence | Specialized knowledge (compliance, finance rules, security checks) |

### 1.4 Out of scope (explicit)

List adjacent things this skill must NOT do. Add them to the `Do NOT use for…` clause of the description.

### 1.5 Is a skill the right shape?

A skill costs context, attention and maintenance. If the job is one-off, a single preference, or fits in one line of `AGENTS.md`, say so and propose that smaller form instead. A skill earns its place when the procedure repeats and carries rules, validations or scripts. Keep it one coherent unit; an umbrella that owns several unrelated jobs should be split.

**Exit:** 2-3 use cases, category, out-of-scope list, and a stated reason a skill is the right shape.

---

## Phase 2: DESIGN

**Goal:** Structural decisions before any writing.

### 2.1 Pick a pattern

| Pattern | When |
|---|---|
| Sequential Workflow | Steps have dependencies, ordering is load-bearing |
| Multi-MCP Coordination | Spans multiple external services |
| Iterative Refinement | Quality improves through review-fix cycles |
| Context-Aware Selection | Best tool depends on input properties |
| Domain-Specific Intelligence | Expert rules drive correct execution |

Most skills combine. Identify the **primary** pattern.

### 2.2 Folder layout

```
skill-name/
├── SKILL.md           # Required. Target <500 lines, <5000 tokens.
├── scripts/           # Only if deterministic checks needed
├── references/        # Only if deep content >100 lines
├── assets/            # Only if templates/static resources are used in output
└── evals/             # Optional, for output-quality evaluation
    └── evals.json
```

Decision rules:
- Logic that must be deterministic → `scripts/`
- Reference content >100 lines → `references/`
- Templates/images reused in output → `assets/`
- Everything else → keep in SKILL.md

### 2.3 Map progressive disclosure

| Level | What | Token budget |
|---|---|---|
| L1 Frontmatter | `name` + `description` | ~100 words |
| L2 SKILL.md body | Core workflow, steps, examples | <500 lines |
| L3 Linked files | Deep ref, API docs, large examples | As needed |

SKILL.md must tell the agent **when** to read each linked file. "Read `references/spec.md` if X" beats "see references/".

### 2.4 Draft the description (placeholder, finalize in OPTIMIZE)

Format: `[What] + [Use when, with trigger phrases] + [Do NOT use for]`. ≤1024 chars total.

### 2.5 Who invokes it, and how the pointer reads

Choose automatic or user-only invocation. Use `disable-model-invocation` where the target agent supports it. Automatic discovery keeps the description in context. User-only invocation relies on the user remembering the skill name. Then write the description as a pointer: leading trigger first, one trigger per distinct case, no synonyms. See [authoring-patterns](references/authoring-patterns.md) ("The description is a context pointer").

**Exit:** Pattern, folder layout, L1/L2/L3 map, invocation choice, description draft.

---

## Phase 3: AUTHOR

**Goal:** Write the skill with precision.

### 3.1 Frontmatter hard rules

```yaml
---
name: kebab-case-name           # Must match folder. 1-64 chars, [a-z0-9-], no leading/trailing/consecutive hyphens.
description: >                   # Folded multiline OK; ≤1024 chars; no XML angle brackets.
  What it does. Use when [triggers]. Do NOT use for [exclusions].
license: CC-BY-4.0              # Optional in the format. Required in this catalog.
metadata:
  version: 1.0.0
  author: your-name-or-org       # Optional.
---
```

Forbidden:
- Spaces or capitals in `name` or folder
- `claude` / `anthropic` reserved terms
- `SKILL.MD`, `Skill.md`, `skill.md` (must be exactly `SKILL.md`)
- XML angle brackets `<` `>` in description
- Description > 1024 characters

### 3.2 Body writing principles

- Imperative form ("Run X", "Check Y"). Specific > verbose.
- Put critical rules first and give the reason each rule matters. Use [authoring-patterns](references/authoring-patterns.md) when rewriting instructions for an agent reader.
- End each step with a condition the agent can check before continuing.
- 2-3 concrete examples (input → actions → result).
- Reference files with explicit load conditions.
- For deterministic checks, prefer scripts over prose.
- Do not wrap prose at arbitrary column widths; let sentences flow.
- Code blocks may wrap for readability.

### 3.3 Canonical body sections

When applicable, use these sections in this order:

1. `## Overview` — one-paragraph summary of what the skill does.
2. `## When to Use` — concrete scenarios; examples belong inline here.
3. Domain-specific workflow sections (e.g. `## Steps`, `## Process`).
4. `## Common Rationalizations` — why someone might skip a step and why they shouldn't.
5. `## Red Flags` — warning signs that the skill is being misapplied.
6. `## Verification` — how to confirm the skill produced correct output.
7. `## See Also` — related skills or references.

Do NOT create these sections:

- `## Triggers` or `## Do not use for` — triggers and anti-triggers belong in the frontmatter `description`, which is the only field the agent sees at load time. A body section is read after the skill has already loaded and cannot drive triggering.
- `## Validation checklist` — validation is owned by the bundled validator and the OPTIMIZE eval loops; a prose checklist is a weaker duplicate.
- A segregated `## Example` section — examples belong inline in the workflow sections where they are relevant.

Not every skill needs all sections. Omit sections that do not apply. The order above is for sections that are present.

### 3.4 Supporting files

For each `references/*.md` or `scripts/*`:
- Reference it from SKILL.md with a clear WHEN clause.
- For files >300 lines, add a Table of Contents.
- Scripts: see [scripts-guide](references/scripts-guide.md) for PEP 723, agentic design, --help, exit codes.

**Exit:** SKILL.md drafted, all hard rules satisfied, supporting files written.

---

## Phase 4: VALIDATE

**Goal:** Catch structural and mechanism errors before delivery.

### 4.1 Run the bundled validator

```bash
python3 scripts/validate.py <skill-folder>
# Exercise the validator's positive and negative controls:
python3 scripts/validate.py --self-test
```

The validator keeps the format checks and adds forward links from instructions and reference prose, bounded script execution, prerequisite presence, artifact ownership, and published-catalog trigger collision warnings. Read [references/spec.md](references/spec.md) for exact fields, check names, and limits before interpreting a verdict.

Declare `requires` (space-separated executable names, or `none`), `artifact-owner` (`project`, `tool`, or `none`), and `script-tests` (JSON-encoded map of script paths → argument strings, kept scalar for catalog compatibility). Use behavioral self-tests that assert both accepted and rejected inputs; `--help` alone only establishes startup health. The bundled [assets/fixtures](assets/fixtures) and [assets/test_validate.py](assets/test_validate.py) demonstrate good/bad controls, import failure, and timeout detection.

Only validate trusted scripts: the runner uses disposable copies and scratch working/home/temp directories, but is not an OS sandbox. It never installs prerequisites. Project-owned artifacts follow the consuming project's conventions; tool-owned artifacts follow explicit paths documented by that tool. Do not invent a competing output directory.

Pass = exit code 0. Warnings are allowed. Errors are not. A PASS is not proof that prerequisites are available: check `environment_ready` and `prerequisites` in `--format json` or `--json-out FILE`; unknown or missing requirements must be resolved before relying on a runtime-dependent verdict.

### 4.2 Security review

Resolve every security error. Review the warning findings against the promised behavior and document the reason for each expected finding. Use the marker syntax in [security-review](references/security-review.md) for line-based acknowledgments. Read the manual review questions there and check that the description accounts for every tool permission, network destination and file write.

### 4.3 Audit third-party skills before installation

Run `python3 scripts/validate.py <skill-folder> --audit`. Audit ignores allow markers, treats warnings as errors and skips script probes. Read each finding and review the files against the skill's purpose. Record the reviewed content hash with `--pin` and compare future copies with `--audit --verify-pin <sha256>`.

### 4.4 Spec re-check

Confirm against the full format spec (see [references/spec.md](references/spec.md)):
- `compatibility` field if the skill needs specific environment
- `allowed-tools` field if you want to pre-approve specific tools
- File references are relative to the skill root, one level deep preferred

### 4.3 Trigger sanity

Mentally run 5-10 short prompts. Should trigger; should NOT trigger (near-misses). If the description is too narrow, broaden it; if too broad, add exclusions. Save these prompts — they seed the eval in OPTIMIZE.

For the full eval-driven optimization, proceed to OPTIMIZE.

### 4.5 Check quality

Apply the [quality checklist](references/quality-checklist.md) after the validator passes. Save positive trigger prompts and near misses for OPTIMIZE.

**Exit:** Validator passes, expected security warnings have reasons, manual review is recorded, and the skill passes the quality checklist.

---

## Phase 5: OPTIMIZE

**Goal:** Make the skill trigger reliably and prove it improves output quality.

Two eval loops, run in this order:

### 5.1 Description triggering eval

Open [description-optimization](references/description-optimization.md).

Write ~20 eval queries (8-10 should-trigger, 8-10 should-NOT-trigger), emphasizing near-misses. Split 60/40 into `train_queries.json` and `validation_queries.json`. Run the trigger script 3x per query. Iterate on the description (using only the train set) until stable. Select the best iteration by validation pass rate.

### 5.2 Output-quality eval (optional, recommended for workflow skills)

Open [output-evaluation](references/output-evaluation.md).

Build `evals/evals.json` with 2-3 test cases. Run each twice (with-skill, without-skill) into `iteration-1/`. Add assertions, grade, aggregate to `benchmark.json`. Iterate the skill body based on failed assertions and human review. Stop when pass rate plateaus or feedback is empty.

**Exit:** Description eval pass rate ≥0.5 on validation set; output eval (if run) shows skill adds value.

---

## Phase 6: DELIVER

**Goal:** Install + register.

### 6.1 Local install

Install under `.agents/skills/` in the target project or `~/.agents/skills/` for user-wide use.

Optionally add a slash command to the agent's command file (e.g. `/forge`) so the trigger works without typing a long phrase.

### 6.2 For catalog publication

1. Add a row to the catalog's index (package README) with version, description, main trigger, and link to the skill's README.
2. Create a release note in whatever format the catalog uses (changeset, changelog entry, release tag, etc.).
3. Bump the skill's own `metadata.version` to match the release.
4. Publish through whatever distribution mechanism the catalog uses (npm package, git tag, registry upload).

### 6.3 For distribution elsewhere

Keep the skill self-contained. Place the skill under `.agents/skills/`. Include a top-level human-facing README alongside the skill folder (not inside it).

**Exit:** Skill installed, registered, and a test prompt verifies triggering in the target agent.

---

## Common Rationalizations

- “The validator passed, so the skill is safe.” Review every instruction and script against the description. The scanner catches patterns and the review checks intent.

## Red Flags

- ❌ Vague description: "Helps with documents."
- ❌ Verbose body the agent will skim.
- ❌ No examples.
- ❌ Wrong `SKILL.md` casing.
- ❌ Spaces or capitals in folder or name.
- ❌ `claude` or `anthropic` in the name.
- ❌ XML angle brackets in description.
- ❌ SKILL.md > 500 lines (move detail to references/).
- ❌ Description > 1024 chars.
- ❌ Claiming to be the only skill loaded (skills compose).
- ❌ Re-explaining what the agent already knows (PDFs, HTTP, etc.).
- ❌ Referencing internal projects, packages, or repos by name in the skill body.
- Instructions fetched at run time from a mutable URL.
- A security warning suppressed without a reason.
- A workflow that fits on one line in `AGENTS.md`.

## Verification

Record the validation result, security review and trigger prompts before delivery.

## See Also

- **[references/spec.md](references/spec.md)** — the open SKILL.md format reference.
- **[references/authoring-patterns.md](references/authoring-patterns.md)** — best practices: gotchas, templates, checklists, validation loops, plan-validate-execute, calibrating control.
- **[references/description-optimization.md](references/description-optimization.md)** — trigger eval methodology with train/val split.
- **[references/output-evaluation.md](references/output-evaluation.md)** — output-quality eval: with-skill vs without-skill, assertions, benchmark.
- **[references/scripts-guide.md](references/scripts-guide.md)** — using scripts in skills: PEP 723, agentic script design, --help, exit codes.
- **[scripts/validate.py](scripts/validate.py)** — run for validation. Through MCP, use `prepare_skill_files` to stage this script if it exceeds the inline file limit.
- **[assets/SKILL.template.md](assets/SKILL.template.md)** — blank template for new skills.
- **[references/validation-baseline.json](references/validation-baseline.json)** — catalog findings accepted as the initial additive-check baseline; consult when the catalog check reports a regression.

- **[references/security-review.md](references/security-review.md)** — load during validation or third-party review.
- **[references/quality-checklist.md](references/quality-checklist.md)** — apply after the validator passes.
