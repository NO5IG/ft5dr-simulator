#!/usr/bin/env python3
"""MAIN and SUB firmware running together on one virtual clock.

    cosim.py [SECONDS] [--screenshot out.png] [--fresh]

MAIN SCI6 <-> SUB SCI0, 500 000 baud.  First cut: no RF, no audio.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "main"))
sys.path.insert(0, os.path.join(ROOT, "sub"))
from ft5dmain.machine import Machine as Main          # noqa: E402
from ft5dsub.machine import Machine as Sub            # noqa: E402

SLICE = 50e-6          # seconds of virtual time each CPU runs before the other catches up


class Radio:
    def __init__(self, nvram=os.path.join(ROOT, "main", "nvram.bin"), log=False):
        self.main = Main(nvram=nvram)
        self.sub = Sub()
        self.now = 0.0
        self.log = [] if log else None           # (time, 'M>S' | 'S>M', byte)
        self.main.sci[6].on_tx = self._m2s
        self.sub.sci[0].on_tx = self._s2m

    def _m2s(self, b):
        if self.log is not None:
            self.log.append((self.now, "M>S", b))
        self.sub.sci[0].rx(b)

    def _s2m(self, b):
        if self.log is not None:
            self.log.append((self.now, "S>M", b))
        self.main.sci[6].feed(b)

    def step(self, seconds):
        end = self.now + seconds
        main, sub = self.main, self.sub
        while self.now < end:
            self.now += SLICE
            while main.now < self.now and not main.stopped:
                main.step()
            while sub.now < self.now and not sub.stopped:
                sub.step()
        return main.stopped or sub.stopped

    def power_key(self, down):
        self.main.power_key(down)


def frames(log):
    """Group the byte log into bursts per direction."""
    out, cur = [], None
    for t, d, b in log:
        if cur and cur[1] == d and t - cur[3] < 3e-3:
            cur[2].append(b)
            cur[3] = t
        else:
            cur = [t, d, bytearray([b]), t]
            out.append(cur)
    return [(t, d, bytes(buf)) for t, d, buf, _ in out]


if __name__ == "__main__":
    import time
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    secs = float(args[0]) if args else 8
    r = Radio(nvram=b"" if "--fresh" in sys.argv else os.path.join(ROOT, "main", "nvram.bin"), log=True)
    t0 = time.time()
    r.step(1.0)
    r.power_key(True); r.step(1.5); r.power_key(False)
    why = r.step(secs)
    print(f"ran {r.now:.1f} virtual s in {time.time() - t0:.1f} s; stopped={why}")
    for t, d, buf in frames(r.log)[:80]:
        print(f"[{t:9.4f}] {d} [{len(buf)}] {buf[:48].hex(' ')}{' ...' if len(buf) > 48 else ''}")
    print("bursts:", len(frames(r.log)))
    if "--screenshot" in sys.argv:
        out = sys.argv[sys.argv.index("--screenshot") + 1]
        r.sub.lcd.save(out, scale=2)
        print("screenshot ->", out)
