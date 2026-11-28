import pytest

from open25_cal.stability import assess

TARGET = 433450000


def estimates(times, equivalent_hz):
    return [{"elapsed_seconds": t, "ppm": hz / TARGET * 1e6}
            for t, hz in zip(times, equivalent_hz)]


def test_repeatable_corrections_are_ready_after_three_sweeps_and_45_seconds():
    rows = estimates([0, 25, 50], [0, 12, -8])
    got = assess(rows, TARGET, 50, 2)
    assert got == {"ready": True, "status": "ready",
                   "repeatability_hz": pytest.approx(20), "limit_hz": 25}


def test_fast_sweeps_need_the_same_minimum_observation_span():
    rows = estimates(range(0, 46, 5), [0] * 10)
    assert not assess(rows, TARGET, 40, 2)["ready"]
    assert assess(rows, TARGET, 45, 2)["ready"]
    assert not assess(estimates([0, 45], [0, 0]), TARGET, 45, 2)["ready"]


def test_large_jump_cannot_be_hidden_by_returning_to_the_original_value():
    rows = estimates([0, 25, 50], [0, 250, 0])
    got = assess(rows, TARGET, 50, 2)
    assert not got["ready"]
    assert got["repeatability_hz"] == pytest.approx(250)


@pytest.mark.parametrize("span,ready", [(25, True), (25.001, False)])
def test_25_hz_limit_is_inclusive(span, ready):
    rows = [{"elapsed_seconds": t, "ppm": ppm}
            for t, ppm in [(0, 0), (25, span), (50, 0)]]
    assert assess(rows, 1e6, 50, 2)["ready"] is ready


def test_actual_pasted_corrections_are_close_enough_for_quick_calibration():
    rows = [{"elapsed_seconds": t, "ppm": ppm} for t, ppm in
            [(29, -.045981), (44, -.043427), (59, -.029532),
             (74, -.019146), (88, -.012961)]]
    got = assess(rows, TARGET, 88, 3)
    assert got["ready"]
    assert got["repeatability_hz"] == pytest.approx(14.312519)


def test_failed_sweep_breaks_readiness_until_a_new_sweep_moves_it_out_of_window():
    rows = estimates([0, 25, 50, 100, 125, 150], [0] * 6)
    rows.append({"elapsed_seconds": 75, "ppm": None})
    assert not assess(rows, TARGET, 75, 2)["ready"]
    assert not assess(rows, TARGET, 166, 2)["ready"]
    rows += estimates([166], [0])
    assert assess(rows, TARGET, 166, 2)["ready"]


def test_old_jump_ages_out_without_losing_recent_good_readings():
    rows = estimates([0, 25, 50, 75, 100, 125], [250, 0, 0, 0, 0, 0])
    assert not assess(rows, TARGET, 90, 2)["ready"]
    assert assess(rows, TARGET, 125, 2)["ready"]


def test_current_reference_count_is_required():
    rows = estimates([0, 25, 50], [0, 0, 0])
    assert not assess(rows, TARGET, 50, 1)["ready"]
    assert assess(rows, TARGET, 50, 2)["ready"]


def test_33_second_cadence_does_not_lose_readiness_between_completed_sweeps():
    rows = estimates([33, 66, 99], [0, 0, 0])
    assert assess(rows, TARGET, 99, 2)["ready"]
    assert assess(rows, TARGET, 124, 2)["ready"]
    assert assess(rows, TARGET, 144, 2)["ready"]
    assert not assess(rows, TARGET, 144.001, 2)["ready"]


def test_empty_failed_duplicate_and_future_sweeps_do_not_invent_evidence():
    assert assess([], TARGET, 0, 2)["repeatability_hz"] is None
    assert not assess([{"elapsed_seconds": 0, "ppm": None}], TARGET, 0, 2)["ready"]
    rows = estimates([0, 45, 100], [0, 0, 0])
    rows += [rows[0]] * 10
    assert not assess(rows, TARGET, 45, 2)["ready"]


def test_repeatability_scales_to_the_actual_modem_frequency():
    rows = estimates([0, 25, 50], [0, 20, 0])
    assert assess(rows, TARGET, 50, 2)["ready"]
    assert not assess(rows, TARGET * 2, 50, 2)["ready"]


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_nonfinite_correction_is_a_failed_sweep(bad):
    rows = estimates([0, 25, 50], [0, 0, 0])
    rows.append({"elapsed_seconds": 40, "ppm": bad})
    assert not assess(rows, TARGET, 50, 2)["ready"]


@pytest.mark.parametrize("target,now", [(0, 90), (float("nan"), 90), (TARGET, float("inf"))])
def test_invalid_target_or_time_is_an_explicit_error(target, now):
    with pytest.raises(ValueError):
        assess([], target, now, 2)
