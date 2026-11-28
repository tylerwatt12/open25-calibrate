"""One explicit frequency-axis convention, independent of SDR driver PPM signs."""
from __future__ import annotations

from dataclasses import dataclass
import math
from statistics import median

TX_LIMIT_HZ = 100.0


def scale(ppm: float) -> float:
    value = 1.0 + ppm * 1e-6
    if not math.isfinite(value) or value <= 0:
        raise ValueError("PPM must give a finite positive frequency scale")
    return value


def reference_ppm(known_hz: float, raw_hz: float) -> float:
    if not math.isfinite(known_hz) or not math.isfinite(raw_hz) or min(known_hz, raw_hz) <= 0:
        raise ValueError("Reference frequencies must be finite and positive")
    return (known_hz / raw_hz - 1.0) * 1e6


@dataclass(frozen=True)
class Target:
    name: str
    hz: float

    @classmethod
    def from_entry(cls, entry: str, value: str | None = None) -> Target:
        """Read one bare MHz frequency. Signals have no user-assigned names."""
        if value is not None:
            raise ValueError("Frequencies are bare MHz values, one per line")
        hz = float(entry) * 1e6
        if not math.isfinite(hz) or not 24e6 <= hz <= 1750e6:
            raise ValueError("Target frequency must be 24–1750 MHz")
        return cls(f"{hz/1e6:.7f}".rstrip("0").rstrip("."), hz)


def tx_recommendation(raw_hz: float, nominal_hz: float, ppm: float,
                      current_offset_hz: float | None = None) -> dict:
    measured = raw_hz * scale(ppm)
    error = measured - nominal_hz
    # A programmed-Hz change is also scaled by the transmitter's oscillator.
    # Near calibration, delta=-error is the meaningful precision of this setup.
    delta = -error
    return {"measured_hz": measured, "error_hz": error,
            "adjust_hz": delta,
            "direction": "lower" if error > 0 else "raise" if error < 0 else "hold",
            "suggested_offset_hz": None if current_offset_hz is None else current_offset_hz + delta}


def offset_summary(raw_hz: float | None, average_raw_hz: float | None,
                   nominal_hz: float, ppm: float, reference: bool = False) -> dict:
    """Reference values raise the SDR axis; TX values show corrected carrier error."""
    result = {}
    for label, raw in (("current", raw_hz), ("average", average_raw_hz)):
        value_ppm = offset_hz = None
        if raw is not None:
            if reference:
                value_ppm = reference_ppm(nominal_hz, raw)
                offset_hz = nominal_hz - raw
            else:
                offset_hz = raw * scale(ppm) - nominal_hz
                value_ppm = offset_hz / nominal_hz * 1e6
        result[f"{label}_ppm"] = value_ppm
        result[f"{label}_offset_hz"] = offset_hz
    return result


def combine_references(rows: list[dict]) -> dict:
    """One median/MAD pass, then an equally weighted mean of kept controls."""
    for row in rows:
        row["used_for_correction"] = False
    usable = [r for r in rows if r.get("accepted")]
    if not usable:
        raise ValueError("No usable references")
    values = [reference_ppm(r["known_hz"], r["raw_hz"]) for r in usable]
    # Repeated visits to one frequency do not give it more control of the mean.
    by_frequency: dict[float, list[float]] = {}
    for row, value in zip(usable, values):
        by_frequency.setdefault(row["known_hz"], []).append(value)
    references = [{"frequency_hz": frequency, "ppm": median(v)}
                  for frequency, v in by_frequency.items()]
    center = median(r["ppm"] for r in references)
    mad = median(abs(r["ppm"] - center) for r in references)
    for r in references:
        r["used_for_correction"] = abs(r["ppm"] - center) <= 3 * mad
        r["status"] = "used" if r["used_for_correction"] else "outlier"
    kept = [r["ppm"] for r in references if r["used_for_correction"]]
    correction = math.fsum(kept) / len(kept)
    used_frequencies = {r["frequency_hz"] for r in references if r["used_for_correction"]}
    for row in usable:
        row["reference_ppm"] = reference_ppm(row["known_hz"], row["raw_hz"])
        row["residual_hz"] = row["raw_hz"] * scale(correction) - row["known_hz"]
        row["used_for_correction"] = row["known_hz"] in used_frequencies
    return {"ppm": correction, "reference_count": len(references),
            "used_reference_count": len(kept), "references": references,
            "reference_spread_ppm": max(r["ppm"] for r in references) - min(r["ppm"] for r in references),
            "median_ppm": center, "mad_ppm": mad,
            "outlier_rule": "one pass: absolute distance from median <= 3 * MAD",
            "reference_convention": "corrected_hz = raw_axis_hz * (1 + ppm / 1000000)",
            "absolute_accuracy_verified": False,
            "note": "Tower agreement measures consistency; common tower bias is not independently measured."}
