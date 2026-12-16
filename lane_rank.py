"""Rank eligible fallback lanes only. Never override a requested primary."""
from collections import OrderedDict
from threading import Lock
import time

_recent = OrderedDict()
_lock = Lock()


def observe(room, lane, seconds, limited=False, cooldown=60):
    key = room, lane
    with _lock:
        _, mean, count = _recent.pop(key, (0, 0, 0))
        now = time.monotonic()
        if not limited:
            mean = .75 * mean + .25 * seconds if count else seconds
            count += 1
        _recent[key] = now + max(0, cooldown) if limited else 0, mean, count
        if len(_recent) > 1024:
            _recent.popitem(last=False)


def select(room, candidates, utilization):
    if not candidates:
        return None
    now = time.monotonic()
    with _lock:
        stats = {lane: _recent.get((room, lane), (0, 0, 0)) for lane in candidates}

    def score(lane):
        until, mean, count = stats[lane]
        ratio = utilization.get(lane) if utilization else None
        return (
            until > now,
            ratio is not None and ratio >= 1,
            ratio is not None and ratio >= .9,
            ratio is None,
            mean if count >= 3 else 0,
        )

    return min(candidates, key=score)
