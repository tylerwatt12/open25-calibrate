"""Readiness from recent correction repeatability, not absolute RF accuracy."""
from __future__ import annotations

import math

REPEATABILITY_LIMIT_HZ = 25.0


def assess(estimates: list[dict], target_hz: float, now_seconds: float,
           usable_references: int) -> dict:
    """Compare completed sweep estimates over 90 seconds at the modem frequency."""
    if not math.isfinite(target_hz) or target_hz <= 0 or not math.isfinite(now_seconds):
        raise ValueError("Readiness needs a positive target frequency and finite elapsed time")
    # The caller owns the bounded history. One timestamp represents one sweep.
    completed = {float(row["elapsed_seconds"]): row.get("ppm") for row in estimates
                 if 0 <= float(row["elapsed_seconds"]) <= now_seconds}
    latest = max(completed, default=now_seconds)
    recent = {t: ppm for t, ppm in completed.items() if t >= latest - 90}
    valid = {t: float(ppm) for t, ppm in recent.items()
             if ppm is not None and math.isfinite(ppm)}
    repeatability = ((max(valid.values()) - min(valid.values())) * target_hz / 1e6
                     if valid else None)
    ready = bool(usable_references >= 2 and len(valid) >= 3 and
                 len(valid) == len(recent) and max(valid) - min(valid) >= 45 and
                 now_seconds - latest <= 45 and
                 repeatability <= REPEATABILITY_LIMIT_HZ)
    return {"ready": ready, "status": "ready" if ready else "settling",
            "repeatability_hz": repeatability, "limit_hz": REPEATABILITY_LIMIT_HZ}
