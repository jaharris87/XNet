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
`taskwait` waits for every child task of the calling thread, including tasks an
application created, not only XNet's.

Vendor libraries run on XNet's own stream, which OpenMP tasks do not order.
With the HIP/ROCm backend, `source/xnet_linalg.F90` runs `!$omp taskwait`
before each hipBLAS or rocSOLVER call (in the wrappers, before the device
presence test) and the existing `stream_sync` after it. The batched LU
factorization leaves the stream unsynchronized; its factors are read only by
the batched solve on the same stream, which synchronizes, or after the
`idiag >= 6` synchronization in `jacobian_decomp`. OpenMP offload with the
cuBLAS or MAGMA backend configures but is untested: four of its wrappers have
no `taskwait`, and its batched paths have no `stream_sync`. (OpenACC builds put
the library on the queue's stream instead.) The OpenMP `interop` construct and
task `detach` were evaluated for this boundary on Frontier with CCE 21.0.4 (see
issue 65): `interop` returned the HIP default stream and gave no measured
benefit, and `detach` failed with one host thread.

`omp_target_is_present` and `omp_get_mapped_ptr` see an asynchronous enter data
only after its task has run, so `jacobian_initialize` waits before `dev_ptr`
and the wrappers wait before `device_is_present`.

In `xnet_api.F90`, loops with `XIF(on_device)` run on the host when the caller
passes host arrays. In OpenMP they are then deferred host target tasks, so the
routine waits on the queue in both cases before the host reads their results.
Every public `xnet_*` routine returns with XNet's target tasks complete.

Many internal routines return while their tasks still name automatic arrays
(for example `t09`, `dt09` and `ene` in `cross_sect`) and local pointers (each
routine's `mask`). OpenMP treats mapped items as shared in a deferred target
task, so this is correct only when the compiler resolves map-clause items while
creating the task. The `lifetime` probe form checks that behavior.

## Commands

The runner preprocesses with the production C-preprocessor flags and builds a
small stand-alone probe. The directive inspection alone runs anywhere:

```bash
python3 test/qualification/omp_tasks/run_task_order_checks.py \
    --work-dir /tmp/xnet-task-order --skip-probe
```

Without `--skip-probe` the default compiler is `gfortran`, whose
OpenMP-offload ordering fails (see below), so the probe forms fail locally.
On an OpenMP-offload system, pass the build's compiler and offload flags, the
Cray preprocessing filter if the production build uses it, and a launcher.
For example, inside a Frontier allocation with the XNet CCE environment loaded:

```bash
python3 test/qualification/omp_tasks/run_task_order_checks.py \
    --work-dir "$RUN_DIR/task-order" --fc ftn --fflags "-O2 -fopenmp" \
    --cray-filter --launcher "srun -N1 -n1 -c7 --gpus-per-task=1 --gpu-bind=closest -t 3" \
    --threads 4 --delay 2000000 --generations 20
```

`--threads` sets `OMP_NUM_THREADS` for the probe runs. Choose `--delay` so each
probe loop takes clearly longer than a kernel launch on the device; the output
reports enqueue and join times summed over generations.

## What each check shows

**Directive inspection.** Every `source/*.F90` file is preprocessed for OpenMP
offload and for OpenACC with the same ROCm library backend (other backends are
not inspected). In the OpenMP output:

- every target construct must carry `depend(inout:gpu_queue)`;
- the `nowait` constructs must match the OpenACC `async(gpu_queue)` clauses one
  for one, the synchronous target updates must match the OpenACC updates with
  `wait(gpu_queue)`, and the taskwaits must match the OpenACC standalone waits
  plus the taskwaits written directly in the source;
- a scan of each routine, following `If`/`Else`/`Select Case` branches, loops
  and calls into routines in any source file, must find a `taskwait` (or a
  synchronous dependent target construct) on every path before each hipBLAS,
  rocBLAS or rocSOLVER call in `xnet_linalg.F90`, with no `nowait` construct in
  between; the unbatched `LUDecomp_GPU`, `LUBksub_GPU` and `LinearSolve_GPU`
  are exempt because their callers in `xnet_linalg.F90` wait first;
- the same scan must find `Call stream_sync` after each such library call
  before any later target construct (the batched LU factorization is exempt, as
  described above);
- every routine in `xnet_api.F90` must have waited for the target tasks it or
  its callees started before each `Return` and its end.

The OpenACC output must contain no OpenMP task clauses. Seven scratch negative
controls must be rejected: macros whose async form drops the dependence;
`xnet_integrate.F90` with the wait clause removed from one update;
`xnet_linalg.F90` with the `taskwait` removed from `LUDecomp` or from
`LUBksubBatched_GPU`, with that `taskwait` moved into one branch of an `If`, or
with the `stream_sync` after the batched solve removed; and `xnet_api.F90` with
the `evolve_batch` wait moved back inside `If (on_device)`. The runner counts
each scratch tree's own taskwaits, so the count comparison does not reject the
library controls by itself.

This inspection checks source spelling, not what a compiler generates. It does
not detect a queue wait that is missing in both models (the counts compare the
OpenMP and OpenACC expansions of the same source line), a host read or
`Deallocate` that follows asynchronous work inside an internal routine, a
removed `stream_sync` after the batched LU factorization, or vendor calls
outside `xnet_linalg.F90`.

**Runtime probe.** `task_order_probe.F90` uses the production macros. Each
generation writes a new tag into the input, runs a producer loop that delays
before writing each element and a consumer loop that reads each element before
its delay, joins, reads the output and reuses the arrays. A consumer that
starts early therefore reads the previous generation. `team` mode creates the
tasks inside a host parallel region so a host-fallback runtime can run them on
other threads; `direct` mode creates them outside any parallel region, as XNet
does in GPU builds.

| Form | What runs | Join | Role |
| --- | --- | --- | --- |
| `sync` | device loops, synchronous | none needed | reference |
| `queue` | device loops, `nowait depend(inout:q)` | update with `depend(inout:q)` | production |
| `queue_taskwait` | device loops, `nowait depend(inout:q)` | `taskwait`, then plain update | production |
| `queue_no_depend` | consumer `nowait` only | update with `depend(inout:q)` | negative control |
| `queue_no_join` | device loops, `nowait depend(inout:q)` | plain update | negative control |
| `host` | host arrays, device clause false, `nowait depend(inout:q)`; per-element delay divided by the 4096 elements | `taskwait` | production (`xnet_api` host path) |
| `host_no_join` | as `host` | none | negative control |
| `lifetime` | a routine maps an automatic array and a local mask pointer, runs a delayed `nowait` kernel, releases the mapping with `nowait` and returns; the caller reuses the stack | `taskwait`, then update | production (local storage after return) |

Every production form must return the new generation everywhere. A negative
control counts only if its production form passed in the same mode; one that
still returns the correct generation was not detected on that compiler,
runtime and device, and the runner reports it as inconclusive.

## Compilers checked

GNU Fortran 16.2.0 (Homebrew, macOS arm64, host fallback) drops `depend`
clauses from combined constructs that begin with `target` (`target teams`,
`target teams distribute`, `target teams distribute parallel do simd`,
`target parallel do`); `-fdump-tree-original` shows a bare `target nowait`.
A standalone `target nowait depend(...)` keeps the clause. With that compiler
the `queue`, `queue_taskwait` and `host` forms fail like their controls, and
the `lifetime` form crashes (it passes with the asynchronous clauses removed),
so GNU Fortran must not be used for OpenMP-offload builds of XNet. XNet's Make
configuration selects OpenMP offload only for Cray Fortran.

Cray Fortran 21.0.4 with ROCm 7.0.2 on a Frontier MI250X GCD keeps the
dependences: `queue`, `queue_taskwait`, `host` and `lifetime` pass in both
modes and `queue_no_depend` is detected. The `lifetime` result shows that this
compiler resolves map-clause items when it creates the task. It blocks the host
thread while enqueueing a `nowait` target task whose dependence is still
outstanding. `queue_no_join` is not detected: its plain `target update from`
returned only after the outstanding consumer finished. `host_no_join` is not
detected either; its enqueue time equals its run time, so the host tasks ran
before the enqueue returned. A missing join therefore cannot be observed with
this probe on that compiler (issue 65 records the measurements). No other
compiler has been checked; run the probe before using one.
