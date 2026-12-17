# Quality Checklist

> Use at the end of VALIDATE, after the validator passes. The validator checks format and flags known security patterns. Use this checklist to judge the skill's quality. Score each line 1-5 and fix anything under 4 before moving to OPTIMIZE.

## Shape

- [ ] A skill is the right shape. The work repeats, has rules or validations worth encoding, and does not fit as one line in `AGENTS.md` or a plain prompt. If it fails this line, say so and stop.
- [ ] One coherent unit of work. Not an umbrella of unrelated duties, not so narrow that three skills must load together.
- [ ] Every claim of expertise comes from real material (runs, runbooks, schemas, corrections), not generic advice.

## Description (one score per line)

- [ ] **Specificity**: names a concrete capability, not "helps with X".
- [ ] **Trigger clarity**: a first-time agent knows exactly when to load it.
- [ ] **User language**: uses phrases a person would type, in each language the audience uses.
- [ ] **One trigger per branch**: each phrase names a distinct case. Synonyms for the same case are one case written twice; keep one.
- [ ] **Boundaries**: says which neighboring skills or tasks it does not cover.
- [ ] **Assertiveness**: agents under-trigger, so the description says "use whenever" for the cases that matter. Do not inflate it past the real scope.

## Instructions (one score per line)

- [ ] **Actionable**: every step can be followed without guessing; no "handle properly".
- [ ] **Completion criteria**: each step ends on a condition the agent can check (see authoring-patterns).
- [ ] **Why before MUST**: rules come with their reason; capital letters are rare.
- [ ] **Examples**: two or three realistic input, action, result sets.
- [ ] **Gotchas and troubleshooting**: the mistakes the agent will actually make, and what a failure looks like with its fix.
- [ ] **Disclosure**: the body carries only what every run needs; the rest sits behind a pointer with a "load when" clause.
- [ ] **Composable**: assumes other skills are loaded; does not restate what the environment or the agent already knows.

## Security (gate, not a score)

- [ ] `validate.py` shows no security errors; each warning fixed or acknowledged with a reason.
- [ ] The lack-of-surprise questions in [security-review.md](security-review.md) are answered.

## Evidence

- [ ] Trigger test: 3-5 prompts that should load it and 3-5 near-misses that should not, run, with results.
- [ ] Output test (workflow skills): with the skill versus without it on the same task, and the skill adds value.
- [ ] A fresh reader (or fresh agent) followed it end to end without asking a question.
