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
                reference: bool = False, tracking=None) -> dict:
    from .dsp import estimate
    raw_target = target.hz / scale(ppm)
    try:
        e = estimate(iq, rate, raw_target - center, estimator, hint=tracking) if tracking else estimate(iq, rate, raw_target - center, estimator)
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



def run(config, dev, stop, notify, history=None, control=None, detail=None):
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
    held = None
    report = {"kind": "calibration", "started_at": utc(), "receiver": dev.serial,
              "FNE_connection": False, "tx_limit_hz": TX_LIMIT_HZ}
    def publish():
        elapsed = time.monotonic() - began
        stability = assess(estimates, target_hz, elapsed, usable)
        if held is not None and held['correction_status'] != 'Live references':
            stability['ready'] = False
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
                      hold=held,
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

    def hold_if_requested(default_center):
        nonlocal held, ppm, correction, usable, sampling, listening
        if control is None or not control.get()[0] or not running():
            return
        from .stream import Bank
        requested, anchor, revision = control.state()
        if not requested:return
        targets = refs + carriers
        center = default_center
        if anchor is not None:
            group = next((group for group in capture_groups(targets, dev.sample_rate, ppm)
                          if any(t.hz == anchor for t in group)), None)
            if group is None:
                control.finish(revision)
                return
            center = capture_center(group, dev.sample_rate, ppm)
        half = min(.4 * dev.sample_rate, dev.sample_rate / 2 - 11001)
        entries = [(group, target) for group, rows in [('references', refs), ('transmitters', carriers)]
                   for target in rows if abs(target.hz / scale(ppm) - center) < half]
        if not entries:
            control.finish(revision)
            return
        offsets = {(group, target.hz): target.hz / scale(ppm) - center for group, target in entries}
        status = 'Correction held' if correction else 'Uncalibrated · Start PPM'
        held = {'center_hz': center, 'sample_rate': dev.sample_rate, 'correction_status': status}
        if detail is not None:
            detail.begin(center, dev.sample_rate, offsets, status)
        # Out-of-band rows cannot remain eligible for live correction or show
        # an old green TX cue while this band is held.
        for group, rows in [('references', reference_rows), ('transmitters', tx_rows)]:
            for hz, row in rows.items():
                row['accepted'] = False
                if group == 'references': row['used_for_correction'] = False
                if history is not None: history.add(group, hz, time.monotonic(), None)
        estimates.clear(); usable = 0
        sampling = [t.hz for _, t in entries]
        listening = 'Hi-res hold'
        publish()
        previous = 0
        last_statistics_position = -48000
        frames = []
        tracking = {}
        probes = {}
        try:
            dev.tune(center)
            with dev.capture():
                samples(dev, .25, stop)
                with Bank(dev, offsets) as bank:
                    while running() and control.state() == (True, anchor, revision):
                        snapshot = bank.latest(previous, stop)
                        if snapshot is None: break
                        previous, stamp, channels, position = snapshot
                        captured = stamp - began
                        count_statistics = position - last_statistics_position >= 48000
                        for group, target in entries:
                            key = group, target.hz
                            hint = None
                            prior = tracking.get(key)
                            if prior and not count_statistics:
                                hint = dict(prior[1])
                                if 'symbol_phase' in hint:
                                    hint['symbol_phase'] = (hint['symbol_phase'] - (position - prior[0])) % 10
                            if not prior and stamp - probes.get(key, -math.inf) < .5:
                                if history is not None: history.add(group, target.hz, stamp, None)
                                if detail is not None: detail.add(key, stamp, None)
                                continue
                            row = measurement(channels[key], 48000, center + offsets[key], target, ppm,
                                              estimator='p25' if group == 'references' else 'auto',
                                              reference=group == 'references', tracking=hint)
                            probes[key] = stamp
                            if row['accepted']: tracking[key] = (position, row['details'])
                            else: tracking.pop(key, None)
                            row['elapsed_seconds'] = captured
                            rows = reference_rows if group == 'references' else tx_rows
                            old = rows[target.hz]
                            if group == 'references':
                                row['used_for_correction'] = old.get('used_for_correction', False)
                            # Preserve the last value and age on a failed measurement.
                            if row['accepted']: rows[target.hz] = row
                            else:
                                old['accepted'] = False
                                if group == 'references': old['used_for_correction'] = False
                            value = row.get('error_hz') if row['accepted'] else None
                            if history is not None: history.add(group, target.hz, stamp, value)
                            if detail is not None: detail.add(key, stamp, value)
                            if count_statistics and row['accepted']:
                                recent[group == 'references', target.hz].append((captured, row['raw_hz'],
                                    row['details'].get('sync_bit_errors', 0), row['details'].get('sync_bits', 0)))
                        if count_statistics:
                            live = [reference_rows[t.hz] for group, t in entries if group == 'references']
                            candidate = combine_references(live) if any(r['accepted'] for r in live) else None
                            usable = candidate['used_reference_count'] if candidate else 0
                            if usable >= 2:
                                correction, ppm = candidate, candidate['ppm']
                                held['correction_status'] = 'Live references'
                                estimates.append({'elapsed_seconds': captured, 'ppm': ppm})
                            else:
                                held['correction_status'] = 'Correction held' if correction else 'Uncalibrated · Start PPM'
                                estimates.append({'elapsed_seconds': captured, 'ppm': None})
                                for row in live: row['used_for_correction'] = False
                            estimates[:] = [p for p in estimates if p['elapsed_seconds'] >= captured - 90]
                            last_statistics_position = position
                        frames.append(stamp); frames[:] = frames[-30:]
                        rate = (len(frames) - 1) / (frames[-1] - frames[0]) if len(frames) > 1 else 0.0
                        if detail is not None:
                            detail.update(correction_status=held['correction_status'], updates_per_second=rate)
                        publish()
                        # Acquisition has its own reader; wait here to limit UI/
                        # estimation cadence without ever throttling the SDR.
                        stop.wait(max(0.0, .1 - (time.monotonic() - stamp)))
        finally:
            if detail is not None:
                detail.update(active=False)
                for group, target in entries: detail.add((group, target.hz), time.monotonic(), None)
            for group, rows in [('references', reference_rows), ('transmitters', tx_rows)]:
                for hz, row in rows.items():
                    row['accepted'] = False
                    if group == 'references': row['used_for_correction'] = False
                    if history is not None: history.add(group, hz, time.monotonic(), None)
            control.finish(revision); held = None
            estimates.clear(); usable = 0; sampling = []
            listening = 'Resuming scan' if running() else 'Stopped'
            publish()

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
                    hold_if_requested(center)
                    for group in capture_groups(carriers,dev.sample_rate,ppm):
                        if not running():
                            break
                        sampling = [target.hz for target in group]
                        listening = "TX"
                        publish()
                        hold_if_requested(center)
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
        if control is not None: control.release()
        for group,rows in [('references',reference_rows),('transmitters',tx_rows)]:
            for row in rows.values():
                row['accepted']=False
                if history is not None:history.add(group,row['known_hz'],time.monotonic(),None)
        sampling = []
        listening = "Stopped"
        report["finished_at"] = utc()
        publish()
    return report
