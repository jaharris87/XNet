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

GPU builds link `-L${ROCM_PATH}/lib -lhipblas -lamdhip64`. The exact Frontier
lines for each compiler are recorded with the results.
