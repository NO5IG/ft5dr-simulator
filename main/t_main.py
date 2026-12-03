#!/usr/bin/env python3
"""Smoke test of the MAIN machine: python3 t_main.py  (blank EEPROM, nothing written to disk)"""
import ctypes
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ft5dmain.machine import Machine          # noqa: E402

ok = True


def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print(("ok   " if cond else "FAIL ") + name + (f"   {detail}" if detail else ""))


m = Machine(nvram=b"")
frames = []
m.sci[6].on_tx = frames.append
m.run(1.0)
check("after reset: software standby, waiting for the POWER key (IRQ3)",
      m.sleeping and m.cpu.pc == 0x2898 and m.io[0xFFFF35] == 0x08, m.cpu.dump())
m.power_key(True); m.run(1.5); m.power_key(False)
m.run(12)
writes = ctypes.c_ulong.in_dll(m.cpu.lib, "h8_i2cmem_writes").value
check("blank EEPROM is initialised", writes > 20000, f"{writes} bytes written")
check("EEPROM power-state byte (0xFFFE) says ON", m.nvram[0xFFFE] == 0xC9, f"{m.nvram[0xFFFE]:02x}")
check("first frame to SUB on SCI6 starts F0 02 00 1E", bytes(frames[:4]) == b"\xf0\x02\x00\x1e", bytes(frames[:8]).hex())
s = sum(frames[:32])
check("frame checksum is the 16-bit byte sum", frames[32:34] == [s >> 8, s & 0xFF])
check("SCI6 runs at 500 kbaud, SCI4 at 9600", round(m.sci[6].baud()) == 500000 and abs(m.sci[4].baud() - 9600) < 30)
check("5 ms tick (TPU5 compare match A) is running", 2000 < m.irq_counts[110] < 3200, str(m.irq_counts[110]))
loops = m.read_counts[0xFFFF45]
m.run(2)
check("main loop is polling its inputs", m.read_counts[0xFFFF45] - loops > 5000 and not m.stopped,
      f"{m.read_counts[0xFFFF45] - loops} passes in 2 s, stopped={m.stopped}")
codec = ctypes.c_ulong.in_dll(m.cpu.lib, "h8_i2cdev_writes").value
check("I2C device 0x30 was set up", codec >= 20, f"{codec} register writes")
sys.exit(0 if ok else 1)
