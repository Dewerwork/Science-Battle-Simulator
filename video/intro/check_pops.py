"""Biggest single-frame jump of any joint inside a shot, in radians."""
import motion as m
from build_greybox import RANGES

v = lambda q: q if isinstance(q, tuple) else (0, q, 0)
worst = {}
for side, n in (("bro", 5), ("gru", 10)):
    for i in range(n):
        for shot, (a, b) in RANGES.items():
            prev = None
            for f in range(a, b + 1):
                p = m.pose(side, i, f)[1]
                for k in prev or ():
                    d = max(abs(m.wrap(x - y)) for x, y in zip(v(p[k]), v(prev[k])))
                    key = side, shot, k.rstrip("LR")
                    worst[key] = max(worst.get(key, (0,)), (round(d, 2), i, f))
                prev = p
for k, x in sorted(worst.items(), key=lambda t: -t[1][0])[:10]:
    print(*k, "%.2f rad, figure %d, frame %d" % x)
