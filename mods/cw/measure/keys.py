"""Which handler each key event reaches (docs/cw-mod/hooks.md, section 2).  Stock image.
    nix develop -c python3 mods/cw/measure/keys.py"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import *
import struct
r = make(); m = r.main; mem = m.cpu.mem
boot(r)
A = 0xFFA9F3
m.cpu.hook(A)
ev = []
def rd():
    v = mem[A]
    pc = m.cpu.pc
    if v < 0x80 and 0x11290 <= pc <= 0x112b0:
        er5 = m.cpu.reg(5)
        h = struct.unpack(">I", bytes(mem[er5 + 4 * v: er5 + 4 * v + 4]))[0]
        ev.append((round(r.now, 3), "dispatch", hex(v), "table", hex(er5), "handler", hex(h), "long" if mem[0xFFA9F4] & 0x80 else "short", "pc", hex(pc)))
    return v
def wr(old, new):
    if new < 0x80:
        ev.append((round(r.now, 3), "write", hex(new), "pc", hex(m.cpu.pc), "a9f4", hex(mem[0xFFA9F4])))
m.read_hooks[A] = rd
m.write_hooks[A] = wr
def show(name):
    global ev
    print("==", name, "screen", last_screen(r)[:2].hex())
    for e in ev: print("  ", e)
    ev = []
press(r, "PMG", 0.2, 1.0); show("PMG short")
press(r, "PMG", 2.0, 1.0); show("PMG long")
press(r, "BACK", 0.2, 1.0); show("BACK short (after PMG long)")
press(r, "BACK", 0.2, 1.0); show("BACK short")
press(r, "BACK", 2.0, 1.0); show("BACK long")
press(r, "MONI", 0.3, 0.5); show("MONI")
press(r, "SQL", 0.3, 0.5); show("SQL"); press(r, "SQL", 0.3, 0.5); show("SQL again")
press(r, "PTT", 0.5, 1.0); show("PTT")
press(r, "GM_X", 2.0, 1.0); show("GM long"); press(r, "BACK", 0.2, 1.0); show("back")
press(r, "A_B", 0.2, 1.0); show("A/B short"); press(r, "A_B", 0.2, 1.0); show("A/B short")
press(r, "BAND", 2.0, 1.0); show("BAND long"); press(r, "BACK", 0.2, 1.0); show("back")
# VFO-screen table dump
t = 0x11f9a
print("table 0x11f9a:", [hex(struct.unpack(">I", bytes(mem[t+4*i:t+4*i+4]))[0]) for i in range(18)])
