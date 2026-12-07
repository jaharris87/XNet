#!/usr/bin/env python3
"""Check the experimental OpenMP target-task ordering in cross_sect (issue 65).

Two independent checks are run:

1. Directive inspection. source/xnet_integrate.F90 is preprocessed for synchronous
   OpenMP offload and for the target-task opt-in, and the cross_sect directives are
   checked for the producer/consumer dependence and the enclosing taskgroup. The same
   check is applied to two scratch copies of the source, one without the consumer
   dependence and one without the taskgroup; it must reject both.
2. Runtime ordering. task_order_probe.F90 is built as the synchronous reference, the
   candidate, and the same two negative controls, and run with and without a host
   team. The split_* variants repeat the candidate and controls with each loop
   spelled as a standalone target task around teams distribute; they are a probe
   reference, not the production spelling. A negative control that still produces
   the new generation everywhere was not detected at run time on this
   compiler/runtime/device; it is reported as inconclusive rather than as coverage.

The sync, candidate and split candidate must order correctly for the script to succeed.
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
OMP_OL = ["-DXNET_OMP_OL"]
TASKS = OMP_OL + ["-DXNET_OMP_OL_TASKS"]
VARIANTS = {
    "sync": OMP_OL,
    "tasks": TASKS,
    "no_depend": TASKS + ["-DPROBE_NO_DEPEND"],
    "no_join": TASKS + ["-DPROBE_NO_JOIN"],
    "split_tasks": TASKS + ["-DPROBE_SPLIT_TARGET"],
    "split_no_depend": TASKS + ["-DPROBE_SPLIT_TARGET", "-DPROBE_NO_DEPEND"],
    "split_no_join": TASKS + ["-DPROBE_SPLIT_TARGET", "-DPROBE_NO_JOIN"],
}
ORDERED_VARIANTS = ("sync", "tasks", "split_tasks")


def preprocess(cpp, source, defines, output, include, cray_filter):
    """Preprocess one source with the production cpp flags (and Cray filter if requested)."""
    flags = ["-I" + str(include)] + defines
    if cray_filter:
        env = dict(os.environ, XNET_CPP_OUTPUT=str(output), XNET_CPP=cpp)
        subprocess.run([str(CRAY_FILTER), *flags, str(source)], env=env, check=True)
    else:
        with open(output, "w") as handle:
            subprocess.run([cpp, "-P", "-C", "-nostdinc", *flags, str(source)], stdout=handle, check=True)
    return output.read_text()


def directive_statements(text):
    """Return (line number, lower-case statement) for each !$omp directive, joining continuations."""
    statements, current, start = [], None, 0
    for number, line in enumerate(text.splitlines(), 1):
        match = re.match(r"\s*!\$omp\b(.*)$", line, re.IGNORECASE)
        if current is not None:
            if match is None:
                raise ValueError(f"unterminated OpenMP continuation before line {number}")
            body = match.group(1).strip()
            body = body[1:] if body.startswith("&") else body
        elif match is None:
            continue
        else:
            body, start, current = match.group(1).strip(), number, ""
        continued = body.endswith("&")
        current += " " + body.rstrip("&").strip()
        if not continued:
            statements.append((start, " ".join(current.lower().split())))
            current = None
    return statements


def cross_sect_problems(text, tasks):
    """List ordering problems in the preprocessed cross_sect directives."""
    lines = text.splitlines()
    begin = next(i for i, l in enumerate(lines, 1) if re.match(r"\s*subroutine\s+cross_sect\b", l, re.I))
    end = next(i for i, l in enumerate(lines, 1) if re.match(r"\s*end\s+subroutine\s+cross_sect\b", l, re.I))
    problems = []
    every = directive_statements(text)
    task_words = re.compile(r"\b(nowait|depend|taskgroup|taskwait)\b")
    outside = [(n, s) for n, s in every if task_words.search(s) and not begin <= n <= end]
    if outside:
        problems.append(f"task directives outside cross_sect: {outside}")
    inside = [(n, s) for n, s in every if begin <= n <= end]
    loops = [(n, s) for n, s in inside if s.startswith("target teams distribute")]
    groups = [n for n, s in inside if s == "taskgroup"]
    ends = [n for n, s in inside if s == "end taskgroup"]
    tasked = [(n, s) for n, s in inside if task_words.search(s)]
    if not tasks:
        if tasked:
            problems.append(f"synchronous build has task directives: {tasked}")
        return problems
    if len(loops) != 3:
        return problems + [f"expected three cross_sect target loops, found {len(loops)}"]
    (_, first), (producer_line, producer), (consumer_line, consumer) = loops
    if task_words.search(first):
        problems.append("thermodynamic-moment loop is not synchronous")
    if not ("nowait" in producer and "depend(out:csect_dep)" in producer):
        problems.append("producer lacks nowait depend(out:csect_dep)")
    if not ("nowait" in consumer and "depend(in:csect_dep)" in consumer):
        problems.append("consumer lacks nowait depend(in:csect_dep)")
    if len(groups) != 1 or len(ends) != 1:
        problems.append(f"expected one taskgroup and one end taskgroup, found {len(groups)} and {len(ends)}")
    else:
        later = [n for n, s in inside if n > consumer_line and
                 (s.startswith("target update") or s.startswith("target exit data"))]
        if not groups[0] < producer_line < consumer_line < ends[0]:
            problems.append("taskgroup does not enclose both target tasks")
        if not later or ends[0] > min(later):
            problems.append("taskgroup does not end before the diagnostic copy and exit data")
    extra = [(n, s) for n, s in tasked if n not in (producer_line, consumer_line) and n not in groups + ends]
    if extra:
        problems.append(f"unexpected task directives in cross_sect: {extra}")
    return problems


def directive_checks(args, work):
    """Inspect production directives and reject the two scratch negative controls."""
    source = ROOT / "source" / "xnet_integrate.F90"
    original = source.read_text()
    marker_in = "XNOWAIT_IN(csect_dep)"
    if original.count(marker_in) != 1 or original.count("!XTASKDIR") != 2:
        raise SystemExit("cross_sect task markers not found as expected in xnet_integrate.F90")
    scratch = work / "scratch-source"
    scratch.mkdir(exist_ok=True)
    for header in (ROOT / "source").glob("*.fh"):
        (scratch / header.name).write_text(header.read_text())
    mutants = {
        "candidate": original,
        "no_depend": original.replace(marker_in, "nowait"),
        "no_join": "".join(l for l in original.splitlines(keepends=True) if "!XTASKDIR" not in l),
    }
    failures = 0
    for name, defines, tasks in (("sync", OMP_OL, False), ("candidate", TASKS, True)):
        text = preprocess(args.cpp, source, defines, work / f"xnet_integrate.{name}.f90",
                          ROOT / "source", args.cray_filter)
        problems = cross_sect_problems(text, tasks)
        failures += bool(problems)
        print(f"DIRECTIVES {name:10s} {'PASS' if not problems else 'FAIL ' + '; '.join(problems)}")
    for name in ("no_depend", "no_join"):
        path = scratch / "xnet_integrate.F90"
        path.write_text(mutants[name])
        text = preprocess(args.cpp, path, TASKS, work / f"xnet_integrate.{name}.f90", scratch, args.cray_filter)
        problems = cross_sect_problems(text, True)
        failures += not problems
        state = "DETECTED: " + "; ".join(problems) if problems else "NOT DETECTED"
        print(f"DIRECTIVES {name:10s} {state}")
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
        preprocess(args.cpp, PROBE, defines, source, ROOT / "source", args.cray_filter)
        executable = directory / "task_order_probe"
        build = subprocess.run([args.fc, *shlex.split(args.fflags), str(source), "-o", str(executable)],
                               cwd=directory, text=True, capture_output=True, check=False)
        (directory / "build.log").write_text(build.stdout + build.stderr)
        if build.returncode != 0:
            print(f"PROBE {variant:15s} BUILD FAILED (see {directory / 'build.log'})")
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
                print(f"PROBE {variant:15s} {mode:6s} NO RESULT exit={run.returncode} (see {directory / (mode + '.log')})")
                failures += 1
            elif variant in ORDERED_VARIANTS:
                failures += ordered != "PASS"
                print(f"PROBE {variant:15s} {mode:6s} {'PASS' if ordered == 'PASS' else 'FAIL'} {summary}")
            elif ordered == "FAIL":
                print(f"PROBE {variant:15s} {mode:6s} DETECTED {summary}")
            else:
                undetected += 1
                print(f"PROBE {variant:15s} {mode:6s} NOT DETECTED (inconclusive) {summary}")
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
    parser.add_argument("--delay", type=int, default=20000, help="producer delay iterations per element")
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
