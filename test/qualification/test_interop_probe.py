"""Verdict rules for the OpenMP interop handoff probe (issue 305)."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).with_name("omp_interop")))
from run_interop_probe import judge, main, parse_probe_output  # noqa: E402

GENERATIONS = 10
CONTROLS = ("bridge_no_in", "bridge_no_out")


def report(form, stream, enqueue, join, stale=0, offloaded="T", first=(0.5, 0.6),
           available=True, stale_timed=None, generations=GENERATIONS):
    """Probe output text with the keys interop_probe.F90 writes."""
    if stale_timed is None:
        stale_timed = stale
    lines = [
        f"XNET_INTEROP_PROBE form {form} {stream}",
        f"XNET_INTEROP_PROBE delay_generations_dgemm 200000 {generations} 2048",
        f"XNET_INTEROP_PROBE offloaded {offloaded}",
        "XNET_INTEROP_PROBE library_stream 0x00000000DEADBEEF",
    ]
    if form != "sync":
        lines += [
            "XNET_INTEROP_PROBE interop_directives fortran",
            f"XNET_INTEROP_PROBE interop_available {'T' if available else 'F'}",
            f"XNET_INTEROP_PROBE interop_rc {0 if available else -1}",
            "XNET_INTEROP_PROBE interop_fr_id 5",
            "XNET_INTEROP_PROBE targetsync 0x0000000000000000",
            "XNET_INTEROP_PROBE targetsync_is_null T",
        ]
        if not available:
            return "\n".join(lines) + "\n"
    lines += [
        f"XNET_INTEROP_PROBE first_generation_enqueue_join {first[0]:.5E} {first[1]:.5E}",
        f"XNET_INTEROP_PROBE enqueue_join_seconds {enqueue:.5E} {join:.5E}",
        f"XNET_INTEROP_PROBE stale_generations_elements_first {stale} {stale * 4096} "
        f"{2 if stale else 0}",
        f"XNET_INTEROP_PROBE stale_timed_generations {stale_timed}",
        "XNET_INTEROP_PROBE sink_sum  1.00000E+04",
        f"XNET_INTEROP_PROBE ordered {'FAIL' if stale else 'PASS'}",
    ]
    return "\n".join(lines) + "\n"


def runs(streams=("blocking", "nonblocking"), **override):
    """A passing set of runs; override maps (form, stream) to (text, exit status)."""
    out, codes = {}, {}
    for stream in streams:
        cases = {
            "sync": (report("sync", stream, 4.0, 4.0), 0),
            "bridge": (report("bridge", stream, 0.4, 4.0), 0),
            "bridge_no_in": (report("bridge_no_in", stream, 0.4, 4.0, stale=9), 1),
            "bridge_no_out": (report("bridge_no_out", stream, 0.4, 4.0, stale=9), 1),
        }
        for form, (text, code) in cases.items():
            out[(form, stream)] = parse_probe_output(text)
            codes[(form, stream)] = code
    for key, (text, code) in override.items():
        form, stream = key.split("__")
        out[(form, stream)] = parse_probe_output(text)
        codes[(form, stream)] = code
    return out, codes


def verdict(results, codes):
    return judge(results, codes)[0]


def test_parse_reads_probe_keys():
    result = parse_probe_output(report("bridge", "nonblocking", 0.4, 4.0))
    assert result.form == "bridge"
    assert result.stream_kind == "nonblocking"
    assert result.offloaded is True
    assert result.targetsync_is_null is True
    assert result.interop_fr_id == 5
    assert result.generations == GENERATIONS
    assert (result.enqueue, result.join) == (0.4, 4.0)
    assert result.stale_generations == 0
    assert result.stale_timed_generations == 0
    assert result.interop_directives == "fortran"
    assert result.ordered == "PASS"


def test_parse_missing_keys_are_none():
    result = parse_probe_output("XNET_INTEROP_PROBE form sync blocking\n")
    assert result.join is None
    assert result.ordered is None


def test_pass_verdict():
    assert verdict(*runs()) == "PASS"


def test_host_wait_is_no_overlap():
    results, codes = runs(bridge__blocking=(report("bridge", "blocking", 3.9, 4.0), 0))
    assert verdict(results, codes) == "NO_OVERLAP"


def test_bridge_stale_is_unordered():
    results, codes = runs(bridge__blocking=(report("bridge", "blocking", 0.4, 4.0, stale=2), 1))
    assert verdict(results, codes) == "UNORDERED"


def test_controls_undetected_is_inconclusive():
    for control in CONTROLS:
        override = {f"{control}__blocking": (report(control, "blocking", 0.4, 4.0), 0)}
        results, codes = runs(**override)
        assert verdict(results, codes) == "INCONCLUSIVE", control


def test_short_delay_is_inconclusive():
    results, codes = runs(sync__blocking=(report("sync", "blocking", 0.18, 0.18), 0))
    assert verdict(results, codes) == "INCONCLUSIVE"


def test_overlap_ignores_first_generation():
    text = report("bridge", "blocking", 0.4, 4.0, first=(3.0, 3.1))
    results, codes = runs(bridge__blocking=(text, 0))
    assert verdict(results, codes) == "PASS"


def test_unavailable_verdict():
    text = report("bridge", "blocking", 0.0, 0.0, available=False)
    results, codes = runs(bridge__blocking=(text, 3))
    assert verdict(results, codes) == "UNAVAILABLE"


def test_not_offloaded_rejected():
    results, codes = runs(sync__blocking=(report("sync", "blocking", 4.0, 4.0, offloaded="F"), 0))
    assert verdict(results, codes) == "ERROR"


def test_worst_stream_kind_wins():
    stale = report("bridge", "nonblocking", 0.4, 4.0, stale=3)
    results, codes = runs(streams=("blocking", "nonblocking"), bridge__nonblocking=(stale, 1))
    assert verdict(results, codes) == "UNORDERED"


def test_missing_form_is_error():
    results, codes = runs()
    del results[("bridge_no_out", "blocking")], codes[("bridge_no_out", "blocking")]
    assert verdict(results, codes) == "ERROR"


def test_exit_status_contradicting_output_is_error():
    results, codes = runs(bridge__blocking=(report("bridge", "blocking", 0.4, 4.0), 1))
    assert verdict(results, codes) == "ERROR"


def test_api_error_exit_is_error():
    results, codes = runs(bridge__blocking=("XNET_INTEROP_PROBE error hipblasDgemm 7\n", 4))
    assert verdict(results, codes) == "ERROR"


def test_stale_per_call_variant_is_unordered():
    stale = report("bridge_per_call", "blocking", 0.5, 4.0, stale=1)
    results, codes = runs(bridge_per_call__blocking=(stale, 1))
    assert verdict(results, codes) == "UNORDERED"


def unavailable(form="bridge", stream="blocking", offloaded="T"):
    return report(form, stream, 0.0, 0.0, available=False, offloaded=offloaded)


def test_sync_exit_3_is_error():
    results, codes = runs(sync__blocking=(report("sync", "blocking", 4.0, 4.0), 3))
    assert verdict(results, codes) == "ERROR"


def test_exit_3_without_unavailable_report_is_error():
    results, codes = runs(bridge__blocking=("", 3))
    assert verdict(results, codes) == "ERROR"


def test_exit_3_without_offload_is_error():
    results, codes = runs(bridge__blocking=(unavailable(offloaded="F"), 3))
    assert verdict(results, codes) == "ERROR"


def test_stale_bridge_outranks_unavailable_variant():
    stale = report("bridge", "blocking", 0.4, 4.0, stale=5)
    results, codes = runs(bridge__blocking=(stale, 1),
                          bridge_per_call__blocking=(unavailable("bridge_per_call"), 3))
    assert verdict(results, codes) == "UNORDERED"


def test_stale_sync_outranks_unavailable_bridge():
    override = {f"{form}__blocking": (unavailable(form), 3)
                for form in ("bridge",) + CONTROLS}
    override["sync__blocking"] = (report("sync", "blocking", 4.0, 4.0, stale=5), 1)
    results, codes = runs(**override)
    assert verdict(results, codes) == "UNORDERED"


def test_missing_stream_kind_is_error():
    results, codes = runs(streams=("blocking",))
    assert verdict(results, codes) == "ERROR"


def test_missing_generation_settings_is_error():
    text = "\n".join(line for line in report("sync", "blocking", 0.09, 0.09).splitlines()
                     if "delay_generations_dgemm" not in line)
    results, codes = runs(sync__blocking=(text, 0))
    assert verdict(results, codes) == "ERROR"


def test_mismatched_generation_settings_is_error():
    text = report("bridge", "blocking", 0.4, 4.0, generations=GENERATIONS + 1)
    results, codes = runs(bridge__blocking=(text, 0))
    assert verdict(results, codes) == "ERROR"


@pytest.mark.parametrize("enqueue, join", [(0.0, 0.0), (float("nan"), 4.0), (0.4, float("inf"))])
def test_invalid_timings_are_error(enqueue, join):
    results, codes = runs(bridge__blocking=(report("bridge", "blocking", enqueue, join), 0))
    assert verdict(results, codes) == "ERROR"


def test_mismatched_form_tag_is_error():
    results, codes = runs(bridge__blocking=(report("sync", "nonblocking", 0.4, 4.0), 0))
    assert verdict(results, codes) == "ERROR"


def test_control_stale_only_in_first_generation_is_inconclusive():
    text = report("bridge_no_in", "blocking", 0.4, 4.0, stale=1, stale_timed=0)
    results, codes = runs(bridge_no_in__blocking=(text, 1))
    assert verdict(results, codes) == "INCONCLUSIVE"


def test_c_shim_is_noted():
    text = report("bridge", "blocking", 0.4, 4.0).replace(
        "interop_directives fortran", "interop_directives c_shim")
    results, codes = runs(bridge__blocking=(text, 0))
    verdict_, reasons = judge(results, codes)
    assert verdict_ == "PASS"
    assert any("c_shim" in reason for reason in reasons)


def test_work_dir_must_be_empty(tmp_path):
    (tmp_path / "old.out").write_text("old")
    with pytest.raises(SystemExit) as stop:
        main(["--exe", sys.executable, "--work-dir", str(tmp_path)])
    assert stop.value.code == 2
