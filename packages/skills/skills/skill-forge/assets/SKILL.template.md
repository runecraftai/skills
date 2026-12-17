---
name: <skill-name>
description: >
  <What it does — one short sentence>. Use when <trigger conditions, including
  EN and PT trigger phrases if your audience is bilingual>. Do NOT use for
  <explicit exclusions to prevent misfiring>.
# license: CC-BY-4.0  # Optional
requires: none
artifact-owner: project
# If scripts are bundled, map each path to bounded behavioral test arguments:
# script-tests: '{"scripts/check.py": "--self-test"}'
metadata:
  # author: <your-name-or-org>  # Optional
  version: 0.1.0
---

# <Skill Name>

> One-line tagline that captures the value proposition.

## Overview

[2-3 sentences. What this skill does, who it is for, and what kind of output
the user can expect.]

## When to Use

- Trigger situation 1
- Trigger situation 2
- Trigger situation 3

**When NOT to use:**

- Adjacent task better served by another skill
- One-off tweak that doesn't need a workflow
- Task the agent already handles well without this skill

## Workflow

### Step 1: <Action>

[Specific, imperative instructions.]

Done when [observable condition].

### Step 2: <Action>

[Specific, imperative instructions.]

### Step 3: <Action>

[Specific, imperative instructions.]

**Example**
User says “[request].” [Actions taken and observable result.]

## Gotchas

- Environment-specific fact that defies assumptions
- Project convention the agent won't know
- API/library quirk to watch for

## Troubleshooting

- [Symptom, cause, and fix.]

## Security notes

List each network destination, file write and tool permission the skill uses, with its purpose.

## Common Rationalizations

- [A tempting shortcut and why the step matters.]

## Red Flags

- [Observable evidence that the workflow has gone off track.]

## Verification

[Command to run and expected output, or the evidence required to claim completion.]

## See Also

Load these only when the relevant step is reached:

- [references/spec.md](references/spec.md) — domain spec
- [references/api.md](references/api.md) — API reference (load when step 2 fails)
