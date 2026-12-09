# XNet repository guidance

This file applies to the whole repository. Follow a governing issue or
explicit maintainer instruction when it is more specific and remains
consistent with repository-wide safety, compatibility, and evidence
requirements. Report apparent conflicts before proceeding.

## Project purpose

XNet is a thermonuclear reaction-network code for astrophysical
nucleosynthesis, written primarily in Fortran. It evolves abundances for an
arbitrary collection of nuclei linked by nuclear reaction rates. The stiff ODE
system is integrated with implicit Backward Euler or BDF methods and selectable
linear-algebra implementations.

The principal uses are stand-alone post-processing calculations, commonly
from Lagrangian tracer-particle histories, and integration into multiphysics
simulation packages such as Flash-X and CHIMERA. XNet supports astrophysical
problems ranging from supernovae and neutron-star mergers to X-ray bursts,
novae, and big-bang nucleosynthesis. Portability spans laptops, HPC systems,
multiple compilers, MPI, CPUs, and accelerators.

## Smallest useful working set

Start with the governing issue, the source being changed, and the tests or
inputs that exercise it. Read additional guidance when the task calls for it:

| Read this | When |
| --- | --- |
| `doc/development/build-and-test.md` | Changing build logic, configurations, tests, numerical results, or performance |
| `docs/development/maintainer-workflow.md` | Creating issues, branches, PRs, reviews, or coordinated work |
| `docs/development/review-playbook.md` | Selecting, briefing, recording, or responding to independent review |
| `doc/development/scientific-validation.md` | Changing physics, rates, solvers, convergence, tolerances, or numerical behavior |
| `doc/development/architecture-overview.md` | Work spans modules or requires architectural reasoning |
| `doc/XNet_Formatting_Guidelines.md` | Editing production Fortran |

## Sources of truth

- Use the governing issue for the intended change, its limits, and acceptance
  criteria.
- Use current source and Makefiles for program and build behavior.
- Treat `test/` as historical inputs and run instructions. Establish
  correctness through explicit inspection and appropriate comparisons.
- Use documentation for orientation, then verify task-relevant claims against
  the code.
- Describe current state and proposed design separately. Current structure may
  reflect legacy constraints.
- Report disagreements among the issue, code, tests, and documentation and
  resolve them from evidence or maintainer direction.

## Repository map

- The repository-root `Makefile`, `Makefile.opt`, `Makefile.internal`, and
  `make/` directory contain the GNU Make build.
- `source/` contains production Fortran, the stand-alone driver, and utility
  programs.
- `test/` contains the legacy shell drivers, runtime settings, problem inputs,
  and pre-built `Data_*` networks.
- `tools/` contains vendored numerical code and supporting network-building,
  analysis, thermodynamic, and data utilities. Verify each tool before relying
  on it.
- `doc/` contains user guides, technical developer notes, formatting
  guidance, and scientific or solver references.
- `docs/development/` contains fork-only maintainer, review, and agent
  workflow guidance.

## Build and test essentials

Build the tracked default configuration from the repository root:

```bash
make -j
```

Build products are isolated under a caller-readable directory such as
`build/GNU-OPT` or a directory selected with `BUILD_NAME` or `BUILD_DIR`,
including distinct object and module directories. Major public selectors are
part of the automatic name; incompatible reuse is still rejected when other
recorded settings change. Run only one top-level Make invocation per build
directory and do not clean it while it is in use. Different build directories
generally allow concurrent builds. For Cray Fortran OpenMP offload, run builds
sequentially within one source checkout or use separate source checkouts and
build directories. Cray Fortran writes accelerator intermediates in the
working directory.

The legacy test commands provide useful run recipes and comparisons with
unreliable pass/fail behavior. Treat the wrapper's exit status as wrapper
status. Confirm XNet invocation and completion from direct program status and
produced diagnostics, then inspect diff files before reporting numerical
agreement. See `doc/development/build-and-test.md` for tracked defaults,
utility targets, runtime inputs, test side effects, and evidence requirements.

## Shared HPC facility work

When operating on a managed HPC facility:

- Treat facility documentation and facility-provided agent guidance as
  authoritative for scheduler, module, filesystem, network, accelerator,
  and placement behavior. Verify local facts rather than guessing them.
- Establish whether commands are running on a login node or inside an
  allocated compute environment before doing resource-intensive work.
- Do not submit, cancel, requeue, or modify scheduler jobs or allocations
  without explicit maintainer approval.
- Keep filesystem searches bounded to known repository, build, input, and
  output roots. Do not recursively inspect shared facility filesystems.
- Treat shared/project data and software installations as read-only unless
  the task explicitly authorizes modification.
- Keep source, builds, runtime inputs, and benchmark records separated using
  facility-appropriate storage.
- Record actual modules, compiler/runtime versions, launcher commands,
  scheduler resources, CPU/GPU placement, and binding for facility evidence.

## Core change rules

- Keep changes within the issue. Separate functional work from unrelated
  cleanup, reformatting, file moves, and renames.
- Preserve current behavior before refactoring it. Add characterization
  evidence when behavior lacks clear coverage.
- Record nearby technical debt for separate work.
- Require issue-level evidence and approval before deleting code or data.
- Scope changes to public interfaces, runtime file formats, diagnostic
  formats, numerical algorithms, convergence criteria, physical constants,
  dependencies, and compiler requirements explicitly in the governing issue.
- Avoid new mutable module-global state. Broad removal of existing global
  state requires a dedicated task and adequate tests.
- Preserve serial, MPI, threaded, and accelerator considerations in shared
  code. Report portability for the configurations actually checked.
- Update explicit object prerequisites in `make/dependencies.mk` when a changed
  `Use` dependency affects parallel builds.
- Keep generated objects, module files, executables, runtime outputs,
  comparison files, local paths, and machine-specific settings out of commits.
- Treat the line-oriented `control` input and fixed diagnostic outputs as
  compatibility-sensitive interfaces.

Scientific validity and consequential numerical or architectural choices
remain human maintainer decisions. Agents expose assumptions and evidence for
those decisions.

## Simplicity and scientific-HPC design

Prefer the simplest technically sound solution that meets demonstrated XNet
requirements and remains familiar to scientific-HPC maintainers. Favor
conventional Make, Fortran, POSIX, and existing interface practices. New
required dependencies, extra Fortran wrapper or dispatch layers, additional
GNU Make indirection, or new runtime-selection mechanisms need a demonstrated
XNet requirement and maintainer escalation before adoption.

Document reasonable unsupported-use constraints instead of engineering around
speculative cases. Keep Flash-X and CHIMERA integration proportional to
observed consumer requirements; seek a second real use case before adding a
shared interface or selection mechanism. A maintainer should be able to
understand the local change without learning a new project-specific system.
This policy does not weaken testing, error checking, portability, or scientific
safeguards.

## Fortran essentials

Use surrounding production source as the primary style reference and
`doc/XNet_Formatting_Guidelines.md` as a secondary reference. Vendor binding
files may follow external conventions.

- Limit formatting changes to lines touched by the task.
- Use kinds from `xnet_types`, normally `dp`, consistently with nearby code.
- Retain existing integer-valued control flags across touched interfaces.
- Use `Implicit None`, explicit argument `Intent`, and focused
  `Use ..., Only: ...` lists in ordinary XNet source.
- Comment scientific intent, units, assumptions, and non-obvious algorithms.
- Cite material scientific sources accurately.

## Development workflow

The fork's `main` branch mirrors upstream `main`. Feature work branches from
the verified current `development` base and targets PRs back to `development`.
The maintainer coordinates eventual upstream integration and subsequent
branch synchronization. See `docs/development/maintainer-workflow.md` before
performing repository operations.

Repository work intended for merge follows this compact flow:

1. Create or identify a governing issue with acceptance criteria and required
   evidence.
2. Investigate first for nontrivial work and identify the smallest credible
   change.
3. Implement on a feature branch with appropriate tests or other objective
   evidence.
4. Self-review the complete local diff against the issue.
5. Commit and push the review candidate.
6. Open a draft PR to `development` with exact verification results and
   remaining checks.
7. Only after the draft PR exists and the review candidate is committed and
   pushed, use `docs/development/review-playbook.md` to obtain independent,
   fresh-context review for the risk-selected roles.
8. Give every consequential finding a documented disposition. Push
   substantive review fixes and identify the new commit in any required
   re-review.
9. Hand the PR to the human maintainer after required checks pass and
   merge-blocking findings are resolved.

Successful implementation and local verification do not complete work
intended for merge. Continue through the steps above unless the maintainer
explicitly requested local-only work or a documented blocker prevents
progress; report the blocker when handing off incomplete work.

Another developer, using any tool or none, must be able to continue
substantial work from the fork's issue, Git history, PR, and validation
records without the original conversation. Before starting, pausing,
resuming, or handing off such work, follow "Checkpoints and handoff" in
`docs/development/maintainer-workflow.md`.

## Communication

Write for an XNet collaborator who understands Fortran, reaction networks,
numerical integration, compilers, Make, and scientific HPC, but has not read
the agent conversation that produced the work. Use plain, direct language in
issues, plans, PRs, review comments, documentation, and reports.

Describe the concrete facts: the file or behavior that changed, what a command
or test ran, what result it produced, what failed, what limitation remains, or
what decision is needed. Prefer verbs and concrete nouns to abstract process
terms. Name the routine, module, Make target, compiler option, numerical
result, or affected user when that is what matters.

Use scientific-HPC and Fortran terminology when it is the natural domain
language. Keep agent-workflow, audit, compliance, and evidence-system language
out of normal project prose unless that terminology is itself the subject.
Specialized words such as `contract`, `boundary`, `provenance`, `evidence`,
`identity`, `qualification`, and `artifact` are appropriate when their precise
meaning adds useful information. Ask whether the term adds technical precision
or replaces the concrete thing being described. Likewise, avoid qualifiers
such as `exact`, `explicit`, `retained`, `bounded`, `accepted`,
`authoritative`, and `verified` when they do not distinguish one real case from
another.

For example:

- Prefer "The runner records the compiler version, Make options, launcher
  command, and relevant environment variables" to "The runner retains build
  and execution provenance."
- Prefer "The runner was tested with a serial CPU build, an OpenMP CPU build,
  and a Frontier GPU build" to "The implementation gate is complete."
- Prefer "The historical source is not modified; configurations that require
  a source change are reported as unavailable" to "Verify the
  immutable-source/unavailable boundary."

Keep issues and PR descriptions proportional to the change. Write durable
documentation about XNet behavior, inputs, outputs, and limits rather than the
agent process that happened to produce it.

Report evidence separately from interpretation. Include command outcomes and
important limitations. Treat a successful compile, a zero exit status, and one
hardware configuration as specifically limited evidence.
