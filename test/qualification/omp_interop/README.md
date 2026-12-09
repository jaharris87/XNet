# OpenMP interop handoff probe

This probe supports [issue 305](https://github.com/jaharris87/XNet/issues/305).
It asks whether an OpenMP `interop` object can order a HIP library call
between OpenMP target tasks without making the host wait. It is not part of
the regression list and does not change XNet.

## What the probe does

XNet runs hipBLAS on its own HIP stream. In OpenMP-offload builds the
library wrappers in `source/xnet_linalg.F90` join the OpenMP queue with
`!$omp taskwait depend(inout:gpu_queue)` before each call and call
`stream_sync` after it, so the host stops at every library call.

The probe repeats one generation `g` several times. All three arrays hold
4096 doubles and stay mapped for the whole run.

1. An OpenMP producer (`nowait depend(inout:q)`) runs a fixed arithmetic
   delay per element, then sets `x = g`.
2. A handoff orders the library stream after the producer.
3. On a library stream of its own, hipBLAS runs a `dgemm` on scratch matrices
   (a library-side delay) and then copies `x` into `y`.
4. A handoff orders later OpenMP tasks after the library stream.
5. An OpenMP consumer (`nowait depend(inout:q)`) copies `y` into `z`.
6. The host joins and counts elements of `z` that differ from `g`.

A step that starts early reads the previous generation, so a stale `z` shows
a missing order.

| Form | Handoff in (step 2) | Handoff out (step 4) | Role |
| --- | --- | --- | --- |
| `sync` | `taskwait depend(inout:q)` | `hipStreamSynchronize` | current XNet pattern, reference |
| `bridge` | `interop use(obj) depend(inout:q) nowait`, event recorded on the interop `targetsync` stream, library stream waits on it | event recorded on the library stream, `targetsync` waits on it, `interop use(obj) depend(inout:q) nowait` | candidate |
| `bridge_no_in` | as `bridge` without the `interop use` | as `bridge` | control: the copy must read a stale `x` |
| `bridge_no_out` | as `bridge` | as `bridge` without the `interop use` | control: the consumer must read a stale `y` |
| `bridge_per_call` | as `bridge`, with a new interop object per generation | as `bridge` | object lifetime variant |

The controls keep the HIP event calls and drop only the `interop use`. If the
events alone order the work, for example because `targetsync` is the HIP null
stream, a control returns no stale generation and the verdict is
`INCONCLUSIVE` rather than a false `PASS`.

The persistent forms create one interop object before the first generation
with `interop init(prefer_type("hip"), targetsync: obj)` and destroy it after
the last. `bridge_per_call` creates its object inside the timed part of each
generation and destroys it after that generation's join, so the destroy never
waits on outstanding work and never races with the next init.

The library stream is created as XNet creates its stream (`blocking`, with
`hipStreamCreate`) or with `hipStreamNonBlocking` (`nonblocking`). A blocking
stream synchronizes with the HIP null stream. If the interop `targetsync`
stream is the null stream, that implicit synchronization can order work with
no handoff at all, so the runner always runs both kinds.

## Output and exit status

```
interop_probe <form> <blocking|nonblocking> [delay [generations [dgemm_n]]]
```

Defaults are `delay=20000`, `generations=10` and `dgemm_n=512`. Each line of
output starts with `XNET_INTEROP_PROBE`. Times exclude the first generation,
which is reported on its own line. `enqueue` is the time from the start of a
generation until the host has submitted the consumer; `join` runs until the
host has the result. `stale_generations_elements_first` counts every
generation, and `stale_timed_generations` counts only generations 2 and later,
the ones the times cover. `interop_directives` is `fortran`, or `c_shim` for a
`PROBE_C_SHIM` build.

| Exit | Meaning |
| --- | --- |
| 0 | every generation returned `g` everywhere (`ordered PASS`) |
| 1 | at least one stale generation (`ordered FAIL`) |
| 2 | bad arguments |
| 3 | interop unavailable: no object, or no `targetsync` stream |
| 4 | a HIP or hipBLAS call returned an error |

## Runner and verdict

`run_interop_probe.py` runs every form in its own process on both stream
kinds with `OMP_TARGET_OFFLOAD=MANDATORY`, keeps the raw output in
`--work-dir` (which must be new or empty), and prints
`INTEROP_PROBE VERDICT <verdict>` last:

```bash
python3 test/qualification/omp_interop/run_interop_probe.py \
    --exe "$BUILD/interop_probe" --work-dir "$RUN_DIR/interop" \
    --launcher "srun -N1 -n1 -c7 --gpus-per-task=1 --gpu-bind=closest" \
    --delay D --generations 10 --dgemm-n N
```

For each stream kind, the first rule that applies gives the verdict; the
combined verdict is the worst over the stream kinds, in the order
`PASS < NO_OVERLAP < INCONCLUSIVE < UNAVAILABLE < UNORDERED < ERROR`.

| Verdict | Rule |
| --- | --- |
| `ERROR` | a stream kind or required form is missing; runs disagree on delay, generations or `dgemm_n`; an output's form or stream tag is wrong; `offloaded` is not `T`; a HIP/hipBLAS error; an exit 3 from `sync` or without `interop_available F`; exit status, `ordered` and stale counts disagree; or a time is not finite, or `join` is not positive |
| `UNORDERED` | `sync`, `bridge` or `bridge_per_call` ran to the end and returned a stale generation |
| `UNAVAILABLE` | a `bridge*` form exited 3 after reporting `interop_available F` |
| `INCONCLUSIVE` | a timed `sync` generation took under 0.05 s, or a control returned no stale generation among generations 2 and later |
| `NO_OVERLAP` | `bridge` enqueue time is over 0.25 of its join time |
| `PASS` | none of the above |

The notes printed before the verdict give the enqueue/join ratios of `sync`,
`bridge` and `bridge_per_call`, and say when the interop directives came from
the C shim.

Choose the delays so that the producer takes longer than the library work
and the library work takes clearly longer than a kernel launch. Then
`bridge_no_in` copies `x` before the producer writes it, and
`bridge_no_out` starts the consumer before the copy ends.

## Builds

Build outside the source tree; the commands below write the executable, the
module file and any objects into the current directory. Set `SRC` to this
directory. GPU builds link `-lhipblas -lamdhip64`. On Frontier:

```bash
# CCE 21.0.4 with ROCm 7.0.2
ftn -O2 -fopenmp $SRC/interop_probe.F90 \
    -L${ROCM_PATH}/lib -lhipblas -lamdhip64 -o interop_probe
```

`omp_get_interop_ptr` and `omp_get_interop_int` are declared through
`bind(C)` in the probe, because CCE's `omp_lib` lacks them. CCE 21.0.4 at
`-O2` inlined `init_interop` at one call site and folded the object back to
`omp_interop_none` after `interop init`, dropping the `targetsync` query; the
object is `Volatile` for that reason.

`PROBE_C_SHIM` replaces the three interop directives with calls into
`interop_shim.c`, for compilers whose Fortran front end cannot express them.
Build the shim with the C compiler of the same family, so one OpenMP runtime
is linked and its `depend(inout: q[0])` names the same address as the
Fortran `depend(inout:q)`. The AFAR 24.4.0 drop needs the shim and OpenMP 6.0
semantics, which allow `nowait` on combined target loops:

```bash
A=/sw/crusher/ums/compilers/afar/therock-afar-24.4.0-multiarch-10.3.0-a71da8f
$A/bin/amdclang -O2 -fopenmp --offload-arch=gfx90a -c $SRC/interop_shim.c
$A/bin/amdflang -O2 -fopenmp -fopenmp-version=60 --offload-arch=gfx90a -cpp -DPROBE_C_SHIM \
    $SRC/interop_probe.F90 interop_shim.o -L$A/lib -lhipblas -lamdhip64 -o interop_probe
```

ROCm amdflang cannot build the probe yet (see Results and issue 311).

GNU Fortran 16.2.0 compiles the probe but cannot link it without ROCm. It
drops `depend` from combined constructs that begin with `target` (see
`../omp_tasks/README.md`), and it ICEs on `interop init` of a host-associated
variable in an internal procedure, which is why `init_interop` is a module
procedure.

## Results

Jobs 6122123 and 6122348 used an earlier version of the probe, in which the
controls also dropped the HIP event calls (see the CCE notes); job 6130884 used
the current probe. Raw output is in
`$MEMBERWORK/ast137/xnet-305/runs/<job>` on Frontier, a scratch area that is
purged; the SHA-256 values below identify the source and executables.

### CCE 21.0.4 with ROCm 7.0.2 (Frontier, 2026-12-08)

Job 6122123, frontier10265, one MI250X GCD (`srun -N1 -n1 -c7
--gpus-per-task=1 --gpu-bind=closest`), `OMP_TARGET_OFFLOAD=MANDATORY`,
`OMP_NUM_THREADS=1`. Modules: `PrgEnv-cray`, `cce/21.0.4`,
`craype-accel-amd-gfx90a`, `rocm/7.0.2`, `hipfort/7.0.2`,
`cray-hdf5-parallel/1.14.3.9`, `cray-python/3.12.12`. Cray Fortran 21.0.4
(`20260924082247_f6a00ff4681e4966b764e2698604a26badc818e2`). Probe source at
commit bc47c31 (`interop_probe.F90` SHA-256 `e1296901...`), runner at 40692bb
(`c728c41e...`), executable `e8c5d6e7...`. Ten generations, `dgemm_n=8192`;
times are sums over generations 2 to 10.

| delay | stream | `sync` enqueue / join (s) | `bridge` enqueue / join (s) | `bridge_per_call` enqueue / join (s) | `bridge_no_out` enqueue / join (s) | stale `no_in` / `no_out`, all (timed) | verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2,000,000 | blocking | 1.597 / 1.597 | 1.597 / 1.597 | 1.597 / 1.598 | 1.340 / 1.597 | 9 (9) / 10 (9) | `NO_OVERLAP` |
| 2,000,000 | nonblocking | 1.597 / 1.597 | 1.597 / 1.597 | 1.597 / 1.597 | 1.340 / 1.597 | 9 (9) / 10 (9) | `NO_OVERLAP` |
| 4,000,000 | blocking | 2.935 / 2.935 | 2.935 / 2.936 | 2.936 / 2.936 | 2.679 / 2.936 | 9 (9) / 10 (9) | `NO_OVERLAP` |
| 4,000,000 | nonblocking | 2.935 / 2.935 | 2.935 / 2.936 | 2.935 / 2.935 | 2.678 / 2.935 | 9 (9) / 10 (9) | `NO_OVERLAP` |

- `interop init` succeeds (`rc 0`, foreign runtime id 5, HIP). The
  `targetsync` handle is the HIP null stream.
- `bridge` and `bridge_per_call` return no stale generation, and both
  controls do. In this version the controls dropped the HIP events as well as
  the `interop use`, so the run does not show which of the two ordered the
  work. With a null `targetsync`, the event calls alone may order it through
  the null stream. Job 6130884 below, with the current controls, shows that
  they do.
- The host waits: `bridge` submits as slowly as `sync`. With `bridge_no_out`
  the host submits about 0.03 s per generation before the results are ready,
  which is the library time. So the wait is in the out-handoff (the event
  calls on the null stream or the `interop use ... depend(inout:q) nowait`),
  until the queue reaches that point. This holds whichever of the two orders
  the work, so `NO_OVERLAP` stands.
- `bridge_per_call` is also ordered and also waits.

### CCE 21.0.4 with ROCm 7.0.2, current probe (Frontier, 2026-12-09)

Job 6130884, frontier10246, same modules, launcher and environment as job
6122123. Probe source as at commit 008baea (`interop_probe.F90` SHA-256
`79d6f991...`), runner `91fed185...`, executable `2b0d686d...`. Ten
generations, `dgemm_n=8192`; times are sums over generations 2 to 10.

| delay | stream | `sync` enqueue / join (s) | `bridge` | `bridge_no_in` | `bridge_no_out` | `bridge_per_call` | stale, every form | verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2,000,000 | blocking | 1.595 / 1.596 | 1.595 / 1.596 | 1.596 / 1.596 | 1.340 / 1.596 | 1.596 / 1.596 | 0 | `INCONCLUSIVE` |
| 2,000,000 | nonblocking | 1.595 / 1.596 | 1.596 / 1.596 | 1.595 / 1.595 | 1.339 / 1.596 | 1.595 / 1.595 | 0 | `INCONCLUSIVE` |
| 4,000,000 | blocking | 2.933 / 2.934 | 2.933 / 2.934 | 2.935 / 2.935 | 2.677 / 2.934 | 2.934 / 2.934 | 0 | `INCONCLUSIVE` |
| 4,000,000 | nonblocking | 2.933 / 2.933 | 2.934 / 2.934 | 2.934 / 2.934 | 2.678 / 2.934 | 2.934 / 2.935 | 0 | `INCONCLUSIVE` |

- With the `interop use` removed and the HIP events kept, neither control
  returns a stale generation, on either stream kind. The HIP event calls on
  the null `targetsync` stream order the work by themselves; the run gives no
  evidence that `interop use` adds ordering.
- A `CRAY_ACC_DEBUG=3` trace of `bridge` (3 generations, `delay=200000`,
  `dgemm_n=1024`) shows each `interop use ... depend(inout:q) nowait` as two
  runtime joins, from the stream holding the `q` dependence to the null stream
  and back (`Join ... stream 0xaed7b0 to stream (nil)`). The trace shows no
  host wait there.
- The host still waits: `bridge` and `bridge_no_in` submit as slowly as
  `sync`, and `bridge_no_out` submits about 0.03 s per generation sooner, as
  in job 6122123. Whether that wait comes from CCE's join or from HIP's
  null-stream handling was not investigated.
- For XNet this means an interop handoff on CCE 21.0.4 is not asynchronous and
  routes every handoff through the HIP null stream. Each XNet thread has its
  own blocking HIP stream, so null-stream work would also order the threads'
  library calls against each other; this probe runs one thread and does not
  measure that.

### amdflang (Frontier, compile only, 2026-12-08)

| Compiler | Outcome |
| --- | --- |
| ROCm 7.0.2 amdflang (flang-new 20) | `interop` does not parse |
| ROCm 7.2.0 amdflang (flang 22) | `depend` rejected on `interop use`/`destroy`; `interop` not lowered; `taskwait depend` not lowered; `nowait` target with privatization not lowered |
| ROCm 7.14.1 and 10.0.0 amdflang (flang 23) | as 7.2.0, except the last; `depend` on `target update` not lowered |
| AFAR 24.4.0 (`therock-afar-24.4.0-multiarch-10.3.0-a71da8f`, flang 24) | builds with `-fopenmp-version=60` and the C shim (without the first, `nowait` is rejected on `target teams distribute parallel do`); see the run below |

`amdclang` from ROCm 7.2.0, 7.14.1 and 10.0.0 compiles and links
`interop_shim.c`. That shows only that those compilers accept the directives;
the objects were not run, and on AFAR 24.4.0 the same shim returned no interop
object at run time.

### AFAR 24.4.0 (Frontier, 2026-12-08)

Job 6122348, frontier10243, one MI250X GCD, same launcher and environment
variables as the CCE run. AMD flang 24.0.0git
(`ROCm/llvm-project af5d6a9790939cc301486abeec5a51ee48f59c18`) and the AFAR
`amdclang`. Probe source at commit 6fce657 (`interop_probe.F90` SHA-256
`a71327a0...`), `interop_shim.c` `08fcc208...`, runner `c728c41e...`,
executable `c47d1bad...`; the build defined `PROBE_PLAIN_JOIN_UPDATE`, whose
behavior is now the default. `ldd` confirms the AFAR `libomp`,
`libomptarget.so.24.0git`, `libhipblas` and `libamdhip64`. Ten generations,
`dgemm_n=8192`.

Verdict `UNAVAILABLE` at both delays and both stream kinds. `interop init`
returns `omp_interop_none` in every bridge form, `bridge_per_call` included,
so the probe stops with exit 3. `sync` is ordered and offloaded; it takes
1.299 s (delay 2,000,000) and 2.339 s (delay 4,000,000) over generations 2 to 10.

AFAR's clang lowers `interop init(prefer_type("hip"), targetsync: obj)` to the
legacy `__tgt_interop_init` entry with no preference list, and the runtime's
interop path goes through its liboffload layer. The run printed no runtime
message, and the cause was not investigated further.
