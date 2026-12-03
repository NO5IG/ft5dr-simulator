#!/usr/bin/env python3
"""Boot the FT5DR SUB CPU firmware standalone.

  run_sub.py [SECONDS] [-t] [--no-main] [--screenshot out.png] [--touch X,Y] ...

Without the MAIN CPU the SUB firmware initialises its peripherals and the LCD controller and then
waits for display messages.  By default a stand-in for MAIN (ft5dsub/link.py: MainStub) switches
the panel on and sends a dual-band VFO screen message; --no-main leaves the link silent.
"""
import argparse
import sys
import time

from ft5dsub.machine import Machine
from ft5dsub.link import MainStub, describe

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("seconds", nargs="?", type=float, default=1.5, help="virtual seconds to run (default 1.5)")
ap.add_argument("-t", action="store_true", help="trace the first access to each I/O register")
ap.add_argument("--no-main", action="store_true", help="no stand-in MAIN CPU on the link")
ap.add_argument("--a", type=float, default=144.52, help="band A frequency in MHz for the stand-in")
ap.add_argument("--b", type=float, default=433.0, help="band B frequency in MHz for the stand-in")
ap.add_argument("--touch", metavar="X,Y", help="press the touch panel there for the last 0.3 s")
ap.add_argument("--gps", action="store_true", help="switch the GPS on (flag in the display message) and feed NMEA")
ap.add_argument("--sd", metavar="IMAGE", help="insert an SD card backed by this raw image file")
ap.add_argument("--screenshot", metavar="PNG", help="save what the LCD shows at the end")
ap.add_argument("--raw", action="store_true", help="screenshot the controller's memory even if the panel is off")
ap.add_argument("--scale", type=int, default=1)
ap.add_argument("-q", action="store_true", help="do not print serial bytes")
a = ap.parse_args()

m = Machine(trace=a.t)
names = {0: "sci0/MAIN", 2: "sci2/GPS", 3: "sci3/BT"}
if not a.q:
    for n, s in m.sci.items():
        s.on_tx = lambda b, n=n: print(f"[{names.get(n, 'sci%d' % n)} tx {m.now:8.4f}] {b:02x}", file=sys.stderr)
stub = None
if not a.no_main:
    stub = MainStub(m, a_hz=round(a.a * 1e6), b_hz=round(a.b * 1e6), verbose=not a.q)
    if a.gps:
        stub.extra[1] = 0x02
if a.sd:
    from ft5dsub.sdhi import SDCard
    m.after(0.2, m.sdhi.insert, SDCard(bytearray(open(a.sd, "rb").read())))
if a.gps:
    def nmea():
        m.sci[2].rx(b"$GPRMC,123519,A,4807.038,N,01131.000,E,022.4,084.4,230394,003.1,W*6A\r\n")
        m.after(1.0, nmea)
    m.after(0.8, nmea)

t0 = time.time()
if a.touch:
    x, y = (int(v) for v in a.touch.split(","))
    m.run(max(0.0, a.seconds - 0.3))
    m.touch(x, y)
    m.run(0.2)
    m.release()
    m.run(0.1)
else:
    m.run(a.seconds)
dt = time.time() - t0

print(f"ran {m.now:.3f} s virtual in {dt:.2f} s real ({m.insns / dt / 1e6:.1f} M insn/s)")
print("stopped:", m.stopped, " waiting:", m.waiting)
print(m.cpu.dump())
print("irqs taken:", dict(sorted(m.irq_counts.items())))
print("serial:", {names.get(n, "sci%d" % n): f"{s.baud():.0f} baud, {len(s.tx_log)} bytes sent"
                  for n, s in m.sci.items() if m.io.get(s.base + 2, 0) & 0x30})
lcd = m.lcd
print(f"lcd: sleeping={lcd.sleeping} on={lcd.display_on} RAMWR={lcd.frames} pixels={lcd.pixels_written} "
      f"exdmac transfers={m.exdmac_count}")
print("sd:", "card inserted, commands " + str(m.sdhi.commands[-12:]) if m.sdhi.card else "no card")
if stub:
    print("frames from SUB:", [describe(t, s, b) for _, t, s, b in stub.events[-8:]])
print("hot reads:", [(hex(x), c) for x, c in m.read_counts.most_common(6)])
if a.screenshot:
    lcd.save(a.screenshot, raw=a.raw, scale=a.scale)
    print("screenshot ->", a.screenshot)
