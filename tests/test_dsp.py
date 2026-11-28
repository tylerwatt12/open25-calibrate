import unittest
import numpy as np
from scipy import signal
from open25_cal.dsp import estimate, _rrc

RATE = 96000
TARGET = 10000


def capture(waveform="c4fm", offset=237.5, duration=.6, snr=35, probabilities=None, seed=1):
    rng = np.random.default_rng(seed)
    sps = RATE // 4800
    count = int(duration * 4800) + 40
    levels = np.array([-3, -1, 1, 3])
    symbols = rng.choice(levels, count, p=probabilities)
    if waveform == "c4fm":
        t = np.arange(-8 * sps, 8 * sps + 1) / sps
        alpha = .2
        with np.errstate(divide="ignore", invalid="ignore"):
            pulse = np.sinc(t) * np.cos(np.pi * alpha * t) / (1 - (2 * alpha * t) ** 2)
        special = abs(abs(t) - 1/(2*alpha)) < 1e-8
        pulse[special] = np.pi / 4 * np.sinc(1/(2*alpha))
        impulses = np.zeros(count*sps)
        impulses[::sps] = symbols * 600
        freq = signal.fftconvolve(impulses, pulse, mode="same")
        x = np.exp(2j*np.pi*np.cumsum(freq)/RATE)
    elif waveform == "cqpsk":
        phase = np.cumsum(symbols * np.pi / 4)
        impulses = np.zeros(count*sps, complex)
        impulses[::sps] = np.exp(1j*phase)
        x = signal.fftconvolve(impulses, _rrc(sps=sps)*np.sqrt(sps), mode="same")
    elif waveform == "cw":
        x = np.ones(count*sps, complex)
    else:
        raise ValueError(waveform)
    x = x[20*sps:-20*sps]
    x = x * np.exp(2j*np.pi*(TARGET+offset)*np.arange(len(x))/RATE)
    noise = (rng.normal(size=len(x))+1j*rng.normal(size=len(x))) / np.sqrt(2)
    return (x + noise*10**(-snr/20)).astype(np.complex64)


def p25_reference(waveform="c4fm", offset=237.5, duration=1, snr=30, seed=7, sync_errors=0):
    """Known P25 frame syncs with arbitrary payload, not balanced PRBS data."""
    rng = np.random.default_rng(seed)
    sps = RATE // 4800
    count = int(duration * 4800) + 80
    symbols = rng.choice([-3, -1, 1, 3], count, p=[.15,.15,.25,.45])
    word = f"{0x5575F5FF77FF:048b}"
    sync = np.array([1,3,-1,-3])[[int(word[i:i+2], 2) for i in range(0, 48, 2)]]
    for at in range(40, count-64, 180):
        symbols[at:at+24] = sync
        if sync_errors:
            symbols[at+10] = 3 if symbols[at+10] == 1 else 1
    t = np.arange(-8*sps, 8*sps+1) / sps
    alpha = .2
    with np.errstate(divide="ignore", invalid="ignore"):
        pulse = np.sinc(t)*np.cos(np.pi*alpha*t)/(1-(2*alpha*t)**2)
    special = abs(abs(t)-1/(2*alpha)) < 1e-8
    pulse[special] = np.pi/4*np.sinc(1/(2*alpha))
    impulses = np.zeros(count*sps, complex)
    if waveform == "cqpsk":
        impulses[::sps] = np.exp(1j*np.cumsum(symbols*np.pi/4))
        x = signal.fftconvolve(impulses, pulse, mode="same")
    else:
        impulses[::sps] = symbols*600
        frequency = signal.fftconvolve(impulses, pulse, mode="same").real
        x = np.exp(2j*np.pi*np.cumsum(frequency)/RATE)
    x = x[40*sps:-40*sps]
    x *= np.exp(2j*np.pi*(TARGET+offset)*np.arange(len(x))/RATE)
    noise = (rng.normal(size=len(x))+1j*rng.normal(size=len(x))) / np.sqrt(2)
    return (x+noise*10**(-snr/20)).astype(np.complex64)


def keyed_capture(burst, start=.2):
    rng = np.random.default_rng(10)
    x = (rng.normal(size=RATE)+1j*rng.normal(size=RATE))*.01
    at = round(start*RATE)
    x[at:at+len(burst)] += burst
    return x.astype(np.complex64)


def test_two_p25_references_have_independent_errors_in_one_shared_capture():
    from open25_cal.engine import capture_center,measurement
    from open25_cal.model import Target,scale
    targets=[Target.from_entry('772'),Target.from_entry('772.025')]
    ppm=.07;center=capture_center(targets,RATE,ppm)
    errors=[23.,-31.]
    channels=[p25_reference(waveform=waveform,offset=target.hz/scale(ppm)+error-center-TARGET,
                            snr=40,seed=seed)
              for target,error,waveform,seed in zip(targets,errors,('c4fm','cqpsk'),(7,9))]
    iq=channels[0]+.7*channels[1]+.4
    rows=[measurement(iq,RATE,center,target,ppm,estimator='p25',reference=True) for target in targets]
    assert all(row['accepted'] for row in rows)
    for row,error in zip(rows,errors):
        assert abs(row['error_hz']-error)<3
        assert row['details']['sync_bits']>=48


def test_fast_p25_tracking_remeasures_shifted_windows_with_the_same_quality_gates():
    x=p25_reference(offset=93,duration=1.5,snr=40)
    initial=estimate(x[:RATE],RATE,TARGET,'p25')
    shift=3744 # 1,872 samples at the estimator's 48 kHz input; changes symbol phase.
    hint=dict(initial.details);hint['symbol_phase']=(hint['symbol_phase']-shift//2)%10
    next_window=x[shift:shift+RATE]
    fast=estimate(next_window,RATE,TARGET,'p25',hint=hint)
    full=estimate(next_window,RATE,TARGET,'p25')
    assert abs(fast.offset_hz-93)<3
    assert abs(fast.offset_hz-full.offset_hz)<3
    assert fast.details['sync_matches']>=5 and fast.details['regular_sync_fraction']>=.6


class DSPTests(unittest.TestCase):
    def test_signed_c4fm_offsets(self):
        for offset in [-1800.2, -315.7, 0, 429.3, 2100.7]:
            with self.subTest(offset=offset):
                got = estimate(capture(offset=offset), RATE, TARGET)
                self.assertAlmostEqual(got.offset_hz, offset, delta=12)
                self.assertGreaterEqual(got.uncertainty_hz, 0)
                self.assertLess(got.uncertainty_hz, 30)

    def test_unequal_symbol_populations_do_not_move_c4fm_center(self):
        got = estimate(capture(offset=-187.2, duration=1, probabilities=[.05,.08,.17,.70]), RATE, TARGET)
        self.assertAlmostEqual(got.offset_hz, -187.2, delta=18)

    def test_cw_and_dc_spur_and_neighbor(self):
        x = capture("cw", offset=137.3)
        t = np.arange(len(x))/RATE
        x += 3 + 5*np.exp(2j*np.pi*(TARGET+12500)*t)
        got = estimate(x, RATE, TARGET, "cw")
        self.assertAlmostEqual(got.offset_hz, 137.3, delta=1)

    def test_c4fm_neighbor_and_dc(self):
        x = capture(offset=137.3)
        t = np.arange(len(x))/RATE
        x += 3 + 5*np.exp(2j*np.pi*(TARGET+12500)*t)
        got = estimate(x, RATE, TARGET, "c4fm")
        self.assertAlmostEqual(got.offset_hz, 137.3, delta=15)

    def test_cqpsk_signed_coarse_and_fine_offsets(self):
        for offset in [-2600.2, -813.7, 0, 313.3, 2470.7]:
            with self.subTest(offset=offset):
                got = estimate(capture("cqpsk", offset=offset), RATE, TARGET, "cqpsk")
                self.assertAlmostEqual(got.offset_hz, offset, delta=6)
                self.assertGreaterEqual(got.uncertainty_hz, 0)
                self.assertLess(got.uncertainty_hz, 5)
                self.assertEqual(got.details["ambiguity_spacing_hz"], 1200)

    def test_cqpsk_skew_requires_correct_branch_or_explicit_refusal(self):
        for probabilities in [[.05,.08,.17,.70], [.1,.1,.3,.5]]:
            with self.subTest(probabilities=probabilities):
                x = capture("cqpsk", offset=213, duration=1, probabilities=probabilities)
                try:
                    got = estimate(x, RATE, TARGET, "cqpsk")
                except ValueError as exc:
                    self.assertIn("ambiguous", str(exc))
                else:
                    self.assertAlmostEqual(got.offset_hz, 213, delta=5)

    def test_cqpsk_multipath_correct_or_refused_never_confident_alias(self):
        for delay in [5,10,20,40]:
            with self.subTest(delay=delay):
                x = capture("cqpsk", offset=213, duration=1)
                x += .6*np.roll(x,delay)*np.exp(.7j)
                try:
                    got = estimate(x,RATE,TARGET,"cqpsk")
                except ValueError:
                    continue
                self.assertAlmostEqual(got.offset_hz,213,delta=5)

    def test_auto_compares_estimators_without_claiming_waveform_identity(self):
        for waveform in ["cw", "c4fm", "cqpsk"]:
            with self.subTest(waveform=waveform):
                got = estimate(capture(waveform,offset=-723.1),RATE,TARGET,"auto")
                self.assertAlmostEqual(got.offset_hz,-723.1,delta=10)
                self.assertEqual(got.details["waveform_classification"],"not inferred")

    def test_zero_target_preserves_valid_cw(self):
        x = capture("cw",offset=0)
        x *= np.exp(-2j*np.pi*TARGET*np.arange(len(x))/RATE)
        got = estimate(x,RATE,0,"cw")
        self.assertAlmostEqual(got.offset_hz,0,delta=1)

    def test_noise_only_is_rejected(self):
        rng = np.random.default_rng(2)
        x = (rng.normal(size=RATE) + 1j*rng.normal(size=RATE)).astype(np.complex64)
        for waveform in ["cw", "c4fm", "cqpsk", "auto", "p25"]:
            with self.subTest(waveform=waveform), self.assertRaises(ValueError):
                estimate(x, RATE, TARGET, waveform)

    def test_repeated_p25_sync_measures_both_modulations(self):
        for waveform in ["c4fm", "cqpsk"]:
            for offset in [-513.25, 0, 437.5]:
                with self.subTest(waveform=waveform, offset=offset):
                    got = estimate(p25_reference(waveform, offset), RATE, TARGET, "p25")
                    self.assertAlmostEqual(got.offset_hz, offset, delta=15)
                    self.assertGreaterEqual(got.details["sync_matches"], 5)
                    self.assertGreater(got.details["sync_correlation"], .9)
                    self.assertEqual(got.details["waveform"], "p25-sync")

    def test_p25_sync_tracks_known_added_offsets_without_modulation_aliases(self):
        for waveform in ["c4fm", "cqpsk"]:
            x = p25_reference(waveform, offset=137.25)
            base = estimate(x, RATE, TARGET, "p25")
            for added in [-500, -100, 100, 500]:
                with self.subTest(waveform=waveform, added=added):
                    moved = x*np.exp(2j*np.pi*added*np.arange(len(x))/RATE)
                    got = estimate(moved, RATE, TARGET, "p25")
                    self.assertAlmostEqual(got.offset_hz-base.offset_hz, added, delta=4)

    def test_strong_unsynchronized_test_waveform_is_not_a_tower_reference(self):
        for waveform in ["c4fm", "cqpsk", "cw"]:
            with self.subTest(waveform=waveform), self.assertRaises(ValueError):
                estimate(capture(waveform), RATE, TARGET, "p25")

    def test_auto_prefers_actual_sync_and_keeps_prbs_test_measurement(self):
        synced = estimate(p25_reference("cqpsk"), RATE, TARGET, "auto")
        self.assertEqual(synced.details["waveform"], "p25-sync")
        unsynced = estimate(capture("c4fm"), RATE, TARGET, "auto")
        self.assertNotEqual(unsynced.details["waveform"], "p25-sync")

    def test_wrong_waveform_not_accepted_as_cw(self):
        for waveform in ["c4fm", "cqpsk"]:
            with self.subTest(waveform=waveform), self.assertRaises(ValueError):
                estimate(capture(waveform), RATE, TARGET, "cw")

    def test_plain_cw_not_accepted_as_four_level_or_dqpsk(self):
        for waveform in ["c4fm", "cqpsk"]:
            with self.subTest(waveform=waveform), self.assertRaises(ValueError):
                estimate(capture("cw"), RATE, TARGET, waveform)

    def test_invalid_inputs(self):
        for x, rate, target in [(np.zeros(RATE,dtype=complex), RATE, TARGET),
                                (np.ones(10,dtype=complex),RATE,TARGET),
                                (np.ones(RATE),RATE,TARGET),
                                (np.ones(RATE,dtype=complex)*np.nan,RATE,TARGET),
                                (capture(),RATE,RATE/2-1000)]:
            with self.assertRaises(ValueError):
                estimate(x,rate,target)

    def test_uncertainty_reflects_noise(self):
        quiet = estimate(capture(offset=117.3,duration=1,snr=45),RATE,TARGET)
        noisy = estimate(capture(offset=117.3,duration=1,snr=18),RATE,TARGET)
        self.assertGreater(noisy.uncertainty_hz, quiet.uncertainty_hz)
        self.assertAlmostEqual(noisy.offset_hz,117.3,delta=max(15,3*noisy.uncertainty_hz))

    def test_auto_measures_keyed_signals_at_start_middle_and_end(self):
        for waveform in ["cw", "c4fm", "cqpsk"]:
            for start in [0, .2, .65]:
                with self.subTest(waveform=waveform, start=start):
                    x=keyed_capture(capture(waveform,offset=-237.5,duration=.35),start)
                    got=estimate(x,RATE,TARGET,"auto")
                    self.assertAlmostEqual(got.offset_hz,-237.5,delta=12)

    def test_keyed_p25_signal_still_uses_valid_syncs(self):
        x=keyed_capture(p25_reference("c4fm",offset=137.25,duration=.35))
        got=estimate(x,RATE,TARGET,"auto")
        self.assertEqual(got.details["waveform"],"p25-sync")
        self.assertAlmostEqual(got.offset_hz,137.25,delta=15)

    def test_keyed_unequal_symbols_do_not_bias_the_result(self):
        x=keyed_capture(capture("c4fm",offset=-187.2,duration=.4,
                                probabilities=[.05,.08,.17,.70]))
        got=estimate(x,RATE,TARGET,"auto")
        self.assertAlmostEqual(got.offset_hz,-187.2,delta=18)

    def test_continuous_amplitude_fading_is_not_mistaken_for_short_keying(self):
        x=capture("c4fm",offset=137.25,duration=.6)
        t=np.arange(len(x))/RATE
        x*=.2+.8*(.5+.5*np.sin(2*np.pi*t/.06))
        got=estimate(x,RATE,TARGET,"auto")
        self.assertAlmostEqual(got.offset_hz,137.25,delta=15)

    def test_short_keying_spikes_produce_no_measurement(self):
        for duration in [.005,.04,.1]:
            with self.subTest(duration=duration),self.assertRaises(ValueError):
                estimate(keyed_capture(capture("cw",duration=duration)),RATE,TARGET,"auto")

    def test_separate_bursts_are_not_stitched_or_averaged(self):
        x=keyed_capture(capture("cw",offset=150,duration=.3),.05)
        other=capture("cw",offset=-200,duration=.15)
        x[60000:60000+len(other)]+=other
        got=estimate(x,RATE,TARGET,"auto")
        self.assertAlmostEqual(got.offset_hz,150,delta=1)

    def test_neighbor_without_keyed_target_produces_no_measurement(self):
        rng=np.random.default_rng(10)
        x=(rng.normal(size=RATE)+1j*rng.normal(size=RATE))*.01
        x+=5*np.exp(2j*np.pi*(TARGET+12500)*np.arange(len(x))/RATE)
        with self.assertRaises(ValueError):
            estimate(x,RATE,TARGET,"auto")


if __name__ == "__main__":
    unittest.main()


def test_detected_sync_ber_counts_known_bits():
    clean=estimate(p25_reference(snr=50),RATE,TARGET,'p25').details
    bad=estimate(p25_reference(snr=50,sync_errors=1),RATE,TARGET,'p25').details
    assert clean['sync_bits']==48*clean['sync_matches']
    assert clean['sync_bit_errors']==0
    assert bad['sync_bit_errors']>0
    assert 0 < bad['sync_bit_errors']/bad['sync_bits'] < .1
