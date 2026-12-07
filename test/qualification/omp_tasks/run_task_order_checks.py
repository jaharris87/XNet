#!/usr/bin/env python3
"""Check the async-queue mapping of the XNet directive macros in OpenMP offload builds (issue 65).

Two independent checks are run:

1. Directive inspection. Every source/*.F90 file is preprocessed for OpenMP offload and for
   OpenACC. In the OpenMP output every target construct other than a structured target data
   region must carry depend(inout:gpu_queue); constructs with nowait must match the OpenACC
   async(gpu_queue) clauses one for one, synchronous target updates must match the OpenACC
   updates with wait(gpu_queue), and taskwait directives must match the OpenACC standalone
   waits plus the taskwaits written directly before vendor-library calls. The OpenACC output
   must carry no OpenMP task clauses. Two scratch negative controls must be rejected: macros
   whose async form drops the dependence, and xnet_integrate.F90 with the wait clause removed
   from one update.
2. Runtime ordering. task_order_probe.F90 is built in several forms and run with and without a
   host team: the production queue form joined by a waiting update (queue), the same joined by
   the standalone queue wait (queue_taskwait), a synchronous reference (sync), and negative
   controls that drop the consumer dependence or the join. A negative control that still
   produces the new generation everywhere was not detected at run time on this
   compiler/runtime/device; it is reported as inconclusive rather than as coverage.

Every form without a negative control must order correctly for the script to succeed.
Negative-control detection is reported and, with --require-detection, required.
"""
import argparse
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PROBE = Path(__file__).resolve().with_name("task_order_probe.F90")
CRAY_FILTER = ROOT / "make" / "crayftn_cpp.sh"
OMP_OL = ["-DXNET_GPU", "-DXNET_HIP", "-DXNET_LA_ROCM", "-DXNET_OMP_OL"]
OACC = ["-DXNET_GPU", "-DXNET_HIP", "-DXNET_LA_ROCM", "-DXNET_OACC"]  # same backend as OMP_OL
QUEUE_DEPEND = "depend(inout:gpu_queue)"
VARIANTS = {
    "sync": ["-DPROBE_SYNC"],
    "queue": [],
    "queue_taskwait": ["-DPROBE_TASKWAIT"],
    "queue_no_depend": ["-DPROBE_NO_DEPEND"],
    "queue_no_join": ["-DPROBE_NO_JOIN"],
}
ORDERED_VARIANTS = ["sync", "queue", "queue_taskwait"]


def preprocess(cpp, source, defines, output, include, cray_filter):
    """Preprocess one source with the production cpp flags (and Cray filter if requested)."""
    flags = ["-I" + str(include)] + defines
    if cray_filter:
        env = dict(os.environ, XNET_CPP_OUTPUT=str(output), XNET_CPP=cpp)
        subprocess.run([str(CRAY_FILTER), *flags, str(source)], env=env, check=True)
    else:
        with open(output, "w") as handle:
            subprocess.run([cpp, "-P", "-C", "-nostdinc", *flags, str(source)], stdout=handle,
                           stderr=subprocess.DEVNULL, check=True)
    return output.read_text()


def directive_statements(text, sentinel):
    """Return (line number, lower-case statement) for each directive, joining continuations."""
    statements, current, start = [], None, 0
    pattern = re.compile(r"\s*!\$" + sentinel + r"\b(.*)$", re.IGNORECASE)
    for number, line in enumerate(text.splitlines(), 1):
        match = pattern.match(line)
        if current is not None:
            if match is None:
                raise ValueError(f"unterminated continuation before line {number}")
            body = match.group(1).strip()
            body = body[1:] if body.startswith("&") else body
        elif match is None:
            continue
        else:
            body, start, current = match.group(1).strip(), number, ""
        continued = body.endswith("&")
        current += " " + body.rstrip("&").strip()
        if not continued:
            statement = " ".join(current.lower().split())
            if statement:
                statements.append((start, statement))
            current = None
    return statements


def queue_counts(omp_texts, acc_texts, explicit_taskwaits):
    """Return (counts, problems) for the OpenMP-offload and OpenACC preprocessing of all sources."""
    problems = []
    counts = dict.fromkeys(("omp_nowait", "omp_sync_update", "omp_taskwait", "acc_async",
                            "acc_wait_update", "acc_wait"), 0)
    for name, text in omp_texts.items():
        for line, statement in directive_statements(text, "omp"):
            words = statement.split()
            if words[0] == "taskwait":
                counts["omp_taskwait"] += 1
                if len(words) != 1:
                    problems.append(f"{name}:{line}: unexpected taskwait clauses: {statement}")
                continue
            if words[0] == "taskgroup" or words[:2] == ["end", "taskgroup"]:
                problems.append(f"{name}:{line}: taskgroup is not part of the queue mapping")
                continue
            if words[0] != "target" or words[:2] == ["target", "data"]:
                if "depend(" in statement or "nowait" in words:
                    problems.append(f"{name}:{line}: task clause outside a target construct: {statement}")
                continue
            if QUEUE_DEPEND not in statement:
                problems.append(f"{name}:{line}: target construct without {QUEUE_DEPEND}: {statement}")
            if re.search(r"depend\((?!inout:gpu_queue\))", statement):
                problems.append(f"{name}:{line}: other dependence: {statement}")
            if "nowait" in words:
                counts["omp_nowait"] += 1
            elif words[:2] == ["target", "update"]:
                counts["omp_sync_update"] += 1
            else:
                problems.append(f"{name}:{line}: synchronous target construct other than update: {statement}")
    for name, text in acc_texts.items():
        for line, statement in directive_statements(text, "acc"):
            if re.search(r"\b(nowait|depend|taskwait|taskgroup)\b", statement):
                problems.append(f"{name}:{line}: OpenMP task clause in OpenACC output: {statement}")
            counts["acc_async"] += len(re.findall(r"\basync\(gpu_queue\)", statement))
            if statement.startswith("wait(gpu_queue)"):
                counts["acc_wait"] += 1
            elif statement.startswith("update") and "wait(gpu_queue)" in statement:
                counts["acc_wait_update"] += 1
    if counts["omp_nowait"] != counts["acc_async"]:
        problems.append(f"{counts['omp_nowait']} OpenMP nowait constructs but {counts['acc_async']} OpenACC async clauses")
    if counts["omp_sync_update"] != counts["acc_wait_update"]:
        problems.append(f"{counts['omp_sync_update']} synchronous OpenMP updates but "
                        f"{counts['acc_wait_update']} OpenACC updates with wait")
    if counts["omp_taskwait"] != counts["acc_wait"] + explicit_taskwaits:
        problems.append(f"{counts['omp_taskwait']} OpenMP taskwaits but {counts['acc_wait']} OpenACC waits "
                        f"plus {explicit_taskwaits} library-boundary taskwaits")
    return counts, problems


def preprocess_tree(args, source_dir, work, tag):
    """Preprocess every source file for OpenMP offload and OpenACC."""
    omp_texts, acc_texts = {}, {}
    out = work / tag
    out.mkdir(exist_ok=True)
    for source in sorted(source_dir.glob("*.F90")):
        omp_texts[source.name] = preprocess(args.cpp, source, OMP_OL, out / f"omp_ol.{source.stem}.f90",
                                            source_dir, args.cray_filter)
        acc_texts[source.name] = preprocess(args.cpp, source, OACC, out / f"oacc.{source.stem}.f90",
                                            source_dir, False)
    return omp_texts, acc_texts


def explicit_taskwait_count(source_dir):
    return sum(len(re.findall(r"^\s*!\$omp\s+taskwait\s*$", p.read_text(), re.M | re.I))
               for p in source_dir.glob("*.F90"))


def directive_checks(args, work):
    """Inspect the production directives and reject the two scratch negative controls."""
    source_dir = ROOT / "source"
    explicit = explicit_taskwait_count(source_dir)
    failures = 0
    omp_texts, acc_texts = preprocess_tree(args, source_dir, work, "production")
    counts, problems = queue_counts(omp_texts, acc_texts, explicit)
    failures += bool(problems)
    summary = " ".join(f"{k}={v}" for k, v in counts.items()) + f" library_taskwaits={explicit}"
    print(f"DIRECTIVES {'production':12s} {'PASS' if not problems else 'FAIL'} {summary}")
    for problem in problems[:20]:
        print(f"  {problem}")

    # Negative controls on scratch copies of the source tree.
    macros = (source_dir / "xnet_macros.fh").read_text()
    integrate = (source_dir / "xnet_integrate.F90").read_text()
    async_line = "#define XASYNC(N)          nowait depend(inout:N)"
    wait_update = re.search(r"!XDIR XUPDATE XWAIT\(gpu_queue\) &", integrate)
    if async_line not in macros or wait_update is None:
        raise SystemExit("queue macro or waiting update not found as expected")
    mutants = {
        "no_depend": {"xnet_macros.fh": macros.replace(async_line, "#define XASYNC(N)          nowait")},
        "no_wait": {"xnet_integrate.F90": integrate[:wait_update.start()] + "!XDIR XUPDATE &"
                    + integrate[wait_update.end():]},
    }
    for name, replacements in mutants.items():
        scratch = work / f"scratch-{name}"
        scratch.mkdir(exist_ok=True)
        for path in list(source_dir.glob("*.F90")) + list(source_dir.glob("*.fh")):
            (scratch / path.name).write_text(replacements.get(path.name, path.read_text()))
        omp_texts, acc_texts = preprocess_tree(args, scratch, work, f"mutant-{name}")
        _, problems = queue_counts(omp_texts, acc_texts, explicit)
        failures += not problems
        state = f"DETECTED ({len(problems)} problems): {problems[0]}" if problems else "NOT DETECTED"
        print(f"DIRECTIVES {name:12s} {state}")
    return failures


def probe_checks(args, work):
    """Build and run the probe variants; return (failures, undetected negative controls)."""
    failures, undetected = 0, 0
    launcher = shlex.split(args.launcher) if args.launcher else []
    env = dict(os.environ, OMP_NUM_THREADS=str(args.threads))
    for variant, defines in VARIANTS.items():
        directory = work / variant
        directory.mkdir(exist_ok=True)
        source = directory / "task_order_probe.f90"
        preprocess(args.cpp, PROBE, ["-DXNET_OMP_OL"] + defines, source, ROOT / "source", args.cray_filter)
        executable = directory / "task_order_probe"
        build = subprocess.run([args.fc, *shlex.split(args.fflags), str(source), "-o", str(executable)],
                               cwd=directory, text=True, capture_output=True, check=False)
        (directory / "build.log").write_text(build.stdout + build.stderr)
        if build.returncode != 0:
            print(f"PROBE {variant:16s} BUILD FAILED (see {directory / 'build.log'})")
            failures += 1
            continue
        for mode in ("team", "direct"):
            command = [*launcher, str(executable), mode, str(args.delay), str(args.generations)]
            run = subprocess.run(command, cwd=directory, env=env, text=True, capture_output=True,
                                 timeout=args.timeout, check=False)
            log = run.stdout + run.stderr + f"\nPROCESS_EXIT_STATUS {run.returncode}\n"
            (directory / f"{mode}.log").write_text(log)
            fields = dict(re.findall(r"^XNET_TASK_PROBE (\S+) ?(.*)$", run.stdout, re.M))
            stale = "/".join(fields.get("stale_generations_elements_first", "?").split())
            timing = "/".join(fields.get("enqueue_join_seconds", "?").split())
            summary = (f"offloaded={fields.get('offloaded', '?')} threads={fields.get('host_threads', '?')} "
                       f"stale/elements/first={stale} enqueue/join_s={timing}")
            ordered = fields.get("ordered")
            if ordered not in ("PASS", "FAIL"):
                print(f"PROBE {variant:16s} {mode:6s} NO RESULT exit={run.returncode} (see {directory / (mode + '.log')})")
                failures += 1
            elif variant in ORDERED_VARIANTS:
                failures += ordered != "PASS"
                print(f"PROBE {variant:16s} {mode:6s} {'PASS' if ordered == 'PASS' else 'FAIL'} {summary}")
            elif ordered == "FAIL":
                print(f"PROBE {variant:16s} {mode:6s} DETECTED {summary}")
            else:
                undetected += 1
                print(f"PROBE {variant:16s} {mode:6s} NOT DETECTED (inconclusive) {summary}")
    return failures, undetected


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--work-dir", type=Path, required=True, help="new or empty scratch directory")
    parser.add_argument("--fc", default="gfortran", help="Fortran compiler for the probe")
    parser.add_argument("--fflags", default="-O2 -fopenmp -ffree-line-length-none",
                        help="probe compiler flags, including the OpenMP offload options")
    parser.add_argument("--cpp", default="cpp", help="C preprocessor used by the XNet build")
    parser.add_argument("--cray-filter", action="store_true",
                        help="preprocess through make/crayftn_cpp.sh, as Cray OpenMP-offload builds do")
    parser.add_argument("--launcher", default="", help="command prefix for probe runs, for example srun options")
    parser.add_argument("--threads", type=int, default=4, help="OMP_NUM_THREADS for the probe runs")
    parser.add_argument("--delay", type=int, default=20000, help="loop delay iterations per element")
    parser.add_argument("--generations", type=int, default=20)
    parser.add_argument("--timeout", type=float, default=300.0, help="seconds allowed for each probe run")
    parser.add_argument("--skip-probe", action="store_true", help="run only the directive inspection")
    parser.add_argument("--require-detection", action="store_true",
                        help="fail when a negative control is not detected at run time")
    args = parser.parse_args()
    args.work_dir.mkdir(parents=True, exist_ok=True)
    work = args.work_dir.resolve()
    print(f"Task-order checks in {work}", flush=True)
    failures = directive_checks(args, work)
    undetected = 0
    if not args.skip_probe:
        probe_failures, undetected = probe_checks(args, work)
        failures += probe_failures
    if args.require_detection:
        failures += undetected
    print(f"TASK_ORDER_CHECKS {'PASS' if failures == 0 else 'FAIL'} "
          f"failures={failures} undetected_runtime_controls={undetected}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
