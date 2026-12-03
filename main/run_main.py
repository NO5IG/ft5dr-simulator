#!/usr/bin/env python3
"""Boot the FT5DR MAIN CPU standalone.

    run_main.py [SECONDS] [-t] [-p] [-i] [--fresh]
        -t       trace the first touch of every I/O register
        -p       count the writes to every port output latch (finds bit-banged buses)
        -i       trace I2C EEPROM transactions
        --fresh  start from a blank EEPROM instead of nvram.bin
        --off    do not press the POWER key (the firmware stays in software standby)
"""
import ctypes
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from ft5dmain.machine import Machine, PORTS, REG_NAMES       # noqa: E402

args = [a for a in sys.argv[1:] if not a.startswith('-')]
flags = [a for a in sys.argv[1:] if a.startswith('-')]
nv = os.path.join(HERE, 'nvram.bin')
m = Machine(trace='-t' in flags, nvram=b'' if '--fresh' in flags else nv)
if '-i' in flags:
    ctypes.c_int.in_dll(m.cpu.lib, 'h8_i2c_trace').value = 1
port_log = {}
if '-p' in flags:
    for name in PORTS:
        def cb(old, new, name=name):
            c = port_log.setdefault(name, [0] * 9)
            c[8] += 1
            for b in range(8):
                if (old ^ new) >> b & 1:
                    c[b] += 1
        m.on_port(name, cb)
class TxPrinter:
    """Print what a serial channel sends, one line per burst."""

    def __init__(self, n):
        self.n, self.buf, self.t0, self.last = n, bytearray(), 0.0, 0.0

    def __call__(self, b):
        if self.buf and m.now - self.last > 4 * m.sci[self.n].byte_time():
            self.flush()
        if not self.buf:
            self.t0 = m.now
        self.buf.append(b)
        self.last = m.now

    def flush(self):
        if self.buf:
            print(f"[t={self.t0:9.5f}] sci{self.n} tx[{len(self.buf)}] {self.buf.hex(' ')}")
            self.buf = bytearray()


for n, s in m.sci.items():
    s.on_tx = TxPrinter(n)
secs = float(args[0]) if args else 3


def state(tag):
    ier = (m.io[0xFFFF34] << 8) | m.io[0xFFFF35]
    print(f"[{tag} t={m.now:.2f}] sleeping={m.sleeping} stopped={m.stopped} IER={ier:04x} {m.cpu.dump()}")


m.run(1.0); state("reset")
if '--off' not in flags:
    m.power_key(True); m.run(1.5); m.power_key(False); state("power key")
m.run(secs); state("later")
for s in m.sci.values():
    s.on_tx.flush()
print("hot reads: ", [(REG_NAMES.get(a, hex(a)), c) for a, c in m.read_counts.most_common(10)])
print("hot writes:", [(REG_NAMES.get(a, hex(a)), c) for a, c in m.write_counts.most_common(10)])
for n, s in m.sci.items():
    if s.r[2] or s.tx_log:
        print(f"sci{n} smr={s.r[0]:02x} brr={s.r[1]:02x} scr={s.r[2]:02x} baud~{s.baud():.0f} "
              f"tx[{len(s.tx_log)}]={bytes(s.tx_log[:60]).hex()}")
print("timers", {k: round(v, 4) for k, v in m.timers.items()}, "pending", sorted(m.irq.pending))
print("interrupts taken", dict(sorted(m.irq_counts.items())), "dmac transfers", m.dmac.transfers)
print("ports (DR/DDR):", " ".join(f"{k}={m.port_out(k)[0]:02x}/{m.port_out(k)[1]:02x}" for k in PORTS))
adc = (ctypes.c_ulong * 8).in_dll(m.cpu.lib, 'h8_adc_count')
print("adc conversions per channel", list(adc))
for name, c in sorted(port_log.items()):
    print(f"port {name}: {c[8]} writes, toggles bit0..7 = {c[:8]}")
print("eeprom byte writes", ctypes.c_ulong.in_dll(m.cpu.lib, "h8_i2cmem_writes").value)
