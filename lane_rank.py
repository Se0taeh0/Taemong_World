"""Rank eligible fallback lanes only. Never override a requested primary."""
from collections import OrderedDict
from threading import Lock
import time

_recent = OrderedDict()
_lock = Lock()


def observe(room, lane, seconds, limited=False):
    key = room, lane
    with _lock:
        _, mean, count = _recent.pop(key, (0, 0, 0))
        now = time.monotonic()
        if not limited:
            mean = .75 * mean + .25 * seconds if count else seconds
            count += 1
        _recent[key] = now + 60 if limited else 0, mean, count
        if len(_recent) > 1024:
            _recent.popitem(last=False)


def select(room, candidates, utilization):
    if not candidates:
        return None
    now = time.monotonic()
    with _lock:
        stats = {lane: _recent.get((room, lane), (0, 0, 0)) for lane in candidates}
    # Compare response times only when every alternative has enough samples.
    measured = all(n >= 3 for _, _, n in stats.values())

    def score(lane):
        until, mean, _ = stats[lane]
        ratio = utilization.get(lane, 0)
        return until > now, ratio >= 1, ratio >= .9, mean if measured else 0

    return min(candidates, key=score)
