# OpenMP target-task ordering checks

These checks support the experimental OpenMP target-task build of the two
REACLIB loops in `cross_sect` ([issue 65](https://github.com/jaharris87/XNet/issues/65)).
They are not part of the ordinary regression list and do not establish
performance.

## What the experiment changes

With `-DXNET_OMP_OL_TASKS` in an OpenMP-offload build, the loop that forms the
REACLIB exponents `h1..h4` and their temperature derivatives becomes a target
task with `nowait depend(out:csect_dep)`. The cross-section loop that reads
them becomes a sibling target task with `nowait depend(in:csect_dep)`.
`csect_dep` is a local integer that is only used as a dependence locator. An
OpenMP `taskgroup` encloses both loops and ends before the `idiag >= 6`
diagnostic copy, the exit-data release of `mask`, `t09`, `dt09` and `ene`, and
the return. All other target work, data mapping, EOS, screening, FFN/NNU and
linear-algebra calls stay synchronous. OpenACC, synchronous OpenMP offload and
CPU builds preprocess to the same directive lines as before.

## Commands

The runner preprocesses with the production C-preprocessor flags and builds a
small stand-alone probe. Local host-fallback check with GNU Fortran:

```bash
python3 test/qualification/omp_tasks/run_task_order_checks.py \
    --work-dir /tmp/xnet-task-order --threads 4
```

On an OpenMP-offload system, pass the build's compiler and offload flags, the
Cray preprocessing filter if the production build uses it, and a launcher.
For example, with a Frontier CCE environment loaded:

```bash
python3 test/qualification/omp_tasks/run_task_order_checks.py \
    --work-dir "$SCRATCH_RUN_DIR/task-order" --fc ftn --fflags "-O2 -fopenmp" \
    --cray-filter --launcher "srun -n1 -c7 --gpus=1" --threads 4 \
    --delay 200000 --require-detection
```

Choose `--delay` so the producer takes clearly longer than a kernel launch on
the device; the output reports enqueue and join times summed over generations.

## What each check shows

**Directive inspection.** The preprocessed `cross_sect` must contain exactly
the producer `nowait depend(out:csect_dep)`, the consumer
`nowait depend(in:csect_dep)`, and one taskgroup enclosing both and ending
before the diagnostic update and exit data. The synchronous build must contain
no task directives. The runner also writes two scratch copies of the source,
one without the consumer dependence and one without the taskgroup, and
requires the inspection to reject both. This shows the source spelling, not
what a compiler generates.

**Runtime probe.** `task_order_probe.F90` uses the production macros. Each
generation writes a new tag into mapped input, delays the producer by a fixed
amount of arithmetic, has the consumer copy the producer's work array into a
separate output, reads the output immediately after the join, and then reuses
the arrays. `team` mode creates the tasks inside a host parallel region so a
host-fallback runtime can run them on other threads; `direct` mode creates
them outside any parallel region, as XNet does in GPU builds. The `split_*`
variants spell each loop as a standalone `target nowait depend(...)` around
`teams distribute`. They are a probe reference for compilers that handle
combined constructs differently, not the production spelling.

The synchronous, candidate and split-candidate variants must return the new
generation everywhere. A negative control that still returns the correct
generation was not detected on that compiler, runtime and device; the runner
reports it as inconclusive. On a GPU, an in-order device queue can serialize
two kernels even without a dependence, so an undetected control there does
not show that the dependence is unnecessary.

## Known compiler behavior

GNU Fortran 16.2.0 (Homebrew, macOS arm64, host fallback) drops `depend`
clauses from combined constructs that begin with `target` (`target teams`,
`target teams distribute`, `target teams distribute parallel do simd`,
`target parallel do`); `-fdump-tree-original` shows a bare `target nowait`.
A standalone `target nowait depend(...)` keeps the clause. With that compiler
the production candidate fails the runtime probe exactly like the
no-dependence control, while the split-target reference passes and both of
its controls are detected. Check this on each compiler before relying on the
production spelling.
