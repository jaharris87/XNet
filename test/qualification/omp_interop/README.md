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
| `bridge_no_in` | omitted | as `bridge` | control: the copy must read a stale `x` |
| `bridge_no_out` | as `bridge` | omitted | control: the consumer must read a stale `y` |
| `bridge_per_call` | as `bridge`, with a new interop object per generation | as `bridge` | object lifetime variant |

The persistent forms create one interop object before the first generation
with `interop init(prefer_type("hip"), targetsync: obj)` and destroy it after
the last. `bridge_per_call` creates its object inside the timed part of each
generation and destroys it after that generation's join, so the destroy never
waits on outstanding work and never races with the next init.

The library stream is created as XNet creates its stream (`blocking`, with
`hipStreamCreate`) or with `hipStreamNonBlocking` (`nonblocking`). A blocking
stream synchronizes with the HIP null stream. If the interop `targetsync`
stream is the null stream, that implicit synchronization can order work with
no handoff at all, so run both kinds.

## Output and exit status

```
interop_probe <form> <blocking|nonblocking> [delay [generations [dgemm_n]]]
```

Defaults are `delay=20000`, `generations=10` and `dgemm_n=512`. Each line of
output starts with `XNET_INTEROP_PROBE`. Times exclude the first generation,
which is reported on its own line. `enqueue` is the time from the start of a
generation until the host has submitted the consumer; `join` runs until the
host has the result.

| Exit | Meaning |
| --- | --- |
| 0 | every generation returned `g` everywhere (`ordered PASS`) |
| 1 | at least one stale generation (`ordered FAIL`) |
| 2 | bad arguments |
| 3 | interop unavailable: no object, or no `targetsync` stream |
| 4 | a HIP or hipBLAS call returned an error |

## Runner and verdict

`run_interop_probe.py` runs each form in its own process for each stream
kind, keeps the raw output in `--work-dir`, and prints
`INTEROP_PROBE VERDICT <verdict>` last:

```bash
python3 test/qualification/omp_interop/run_interop_probe.py \
    --exe "$BUILD/interop_probe" --work-dir "$RUN_DIR/interop" \
    --launcher "srun -N1 -n1 -c7 --gpus-per-task=1 --gpu-bind=closest" \
    --delay D --generations 10 --dgemm-n N --require-offload
```

For each stream kind, the first rule that applies gives the verdict; the
combined verdict is the worst over the stream kinds, in the order
`PASS < NO_OVERLAP < UNORDERED < INCONCLUSIVE < UNAVAILABLE < ERROR`.

| Verdict | Rule |
| --- | --- |
| `ERROR` | a required form is missing; a HIP/hipBLAS error; exit status, `ordered` and stale counts disagree; or `offloaded F` with `--require-offload` |
| `UNAVAILABLE` | a `bridge*` form exited 3 |
| `UNORDERED` | `sync`, `bridge` or `bridge_per_call` returned a stale generation |
| `INCONCLUSIVE` | a timed `sync` generation took under 0.05 s, or a control returned no stale generation |
| `NO_OVERLAP` | `bridge` enqueue time is over 0.25 of its join time |
| `PASS` | none of the above |

Choose the delays so that the producer takes longer than the library work
and the library work takes clearly longer than a kernel launch. Then
`bridge_no_in` copies `x` before the producer writes it, and
`bridge_no_out` starts the consumer before the copy ends.

## Builds

Local build without ROCm, with host stand-ins for HIP and hipBLAS. Only the
argument handling and the unavailable path mean anything here:

```bash
gfortran -O2 -fopenmp -cpp -DPROBE_HOST_STUBS -DPROBE_OWN_INTEROP_API \
    interop_probe.F90 host_stubs.c -o interop_probe
./interop_probe sync blocking 100 3        # runs to the end (see below)
./interop_probe bridge blocking 100 3      # exit 3, "interop_available F"
./interop_probe nosuch blocking            # exit 2
```

GNU Fortran 16.2.0 drops `depend` from combined constructs that begin with
`target` (see `../omp_tasks/README.md`), so `taskwait depend(inout:q)` does
not wait for the producer and the local `sync` form reports `ordered FAIL`.
It also ICEs on `interop init` of a host-associated variable in an internal
procedure, which is why `init_interop` is a module procedure.

`PROBE_OWN_INTEROP_API` declares `omp_get_interop_ptr` and
`omp_get_interop_int` through `bind(C)` for compilers whose Fortran `omp_lib`
lacks them. `PROBE_INIT_PREFER` replaces the `init` modifier (default
`prefer_type("hip")`) for compilers that spell it differently.

`PROBE_C_SHIM` replaces the three interop directives with calls into
`interop_shim.c`, for compilers whose Fortran front end cannot express them.
Build the shim with the C compiler of the same family, so one OpenMP runtime
is linked and its `depend(inout: q[0])` names the same address as the
Fortran `depend(inout:q)`.

GPU builds link `-L${ROCM_PATH}/lib -lhipblas -lamdhip64`. On Frontier:

```bash
# CCE 21.0.4: the directives compile, but omp_lib lacks the interop query routines.
ftn -O2 -fopenmp -DPROBE_OWN_INTEROP_API interop_probe.F90 \
    -L${ROCM_PATH}/lib -lhipblas -lamdhip64 -o interop_probe
```

CCE 21.0.4 at `-O2` inlined `init_interop` at one call site and folded the
object back to `omp_interop_none` after `interop init`, dropping the
`targetsync` query; the object is `Volatile` for that reason.

The AFAR 24.4.0 drop builds the probe with OpenMP 6.0 semantics, which allow
`nowait` on combined target loops, and with `PROBE_PLAIN_JOIN_UPDATE`, which
drops the redundant `depend` on the final `target update` that AFAR does not
lower:

```bash
A=/sw/crusher/ums/compilers/afar/therock-afar-24.4.0-multiarch-10.3.0-a71da8f
$A/bin/amdclang -O2 -fopenmp --offload-arch=gfx90a -c interop_shim.c
$A/bin/amdflang -O2 -fopenmp -fopenmp-version=60 --offload-arch=gfx90a -cpp \
    -DPROBE_OWN_INTEROP_API -DPROBE_C_SHIM -DPROBE_PLAIN_JOIN_UPDATE \
    interop_probe.F90 interop_shim.o -L$A/lib -lhipblas -lamdhip64 -o interop_probe
```

The ROCm amdflang builds are not yet possible (see Results). Their intended
form, with `PROBE_PLAIN_TASKWAIT` replacing `taskwait depend(inout:q)` by a
plain `taskwait`, is:

```bash
R=/opt/rocm-<version>
$R/bin/amdclang -O2 -fopenmp --offload-arch=gfx90a -c interop_shim.c
$R/bin/amdflang -O2 -fopenmp --offload-arch=gfx90a -cpp -DPROBE_OWN_INTEROP_API -DPROBE_C_SHIM \
    -DPROBE_PLAIN_TASKWAIT interop_probe.F90 interop_shim.o -L$R/lib -lhipblas -lamdhip64 \
    -o interop_probe
```

## Results

### CCE 21.0.4 with ROCm 7.0.2 (Frontier, 2026-12-08)

Job 6122123, frontier10265, one MI250X GCD (`srun -N1 -n1 -c7
--gpus-per-task=1 --gpu-bind=closest`), `OMP_TARGET_OFFLOAD=MANDATORY`,
`OMP_NUM_THREADS=1`. Modules: `PrgEnv-cray`, `cce/21.0.4`,
`craype-accel-amd-gfx90a`, `rocm/7.0.2`, `hipfort/7.0.2`,
`cray-hdf5-parallel/1.14.3.9`, `cray-python/3.12.12`. Ten generations,
`dgemm_n=8192`; times are sums over generations 2 to 10.

| delay | stream | `sync` enqueue / join (s) | `bridge` enqueue / join (s) | `bridge_no_in` stale | `bridge_no_out` stale | verdict |
| --- | --- | --- | --- | --- | --- | --- |
| 2,000,000 | blocking | 1.597 / 1.597 | 1.597 / 1.597 | 9 | 10 | `NO_OVERLAP` |
| 2,000,000 | nonblocking | 1.597 / 1.597 | 1.597 / 1.597 | 9 | 10 | `NO_OVERLAP` |
| 4,000,000 | blocking | 2.935 / 2.935 | 2.935 / 2.936 | 9 | 10 | `NO_OVERLAP` |
| 4,000,000 | nonblocking | 2.935 / 2.935 | 2.935 / 2.936 | 9 | 10 | `NO_OVERLAP` |

- `interop init` succeeds (`rc 0`, foreign runtime id 5, HIP). The
  `targetsync` handle is the HIP null stream.
- The bridge orders the work, and both controls return stale generations, so
  the order comes from the handoff and not from the delays.
- The host waits: `bridge` submits as slowly as `sync`. With `bridge_no_out`
  the host submits about 0.03 s per generation before the results are ready,
  which is the library time, so the wait is inside
  `interop use ... depend(inout:q) nowait`, until the queue reaches that point.
- `bridge_per_call` is also ordered and also waits.

### amdflang (Frontier, compile only, 2026-12-08)

| Compiler | Outcome |
| --- | --- |
| ROCm 7.0.2 amdflang (flang-new 20) | `interop` does not parse |
| ROCm 7.2.0 amdflang (flang 22) | `depend` rejected on `interop use`/`destroy`; `interop` not lowered; `taskwait depend` not lowered; `nowait` target with privatization not lowered |
| ROCm 7.14.1 and 10.0.0 amdflang (flang 23) | as 7.2.0, except the last; `depend` on `target update` not lowered |
| AFAR 24.4.0 (`therock-afar-24.4.0-multiarch-10.3.0-a71da8f`, flang 24) | builds with `-fopenmp-version=60` and `PROBE_PLAIN_JOIN_UPDATE` (without the first, `nowait` is rejected on `target teams distribute parallel do`); see the run below |

`amdclang` from ROCm 7.2.0, 7.14.1 and 10.0.0 compiles and links
`interop use(obj) depend(inout: q[0]) nowait`, so `interop_shim.c` is ready
for a Fortran front end that can build the rest of the probe.

### AFAR 24.4.0 (Frontier, 2026-12-08)

Job 6122348, frontier10243, one MI250X GCD, same launcher and environment
variables as the CCE run. `amdflang` and `amdclang` from the AFAR drop, built
as shown under Builds; `ldd` confirms the AFAR `libomp`, `libomptarget.so.24.0git`,
`libhipblas` and `libamdhip64`. Ten generations, `dgemm_n=8192`.

Verdict `UNAVAILABLE` at both delays and both stream kinds. `interop init`
returns `omp_interop_none` in every bridge form, `bridge_per_call` included,
so the probe stops with exit 3. `sync` is ordered and offloaded; it takes
1.299 s (delay 2,000,000) and 2.339 s (delay 4,000,000) over generations 2 to 10.

AFAR's clang lowers `interop init(prefer_type("hip"), targetsync: obj)` to the
legacy `__tgt_interop_init` entry with no preference list, and the runtime's
interop path goes through its liboffload layer. The run printed no runtime
message, and the cause was not investigated further.
