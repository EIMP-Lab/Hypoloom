"""Bounded display and notification history. The scheduler never reads these files."""
from __future__ import annotations

import json
import os
from collections import defaultdict
from pathlib import Path

from .subscription_quota import GROUPS, number, validated


def _file(root, run):
    from .observer_trends import _safe_directory
    return _safe_directory(Path(root), "diagnostics", "quotas", run + ".jsonl")


def record(root, run, sample):
    try:
        path = _file(root, run)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # A partial tail cannot absorb the next reading. These are observations
        # only. Pause ownership stays in the existing control journal.
        row = {k: sample[k] for k in ("at", "provider", "groups", "windows")}
        data = ("\n" + json.dumps(row, allow_nan=False, separators=(",", ":")) + "\n").encode()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, data)
        finally:
            os.close(fd)
    except (OSError, ValueError):
        return False
    return True


def samples(root, run):
    try:
        with _file(root, run).open("rb") as f:
            size = f.seek(0, 2)
            f.seek(max(0, size - 2_097_152))
            lines = f.read(2_097_152).splitlines()
    except (OSError, ValueError):
        return
    for line in lines:
        if not line:
            continue
        try:
            sample = json.loads(line)
            provider, at = sample["provider"], sample["at"]
            if provider not in GROUPS or not number(at, 32503680000):
                continue
            groups = [g for g in GROUPS[provider] if g in sample["groups"]]
            yield {"at": at, "provider": provider, "groups": groups,
                   "windows": validated(provider, sample["windows"])}
        except (TypeError, KeyError, ValueError, RecursionError, OverflowError):
            continue


def history(root, run):
    series = defaultdict(list)
    for sample in samples(root, run):
        for w in sample["windows"]:
            series[sample["provider"], w["group"], w["minutes"]].append(
                [sample["at"], round(w["remaining"], 3)])
    return [{"provider": p, "group": g, "minutes": m, "points": points[-180:]}
            for (p, g, m), points in series.items()]


def events(root, run):
    """Threshold crossings only, independent of observer count and delivery retries."""
    from .observation_api import _event

    last = {}
    for sample in samples(root, run):
        at, provider = sample["at"], sample["provider"]
        for w in sample["windows"]:
            if w["group"] not in sample["groups"]:
                continue
            key = (provider, w["group"], w["minutes"])
            p = w["remaining"]
            previous = last.get(key)
            last[key] = p
            kind = None
            if previous == 0 and p > 0:
                kind = "subscription_recovered"
            elif 0 < p <= 10 and (previous is None or previous > 10):
                kind = "subscription_low"
            if kind:
                yield _event("quota", "-".join(map(str, key)), int(at * 1000), kind, at, run,
                             provider=provider, **w)


def display_percent(value):
    if value == 0:
        return "0%"
    if value < .01:
        return "<0.01%"
    return f"{value:.2f}".rstrip("0").rstrip(".") + "%"


def label(minutes, zh=False):
    if minutes == 10080:
        return "每周" if zh else "Week"
    if minutes == 300:
        return "5 小时" if zh else "5h"
    return str(minutes) + (" 分钟" if zh else "min")
