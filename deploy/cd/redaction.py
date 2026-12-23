"""Allow only closed enums, identifiers and integer counters in drill output."""
import re
from .records import require, utc


def summary(run, case, status, metrics=None):
    require(re.fullmatch("[a-f0-9]{32}", run) and re.fullmatch("T0[1-8]", case))
    require(status in ("PASS", "FAIL", "UNAVAILABLE"))
    counters = {} if metrics is None else metrics
    require(type(counters) is dict and counters.keys() <= {"count", "builds", "blocked", "seconds"})
    require(all(type(v) is int and 0 <= v <= 10**8 for v in counters.values()))
    return dict(run=run, case=case, status=status, metrics=counters, time=utc())
