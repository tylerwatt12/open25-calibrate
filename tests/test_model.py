import math
import pytest
from open25_cal.model import (Target, combine_references, offset_summary,
                              reference_ppm, scale, tx_recommendation)


@pytest.mark.parametrize("ppm", [-8.25, 0, 0.375, 12.625])
def test_reference_correction_sign_and_round_trip(ppm):
    known = 773831250.0
    raw = known / scale(ppm)
    assert reference_ppm(known, raw) == pytest.approx(ppm, abs=1e-8)
    assert raw * scale(ppm) == pytest.approx(known, abs=1e-6)


def test_tx_adjustment_includes_applied_sdr_ppm_and_preserves_absolute_offset():
    value = tx_recommendation((433450000+225)/scale(-1.75), 433450000, -1.75, -100)
    assert value["direction"] == "lower"
    assert value["adjust_hz"] == pytest.approx(-225)
    assert value["suggested_offset_hz"] == pytest.approx(-325)
    value = tx_recommendation(433449800, 433450000, 0)
    assert value["direction"] == "raise"
    assert value["suggested_offset_hz"] is None


def test_reference_current_and_average_offsets_use_sdr_correction_sign():
    got = offset_summary(99999900, 100000050, 100000000, 8, reference=True)
    assert got["current_ppm"] == pytest.approx(1.000001, abs=1e-8)
    assert got["current_offset_hz"] == 100
    assert got["average_ppm"] == pytest.approx(-0.49999975, abs=1e-8)
    assert got["average_offset_hz"] == -50


def test_tx_current_and_average_offsets_use_corrected_carrier_error_sign():
    nominal, ppm = 433450000, -1.75
    got = offset_summary((nominal + 225) / scale(ppm),
                         (nominal - 75) / scale(ppm), nominal, ppm)
    assert got["current_offset_hz"] == pytest.approx(225)
    assert got["current_ppm"] == pytest.approx(225 / nominal * 1e6)
    assert got["average_offset_hz"] == pytest.approx(-75)
    assert got["average_ppm"] == pytest.approx(-75 / nominal * 1e6)


@pytest.mark.parametrize("reference", [False, True])
def test_offset_summary_preserves_exact_zero(reference):
    assert offset_summary(433450000, 433450000, 433450000, 0, reference) == {
        "current_ppm": 0, "current_offset_hz": 0,
        "average_ppm": 0, "average_offset_hz": 0}


@pytest.mark.parametrize("reference", [False, True])
def test_offset_summary_missing_inputs_do_not_invent_zero(reference):
    assert offset_summary(None, None, 433450000, 0, reference) == {
        "current_ppm": None, "current_offset_hz": None,
        "average_ppm": None, "average_offset_hz": None}
    current_only = offset_summary(433450100, None, 433450000, 0, reference)
    assert current_only["current_offset_hz"] is not None
    assert current_only["average_ppm"] is None
    assert current_only["average_offset_hz"] is None
    average_only = offset_summary(None, 433450100, 433450000, 0, reference)
    assert average_only["current_ppm"] is None
    assert average_only["current_offset_hz"] is None
    assert average_only["average_offset_hz"] is not None


def test_retained_tx_average_is_recomputed_when_sdr_correction_changes():
    before = offset_summary(None, 433449900, 433450000, 0)
    after = offset_summary(None, 433449900, 433450000, 1)
    assert before["average_offset_hz"] == -100
    assert after["average_offset_hz"] == pytest.approx(333.4499, abs=1e-6)
    assert after["average_ppm"] == pytest.approx(333.4499 / 433450000 * 1e6)
    assert after["current_offset_hz"] is None


def test_tower_consensus_does_not_weight_one_frequently_visited_tower():
    rows = [{"accepted": True, "name": name, "known_hz": f,
             "raw_hz": f/scale(ppm)}
            for name, f, ppm in [("a", 773831250, 1.5), ("b", 855962500, 1.6)] + [("c", 852400000, 8)]*20]
    r = combine_references(rows)
    assert r["ppm"] == pytest.approx(1.55, abs=1e-7)
    assert r["reference_count"] == 3 and r["used_reference_count"] == 2
    assert r["reference_spread_ppm"] == pytest.approx(6.5, abs=1e-7)
    assert [x["status"] for x in r["references"]] == ["used", "used", "outlier"]
    assert rows[-1]["accepted"] and not rows[-1]["used_for_correction"]
    assert not r["absolute_accuracy_verified"]


def test_no_reference_and_invalid_ppm_do_not_invent_result():
    with pytest.raises(ValueError): combine_references([])
    with pytest.raises(ValueError): scale(math.nan)


def test_target_is_only_a_frequency_without_a_user_assigned_name():
    t=Target.from_entry('433.45000')
    assert t.hz==433450000 and t.name=='433.45'
    with pytest.raises(ValueError,match='bare MHz'):
        Target.from_entry('1957','433.45')
    assert not hasattr(t,'waveform')


def test_zero_mad_keeps_matching_center_group_and_marks_outlier():
    rows=[{'accepted':True,'known_hz':freq,'raw_hz':freq/scale(ppm)}
          for freq,ppm in [(771e6,0),(772e6,0),(773e6,0),(855e6,8)]]
    got=combine_references(rows)
    assert got['mad_ppm']==0 and got['ppm']==0
    assert got['used_reference_count']==3
    assert [x['used_for_correction'] for x in rows]==[True,True,True,False]


def test_two_controls_do_not_invent_which_one_is_bad():
    rows=[{'accepted':True,'known_hz':freq,'raw_hz':freq/scale(ppm)}
          for freq,ppm in [(771e6,1),(855e6,9)]]
    got=combine_references(rows)
    assert got['used_reference_count']==2
    assert got['ppm']==pytest.approx(5,abs=1e-7)


def test_cluster_uses_mean_after_one_pass_and_retains_failed_observations():
    rows=[{'accepted':True,'known_hz':freq,'raw_hz':freq/scale(ppm)}
          for freq,ppm in [(771e6,1),(772e6,1.1),(773e6,1.3)]]
    rows.append({'accepted':False,'known_hz':855e6,'error':'no signal'})
    got=combine_references(rows)
    assert got['used_reference_count']==3
    assert got['ppm']==pytest.approx((1+1.1+1.3)/3,abs=1e-7)
    assert not rows[-1]['accepted'] and not rows[-1]['used_for_correction']
