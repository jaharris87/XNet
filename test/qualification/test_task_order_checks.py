"""Validation of the OpenMP ordering probe's process result."""
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).with_name("omp_tasks")))
import run_task_order_checks  # noqa: E402
from run_task_order_checks import probe_result  # noqa: E402


ARGS = SimpleNamespace(threads=4, delay=10, generations=3, require_offload=True)
REPORT = """XNET_TASK_PROBE form_control queue none
XNET_TASK_PROBE mode team
XNET_TASK_PROBE delay_generations 10 3
XNET_TASK_PROBE host_threads 4
XNET_TASK_PROBE offloaded T
XNET_TASK_PROBE stale_generations_elements_first 0 0 0
XNET_TASK_PROBE ordered PASS
"""


def test_valid_result():
    run = SimpleNamespace(stdout=REPORT, returncode=0)
    assert probe_result(run, "queue", "team", ARGS)[1] == "PASS"
    report = REPORT.replace("queue none", "queue no_depend").replace("0 0 0", "1 20 3").replace("PASS", "FAIL")
    run = SimpleNamespace(stdout=report, returncode=1)
    assert probe_result(run, "queue_no_depend", "team", ARGS)[1] == "FAIL"


@pytest.mark.parametrize(("report", "status", "message"), [
    (REPORT, 97, "observations require PASS and exit 0"),
    (REPORT.replace("10 3", "10 0"), 0, "unexpected delay_generations"),
    (REPORT.replace("queue none", "sync none"), 0, "unexpected form_control"),
    (REPORT.replace("offloaded T", "offloaded F"), 0, "GPU offload was required"),
    (REPORT.replace("host_threads 4", "host_threads 1"), 0, "unexpected host_threads"),
    (REPORT.replace("0 0 0", "0 1 3"), 0, "contradictory stale counts"),
    (REPORT.replace("0 0 0", "1 4097 2"), 1, "contradictory stale counts"),
    (REPORT.replace("PASS", "FAIL"), 1, "observations require PASS and exit 0"),
    (REPORT + "XNET_TASK_PROBE ordered PASS\n", 0, "duplicate"),
])
def test_invalid_result(report, status, message):
    run = SimpleNamespace(stdout=report, returncode=status)
    with pytest.raises(ValueError, match=message):
        probe_result(run, "queue", "team", ARGS)



def test_runner_rejects_existing_outputs(tmp_path):
    stale = tmp_path / "queue"
    stale.mkdir()
    (stale / "task_order_probe").touch()
    script = Path(__file__).with_name("omp_tasks") / "run_task_order_checks.py"
    result = subprocess.run(
        [sys.executable, str(script), "--work-dir", str(tmp_path), "--fc", "true"],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 2
    assert "--work-dir must be new or empty" in result.stderr


# Preprocessed OpenMP-offload routines for the lifetime rule.
QUEUE_WAIT = "    !$omp taskwait depend(inout:gpu_queue)\n"
LOCAL_SCRATCH = """Subroutine stage(n,its)
    Integer, Intent(in) :: n
    Integer, Intent(inout) :: its(n)
    Real(dp) :: scratch(n)
    !$omp target enter data nowait depend(inout:gpu_queue) map(alloc:scratch) map(to:its)
    !$omp target exit data nowait depend(inout:gpu_queue) map(release:scratch) map(from:its)
{join}    Return
  End Subroutine stage
"""
MASK_ALIAS = """Subroutine stage(t9,mask_in)
    Real(dp), Intent(in) :: t9(nzbatchmx)
    Logical, Optional, Target, Intent(in) :: mask_in(nzbatchmx)
{extra_decl}    Logical, Pointer :: mask(:)
    If ( present(mask_in) ) Then
      mask => mask_in
    Else
      mask => {default}
    EndIf
    !$omp target enter data nowait depend(inout:gpu_queue) map(to:mask,t9,ytot{extra_map})
    !$omp target exit data nowait depend(inout:gpu_queue) map(release:mask,t9,ytot{extra_map})
    Return
  End Subroutine stage
"""


def lifetime(text, allowed=None):
    return run_task_order_checks.lifetime_problems({"xnet_stage.F90": text}, allowed or {})


def test_lifetime_join_required():
    problems = lifetime(LOCAL_SCRATCH.format(join=""))
    assert problems == ["xnet_stage.F90: stage: routine-local mapping released without a join"]
    assert lifetime(LOCAL_SCRATCH.format(join=QUEUE_WAIT)) == []


def test_lifetime_dummy_only_passes():
    text = LOCAL_SCRATCH.format(join="").replace("map(alloc:scratch) ", "").replace("map(release:scratch) ", "")
    assert lifetime(text) == []


def test_lifetime_alias_allowed():
    text = MASK_ALIAS.format(extra_decl="", default="lzactive", extra_map="")
    assert lifetime(text, {"xnet_stage.F90": ("stage",)}) == []
    assert lifetime(text) == ["xnet_stage.F90: stage: routine-local mapping released without a join"]


def test_lifetime_local_array_rejected():
    text = MASK_ALIAS.format(extra_decl="    Integer :: lt1(nzbatchmx)\n", default="lzactive", extra_map=",lt1")
    problems = lifetime(text, {"xnet_stage.F90": ("stage",)})
    assert problems == ["xnet_stage.F90: stage: local lt1 mapped in a routine returning with work pending"]


def test_lifetime_mask_retarget_rejected():
    text = MASK_ALIAS.format(extra_decl="    Logical, Target :: mask_local(nzbatchmx)\n", default="mask_local",
                             extra_map="")
    problems = lifetime(text, {"xnet_stage.F90": ("stage",)})
    assert problems == ["xnet_stage.F90: stage: mask may alias routine-local storage"]


def test_lifetime_join_after_branch_end():
    text = LOCAL_SCRATCH.format(join="").replace(
        "    !$omp target exit data", "    If ( n > 0 ) Then\n    !$omp target exit data").replace(
        "map(from:its)\n", "map(from:its)\n    EndIf\n" + QUEUE_WAIT)
    assert lifetime(text) == []
    in_branch = text.replace("    EndIf\n" + QUEUE_WAIT, "    Else\n" + QUEUE_WAIT + "    EndIf\n")
    assert lifetime(in_branch) == ["xnet_stage.F90: stage: routine-local mapping released without a join"]


def test_alias_variant_registered():
    assert run_task_order_checks.VARIANTS["alias"] == ["-DPROBE_ALIAS"]
    assert "alias" in run_task_order_checks.ORDERED_VARIANTS


ALIAS_REPORT = REPORT.replace("queue none", "alias none") + "XNET_TASK_PROBE mapping_lost_leaked 0 0\n"


def test_alias_mapping_errors_fail():
    report = ALIAS_REPORT.replace("lost_leaked 0 0", "lost_leaked 0 1").replace("ordered PASS", "ordered FAIL")
    run = SimpleNamespace(stdout=report, returncode=1)
    assert probe_result(run, "alias", "team", ARGS)[1] == "FAIL"
    assert probe_result(SimpleNamespace(stdout=ALIAS_REPORT, returncode=0), "alias", "team", ARGS)[1] == "PASS"


@pytest.mark.parametrize("report", [
    REPORT.replace("queue none", "alias none"),
    ALIAS_REPORT.replace("lost_leaked 0 0", "lost_leaked 0"),
    ALIAS_REPORT.replace("lost_leaked 0 0", "lost_leaked 4 0"),
])
def test_alias_mapping_counts_required(report):
    with pytest.raises(ValueError, match="mapping counts"):
        probe_result(SimpleNamespace(stdout=report, returncode=0), "alias", "team", ARGS)


KERNEL = "    !$omp target teams distribute parallel do simd nowait depend(inout:gpu_queue){private}\n"


def test_lifetime_kernel_local_rejected():
    text = MASK_ALIAS.format(extra_decl="    Real(dp) :: work(nzbatchmx)\n", default="lzactive", extra_map="")
    text = text.replace("    Return\n", KERNEL.format(private="") + "    Return\n")
    problems = lifetime(text, {"xnet_stage.F90": ("stage",)})
    assert problems == ["xnet_stage.F90: stage: local array work used in kernels without a private clause"]
    private = text.replace("depend(inout:gpu_queue)\n    Return", "depend(inout:gpu_queue) private(work)\n    Return")
    assert lifetime(private, {"xnet_stage.F90": ("stage",)}) == []
