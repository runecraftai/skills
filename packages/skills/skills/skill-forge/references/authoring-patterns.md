# Authoring Patterns

> Best practices for writing skill bodies. Read this when drafting a new skill and deciding between flexible guidance and prescriptive steps.

## Start from real expertise

A common pitfall: asking an LLM to generate a skill without providing domain-specific context. The result is vague, generic procedures ("handle errors appropriately", "follow best practices for authentication") rather than the specific API patterns, edge cases, and project conventions that make a skill valuable.

Effective skills are grounded in real expertise. Two ways to feed it in:

**Extract from a hands-on task.** Do the real work in a session with the agent, providing context, corrections, and preferences. Then extract the reusable pattern. Capture:

- Steps that worked (the successful sequence)
- Corrections you made ("use library X instead of Y", "check for edge case Z")
- Input/output formats (what data went in, what came out)
- Context you provided (project facts, conventions, constraints)

**Synthesize from existing project artifacts.** Feed the LLM the actual material, not generic articles. A data-pipeline skill built from your team's incident reports and runbooks will outperform one built from "data engineering best practices" because it captures your schemas, failure modes, and recovery procedures. Good sources:

- Internal documentation, runbooks, style guides
- API specifications, schemas, configuration files
- Code review comments and issue trackers
- Version control history, especially patches and fixes
- Real-world failure cases and their resolutions

## Refine with real execution

The first draft usually needs refinement. Run the skill against real tasks, then feed all results — not just failures — back into the creation process. Ask: what triggered false positives? What was missed? What could be cut?

Read execution traces, not just final outputs. Common causes of wasted steps:

- Instructions too vague (agent tries several approaches before finding one)
- Instructions that don't apply to the current task (agent follows them anyway)
- Too many options without a clear default

Even a single pass of execute-then-revise noticeably improves quality. Complex domains often benefit from several.

## Spending context wisely

Once a skill activates, its full `SKILL.md` body loads into the agent's context window alongside conversation history, system context, and other active skills. Every token in your skill competes for the agent's attention.

### Add what the agent lacks, omit what it knows

Focus on what the agent wouldn't know without your skill: project conventions, domain procedures, non-obvious edge cases, the particular tools or APIs to use. Don't explain what a PDF is, how HTTP works, or what a database migration does.

```markdown
<!-- Too verbose — the agent already knows what PDFs are -->
## Extract PDF text

PDF (Portable Document Format) files are a common file format that contains
text, images, and other content. To extract text from a PDF, you'll need to
use a library. pdfplumber is recommended because it handles most cases well.

<!-- Better — jumps to what the agent wouldn't know -->
## Extract PDF text

Use pdfplumber for text extraction. For scanned documents, fall back to
pdf2image with pytesseract.
```

Ask: "Would the agent get this wrong without this instruction?" If no, cut it. If unsure, test it. If the agent handles the whole task well without the skill, the skill may not be adding value.

### Design coherent units

Skills are functions: encapsulate a coherent unit of work that composes well with other skills.

- Too narrow → multiple skills must load for one task (overhead, conflicting instructions).
- Too broad → hard to activate precisely.

A skill for "query a database and format results" is one coherent unit. A skill that also covers database administration is doing too much.

### Aim for moderate detail

Comprehensive skills can hurt — the agent struggles to extract what's relevant, may pursue unproductive paths from instructions that don't apply. Concise, stepwise guidance with a working example outperforms exhaustive documentation. When you find yourself covering every edge case, consider whether most are better handled by the agent's own judgment.

### Structure with progressive disclosure

Keep `SKILL.md` under 500 lines and 5000 tokens — the core the agent needs on every run. When more is legitimately needed, move detail to `references/` and tell the agent **when** to load each file.

For example, a hypothetical API skill can say:

```text example
Read references/api-errors.md if the API returns a non-200 status code.
```

That is more useful than a generic "see references/ for details."

## Calibrating control

Not every part needs the same level of prescriptiveness. Match specificity to fragility.

### Match specificity to fragility

**Give the agent freedom** when multiple approaches are valid and the task tolerates variation. Explaining *why* often beats rigid directives.

```markdown
## Code review process

1. Check all database queries for SQL injection (use parameterized queries)
2. Verify authentication checks on every endpoint
3. Look for race conditions in concurrent code paths
4. Confirm error messages don't leak internal details
```

**Be prescriptive** when operations are fragile, consistency matters, or a specific sequence must be followed.

````markdown
## Database migration

Run exactly this sequence:

```bash
python scripts/migrate.py --verify --backup
```

Do not modify the command or add additional flags.
````

Most skills have a mix. Calibrate each part independently.

### Provide defaults, not menus

When multiple tools or approaches could work, pick a default and mention alternatives briefly.

````markdown
<!-- Too many options -->
You can use pypdf, pdfplumber, PyMuPDF, or pdf2image...

<!-- Clear default with escape hatch -->
Use pdfplumber for text extraction:

```python
import pdfplumber
```

For scanned PDFs requiring OCR, use pdf2image with pytesseract instead.
````

### Favor procedures over declarations

A skill should teach the agent *how to approach* a class of problems, not *what to produce* for a specific instance.

```markdown
<!-- Specific answer — only useful for this exact task -->
Join the `orders` table to `customers` on `customer_id`, filter where
`region = 'EMEA'`, and sum the `amount` column.

<!-- Reusable method — works for any analytical query -->
1. Read the schema from `references/schema.yaml` to find relevant tables
2. Join tables using the `_id` foreign key convention
3. Apply any filters from the user's request as WHERE clauses
4. Aggregate numeric columns as needed and format as a markdown table
```

Specific details (output templates, hard constraints like "never output PII", tool-specific instructions) are valuable. The point: the *approach* should generalize even when individual details are specific.

## Patterns for effective instructions

### Gotchas sections

The highest-value content in many skills is a list of gotchas — environment-specific facts that defy reasonable assumptions. These aren't general advice; they're concrete corrections to mistakes the agent will make without being told.

```markdown
## Gotchas

- The `users` table uses soft deletes. Queries must include
  `WHERE deleted_at IS NULL` or results will include deactivated accounts.
- The user ID is `user_id` in the database, `uid` in the auth service,
  and `accountId` in the billing API. All three refer to the same value.
- The `/health` endpoint returns 200 as long as the web server is running,
  even if the database connection is down. Use `/ready` to check full
  service health.
```

Keep gotchas in `SKILL.md` where the agent reads them before encountering the situation. A reference file works if you tell the agent when to load it, but for non-obvious issues, the agent may not recognize the trigger.

When the agent makes a mistake you have to correct, add the correction to the gotchas section. This is one of the most direct ways to improve a skill iteratively.

### Templates for output format

When the agent must produce output in a specific format, provide a template. Agents pattern-match well against concrete structures. Short templates can live inline; longer ones go in `assets/`.

````markdown
## Report structure

Use this template, adapting sections as needed:

```markdown
# [Analysis Title]

## Executive summary
[One-paragraph overview of key findings]

## Key findings
- Finding 1 with supporting data
- Finding 2 with supporting data

## Recommendations
1. Specific actionable recommendation
2. Specific actionable recommendation
```
````

### Checklists for multi-step workflows

An explicit checklist helps the agent track progress and avoid skipping steps, especially when steps have dependencies or validation gates.

```markdown
## Form processing workflow

Progress:
- [ ] Step 1: Analyze the form (run `scripts/analyze_form.py`)
- [ ] Step 2: Create field mapping (edit `fields.json`)
- [ ] Step 3: Validate mapping (run `scripts/validate_fields.py`)
- [ ] Step 4: Fill the form (run `scripts/fill_form.py`)
- [ ] Step 5: Verify output (run `scripts/verify_output.py`)
```

### Validation loops

Instruct the agent to validate its own work before moving on: do, validate, fix, repeat.

```markdown
## Editing workflow

1. Make your edits
2. Run validation: `python scripts/validate.py output/`
3. If validation fails:
   - Review the error message
   - Fix the issues
   - Run validation again
4. Only proceed when validation passes
```

A reference document can also be the "validator" — instruct the agent to check its work against the reference before finalizing.

### Plan-validate-execute

For batch or destructive operations: create an intermediate plan, validate it against a source of truth, then execute.

```markdown
## PDF form filling

1. Extract form fields: `python scripts/analyze_form.py input.pdf` → `form_fields.json`
2. Create `field_values.json` mapping each field to its intended value
3. Validate: `python scripts/validate_fields.py form_fields.json field_values.json`
4. If validation fails, revise `field_values.json` and re-validate
5. Fill the form: `python scripts/fill_form.py input.pdf field_values.json output.pdf`
```

The key ingredient is step 3: a validation script that checks the plan against the source of truth. Errors like "Field 'signature_date' not found — available fields: customer_name, order_total, signature_date_signed" give the agent enough information to self-correct.

### Bundling reusable scripts

When iterating on a skill, compare execution traces across test cases. If the agent independently reinvents the same logic each run (building charts, parsing a format, validating output), that's the signal to write a tested script once and bundle it. See [scripts-guide.md](scripts-guide.md).

## Writing for an agent reader

### Explain why, not louder

A rule with its reason generalizes; a rule in capitals gets obeyed literally and misses the cases the author did not think of. Write "Quote the file path in full, because the path often contains spaces" instead of "ALWAYS quote paths". Reserve emphasis for the few hard guardrails where a miss is costly. Start from a draft, then reread it as a stranger and cut what is not pulling weight.

### The description is a context pointer

The description sits in the agent's context on every turn and decides whether the body is ever read. Treat each word as paid for on every turn:

- **Front-load the leading word.** Put the main trigger first.
- **One trigger per branch.** A branch is a distinct case the skill handles. "create a skill", "write a skill" and "author a skill" are one branch; keep the one people really type.
- **Say what it is and when to reach for it**, and cut identity the body already carries.
- A must-have body behind a weak pointer is a reliability bug. Sharpen the wording first; inline the content only if sharpening fails.

### Choose who can invoke it

Two choices, trading two costs:

- **Agent-invoked** (a description the agent reads): the agent can fire it and other skills can reach it. Cost: the description is always in context.
- **User-invoked** (the agent is not allowed to fire it; where supported, for example `disable-model-invocation: true`): zero context cost, but a human has to remember it exists. Cost: attention of the person.

If a skill only ever runs because a person types its name, make it user-invoked. When user-invoked skills pile up, add one router skill that names them and says when to use each; it can only suggest, never fire them.

### Every step ends on a checkable condition

A step without a finish line invites premature completion: the agent ends it early because later steps are visible and pulling. Write the criterion so "done" and "not done" can be told apart ("every changed file has a test that names it", not "tests are adequate"). Make it exhaustive, not just checkable: "every modified model accounted for" forces the digging that "produce a change list" does not. If the bound stays fuzzy and you see the rush, split the steps so the later ones are not in view.

### Prompt the positive

Telling an agent what not to do keeps the forbidden thing in its context and makes it more likely. State the behavior you want ("write one-line comments"). Keep a prohibition for a hard guardrail you cannot phrase positively, and pair it with the target behavior. Note the difference with the `Do NOT use for` clause in a description: that routes between skills (a boundary), it does not steer behavior inside a skill.

### Leading words

A short concept the model already knows ("tracer bullet", "red-green", "blast radius") does the work of a sentence, and anchors the same behavior each time it recurs. Repeat the token, never the sentence. A coined term recruits nothing; pay for its definition or pick an existing one.

### Prune

- **One home per meaning.** The same rule in two places drifts and inflates in weight.
- **The environment is the source of truth.** `--help`, `package.json` scripts and config files answer lookups better than a copy in the skill that goes stale. Cache only what the agent cannot find by looking: the convention nobody wrote down, the reason behind a choice, the gotcha.
- **Check relevance on every line.** Lines that never bear on the task, or describe a world that changed, are sediment. Adding feels safe and removing feels risky; the result is layers nobody dares remove.
- **Keep related things together.** A concept's definition, rules and caveats live under one heading.

### Failure-mode sections

Add three short sections to skills that run a workflow. They are where an agent most needs a human's foresight:

- **Common rationalizations**: the excuses the agent will make for skipping a step, each with the reply.
- **Red flags**: observable signs the run has gone off track.
- **Verification**: the evidence required before claiming done (a command and its expected output).

### Not everything should be a skill

Before building, ask whether a skill is the right container. A one-off task, a single preference, or a rule that fits in one line of `AGENTS.md` should not become a skill; each skill costs context, attention and maintenance. Say so to the user and propose the smaller form. When a workflow does earn a skill, keep it one coherent unit: a procedure with its rules, validations and scripts, not an umbrella that owns several unrelated jobs.

### Troubleshooting section

List the two or three failures you actually saw, each as symptom, cause and fix. This is the cheapest content to write while testing and the first thing a stuck agent needs.
