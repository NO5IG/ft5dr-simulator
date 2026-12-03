#!/usr/bin/env python3
"""A firmware update that goes wrong, and getting the radio back.

    nix develop -c python3 mods/cw/t_recover.py

One simulated radio.  Its program flash is left in the states a failed write of the CW image
would leave it in (the MCU's boot mode erases the whole flash before it writes, so a write
that stops leaves the first part of the image and erased bytes after it), and in two more:
random bytes, and the other CPU's firmware.  Each time the test tries to use the radio (POWER, PTT) and
watches the LCD and the transmitter; then Yaesu's image is written back.  At the end: the CW
image once more (the update repeated after a failure), and the All Reset that Yaesu's update
manual prescribes after an update, through to the call-sign prompt and the VFO screen.

What this shows: what the two firmwares do with a broken MAIN image, and that a good image
written afterwards works with the same EEPROM.  What it cannot show: that a real radio's boot
mode is still reachable after a failed write.  That rests on the boot program being in the
MCU's ROM and selected by the program switch, not on anything simulated here.
"""
import hashlib
import random
import sys

import numpy as np

from cwlib import *                              # noqa: F401,F403
from t_cw import beep_pattern


def main():
    stock = open(STOCK, "rb").read()
    cw = open(IMAGE, "rb").read()
    sub_fw = open(os.path.join(ROOT, "ft5dr-firmware", "firmware", "FT5D_SUB_v1.10.bin"), "rb").read()
    g = Rig(image=None); r = g.r
    hz = lambda: g.rf.receivers()["A"]["hz"]
    lit = lambda: int((np.frombuffer(r.lcd_rgb(), dtype=np.uint8) > 40).sum())
    seen = {"tx": False}

    def run(seconds):
        """Step without stopping the test when MAIN halts (a broken image does)."""
        for _ in range(int(round(seconds / 0.02))):
            r.step(0.02)
            g.audio.append(g.rf.audio(1 << 16))
            g.env += g.rf.tx_envelope()
            seen["tx"] |= bool(g.rf.tx_state().get("tx"))

    def power_key(after):
        r.key("POWER", True); run(1.5); r.key("POWER", False); run(after)

    def fill(image, n):
        return image[:n] + b"\xff" * (0x100000 - n)

    print("== the radio before: Yaesu's image, tuned to 145.040 MHz", flush=True)
    run(1.0); power_key(4.0)
    r.turn("DIAL", 8); run(1.0)
    f1 = hz()
    check("running, VFO screen, 145.040 MHz", r.status()["on"] and g.screen()[:2] == b"\xf1\x00" and f1 == 145_040_000, (g.screen()[:2].hex(), f1))
    lit_ok = lit()
    power_key(2.0)
    check("switched off", not r.status()["on"])

    rnd = random.Random(5)
    bad = [
        ("erased: the write never started", fill(cw, 0)),
        ("write stopped after 4 KiB (vectors only)", fill(cw, 0x1000)),
        ("write stopped at 25 %", fill(cw, 0x40000)),
        ("write stopped at 50 %: every hook written, the mod's code at 0x80000 missing", fill(cw, 0x80000)),
        ("random bytes", bytes(rnd.randrange(256) for _ in range(0x100000))),
        ("the wrong firmware: 1 MiB of the SUB CPU's image", sub_fw[-0x100000:]),
    ]
    for name, image in bad:
        print(f"== bad flash: {name}", flush=True)
        g.env.clear(); seen["tx"] = False
        r.flash_main(image)
        r.power(True); run(1.0)
        power_key(6.0)
        r.key("PTT", True); run(0.5); r.key("PTT", False); run(0.5)
        r.key("POWER", True); run(1.5); r.key("POWER", False); run(1.0)
        s = r.status()
        print(f"     MAIN: {r.main.stopped or 'still executing'}; power latch {'held' if s['on'] else 'not held'}; "
              f"backlight {s['backlight']:.2f}; LCD pixels lit {lit()}", flush=True)
        check("dead: nothing on the LCD, backlight off", lit() == 0 and s["backlight"] == 0, (lit(), s["backlight"]))
        check("no RF at any time (power applied, POWER held, PTT pressed): no carrier, never in transmit",
              not g.env and not seen["tx"], (len(g.env), seen["tx"]))
        check("the SUB CPU is unharmed (still executing its own firmware)", r.sub.stopped is None, r.sub.stopped)
        print("     recovery: Yaesu's image written back", flush=True)
        r.flash_main(None)
        check("flash is Yaesu's image, byte for byte", hashlib.sha256(bytes(g.mem[0:0x100000])).digest() == hashlib.sha256(stock).digest())
        r.power(True); run(1.0); power_key(4.0)
        check("switches on to the VFO screen, LCD as before, still on 145.040 MHz (EEPROM survived)",
              r.status()["on"] and g.screen()[:2] == b"\xf1\x00" and hz() == f1 and abs(lit() - lit_ok) < 0.02 * lit_ok
              and r.main.stopped is None, (g.screen()[:2].hex(), hz(), lit()))
        g.env.clear()
        r.key("PTT", True); run(0.5); tx = g.rf.tx_state(); r.key("PTT", False); run(0.8)
        check("transmits FM on 145.040 MHz, back to receive", tx.get("mode") == "FM" and tx.get("hz") == f1 and g.rf.tx_state() == {"tx": False}, tx)
        power_key(2.0)
        check("switches off", not r.status()["on"])

    print("== the update repeated after the failures: CW image, complete", flush=True)
    r.flash_main(IMAGE); r.power(True); run(1.0); power_key(4.0)
    check("CW image runs: VFO screen, 145.040 MHz", r.status()["on"] and g.screen()[:2] == b"\xf1\x00" and hz() == f1, (g.screen()[:2].hex(), hz()))
    r.key("BACK", True); run(1.3); r.key("BACK", False); run(0.9)
    check("BACK held and released: CW on", g.var("mode") == 1, g.var("mode"))
    power_key(2.0)

    print("== All Reset, as Yaesu's update manual has it after an update (F MENU + A/B + BAND while switching on)", flush=True)
    r.flash_main(None); r.power(True); run(1.0)
    for k in ("F_MENU", "A_B", "BAND"):
        r.key(k, True)
    power_key(3.0)
    for k in ("F_MENU", "A_B", "BAND"):
        r.key(k, False)
    run(1.0)
    check("'ALL RESET?' confirmation screen (frame F0 0A)", g.screen()[:2] == b"\xf0\x0a", g.screen()[:2].hex())
    ee = bytes(r.main.nvram)
    r.touch(72, 182, True); run(0.3); r.touch(72, 182, False); run(6.0)        # [OK]
    changed = sum(a != b for a, b in zip(ee, bytes(r.main.nvram)))
    check("[OK]: settings rewritten, call-sign prompt (frame F0 02)", g.screen()[:2] == b"\xf0\x02" and changed > 0, (g.screen()[:2].hex(), changed))
    r.key("F_MENU", True); run(0.2); r.key("F_MENU", False); run(1.5)
    check("F MENU: call-sign keyboard (frame F0 03)", g.screen()[:2] == b"\xf0\x03", g.screen()[:2].hex())
    r.touch(160, 58, True); run(0.2); r.touch(160, 58, False); run(1.0)        # [abc]: one letter
    r.key("PTT", True); run(0.3); r.key("PTT", False); run(4.0)
    check("a call sign entered, PTT: VFO screen, frequency back at the default 145.000 MHz, not transmitting",
          g.screen()[:2] == b"\xf1\x00" and hz() == 145_000_000 and g.rf.tx_state() == {"tx": False}, (g.screen()[:2].hex(), hz()))
    check("neither CPU stopped", r.main.stopped is None and r.sub.stopped is None)


if __name__ == "__main__":
    if not os.path.exists(IMAGE):
        sys.exit("build the image first: nix develop -c make -C mods/cw")
    main()
    print(("FAILED: " + "; ".join(fails)) if fails else "recovery test: all ok", flush=True)
    sys.exit(1 if fails else 0)
