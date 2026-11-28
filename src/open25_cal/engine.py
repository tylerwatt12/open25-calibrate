"""Continuous measurements; no UI, persistence or FNE commands."""
from __future__ import annotations
from datetime import datetime, timezone
import math
import time
import numpy as np
from .model import TX_LIMIT_HZ, Target, combine_references, offset_summary, scale, tx_recommendation
from .stability import assess

def utc():
    return datetime.now(timezone.utc).isoformat()

def samples(device, seconds: float, stop=None) -> np.ndarray:
    count = math.ceil(seconds * device.sample_rate)
    pieces = []
    total = 0
    while total < count:
        if stop is not None and stop.is_set():
            raise InterruptedError
        block = device.read()
        pieces.append(block)
        total += len(block)
    # Do not discard a suffix from the last callback: every read consists of a
    # contiguous acquisition window, and the next read starts at the next block.
    return np.concatenate(pieces)


def measurement(iq, rate: float, center: float, target: Target, ppm: float,
                estimator: str = "auto", current_offset_hz: float | None = None,
                reference: bool = False) -> dict:
    from .dsp import estimate
    raw_target = target.hz / scale(ppm)
    try:
        e = estimate(iq, rate, raw_target - center, estimator)
        raw = raw_target + e.offset_hz
        row = {"at": utc(), "name": target.name, "known_hz": target.hz,
               "accepted": True, "raw_hz": raw,
               "uncertainty_hz": e.uncertainty_hz * scale(ppm),
               "snr_db": e.snr_db, "details": e.details,
               "measured_hz": raw * scale(ppm),
               "error_hz": raw * scale(ppm) - target.hz}
        if not reference:
            row.update(tx_recommendation(raw, target.hz, ppm, current_offset_hz))
        return row
    except ValueError as error:
        return {"at": utc(), "name": target.name, "known_hz": target.hz,
                "accepted": False, "error": str(error)}


def capture_groups(targets, rate, ppm):
    """Group nearby signals inside the same conservative receive bandwidth."""
    half_width=min(.4*rate,rate/2-11001)
    if half_width<=0:raise ValueError('Sample rate is too low for a measurement')
    span=min(.6*rate,2*half_width)
    groups=[]
    for target in sorted(targets,key=lambda t:t.hz):
        if not groups or (target.hz-groups[-1][0].hz)/scale(ppm)>=span:
            groups.append([])
        groups[-1].append(target)
    return groups


def capture_center(group, rate, ppm):
    """Keep every channel in band and move tuner DC away where possible."""
    raw=[target.hz/scale(ppm) for target in group]
    midpoint=(min(raw)+max(raw))/2
    offset=min(100000,.1*rate)
    centers={max(24000000,min(1750000000,round(midpoint+shift)))
             for shift in (offset,-offset,0,2*offset,-2*offset)}
    half_width=min(.4*rate,rate/2-11001)
    centers=[center for center in sorted(centers)
             if all(abs(f-center)<half_width for f in raw)]
    if not centers:raise ValueError('Signals do not fit inside the receiver capture')
    return max(centers,key=lambda center:min(abs(f-center) for f in raw))



def run(config, dev, stop, notify, history=None):
    refs, carriers = config.references, config.carriers
    ppm, correction = config.ppm, None
    reference_rows = {t.hz: {"known_hz": t.hz, "accepted": False, "error": "WAITING"} for t in refs}
    tx_rows = {t.hz: {"known_hz": t.hz, "accepted": False} for t in carriers}
    recent = {(reference, t.hz): [] for reference, targets in [(True, refs), (False, carriers)] for t in targets}
    estimates = []
    usable = 0
    target_hz = max(t.hz for t in carriers)
    began = time.monotonic()
    listening = "Starting"
    sampling = []
    report = {"kind": "calibration", "started_at": utc(), "receiver": dev.serial,
              "FNE_connection": False, "tx_limit_hz": TX_LIMIT_HZ}
    def publish():
        elapsed = time.monotonic() - began
        stability = assess(estimates, target_hz, elapsed, usable)
        for reference, rows in [(True, reference_rows), (False, tx_rows)]:
            for frequency, row in rows.items():
                values = recent[reference, frequency]
                values[:] = [(t, raw, errors, bits) for t, raw, errors, bits in values if t >= elapsed - 90]
                average = math.fsum(raw for _, raw, _, _ in values) / len(values) if values else None
                bits = sum(bits for _, _, _, bits in values)
                row['average_sync_ber'] = sum(errors for _, _, errors, _ in values) / bits if bits else None
                row.update(offset_summary(row.get("raw_hz"), average, frequency, ppm, reference))
                if not reference and "raw_hz" in row:
                    row.update(tx_recommendation(row["raw_hz"], frequency, ppm))
        report.update(ppm=ppm, correction=correction, stability=stability,
                      elapsed_seconds=elapsed, listening=listening, sampling_frequency_hz=list(sampling),
                      references=list(reference_rows.values()), transmitters=list(tx_rows.values()))
        notify(report)

    def capture(center, seconds):
        dev.tune(center)
        with dev.capture():
            samples(dev, .25, stop)
            iq = samples(dev, seconds, stop)
            captured = time.monotonic() - began
        return iq, captured

    def running():
        return not stop.is_set()

    publish()
    try:
        with dev:
            report["sample_rate"] = dev.sample_rate
            while running():
                reference_groups=capture_groups(refs,dev.sample_rate,ppm)
                for index, group in enumerate(reference_groups):
                    if not running():
                        break
                    sampling = [target.hz for target in group]
                    listening = 'References'
                    publish()
                    center = capture_center(group,dev.sample_rate,ppm)
                    iq, captured = capture(center, 1.0)
                    for target in group:
                        row = measurement(iq, dev.sample_rate, center, target, ppm,
                                          estimator="p25", reference=True)
                        row["elapsed_seconds"] = captured
                        previous=reference_rows[target.hz]
                        row['used_for_correction']=previous.get('used_for_correction') if previous.get('accepted') else None
                        reference_rows[target.hz] = row
                        if history is not None:
                            history.add('references',target.hz,began+captured,row['error_hz'] if row['accepted'] else None)
                        if row["accepted"]:
                            recent[True, target.hz].append((captured, row["raw_hz"], row["details"].get("sync_bit_errors", 0), row["details"].get("sync_bits", 0)))
                    if index == len(reference_groups) - 1:
                        rows = list(reference_rows.values())
                        candidate = combine_references(rows) if any(r["accepted"] for r in rows) else None
                        usable = candidate["used_reference_count"] if candidate else 0
                        if candidate:
                            correction, ppm = candidate, candidate["ppm"]
                        now = time.monotonic() - began
                        estimates.append({"elapsed_seconds": now, "ppm": candidate["ppm"] if candidate else None})
                        estimates[:] = [p for p in estimates if p["elapsed_seconds"] >= now - 90]
                    publish()
                    for group in capture_groups(carriers,dev.sample_rate,ppm):
                        if not running():
                            break
                        sampling = [target.hz for target in group]
                        listening = "TX"
                        publish()
                        center = capture_center(group,dev.sample_rate,ppm)
                        iq, captured = capture(center, .5)
                        for target in group:
                            row = measurement(iq, dev.sample_rate, center, target, ppm)
                            if history is not None:
                                history.add('transmitters',target.hz,began+captured,row['error_hz'] if row['accepted'] else None)
                            if row["accepted"]:
                                row["elapsed_seconds"] = captured
                                tx_rows[target.hz] = row
                                recent[False, target.hz].append((captured, row["raw_hz"], row["details"].get("sync_bit_errors", 0), row["details"].get("sync_bits", 0)))
                            else:
                                tx_rows[target.hz]["accepted"] = False
                        publish()
    except InterruptedError:
        pass
    except Exception as error:
        report["error"] = str(error)
        usable = 0
    finally:
        for group,rows in [('references',reference_rows),('transmitters',tx_rows)]:
            for row in rows.values():
                row['accepted']=False
                if history is not None:history.add(group,row['known_hz'],time.monotonic(),None)
        sampling = []
        listening = "Stopped"
        report["finished_at"] = utc()
        publish()
    return report
