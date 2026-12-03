#!/usr/bin/env python3
"""Test of the CW mod's proof patch (cw.S) on the real MAIN and SUB firmware.

    nix develop -c make -C mods/cw test          (or: python3 mods/cw/t_hooks.py after make)

Boots build/FT5D_MAIN_v1.21_cw.bin in the co-simulation from system/testdata/defaults.nv and checks

  1. the patched image differs from the stock one only in the blob area and the two hooks;
  2. the radio reaches the VFO screen (F1 00) and both receivers are tuned;
  3. the tick hook: the 32-bit counter in free RAM advances 200 times a second;
  4. the key hook: a short BACK press changes nothing, BACK held toggles the flag and the
     firmware sounds the beep the patch asked for (a different pitch for on and off);
  5. the radio is otherwise unchanged: receive with a signal, transmit with PTT, the PMG screen;
  6. Power off and on: the firmware clears the mod's RAM when it starts again (flag 0);
  7. MAIN alone from a blank EEPROM (as main/t_main.py): standby, wake, defaults written, tick.

Writes nothing to disk.
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
STOCK = os.path.join(ROOT, "ft5dr-firmware", "firmware", "FT5D_MAIN_v1.21.bin")
IMAGE = os.path.join(HERE, "build", "FT5D_MAIN_v1.21_cw.bin")
SYMS = os.path.join(HERE, "build", "cw.sym")
STEP = 0.02
fails = []


def check(name, ok, detail=""):
    print(f"{'ok  ' if ok else 'FAIL'} {name}{'  -- ' + str(detail) if detail != '' else ''}", flush=True)
    if not ok:
        fails.append(name)


def symbols():
    return {f[2]: int(f[0], 16) for f in (line.split() for line in open(SYMS)) if len(f) == 3}


def main_alone():
    """MAIN by itself with a blank EEPROM, the checks of main/t_main.py that do not need SUB."""
    import ctypes
    sys.path.insert(0, os.path.join(ROOT, "main"))
    from ft5dmain.machine import Machine
    ram = symbols()["cw_ram"]
    m = Machine(image=open(IMAGE, "rb").read(), nvram=b"")
    frames = []
    m.sci[6].on_tx = frames.append
    m.run(1.0)
    check("MAIN alone: software standby after reset, waiting for the POWER key",
          m.sleeping and m.cpu.pc == 0x2898, m.cpu.dump())
    m.power_key(True); m.run(1.5); m.power_key(False)
    m.run(12)
    writes = ctypes.c_ulong.in_dll(m.cpu.lib, "h8_i2cmem_writes").value
    check("MAIN alone: blank EEPROM is initialised", writes > 20000 and m.nvram[0xFFFE] == 0xC9, writes)
    check("MAIN alone: first frame to SUB starts F0 02 00 1E", bytes(frames[:4]) == b"\xf0\x02\x00\x1e", bytes(frames[:8]).hex())
    n0, t0 = int.from_bytes(bytes(m.cpu.mem[ram:ram + 4]), "big"), m.irq_counts[110]
    loops = m.read_counts[0xFFFF45]
    m.run(2)
    n1, t1 = int.from_bytes(bytes(m.cpu.mem[ram:ram + 4]), "big"), m.irq_counts[110]
    check("MAIN alone: patch counter follows the tick interrupt", n1 - n0 == t1 - t0 and 398 <= n1 - n0 <= 402, (n1 - n0, t1 - t0))
    check("MAIN alone: main loop still polling", m.read_counts[0xFFFF45] - loops > 5000 and not m.stopped, m.stopped)
    return 1 if fails else 0


def main():
    import numpy as np
    sys.path.insert(0, os.path.join(ROOT, "system"))
    import cosim
    from rfmodel import AUDIO_RATE

    if not os.path.exists(IMAGE):
        sys.exit("build the image first: nix develop -c make -C mods/cw")
    sym = symbols()
    ram, base = sym["cw_ram"], sym["cw_tick"]
    stock, image = open(STOCK, "rb").read(), open(IMAGE, "rb").read()
    diff = [i for i in range(len(stock)) if stock[i] != image[i]]
    allowed = set(range(base, base + 0x10000)) | set(range(0x1B8, 0x1BC)) | set(range(0x12006, 0x1200A))
    check("image: only the blob area and the two hooks differ from the stock image",
          diff and set(diff) <= allowed and len(image) == len(stock), f"{len(diff)} bytes")

    r = cosim.Radio(nvram=open(os.path.join(ROOT, "system", "testdata", "defaults.nv"), "rb").read(),
                    log=True, main_image=IMAGE)
    mem, rf = r.main.cpu.mem, r.rf
    r.key("PTT", False)
    audio = []

    def run(seconds, mic=None):
        for _ in range(int(round(seconds / STEP))):
            if mic is not None:
                n = int(STEP * AUDIO_RATE)
                t = (run.mic_n + np.arange(n)) / AUDIO_RATE
                run.mic_n += n
                rf.mic((mic(t) * 32767).astype(np.int16))
            why = r.step(STEP)
            if why:
                raise SystemExit(why)
            audio.append(rf.audio(1 << 16))
    run.mic_n = 0

    def press(key, hold=0.2, after=1.0):
        r.key(key, True); run(hold); r.key(key, False); run(after)

    def heard(seconds):
        x = np.concatenate(audio)[-int(seconds * AUDIO_RATE):].astype(np.float64)
        rms = float(np.sqrt(np.mean(x * x))) if len(x) else 0.0
        spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
        return rms, float(np.argmax(spec[1:]) + 1) * AUDIO_RATE / len(x)

    def screen():
        for t, d, f in reversed(cosim.frames(r.log)):
            if d == "M>S" and 0xF0 <= f[0] <= 0xF8 and len(f) > 6:
                return f
        return b""

    def smeter():
        f = screen()
        return (f[6 + 93], f[6 + 169]) if f[:2] == b"\xf1\x00" and len(f) > 6 + 169 else None

    ticks = lambda: int.from_bytes(bytes(mem[ram:ram + 4]), "big")
    flag = lambda: mem[ram + 4]
    count = lambda: mem[ram + 5]

    # 2. boot
    run(1.0)
    print(f"     (before Power is pressed the firmware ran {ticks()} ticks of its start-up code)")
    r.key("POWER", True); run(1.5); r.key("POWER", False); run(4.0)
    rx = rf.receivers()
    check("boots to the VFO screen (F1 00)", screen()[:2] == b"\xf1\x00", screen()[:2].hex())
    check("receivers tuned to 145.000 / 433.000 MHz", rx["A"]["hz"] == 145_000_000 and rx["B"]["hz"] == 433_000_000, rx)

    # 3. tick hook
    n0, i0, t0 = ticks(), r.main.irq_counts[110], r.now
    run(2.0)
    n1, i1 = ticks(), r.main.irq_counts[110]
    rate = (n1 - n0) / (r.now - t0)
    check("tick hook: counter advances at 200 Hz", abs(rate - 200) <= 0.5, f"{n1 - n0} in {r.now - t0:.2f} s = {rate:.1f} Hz")
    check("tick hook: one count per TPU5 interrupt, the firmware's handler still runs",
          n1 - n0 == i1 - i0 and mem[0xFF94B8] <= 2, (n1 - n0, i1 - i0))

    # 4. key hook
    check("key hook: flag starts 0", flag() == 0 and count() == 0, (flag(), count()))
    press("BACK", 0.2, 1.0)
    check("key hook: short BACK press does not toggle, still the VFO screen",
          flag() == 0 and count() == 0 and screen()[:2] == b"\xf1\x00", (flag(), count()))
    r.key("BACK", True); run(1.5)
    rms, f = heard(0.5)
    check("key hook: BACK held 1 s sets the flag while the key is still down", flag() == 1 and count() == 1, (flag(), count()))
    check("key hook: the firmware sounds the beep the patch requested (1302 Hz)", rms > 100 and abs(f - 1302) < 30, (round(rms), round(f)))
    r.key("BACK", False); run(1.0)
    check("key hook: no second event on release", flag() == 1 and count() == 1 and screen()[:2] == b"\xf1\x00", (flag(), count()))
    r.key("BACK", True); run(1.5)
    rms, f = heard(0.5)
    r.key("BACK", False); run(1.0)
    check("key hook: held again clears the flag, other beep (1042 Hz)", flag() == 0 and count() == 2 and rms > 100 and abs(f - 1042) < 30,
          (flag(), count(), round(rms), round(f)))
    press("BACK", 1.5, 1.0)
    check("key hook: flag set again for the rest of the test", flag() == 1, flag())

    # 5. the radio still works
    run(1.0)
    rms, _ = heard(0.5)
    check("no signal: S-meters 0, speaker silent", smeter() == (0, 0) and rms == 0, (smeter(), rms))
    r.set_signals([{"hz": 145_000_000, "dbm": -80, "mod": "fm", "tone_hz": 1000, "dev_hz": 3000}])
    run(1.5)
    rms, f = heard(0.5)
    a = rf.receivers()["A"]
    check("signal on A: S-meter up, squelch open", smeter()[0] >= 9 and a["squelch_open"], (smeter(), a))
    check("signal on A: 1 kHz tone at the speaker", rms > 500 and abs(f - 1000) < 20, (round(rms), round(f)))
    r.key("PTT", True)
    run(3.0, mic=lambda t: 0.5 * np.sin(2 * np.pi * 1200 * t))
    tx = rf.tx_state()
    check("PTT: transmitting on A at 145.000 MHz", tx.get("tx") and tx.get("band") == "A" and tx.get("hz") == 145_000_000, tx)
    check("PTT: mic tone reported", tx.get("tone_hz") and abs(tx["tone_hz"] - 1200) < 10, tx)
    r.key("PTT", False)
    run(1.5)
    rms, f = heard(0.5)
    check("PTT released: receiving again", rf.tx_state() == {"tx": False} and rms > 500 and abs(f - 1000) < 20, (rf.tx_state(), round(rms)))
    r.set_signals([])
    press("PMG", 2.0, 1.0)
    check("PMG held: the PMG screen (F1 12), as on the stock image", screen()[:2] == b"\xf1\x12", screen()[:2].hex())
    press("BACK")
    check("BACK leaves it", screen()[:2] == b"\xf1\x00", screen()[:2].hex())
    press("F_MENU")
    check("F MENU: function menu (F1 06)", screen()[:2] == b"\xf1\x06", screen()[:2].hex())
    press("BACK")
    check("BACK leaves it, flag untouched", screen()[:2] == b"\xf1\x00" and flag() == 1, (screen()[:2].hex(), flag()))

    # 6. power off and on
    r.key("POWER", True); run(3.0); r.key("POWER", False); run(2.0)
    n = ticks()
    run(0.5)
    # Measured: the tick interrupt can go on while the radio is "off" (the firmware has not
    # reached software standby yet), and the mod's RAM is only cleared at the next wake-up.
    # A keyer in the tick hook must therefore look at the radio's own state, not only its flag.
    check("power off: radio off, the mod's flag survives until the next start", not r.status()["on"] and flag() == 1,
          f"on={r.status()['on']} flag={flag()} ticks in 0.5 s while off: {ticks() - n}")
    r.key("POWER", True); run(1.5); r.key("POWER", False); run(4.0)
    check("power on again: VFO screen, the firmware cleared the mod's RAM (flag 0, counter restarted)",
          screen()[:2] == b"\xf1\x00" and flag() == 0 and count() == 0 and 0 < ticks() < 1500, (flag(), count(), ticks()))
    check("neither CPU stopped", r.main.stopped is None and r.sub.stopped is None)

    # 7. MAIN alone (the core allows one machine per process)
    p = subprocess.run([sys.executable, os.path.abspath(__file__), "--main-alone"])
    check("MAIN-alone checks (above)", p.returncode == 0)

    print("FAILED: " + ", ".join(fails) if fails else "all ok")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main_alone() if "--main-alone" in sys.argv else main())
