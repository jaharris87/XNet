# Maintainer workflow

> Read this document when creating or changing issues, branches, pull
> requests, review findings, coordinated work, or repository integration.

This workflow keeps development focused, evidence-oriented, independently
reviewed, and ready for human scientific judgment. Apply its detail in
proportion to the risk and size of the task.

## Branch policy

The fork's branches have distinct roles:

- `main` mirrors upstream `main` and receives synchronization updates from
  upstream.
- `development` receives feature work and supplies the staged changes for
  eventual upstream integration.
- feature branches start from the current `development` branch and target PRs
  back to `development`.

Name a feature branch for its issue, for example:

```text
work/<issue-number>-<short-name>
```

An existing or tool-generated prefix is also acceptable. A prefix does not
say who owns the work or which tool must continue it. Continue on a suitable
existing branch without renaming it when the developer changes.

Confirm the base branch and worktree state before branching. Preserve user
changes and report any overlap with the intended work.

For a feature branch:

1. inspect the worktree and current branch;
2. fetch `origin`;
3. compare local `development` with `origin/development`, including ahead,
   behind, and divergence state;
4. resolve unexpected local commits or missing remote commits with the
   maintainer;
5. branch from the exact `development` commit confirmed for the issue.

A clean worktree describes file state. The branch comparison establishes the
base commit for the proposed change.

The maintainer decides when accumulated work on `development` is ready for an
upstream PR or other upstream integration process. After upstream accepts the
work, synchronize the fork's `main` and reconcile `development` as directed by
the maintainer. Record the integration decision and combined validation in the
relevant issue or PR.

## Governing issue

Create or identify the governing GitHub issue before repository work intended
for merge. A useful issue states:

- the observed problem or requested capability;
- scientific or user motivation;
- relevant files or subsystems when known;
- constraints and non-goals;
- acceptance criteria;
- required tests and validation evidence;
- expected numerical, compatibility, portability, or performance changes;
- behavior and interfaces that must remain stable.

Separate the problem and acceptance criteria from a speculative implementation
when the solution still requires investigation.

New implementation or design issues include a short section with this heading:

### Simplicity / HPC design constraints

State the concrete problem; the smallest plausible change to Fortran source,
GNU Make configuration, runtime input/output, or test tooling; the established
XNet, Fortran, Make, MPI, or accelerator practice to follow; non-goals; and any
new dependency, module layer, build-selection path, or runtime mechanism that
requires additional evidence. Record reasonable unsupported-use constraints
rather than requiring speculative misuse protection.

## Authority, live status, and supersession records

Use the native GitHub parent/subissue relationship for every new finite
coordinated project and its component issues. A Markdown checklist may mirror the
component set, but it does not replace the native relationship. Record the
parent, child status, and dependencies in GitHub so the relationship remains
queryable outside a single issue body.

For a medium- or high-risk issue or PR, add a concise current-status or
handoff record. It identifies the current status; governing and parent issue;
authorized scope and explicit non-goals; applicable risk classes and
risk-selected review roles from the [review playbook](review-playbook.md);
required checks; current exact pushed candidate SHA, when one exists;
requested decision; limitations; and blocking questions. Do not require this
packet for trivial work, and do not replace detailed evidence or review rounds
with it.

Keep requirements, verified facts, observed results, candidate designs,
maintainer decisions, open questions, and residual limitations visibly
distinct. A current-status summary reports state; it does not turn a proposal,
assumption, or unresolved question into accepted authority.

At component closeout and final initiative integration, update the parent
record with the as-of date and current `development` SHA; completed, active,
and blocked native children; changed dependencies; and remaining work. Keep
detailed evidence in immutable issue or PR comments, or in other
durable records linked from the summary.

When an issue or PR is superseded or abandoned, make that state visible in its
record. Name the authoritative successor, state the reason, and say explicitly
that the superseded record is not implementation authority. Do not silently
reinterpret a plausible-looking historical specification, and do not edit
historical records merely to apply this convention without separate authority.

An issue can add task-specific detail while repository-wide safety,
compatibility, and evidence requirements remain in force. Report conflicts or
ambiguous authority to the maintainer before proceeding.

### Checkpoints and handoff

Keep a short checkpoint for medium- or high-risk work and for any task that
spans sessions or worktrees or involves scientific decisions or costly
validation. A brief low-risk change needs only the ordinary issue, diff, and
PR.

The checkpoint extends the status or handoff record above. The governing
issue's record is the starting point. Before a PR exists, add short dated
checkpoints to the issue. Once a draft PR exists, link it from the issue and
keep candidate-specific updates on the PR. Preserve earlier evidence and
decisions in dated comments or revisioned reports. Give independent tasks
their own issues. For parallel work on one issue, identify each branch and
worktree in its own comment and link those comments from the issue.

Update the checkpoint when scoping starts, when an investigation changes the
plan, when a decision or failed approach changes the next action, when a
candidate is pushed, when a validation or review round finishes, when work
blocks, pauses, or changes hands, and when it closes. Link existing records
instead of copying them, and omit empty items:

- **Task and authority:** issue and parent, phase, approved scope and
  exclusions, scientific constraints, acceptance criteria, and the current
  plan or decision with who approved it. Distinguish proposals from approved
  choices.
- **Recoverable work:** fork, branch, base and current commit, pushed SHA, and
  PR. State whether the worktree is clean, which staged, unstaged, or
  untracked files matter and how an authorized successor can retrieve them,
  and any running jobs or checks, their owner, and their IDs.
- **Progress and evidence:** completed work and outstanding criteria. For each
  material result give the revision, configuration, command or run, outcome,
  and limits. Label interpretations, assumptions, missing checks, and
  inaccessible evidence.
- **Decisions and next action:** decisions and their reasons, failed
  approaches and what ruled them out, open questions, who must approve what,
  the first safe next action, and the completion conditions.

For an implementation checkpoint, copy whichever lines are useful:

```markdown
- **Task and authority** — [issue and approval]; preserve [scientific or interface constraint].
- **Recoverable work** — [branch] at [pushed SHA]; [worktree state and any local-only work].
- **Progress and evidence** — [run or comparison] at [revision] showed [result]; [remaining check].
- **Decisions and next action** — [choice and reason]; [role] will [authorized action] and stop at [decision or result].
```

If GitHub is unavailable, keep a task-scoped Markdown note on the working
branch or in an approved shared location, link it from the issue or PR later,
and say which work exists only locally. Remove a note on the working branch
before merge.

A checkpoint is not a reviewer brief. Brief independent reviewers as the
[review playbook](review-playbook.md) describes.

**Before handing off,** inspect the branch, remotes, `HEAD`, staged and
unstaged diffs, and untracked files. Commit and push intended work when
allowed, or use an approved restricted transfer with its base commit and
retrieval instructions. Identify remaining local edits and external runs.
Preserve unrelated user changes. Publish only material authorized for that
repository and recipient; keep private conversations, credentials, account
data, and restricted inputs out of public records.

When handing work to the maintainer to start the next session, record the
recipient's role, next authorized action, and stopping point in the linked
checkpoint. Standalone reviewers hand back through the playbook's PR comment
procedure and leave the checkpoint for the maintainer or implementer.
For implementation or other continuation, give the maintainer this prompt:

```text
Continue #<issue-or-PR>
```

For independent review, link the playbook's neutral brief and record the
pushed candidate SHA in the checkpoint. Give the maintainer the brief text
for a browser-only reviewer or one without API access. For a reviewer with
API access, you can give a prompt naming the SHA and a request for just the
brief comment, for example:

```bash
gh api repos/OWNER/REPO/issues/comments/COMMENT_ID --jq .body
```

A GitHub comment permalink opens the PR discussion. Ask the reviewer to
leave the PR description and other PR comments unread until they form their
judgment.

For substantial work, finish by presenting the maintainer with the
[next-session profile](#next-session-profile) and the paste-ready prompt.
The maintainer chooses and starts the receiving session. Trivial tasks and
routine continuation in the same session need no profile.

**When resuming implementation or other continuation,** start from the issue
and the root `AGENTS.md`. Work in the intended worktree and confirm that the
tool loaded that file. If it did not, record the tool and version, workspace
root, and any relevant setting, then read the file explicitly if permitted.
Verify the fork, applicable approval, latest checkpoint, PR, and remote head.
Check other worktrees before switching branches. After fetching, compare the
checkout with the record:

```bash
git status --short --branch --untracked-files=all
git rev-parse HEAD
git rev-parse origin/<recorded-branch>
git log --left-right --oneline origin/development...HEAD
```

Inspect the diff and evidence for the claimed revision. Check for review
comments on the candidate posted since the last checkpoint. If returning
from review, confirm that the records for all selected roles are on the PR
before recording dispositions, then update the checkpoint. Recover
outstanding work or identify what is missing, and record any mismatch and
its effect on the next action. Preserve local changes. Ask the responsible
maintainer when scope, approval, or scientific interpretation is unclear.
A checkpoint does not renew a scheduler approval or grant another provider
access. Repeat a check when a change or missing evidence calls for it.

If a session ends unexpectedly or exhausts its quota, use the latest
checkpoint even if there was no outgoing message. Look for newer commits,
PR reviews, CI results, and run records. If you can access the original
worktree, inspect its local commits and staged, unstaged, and untracked
changes before editing. Check the owner and status of a running job before
considering a repeat. If the worktree or outputs are inaccessible, record
what you recovered, what is unknown, and where the evidence ends. Update
the checkpoint and continue from the last supported state. Ask the owner
for missing inputs or approval when they affect the next action.

## Investigation

For nontrivial work, investigate before modification and record a concise
report or plan covering:

- involved entry points and code paths;
- build-time and runtime configurations involved;
- shared state, interfaces, and assumptions;
- existing tests and their limitations;
- uncertainties and questions requiring maintainer input;
- the smallest credible change;
- likely failure modes and unintended effects;
- planned evidence for each acceptance criterion.

Small, low-risk tasks can combine investigation and implementation. Changes to
physics, numerical algorithms, public interfaces, build logic, dependencies,
or performance-sensitive paths benefit from an explicit scope check before
editing.

## Implementation

Implement one cohesive issue scope on the feature branch:

- keep the diff focused;
- preserve unrelated user work;
- add or update tests and reproducible evidence;
- record necessary departures from the issue or investigation plan;
- keep generated and machine-specific files out of commits;
- review changes for serial, MPI, threading, accelerator, and compiler effects
  relevant to the touched code.

For a defect fix, identify or add evidence that distinguishes faulty behavior
from corrected behavior. Prefer demonstrating the pre-fix failure when
practical. See `scientific-validation.md` for numerical and physics changes.

Successful implementation and local verification are not a terminal state for
work intended for merge. Continue through self-review, commit, push, draft PR,
independent review, findings disposition, and maintainer handoff unless the
maintainer explicitly requested local-only work or a documented blocker
prevents progress. Report any such blocker with the incomplete handoff.

## Self-review before the PR

Review the complete diff against the governing issue:

- check every acceptance criterion;
- identify unnecessary edits and cleanup creep;
- confirm tests exercise the intended defect or requirement;
- inspect error paths and relevant limiting cases;
- check comments and documentation against the implementation;
- check for generated files, debug code, and local paths;
- assess floating-point ordering, reproducibility, compatibility, portability,
  and performance effects;
- align the summary with the evidence actually collected.

Local self-review may occur before a PR exists and prepares the change to be
committed and pushed as the review candidate.

## Committing and pushing the review candidate

After self-review, commit the complete review candidate and push the feature
branch. The pushed commit provides the exact candidate for the draft PR and
independent review.

## Opening the draft PR

Open a draft feature PR targeting `development` and reference the governing
issue in the PR description. Use the issue number or URL so the PR record
remains traceable. A **Development** sidebar link is optional. Record:

- the problem and implemented change;
- explicit non-goals and deferred work;
- files, interfaces, and users affected;
- exact build and test commands;
- compiler and relevant build variables;
- numerical comparisons, reference sources, and tolerances;
- expected and observed behavior;
- performance measurements when relevant;
- remaining checks and unavailable configurations;
- known uncertainties or maintainer decisions still needed.

Keep claims proportional to the recorded evidence.

## Independent adversarial review

Do not begin independent review until the draft PR exists, targets
`development`, and the review candidate is committed and pushed. The reviewer
brief or review record must identify the PR and exact candidate commit. The
open PR state is the review source of record; a local diff may supplement it
but does not replace it.

Use [the independent review playbook](review-playbook.md) to declare all
applicable risk classes, select the minimum credible set of composable roles,
prepare read-only fresh-context briefs, challenge XNet-specific false passes,
and record invocations. `PASS` is valid when a reviewer cannot establish a
consequential issue. Record limitations even when the result is `PASS`.

Preserve each original consequential finding under a stable ID before
implementation responses materially alter the reviewed code. Post confirmed
or potentially consequential findings to the PR. Summarize low-value
duplicates and clearly inapplicable findings so the review record stays
useful; do not use finding quotas or arbitrary style, size, or complexity
thresholds.

## Findings disposition

Give every consequential finding one disposition:

- **Agree and fix:** change the implementation or evidence and verify the
  result.
- **Disagree with evidence:** explain the reasoning and cite code, tests,
  numerical results, or authoritative references.
- **Defer with reason:** explain why the work is outside the PR, record the
  consequence, and create or identify an appropriate follow-up location.
- **Accepted limitation:** preserve the bounded gap and identify the human
  authority accepting it. This does not silently waive an acceptance
  criterion.

Post a disposition summary after each substantive review round. Include
non-blocking findings in the summary when they affect future maintenance or
scientific understanding.

When a disposition creates a review-generated follow-up, record the
originating PR; reviewed exact candidate SHA and stable finding ID when known;
the disposition; why the finding is non-blocking; effect on the accepted
claim; bounded scope and non-goals; trigger or priority; completion evidence;
and parent relationship. Use a native parent/subissue relationship when the
follow-up belongs to a finite initiative. The follow-up record complements the
preserved finding and does not replace it.

Commit and push substantive review fixes. When the changes can introduce new
defects or materially change the reviewed solution, repeat independent review.
Identify both the prior and replacement pushed commits, verify accepted
findings, and inspect material repair risk as specified by the playbook. Review
is complete when:

- merge-blocking findings are resolved;
- remaining findings have documented dispositions;
- required evidence is present;
- further review is unlikely to add useful evidence.

Escalate persistent disagreement, repeated review churn, scientific
uncertainty, or an unclear stopping point to the maintainer.

## Ready-to-merge handoff

Hand the PR to the human maintainer with:

- a final issue and acceptance-criteria check;
- a concise diff summary;
- exact verification evidence;
- the review and disposition summary;
- remaining non-blocking work and limitations;
- any scientific or architectural decisions requiring human judgment.

Before that handoff, add a final `development` freshness record. Identify the
reviewed exact candidate SHA, then-current `development` SHA, intervening
changes, base-update method, checks rerun, substantive delta from the reviewed
candidate, and whether independent re-review is required. If re-review is
required, record the prior and replacement SHA, stable finding IDs checked,
and repair risk as specified by the playbook. A refreshed base does not by
itself establish that the review remains applicable; record the basis for that
conclusion. This is a manual readiness record, not authority for an automatic
merge or synchronization.

The human maintainer owns final scientific and architectural judgment, the
merge of ordinary feature PRs, and the final integrated umbrella result. An
umbrella issue can explicitly delegate component-PR merges to its orchestrator
under the rules below.

## Post-merge closeout

After the human maintainer merges an ordinary feature PR into `development`:

1. confirm that the merged PR satisfies the governing issue's acceptance
   criteria, or record the remaining work and keep the issue open;
2. when the issue is complete, close it as completed; and
3. add a closing comment that links the merged PR and identifies any deferred
   follow-up work.

The human maintainer initiates this closeout. An agent may prepare the record
or close the issue only with explicit maintainer authorization.

GitHub processes issue-closing keywords such as `Closes #123` only for pull
requests targeting the repository's default branch. XNet feature PRs target
`development`, so those keywords do not close the issue and do not replace
this post-merge step. If a later PR to `main` is intended to close an issue
that remains open, put the closing keyword in that PR description or in a
commit message merged into `main`.

## Choosing a developer or reviewer

One developer can carry a small change from scoping through self-review.
For substantial work, split, combine, or revisit the responsibilities below
when a change of expertise, access, or available time justifies the handoff.
Independent review still needs fresh context.

| Role | Inputs and useful capabilities | Result and handoff point |
| --- | --- | --- |
| Scoping and requirements | Use the reported problem and affected use cases to identify scientific and interface constraints. | Issue with acceptance criteria, exclusions, and questions for the maintainer. Seek a decision if scientific intent is unclear. |
| Investigation and design | Trace the relevant Fortran, solver, or build paths using the issue, inputs, and prior results. | Recommend the smallest credible change and how to test it. Take consequential scientific or architectural choices to the maintainer. |
| Preparation, baseline, and tests | Use a named revision and representative inputs to reproduce behavior and design a check that can detect the defect. | Hand off a repeatable baseline and the failing case when practical. Identify the quantities and configurations the check covers. |
| Core implementation | Apply the approved scope and baseline tests with the Fortran or tooling skills the change requires. | Hand off a recoverable revision with the focused diff, checks run, and known gaps. |
| Integration and validation | Exercise the candidate in the affected configurations. Use direct run evidence and justified comparisons for numerical claims. | Record results and limits at the tested revision. Complete self-review, push the candidate, and open a draft PR to development before independent review. |
| Independent adversarial review | Use the neutral brief, pushed draft-PR SHA, diff, and permitted evidence. Choose a reviewer who can challenge the claims for the selected risks. | Record findings or PASS, checks, and limitations under the [review playbook](review-playbook.md). Stop before repair. |
| Findings adjudication, repair, and revalidation | Trace each recorded finding to its consequence. Assess the evidence and the risk introduced by a repair. | Record dispositions, fixes, replacement SHA, and checks. Route substantive changes for independent re-review when warranted. Escalate scientific disagreements. |
| Maintainer acceptance and integration | The maintainer weighs acceptance criteria, validation, dispositions, residual risk, and development freshness. | Accept, request changes, or defer. The maintainer owns ordinary feature merges and initiates post-merge closeout. |

One path through an issue:

```text
Scope → investigate/design ↔ characterize/test → implement ↔ validate
Validated candidate → self-review → push and open draft PR → independent review
Findings → disposition → repair and revalidate if needed → re-review when warranted
Resolved review + final checks → maintainer decision → merge and closeout if accepted
```

- **Required with any person or tool:** the issue's scope, authorized access
  and actions, evidence appropriate to the risk, separation of independent
  review from implementation, and human maintainer decisions.
- **Recommended capabilities:** for a bounded edit, the ability to inspect and
  verify the diff; for multi-module, numerical, or HPC work, sound reasoning
  about the relevant Fortran, physics, configurations, and failure modes; for
  long unattended runs, suitable tool access, persistence, and capture of
  program status and output. A reviewer should be able to challenge the
  claims under review.
- **Advisory preferences:** weigh observed implementation quality, tool
  reliability, independent perspectives, available quota, time, and cost. The
  repository ranks no vendor and assigns no model to a phase.
- **Discretionary:** provider, model, effort, and manual or automated
  execution within the constraints above. Delegate to another provider only
  when tooling, data access, and authorization permit it.

For a localized edit with a reproducer, favor a developer who can make the
change and run that comparison economically. For an unexplained BDF
residual, deeper numerical reasoning may be worth the extra time or quota
to distinguish a Jacobian defect from a tolerance or reference problem.
For a facility run, prioritize authorized hardware access and reliable
capture of placement, direct status, and outputs.

### Next-session profile

When the maintainer will start the next session for substantial work, put
this short profile in your closing message. Link the checkpoint for the work
and evidence. Give the maintainer a recommendation they can override. If you
suggest a particular model or harness, date and link the observation from
comparable work in the task record. Weigh known access, quota, cost, and time.
When evidence or availability is unknown, describe the capabilities needed.
The maintainer forwards only the prompt or neutral brief to an independent
reviewer. Keep the profile, its rationale, and the checkpoint out of the
reviewer's starting context.

```markdown
- **Next session** — [role · complexity and risk · checkpoint link]
- **Choice** — [domain/model skills and tool access; suggested model and alternatives if supported]
- **Effort and rationale** — [effort if selectable; why this choice fits the work and resources]
- **Assignment** — [context or independence needed; authorized next action and stopping point]

**Paste into the receiving session**

> [continuation prompt or neutral review prompt]
```

These examples use the implementation handoff on #294 and the subsequent
review on #295. Both prompts illustrate past assignments.

**Implementation handoff**

- **Next session** — Implement the contributor workflow, moderate complexity
  (class D). Ambiguous handoff instructions can compromise independent review.
  See the December 4 “Earlier checkpoint” in [issue #294](https://github.com/jaharris87/XNet/issues/294)
  and its [implementation approval](https://github.com/jaharris87/XNet/issues/294#issuecomment-7421041617).
- **Choice** — A careful Markdown editor with Git, a writable worktree,
  and access to the fork can do this. Ordinary reasoning effort is a
  reasonable starting point because the proposal identifies the edits.
- **Assignment** — Start fresh in another authorized harness. Check which
  instructions loaded, implement the approved edits, and stop with a
  recoverable commit and a completed check for the next recipient to verify.

**Paste into the receiving session**

> Continue #294

**Independent review handoff**

- **Next session** — Independent requirements/scope re-review, moderate
  complexity (class D). The risk is exposing earlier verdicts at startup.
  [Checkpoint](https://github.com/jaharris87/XNet/pull/295#issuecomment-7424302760).
- **Choice** — If available, Gemini 4 Carbon High in Antigravity performed
  read-only PR inspection in the
  [December 4, 2026 review](https://github.com/jaharris87/XNet/pull/295#issuecomment-7422327740).
  Another model or a human
  familiar with GitHub review access can trace the same paths. Allow extra
  reasoning time to check what each recipient can actually see.
- **Assignment** — Start fresh. Inspect the pushed candidate against the
  neutral brief. Stop after returning the review record under the playbook.

**Paste into the receiving session** (API-capable reviewer)

> Review candidate `9b27fa7b58be34b7bef9fa88f8f61c21a24e9d56`. Read only the brief with `gh api repos/jaharris87/XNet/issues/comments/7424296277 --jq .body` and follow it. Leave the PR description and other PR comments unread until you form your judgment.

## Coordinated umbrella work

Use an orchestrating agent when an explicitly authorized umbrella issue
contains bounded sub-issues whose work can proceed through separate
development cycles. A single bounded PR remains the normal shape for ordinary
tasks.

The orchestrator:

- defines or confirms sub-issue scope and dependencies;
- assigns each sub-issue to its own task and issue-to-PR-review cycle;
- tracks decisions and evidence across components;
- prevents component work from broadening into neighboring scopes;
- reviews component findings and dispositions;
- assesses component readiness and, when the umbrella issue explicitly grants
  it, performs component-PR merges;
- performs integrated build, numerical, compatibility, and performance checks
  required by the parent issue;
- hands the final integrated result to the human maintainer.

Component agents remain within their sub-issue and leave cross-component
scope and merge decisions to the orchestrator.

Review records use ordinary GitHub issues, draft PRs, and comments. The
playbook defines the current role and risk terminology; labels and automation
are not required.
