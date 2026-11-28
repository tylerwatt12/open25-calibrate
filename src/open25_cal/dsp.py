"""Small receive-only frequency estimators; uncertainty is statistical, not accuracy.

All frequency values use the uncorrected receiver sample/frequency axis. The measurement loop
owns the separate PPM scale. CQPSK's 1,200 Hz phase ambiguity is resolved from
pulse-shape branch comparison, so field captures are required before claiming LSM accuracy.
"""
from dataclasses import dataclass
from fractions import Fraction

import numpy as np
from scipy import signal


@dataclass(frozen=True)
class Estimate:
    offset_hz: float
    uncertainty_hz: float
    snr_db: float
    details: dict


def _channel(iq, rate, target):
    x = np.asarray(iq)
    if x.ndim != 1 or not np.iscomplexobj(x) or len(x) < rate * .12:
        raise ValueError("Need at least 0.12 s of IQ")
    if not np.isfinite(rate) or rate < 24000 or not np.isfinite(target):
        raise ValueError("invalid sample rate or target frequency")
    if abs(target) + 11000 >= rate / 2:
        raise ValueError("Target outside capture")
    if not np.isfinite(x).all() or not np.any(np.abs(x) > 0):
        raise ValueError("Invalid IQ signal")
    # Off-center tuning keeps the tuner DC spur outside this channel. Removing
    # the raw capture mean does not erase a valid off-center calibration signal.
    if abs(target) > 9500:
        x = x - np.mean(x)
    x = x * np.exp(-2j * np.pi * target / rate * np.arange(len(x)))
    ratio = Fraction(48000 / rate).limit_denominator(10000)
    actual_rate = rate * ratio.numerator / ratio.denominator
    x = signal.resample_poly(x, ratio.numerator, ratio.denominator)
    if abs(actual_rate - 48000) > .01:
        raise ValueError("Cannot resample to 48 kHz")
    # Retain enough bandwidth to acquire a few kHz of initial tuning error.
    taps = signal.firwin(161, 9500, fs=48000)
    x = signal.fftconvolve(x, taps, mode="valid")
    return x.astype(np.complex128), 48000.


def _spectrum(x, rate, require_signal=True):
    f, p = signal.welch(x, rate, nperseg=min(4096, len(x)),
                        return_onesided=False, detrend=False)
    order = np.argsort(f)
    f, p = f[order], p[order]
    # A passband floor estimates channel contrast after filtering. It is a
    # measurement-quality aid, not a calibrated receiver noise figure.
    floor = np.percentile(p[np.abs(f) < 8500], 15)
    excess = np.maximum(p - floor, 0)
    mask = np.abs(f) < 8500
    total = np.sum(excess[mask])
    if total <= 0:
        raise ValueError("No signal")
    coarse = float(np.sum(f[mask] * excess[mask]) / total)
    signal_density = np.mean(p[mask])
    snr = 10 * np.log10(max(signal_density / max(floor, np.finfo(float).tiny) - 1, 1e-12))
    if require_signal and snr < 4:
        raise ValueError("Weak signal")
    return f, p, coarse, float(snr)


def _active(x, rate):
    """Use one sustained keyed interval; constant signals need no cropping."""
    size = round(rate * .01)
    power = np.mean(abs(x[:len(x)//size*size].reshape(-1, size)) ** 2, axis=1)
    floor, peak = np.percentile(power, 5), np.max(power)
    # Fading alone is not keying: require at least 40 ms of quiet IQ.
    quiet = np.convolve(power < 1.5 * floor, np.ones(4), mode="valid")
    if peak <= 4 * floor or not np.any(quiet == 4):
        return x
    edges = np.diff(np.r_[False, power > max(4 * floor, .1 * peak), False].astype(int))
    starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
    first, last = max(zip(starts, ends), key=lambda run: run[1] - run[0])
    # Avoid key-up/down transients and do not stitch unrelated bursts together.
    first, last = (first + 1) * size, (last - 1) * size
    if last - first < .12 * rate:
        raise ValueError("Short burst")
    return x[first:last]


def _center_error(groups):
    if any(len(g) < 12 for g in groups):
        raise ValueError("Missing modulation levels")
    centers = np.array([np.median(g) for g in groups])
    center = float(np.mean(centers))
    # Equal weight per level avoids a data-population-dependent carrier bias.
    sem = [np.std(g, ddof=1) / np.sqrt(len(g)) for g in groups]
    return centers, center, float(2 * np.linalg.norm(sem) / 4)


def _c4fm(x, rate, snr):
    d = np.angle(x[1:] * np.conj(x[:-1])) * rate / (2 * np.pi)
    candidates = []
    for phase in range(10):
        values = d[phase::10]
        values = values[np.isfinite(values)]
        if len(values) < 400:
            continue
        centers = np.linspace(*np.quantile(values, [.005, .995]), 4)
        for _ in range(25):
            labels = np.argmin(abs(values[:, None] - centers), axis=1)
            if any(np.sum(labels == j) < max(12, len(values) * .01) for j in range(4)):
                break
            new = np.array([np.median(values[labels == j]) for j in range(4)])
            if np.max(abs(new - centers)) < .01:
                centers = new
                break
            centers = new
        else:
            continue
        labels = np.argmin(abs(values[:, None] - centers), axis=1)
        groups = [values[labels == j] for j in range(4)]
        try:
            centers, center, statistical = _center_error(groups)
        except ValueError:
            continue
        gaps = np.diff(centers)
        spacing = float(np.mean(gaps) / 2)
        if not (250 < spacing < 1300) or np.max(abs(gaps - 2 * spacing)) > .35 * spacing:
            continue
        residual = values - centers[labels]
        fit = float(np.sqrt(np.mean(np.minimum(residual ** 2, spacing ** 2))) / spacing)
        if fit > .4 or abs((centers[0] + centers[3] - centers[1] - centers[2]) / 2) > .25 * spacing:
            continue
        blocks = []
        for idx in np.array_split(np.arange(len(values)), 6):
            if all(np.sum(labels[idx] == j) >= 4 for j in range(4)):
                blocks.append(np.mean([np.median(values[idx][labels[idx] == j]) for j in range(4)]))
        if len(blocks) < 3:
            continue
        block_error = float(2 * np.std(blocks, ddof=1) / np.sqrt(len(blocks)))
        candidates.append((fit, center, max(statistical, block_error), centers, spacing, phase, len(values)))
    if not candidates:
        raise ValueError("No C4FM fit")
    fit, center, uncertainty, centers, spacing, phase, count = min(candidates, key=lambda c: c[0])
    if abs(center) > 4500:
        raise ValueError("Carrier outside +/-4.5 kHz")
    return Estimate(center, uncertainty, snr, {"waveform": "c4fm", "level_centers_hz": centers.tolist(),
        "inner_deviation_hz": spacing, "fit_rms_relative": fit, "symbol_phase": phase,
        "symbols": count, "uncertainty_kind": "approximate 95% statistical only"})


def _phase_line(z, rate):
    """Estimate a complex sinusoid then regress phases of independent block means."""
    nfft = 8 * 2 ** int(np.ceil(np.log2(len(z))))
    power = abs(np.fft.fft(z * np.hanning(len(z)), nfft)) ** 2
    k = int(np.argmax(power))
    delta = 0.
    if 0 < k < nfft - 1:
        a, b, c = np.log(power[k-1:k+2] + np.finfo(float).tiny)
        delta = .5 * (a - c) / (a - 2 * b + c)
    freq = (k + delta) * rate / nfft
    if freq >= rate / 2:
        freq -= rate
    t = np.arange(len(z)) / rate
    base = z * np.exp(-2j * np.pi * freq * t)
    parts = np.array_split(np.arange(len(z)), 10)
    means = np.array([np.mean(base[idx]) for idx in parts])
    times = np.array([np.mean(t[idx]) for idx in parts])
    phases = np.unwrap(np.angle(means))
    slope, intercept = np.polyfit(times, phases, 1)
    residual = phases - (slope * times + intercept)
    se = np.sqrt(np.sum(residual ** 2) / (len(times) - 2) / np.sum((times - times.mean()) ** 2))
    coherence = float(abs(np.mean(base)))
    return float(freq + slope / (2 * np.pi)), float(2 * se / (2 * np.pi)), coherence


def _rrc(sps=10, alpha=.2, span=10):
    t = np.arange(-span * sps / 2, span * sps / 2 + 1) / sps
    h = np.empty_like(t)
    for i, v in enumerate(t):
        if abs(v) < 1e-10:
            h[i] = 1 + alpha * (4 / np.pi - 1)
        elif abs(abs(v) - 1 / (4 * alpha)) < 1e-8:
            h[i] = alpha / np.sqrt(2) * ((1 + 2 / np.pi) * np.sin(np.pi / (4 * alpha)) + (1 - 2 / np.pi) * np.cos(np.pi / (4 * alpha)))
        else:
            h[i] = (np.sin(np.pi*v*(1-alpha)) + 4*alpha*v*np.cos(np.pi*v*(1+alpha))) / (np.pi*v*(1-(4*alpha*v)**2))
    return h / np.sqrt(np.sum(h*h))


def _p25_sync(x, rate, coarse, snr, hint=None):
    """Measure carrier phase against repeated known P25 frame synchronization.

    TIA-102.BAAA-B 7.3/Table 15 and 8.2/Table 20 define the 48-bit sync and
    four phase increments. This receive-only reference method avoids treating
    arbitrary control-channel data as balanced random symbols.
    """
    word = f"{0x5575F5FF77FF:048b}"
    dibits = np.array([int(word[i:i+2], 2) for i in range(0, 48, 2)])
    levels = np.array([1, 3, -1, -3])[dibits]
    template = np.exp(1j * np.pi / 4 * levels)
    cumulative = np.exp(-1j * np.pi / 4 * np.cumsum(levels))
    # Remove the coarse carrier before filtering. Otherwise an initial tuning
    # error changes the pulse-shape fit and biases the final phase estimate.
    base = x * np.exp(-2j * np.pi * coarse * np.arange(len(x)) / rate)
    rows = []
    for filtered in (False, True):
        if hint is not None and filtered != hint['matched_filter']:
            continue
        y = signal.fftconvolve(base, _rrc(), mode="valid") if filtered else base
        for phase in ([hint['symbol_phase']] if hint is not None else range(10)):
            symbols = y[phase::10]
            differential = symbols[1:] * np.conj(symbols[:-1])
            differential /= np.maximum(abs(differential), np.finfo(float).tiny)
            correlation = signal.correlate(differential, template, mode="valid", method="fft") / 24
            peaks, _ = signal.find_peaks(abs(correlation), height=.90, distance=100)
            errors, qualities, positions, bit_errors = [], [], [], []
            for at in peaks:
                known = (symbols[at+1:at+25] * cumulative)[2:22]
                angles = np.unwrap(np.angle(known))
                n = np.arange(len(angles))
                slope, intercept = np.polyfit(n, angles, 1)
                residual = float(np.sqrt(np.mean((angles - intercept - slope * n) ** 2)))
                error = coarse + slope * 4800 / (2 * np.pi)
                error += 4800 * round((coarse - error) / 4800)
                if abs(error - coarse) > 600 or abs(error) > 4500 or residual > .7:
                    continue
                # Hard decisions on detected sync words only, after removing CFO.
                # This is sync BER, not payload/FEC BER; missed syncs are excluded.
                measured = differential[at:at+24] * np.exp(-2j*np.pi*(error-coarse)/4800)
                distances = np.angle(measured[:, None] * np.exp(-1j*np.pi/4*np.array([1, 3, -1, -3])))
                decoded = np.argmin(abs(distances), axis=1)
                bit_errors.append(int(np.array([0, 1, 1, 2])[decoded ^ dibits].sum()))
                errors.append(error)
                qualities.append(abs(correlation[at]))
                positions.append(at)
            if len(errors) < 5:
                continue
            errors = np.asarray(errors)
            median = np.median(errors)
            mad = np.median(abs(errors - median))
            keep = abs(errors - median) <= max(3 * 1.4826 * mad, 30)
            errors, qualities, positions = errors[keep], np.asarray(qualities)[keep], np.asarray(positions)[keep]
            bit_errors = np.asarray(bit_errors)[keep]
            if len(errors) < 5:
                continue
            # Repeated known syncs need a consistent symbol clock; random
            # isolated correlation peaks cannot authorize a frequency result.
            gaps = np.diff(positions)
            values, counts = np.unique(gaps, return_counts=True)
            period = values[np.argmax(counts)]
            regular = abs(gaps - period * np.round(gaps / period)) <= 1
            if np.mean(regular) < .6:
                continue
            spread = float(np.diff(np.quantile(errors, [.1, .9]))[0] / 2)
            sem = float(2 * np.std(errors) / np.sqrt(len(errors)))
            rows.append({"filtered": filtered, "phase": phase, "count": len(errors),
                         "sync_bit_errors": int(bit_errors.sum()), "sync_bits": 48 * len(errors),
                         "quality": float(np.mean(qualities)), "offset": float(np.median(errors)),
                         "repeat_spread_hz": spread, "statistical_hz": sem,
                         "sync_interval_symbols": int(period), "regular_fraction": float(np.mean(regular))})
    if not rows:
        raise ValueError("No P25 sync")
    rows.sort(key=lambda r: r["quality"] * np.sqrt(r["count"]), reverse=True)
    best = rows[0]
    near = [r for r in rows if r["quality"] >= best["quality"] - .02 and r["count"] >= .8 * best["count"]]
    model_spread = max(r["offset"] for r in near) - min(r["offset"] for r in near)
    uncertainty = max(best["statistical_hz"], best["repeat_spread_hz"], model_spread / 2)
    return Estimate(best["offset"], uncertainty, snr, {"waveform": "p25-sync",
        "sync_bit_errors": best["sync_bit_errors"], "sync_bits": best["sync_bits"],
        "sync_matches": best["count"], "sync_correlation": best["quality"],
        "symbol_phase": best["phase"], "matched_filter": best["filtered"],
        "sync_interval_symbols": best["sync_interval_symbols"],
        "regular_sync_fraction": best["regular_fraction"],
        "repeat_spread_hz": best["repeat_spread_hz"], "timing_model_spread_hz": model_spread,
        "uncertainty_kind": "observed sync repeat/timing spread; excludes absolute reference bias"})


def _cqpsk(x, rate, coarse, snr):
    # Symbol fourth powers cannot distinguish offsets separated by 1200 Hz.
    # Search those branches with the pulse-shape matched filter as well; coarse
    # spectral centering alone is biased by unequal symbols and multipath.
    t = np.arange(len(x)) / rate
    candidates = []
    for branch in range(-3, 4):
        base = coarse + branch * 1200
        matched = signal.fftconvolve(x * np.exp(-2j*np.pi*base*t), _rrc(), mode="valid")
        for phase in range(10):
            symbols = matched[phase::10]
            amplitude = abs(symbols)
            normalized = symbols / np.maximum(amplitude, np.finfo(float).tiny)
            fourth = normalized ** 4 * np.where(np.arange(len(symbols)) % 2, -1, 1)
            fine4, error4, coherence = _phase_line(fourth, 4800)
            fine = fine4 / 4
            center = base + fine
            if abs(center) > 4500:
                continue
            rotated = symbols * np.exp(-2j*np.pi*fine*np.arange(len(symbols))/4800)
            angles = np.angle(rotated[1:] * np.conj(rotated[:-1]))
            levels = np.array([-3, -1, 1, 3]) * np.pi / 4
            distances = np.angle(np.exp(1j * (angles[:, None] - levels)))
            labels = np.argmin(abs(distances), axis=1)
            phase_rms = float(np.sqrt(np.mean(np.min(distances**2, axis=1))))
            if coherence < .25 or phase_rms > .45 or any(np.mean(labels == j) < .015 for j in range(4)):
                continue
            score = coherence / max(phase_rms, .001)
            candidates.append((score, center, error4 / 4, coherence, phase, phase_rms, branch))
    if not candidates:
        raise ValueError("No CQPSK fit")
    candidates.sort(reverse=True)
    best = candidates[0]
    alternatives = [c for c in candidates if abs(c[1] - best[1]) > 100]
    margin = best[0] / alternatives[0][0] if alternatives else None
    if margin is not None and margin < 1.35:
        raise ValueError("CQPSK ambiguous")
    _, center, error, coherence, phase, phase_rms, branch = best
    return Estimate(float(center), float(error), snr, {"waveform": "cqpsk",
        "coarse_spectral_center_hz": coarse, "fourth_power_coherence": coherence,
        "phase_rms_radians": phase_rms, "symbol_phase": phase,
        "ambiguity_spacing_hz": 1200, "ambiguity_resolution": "pulse-shape branch comparison",
        "branch_score_ratio": margin, "selected_branch": branch,
        "uncertainty_kind": "approximate 95% statistical only; excludes pulse-model and LSM multipath bias"})


def _cw(x, rate, f, p, snr):
    allowed = abs(f) < 4500
    peak = f[allowed][np.argmax(p[allowed])]
    concentration = np.sum(p[abs(f - peak) < 100]) / np.sum(p[abs(f) < 8500])
    if concentration < .65:
        raise ValueError("No CW carrier")
    narrow = signal.fftconvolve(x * np.exp(-2j*np.pi*peak*np.arange(len(x))/rate),
                                signal.firwin(257, 150, fs=rate), mode="valid")
    unit = narrow / np.maximum(abs(narrow), np.finfo(float).tiny)
    correction, error, coherence = _phase_line(unit, rate)
    return Estimate(float(peak + correction), error, snr, {"waveform": "cw",
        "coherence": coherence, "spectral_concentration": float(concentration),
        "uncertainty_kind": "approximate 95% statistical only"})


def estimate(iq, sample_rate, target_offset_hz, waveform="c4fm", hint=None):
    """Measure signal center relative to the requested target, in receiver Hz.

    CQPSK is qualified on synthetic RRC-DQPSK, not field-qualified LSM captures.
    Auto compares estimates; it does not identify modulation. No output is an
    FNE command or a measurement of modem RX correction.
    """
    x, rate = _channel(iq, float(sample_rate), float(target_offset_hz))
    if waveform == "auto":
        x = _active(x, rate)
    f, p, coarse, snr = _spectrum(x, rate, require_signal=False)
    if hint is not None:
        # A fast remeasurement uses fresh IQ and the same acceptance gates.
        # Invalid tracking falls back to full acquisition; no value is reused.
        try:
            if hint.get('waveform') == 'p25-sync':
                return _p25_sync(x, rate, coarse, snr, hint)
            if hint.get('estimator', hint.get('waveform')) == 'cw' and snr >= 4:
                return _cw(x, rate, f, p, snr)
        except ValueError:
            pass
    if waveform in ("p25", "auto"):
        try:
            return _p25_sync(x, rate, coarse, snr)
        except ValueError:
            if waveform == "p25":
                raise
    if snr < 4:
        raise ValueError("Weak signal")
    methods = {"c4fm": lambda: _c4fm(x, rate, snr),
               "cqpsk": lambda: _cqpsk(x, rate, coarse, snr),
               "cw": lambda: _cw(x, rate, f, p, snr)}
    if waveform == "lsm":
        waveform = "cqpsk"
    if waveform in methods:
        return methods[waveform]()
    if waveform != "auto":
        raise ValueError("waveform must be auto, cw, c4fm or cqpsk")
    valid = []
    for method in methods.values():
        try:
            valid.append(method())
        except ValueError:
            pass
    if not valid:
        raise ValueError("No carrier estimate")
    spread = max(e.offset_hz for e in valid) - min(e.offset_hz for e in valid)
    if spread > max(50, sum(e.uncertainty_hz for e in valid)):
        raise ValueError("Estimates disagree")
    best = min(valid, key=lambda e: e.uncertainty_hz)
    details = dict(best.details, waveform="auto", estimator=best.details["waveform"],
                   waveform_classification="not inferred", estimator_disagreement_hz=spread,
                   accepted_estimates={e.details["waveform"]: e.offset_hz for e in valid})
    return Estimate(best.offset_hz, max(best.uncertainty_hz, spread / 2), snr, details)
