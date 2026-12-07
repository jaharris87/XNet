# OpenMP async-queue ordering checks

These checks support the OpenMP-offload form of XNet's async-queue directives
([issue 65](https://github.com/jaharris87/XNet/issues/65)). They are not part of
the ordinary regression list and do not establish performance.

## What the code does

XNet's offload directives are written for one OpenACC async queue per host
thread, `gpu_queue`. In an OpenMP-offload build the same macros in
`source/xnet_macros.fh` become OpenMP target tasks that all use `gpu_queue` as
their dependence locator:

| Source macro | OpenACC | OpenMP offload |
| --- | --- | --- |
| `XASYNC(gpu_queue)` on a loop, update, enter data or exit data | `async(gpu_queue)` | `nowait depend(inout:gpu_queue)` |
| `XWAIT(gpu_queue)` on an update | `wait(gpu_queue)` | `depend(inout:gpu_queue)` (the update waits, then runs synchronously) |
| `!XDIR XWAIT_QUEUE(gpu_queue)` | `!$acc wait(gpu_queue)` | `!$omp taskwait` |

Each OpenMP task therefore starts after the previous task on the queue, as on
an OpenACC queue. A target construct without `depend` would not wait for
earlier `nowait` tasks, so every target construct carries the dependence.

Vendor libraries (hipBLAS, rocSOLVER, cuBLAS, MAGMA) run on XNet's own stream,
which OpenMP tasks do not order. In OpenMP-offload builds each linear-algebra
wrapper in `source/xnet_linalg.F90` therefore runs `!$omp taskwait` before the
library call, and the existing `stream_sync` after it. (OpenACC builds put the
library on the queue's stream instead.) The OpenMP `interop` construct and task
`detach` were evaluated for this boundary on Frontier with CCE 21.0.4 (see
issue 65): `interop` returned the HIP default stream and gave no measured
benefit, and `detach` failed with one host thread.

In `xnet_api.F90`, loops with `XIF(on_device)` run on the host when the caller
passes host arrays. In OpenMP they are then deferred host target tasks, so the
routine waits on the queue in both cases before the host reads their results.
OpenACC and CPU builds preprocess to the same directive lines as before.

## Commands

The runner preprocesses with the production C-preprocessor flags and builds a
small stand-alone probe. Local host-fallback check:

```bash
python3 test/qualification/omp_tasks/run_task_order_checks.py \
    --work-dir /tmp/xnet-task-order --threads 4
```

On an OpenMP-offload system, pass the build's compiler and offload flags, the
Cray preprocessing filter if the production build uses it, and a launcher.
For example, inside a Frontier allocation with the XNet CCE environment loaded:

```bash
python3 test/qualification/omp_tasks/run_task_order_checks.py \
    --work-dir "$RUN_DIR/task-order" --fc ftn --fflags "-O2 -fopenmp" \
    --cray-filter --launcher "srun -n1 -c7 --gpus=1" --threads 4 \
    --delay 2000000 --generations 20
```

Choose `--delay` so each probe loop takes clearly longer than a kernel launch
on the device; the output reports enqueue and join times summed over
generations.

## What each check shows

**Directive inspection.** Every `source/*.F90` file is preprocessed for OpenMP
offload and for OpenACC with the same ROCm library backend. In the OpenMP
output every target construct must carry `depend(inout:gpu_queue)`; the
`nowait` constructs must match the OpenACC `async(gpu_queue)` clauses one for
one, the synchronous target updates must match the OpenACC updates with
`wait(gpu_queue)`, and the taskwaits must match the OpenACC standalone waits
plus the library-boundary taskwaits. The OpenACC output must contain no OpenMP
task clauses. Every routine that reaches a hipBLAS or rocSOLVER call in
`xnet_linalg.F90`, directly or through other routines in any source file, must
run `taskwait` first with no `nowait` target construct in between; the
unbatched `LUDecomp_GPU`, `LUBksub_GPU` and `LinearSolve_GPU` are the only
exceptions, and their callers in `xnet_linalg.F90` run the `taskwait`. This
scan reads each routine top to bottom and ignores `If`/`Else` branches. Four
scratch negative controls must be rejected: macros whose async form drops the
dependence, `xnet_integrate.F90` with the wait clause removed from one update,
and `xnet_linalg.F90` with the `taskwait` removed from `LUDecomp` or from
`LUBksubBatched_GPU`. This shows the source spelling, not what a compiler
generates.

**Runtime probe.** `task_order_probe.F90` uses the production macros. Each
generation writes a new tag into mapped input, sends it with an asynchronous
update, runs a producer loop that delays before writing each element and a
consumer loop that reads each element before its delay, joins, reads the
output and reuses the arrays. A consumer that starts early therefore reads the
previous generation. `team` mode creates the tasks inside a host
parallel region so a host-fallback runtime can run them on other threads;
`direct` mode creates them outside any parallel region, as XNet does in GPU
builds.

| Form | Consumer | Join | Role |
| --- | --- | --- | --- |
| `sync` | synchronous | none needed | reference |
| `queue` | `nowait depend(inout:q)` | update with `depend(inout:q)` | production |
| `queue_taskwait` | `nowait depend(inout:q)` | `taskwait`, then plain update | production |
| `queue_no_depend` | `nowait` only | update with `depend(inout:q)` | negative control |
| `queue_no_join` | `nowait depend(inout:q)` | plain update | negative control |

Every form without a control must return the new generation everywhere. A
negative control that still returns the correct generation was not detected
on that compiler, runtime and device; the runner reports it as inconclusive.

## Compilers checked

GNU Fortran 16.2.0 (Homebrew, macOS arm64, host fallback) drops `depend`
clauses from combined constructs that begin with `target` (`target teams`,
`target teams distribute`, `target teams distribute parallel do simd`,
`target parallel do`); `-fdump-tree-original` shows a bare `target nowait`.
A standalone `target nowait depend(...)` keeps the clause. With that compiler
the `queue` and `queue_taskwait` forms fail like their controls, so GNU
Fortran must not be used for OpenMP-offload builds of XNet. XNet's Make
configuration selects OpenMP offload only for Cray Fortran.

Cray Fortran 21.0.4 with ROCm 7.0.2 on a Frontier MI250X GCD keeps the
dependences: `queue` and `queue_taskwait` pass and `queue_no_depend` is
detected. It also blocks the host thread while enqueueing a `nowait` target
task whose dependence is still outstanding, so `queue_no_join` is not detected
at run time with that compiler; the directive inspection covers that edge
(issue 65 records the measurements).
