#!/usr/bin/env python3
"""Run the OpenMP interop handoff probe forms and give one verdict (issue 305).

Each form runs in its own process, on both library stream kinds, with
OMP_TARGET_OFFLOAD=MANDATORY. Raw output goes to WORK_DIR/<form>-<stream>.out, and the last
line printed is ``INTEROP_PROBE VERDICT <verdict>``. See README.md for the forms and the rules.
"""
import argparse
from dataclasses import dataclass
import math
import os
from pathlib import Path
import shlex
import subprocess
import sys
from typing import Dict, List, Optional, Tuple

PREFIX = "XNET_INTEROP_PROBE"
STREAMS = ("blocking", "nonblocking")
REQUIRED_FORMS = ("sync", "bridge", "bridge_no_in", "bridge_no_out")
ALL_FORMS = REQUIRED_FORMS + ("bridge_per_call",)
CONTROLS = ("bridge_no_in", "bridge_no_out")
# Ascending severity; a combined verdict is the worst of its parts.
VERDICTS = ("PASS", "NO_OVERLAP", "INCONCLUSIVE", "UNAVAILABLE", "UNORDERED", "ERROR")
MIN_GENERATION_SECONDS = 0.05
MAX_OVERLAP_RATIO = 0.25


@dataclass
class ProbeResult:
    form: Optional[str] = None
    stream_kind: Optional[str] = None
    delay: Optional[int] = None
    generations: Optional[int] = None
    dgemm_n: Optional[int] = None
    offloaded: Optional[bool] = None
    library_stream: Optional[str] = None
    interop_directives: Optional[str] = None
    interop_available: Optional[bool] = None
    interop_rc: Optional[int] = None
    interop_fr_id: Optional[int] = None
    targetsync: Optional[str] = None
    targetsync_is_null: Optional[bool] = None
    first_enqueue: Optional[float] = None
    first_join: Optional[float] = None
    enqueue: Optional[float] = None
    join: Optional[float] = None
    stale_generations: Optional[int] = None
    bad_elements: Optional[int] = None
    first_stale: Optional[int] = None
    stale_timed_generations: Optional[int] = None
    error: Optional[str] = None
    ordered: Optional[str] = None


def _flag(text: str) -> bool:
    return text.upper() == "T"


def parse_probe_output(text: str) -> ProbeResult:
    """Read the tagged lines of one probe run; keys that are absent stay None."""
    result = ProbeResult()
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 3 or fields[0] != PREFIX:
            continue
        key, values = fields[1], fields[2:]
        if key == "form" and len(values) >= 2:
            result.form, result.stream_kind = values[0], values[1]
        elif key == "delay_generations_dgemm" and len(values) >= 3:
            result.delay, result.generations, result.dgemm_n = (int(v) for v in values[:3])
        elif key == "offloaded":
            result.offloaded = _flag(values[0])
        elif key == "library_stream":
            result.library_stream = values[0]
        elif key == "interop_directives":
            result.interop_directives = values[0]
        elif key == "interop_available":
            result.interop_available = _flag(values[0])
        elif key == "interop_rc":
            result.interop_rc = int(values[0])
        elif key == "interop_fr_id":
            result.interop_fr_id = int(values[0])
        elif key == "targetsync":
            result.targetsync = values[0]
        elif key == "targetsync_is_null":
            result.targetsync_is_null = _flag(values[0])
        elif key == "first_generation_enqueue_join" and len(values) >= 2:
            result.first_enqueue, result.first_join = float(values[0]), float(values[1])
        elif key == "enqueue_join_seconds" and len(values) >= 2:
            result.enqueue, result.join = float(values[0]), float(values[1])
        elif key == "stale_generations_elements_first" and len(values) >= 3:
            (result.stale_generations, result.bad_elements,
             result.first_stale) = (int(v) for v in values[:3])
        elif key == "stale_timed_generations":
            result.stale_timed_generations = int(values[0])
        elif key == "error":
            result.error = " ".join(values)
        elif key == "ordered":
            result.ordered = values[0]
    return result


def _worst(verdicts: List[str]) -> str:
    return max(verdicts, key=VERDICTS.index)


def _settings(result: ProbeResult) -> Tuple[Optional[int], Optional[int], Optional[int]]:
    return result.delay, result.generations, result.dgemm_n


def _identity_problem(result: ProbeResult, form: str, stream: str) -> Optional[str]:
    """Checks every run must pass, whatever its exit status."""
    if result.error:
        return f"HIP/hipBLAS error: {result.error}"
    if (result.form, result.stream_kind) != (form, stream):
        return f"output is for {result.form} {result.stream_kind}"
    if result.generations is None or result.generations < 2:
        return "missing or invalid generation settings"
    if result.offloaded is not True:
        return "did not run on the GPU"
    return None


def _unavailable_problem(result: ProbeResult, form: str) -> Optional[str]:
    """Why an exit-3 run is not a valid 'interop unavailable' report, or None."""
    if form == "sync":
        return "exit status 3 from a form that does not use interop"
    if result.interop_available is not False:
        return "exit status 3 without an interop_available F report"
    return None


def _completed_problem(result: ProbeResult, status: int) -> Optional[str]:
    """Why a run that finished the generation loop cannot be used, or None."""
    expected = {0: "PASS", 1: "FAIL"}.get(status)
    if expected is None or result.ordered != expected:
        return f"exit status {status} does not match ordered {result.ordered}"
    if (result.stale_generations is None or result.stale_timed_generations is None
            or result.join is None or result.enqueue is None):
        return "missing result lines"
    if not (math.isfinite(result.enqueue) and math.isfinite(result.join)
            and result.enqueue >= 0.0 and result.join > 0.0):
        return f"invalid timings {result.enqueue} {result.join}"
    if (result.stale_generations > 0) != (result.ordered == "FAIL"):
        return "stale count contradicts ordered"
    if not 0 <= result.stale_timed_generations <= result.stale_generations:
        return "timed stale count contradicts total"
    return None


def _ratio(result: ProbeResult) -> float:
    return result.enqueue / result.join


def _judge_stream(stream: str, results: Dict[Tuple[str, str], ProbeResult],
                  codes: Dict[Tuple[str, str], int], reasons: List[str]) -> str:
    forms = [form for form in ALL_FORMS if (form, stream) in results]
    missing = [form for form in REQUIRED_FORMS if form not in forms]
    if missing:
        reasons.append(f"{stream}: missing forms {', '.join(missing)}")
        return "ERROR"

    problems, unavailable = [], []
    for form in forms:
        result, status = results[(form, stream)], codes[(form, stream)]
        problem = _identity_problem(result, form, stream)
        if problem is None and status == 3:
            problem = _unavailable_problem(result, form)
            if problem is None:
                unavailable.append(form)
        elif problem is None:
            problem = _completed_problem(result, status)
        if problem:
            problems.append(f"{stream} {form}: {problem}")
    if problems:
        reasons.extend(problems)
        return "ERROR"

    stale = [form for form in forms if form not in CONTROLS and form not in unavailable
             and results[(form, stream)].stale_generations > 0]
    if stale:
        reasons.append(f"{stream}: stale results in {', '.join(stale)}")
        return "UNORDERED"
    if unavailable:
        reasons.append(f"{stream}: interop unavailable in {', '.join(unavailable)}")
        return "UNAVAILABLE"

    shims = [form for form in forms if results[(form, stream)].interop_directives == "c_shim"]
    if shims:
        reasons.append(f"{stream}: interop directives issued from C (c_shim) in "
                       f"{', '.join(shims)}")

    sync = results[("sync", stream)]
    per_generation = sync.join / (sync.generations - 1)
    if per_generation < MIN_GENERATION_SECONDS:
        reasons.append(f"{stream}: sync generation takes {per_generation:.3g} s, "
                       f"below {MIN_GENERATION_SECONDS} s; lengthen the delay")
        return "INCONCLUSIVE"
    undetected = [form for form in CONTROLS
                  if results[(form, stream)].stale_timed_generations == 0]
    if undetected:
        reasons.append(f"{stream}: controls not detected in generations 2 to "
                       f"{sync.generations}: {', '.join(undetected)}")
        return "INCONCLUSIVE"

    ratio = _ratio(results[("bridge", stream)])
    note = f"{stream}: bridge enqueue/join {ratio:.3f}, sync {_ratio(sync):.3f}"
    if ("bridge_per_call", stream) in results:
        note += f", bridge_per_call {_ratio(results[('bridge_per_call', stream)]):.3f}"
    reasons.append(note)
    if ratio > MAX_OVERLAP_RATIO:
        return "NO_OVERLAP"
    return "PASS"


def judge(results: Dict[Tuple[str, str], ProbeResult],
          exit_codes: Dict[Tuple[str, str], int]) -> Tuple[str, List[str]]:
    """Combine the runs of both stream kinds into one verdict (the worst kind wins)."""
    reasons: List[str] = []
    missing = [stream for stream in STREAMS
               if not any(key[1] == stream for key in results)]
    if missing:
        return "ERROR", [f"missing stream kinds {', '.join(missing)}"]
    settings = {_settings(result) for result in results.values()}
    if len(settings) != 1:
        return "ERROR", [f"runs used different delay/generations/dgemm_n: {sorted(map(str, settings))}"]
    verdicts = [_judge_stream(stream, results, exit_codes, reasons) for stream in STREAMS]
    return _worst(verdicts), reasons


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--work-dir", required=True, type=Path, help="new or empty directory")
    parser.add_argument("--launcher", default="", help="command prefix, e.g. an srun line")
    parser.add_argument("--delay", type=int, default=20000)
    parser.add_argument("--generations", type=int, default=10)
    parser.add_argument("--dgemm-n", type=int, default=512)
    parser.add_argument("--timeout", type=float, default=600.0)
    args = parser.parse_args(argv)

    if args.work_dir.exists() and any(args.work_dir.iterdir()):
        parser.error(f"--work-dir {args.work_dir} is not empty")
    args.work_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, OMP_TARGET_OFFLOAD="MANDATORY")
    results: Dict[Tuple[str, str], ProbeResult] = {}
    codes: Dict[Tuple[str, str], int] = {}
    for stream in STREAMS:
        for form in ALL_FORMS:
            command = shlex.split(args.launcher) + [
                str(args.exe.resolve()), form, stream, str(args.delay), str(args.generations),
                str(args.dgemm_n)]
            try:
                run = subprocess.run(command, capture_output=True, text=True, env=env,
                                     timeout=args.timeout, check=False)
                text, status = run.stdout + run.stderr, run.returncode
            except subprocess.TimeoutExpired as exc:
                text, status = f"TIMEOUT after {args.timeout} s\n{exc.stdout or ''}", 124
            (args.work_dir / f"{form}-{stream}.out").write_text(
                "$ " + " ".join(shlex.quote(word) for word in command) + "\n" + text)
            results[(form, stream)] = parse_probe_output(text)
            codes[(form, stream)] = status
            print(f"INTEROP_PROBE RUN {form} {stream} exit={status} "
                  f"ordered={results[(form, stream)].ordered}")

    verdict, reasons = judge(results, codes)
    for reason in reasons:
        print(f"INTEROP_PROBE NOTE {reason}")
    print(f"INTEROP_PROBE VERDICT {verdict}")
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
