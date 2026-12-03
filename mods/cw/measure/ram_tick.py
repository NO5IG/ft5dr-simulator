"""Watch on candidate free RAM, stack depth, tick lateness and main-loop gaps over a scripted
session (docs/cw-mod/hooks.md, sections 3 and 4c).  Stock image; about 100 s.
    nix develop -c python3 mods/cw/measure/ram_tick.py [--fresh]"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import *
import collections, numpy as np
fresh = "--fresh" in sys.argv
r = make(nv=b"" if fresh else NV); m = r.main; mem = m.cpu.mem
# stack pattern (the reset clear stops at FF7300)
for a in range(0xFF7300, 0xFF7F00): mem[a] = 0xA5
REG = [(0xFF6500, 0xFF7300), (0xFF7F00, 0xFF8000), (0xFF8188, 0xFF85DC), (0xFFBEB5, 0xFFC000), (0xFF9311, 0xFF94A0)]
acc = collections.defaultdict(set)     # (kind, region) -> pcs
touched = collections.defaultdict(set)
def region(a):
    for lo, hi in REG:
        if lo <= a < hi: return lo
orig_r, orig_w = m._io_read, m._io_write
def io_read(addr, size):
    g = region(addr)
    if g: acc[("R", g)].add(m.cpu.pc); touched[g].add(addr)
    return orig_r(addr, size)
def io_write(addr, size, val):
    g = region(addr)
    if g:
        acc[("W", g)].add((m.cpu.pc, val != 0)); touched[g].add(addr)
    return orig_w(addr, size, val)
# the core holds the callbacks given at construction; patch via the ctypes wrappers is not possible,
# so use read_hooks/write_hooks per address instead
for lo, hi in REG:
    m.cpu.hook(lo, hi)
    for a in range(lo, hi):
        def mk(a, g=lo):
            def rd():
                acc[("R", g)].add(m.cpu.pc); touched[g].add(a); return mem[a]
            def wr(old, new):
                acc[("W", g)].add((m.cpu.pc, new != 0)); touched[g].add(a)
            return rd, wr
        m.read_hooks[a], m.write_hooks[a] = mk(a)
# tick jitter
late = []; tick_t = []
oi = m.cpu.interrupt
def intr(vec, prio=-1, nmi=False):
    ok = oi(vec, prio=prio, nmi=nmi)
    if ok and vec == 110:
        m._tpu_advance(5, m.now)
        tc = (mem[0xFFFEF6] << 8) | mem[0xFFFEF7]
        late.append((tc * 0.25e-6, m.now)); tick_t.append(m.now)
    return ok
m.cpu.interrupt = intr
# software 10 ms tick (FF94B8 reloaded with 2 at 0x36c6) and main-loop passes (FF9804 read at 0x2c26)
soft = []; loops = []
m.cpu.hook(0xFF94B8); m.cpu.hook(0xFF9804)
def w94(old, new):
    if new == 2 and old == 0: soft.append(m.now)
m.write_hooks[0xFF94B8] = w94
def r98():
    if 0x2c20 <= m.cpu.pc <= 0x2c30: loops.append(m.now)
    return mem[0xFF9804]
m.read_hooks[0xFF9804] = r98
marks = []
def mark(n): marks.append((n, r.now, len(late), len(soft), len(loops))); print("..", n, round(r.now, 2), last_screen(r)[:2].hex() if last_screen(r) else None, flush=True)
run(r, 1.0); r.key("POWER", True); run(r, 1.5); r.key("POWER", False); run(r, 12.0 if fresh else 4.0); mark("boot")
if fresh:
    press(r, "F_MENU"); r.touch(158, 57, True); run(r, 0.15); r.touch(158, 57, False); run(r, 0.6); press(r, "PTT", 0.3, 3.0); mark("callsign")
r.set_signals([{"hz": 145_000_000, "dbm": -80, "mod": "fm", "tone_hz": 1000, "dev_hz": 3000}]); run(r, 2.0); mark("rx")
r.key("PTT", True); run(r, 2.0); r.key("PTT", False); run(r, 1.5); mark("tx")
r.set_signals([])
press(r, "F_MENU"); mark("fmenu"); press(r, "BACK"); mark("back")
press(r, "F_MENU", 2.0, 1.5); mark("setup")
r.touch(60, 60, True); run(r, 0.15); r.touch(60, 60, False); run(r, 1.0); mark("setup-touch")
press(r, "BACK"); press(r, "BACK"); press(r, "BACK"); mark("back2")
press(r, "A_B"); press(r, "BAND"); press(r, "V_M"); press(r, "V_M"); press(r, "GM_X"); press(r, "BACK"); mark("keys")
r.turn("DIAL", 5); run(r, 1.0); r.turn("VOL", 3); run(r, 1.0); press(r, "SQL", 0.2, 0.3); r.turn("VOL", 2); run(r, 4.0); mark("knobs")
press(r, "PMG", 2.0, 1.0); press(r, "PMG"); press(r, "BACK"); mark("pmg")
press(r, "MONI", 0.5, 0.5); press(r, "A_B", 2.0, 1.0); press(r, "A_B", 2.0, 1.0); mark("moni/mono")
run(r, 3.0); mark("idle")
r.key("POWER", True); run(r, 3.0); r.key("POWER", False); run(r, 2.0); mark("off")
r.key("POWER", True); run(r, 1.5); r.key("POWER", False); run(r, 5.0); mark("on again")
print("== RAM regions")
for lo, hi in REG:
    t = sorted(touched[lo])
    print(f"{lo:06x}-{hi:06x}: {len(t)} bytes touched", (hex(t[0]), hex(t[-1])) if t else "")
    print("   read pcs", sorted(hex(p) for p in acc[("R", lo)])[:20])
    w = acc[("W", lo)]
    print("   write pcs", sorted((hex(p), nz) for p, nz in w)[:30])
    nz = [a for a in range(lo, hi) if mem[a]]
    print("   nonzero now:", len(nz), [hex(a) for a in nz[:10]])
lowest = next(a for a in range(0xFF7300, 0xFF7F00) if mem[a] != 0xA5)
print(f"== stack: lowest byte written {lowest:06x}: depth {0xFF7F00 - lowest} bytes of {0xC00}")
print("== tick")
L = np.array([x for x, _ in late]); T = np.array(tick_t)
d = np.diff(T)
print("ticks", len(L), "lateness us: median %.0f p99 %.0f max %.0f" % (np.median(L) * 1e6, np.percentile(L, 99) * 1e6, L.max() * 1e6))
print("interval ms: min %.3f max %.3f" % (d.min() * 1e3, d.max() * 1e3), "intervals >7.5ms:", int((d > 7.5e-3).sum()), ">10ms (tick lost):", int((d > 9.9e-3).sum()))
prev = ("start", 0, 0, 0, 0)
for n, t, a, b, c in marks:
    seg = L[prev[2]:a]; sd = np.diff(np.array(soft[prev[3]:b])); ld = np.diff(np.array(loops[prev[4]:c]))
    print(f"  {n:12s} ticks {len(seg):5d} late max {seg.max()*1e6 if len(seg) else 0:8.0f} us | soft10ms n {len(sd):4d} max {sd.max()*1e3 if len(sd) else 0:7.2f} ms | loop passes {len(ld):6d} rate {len(ld)/max(t-prev[1],1e-9):6.0f}/s max gap {ld.max()*1e3 if len(ld) else 0:7.2f} ms p99 {np.percentile(ld,99)*1e3 if len(ld) else 0:6.3f}")
    prev = (n, t, a, b, c)
worst = sorted(late)[-8:]
print("worst lateness (us, at t):", [(round(x * 1e6), round(t, 3)) for x, t in worst])
