#!/usr/bin/env python3
"""Firmware update in place: stock -> CW mod -> stock, on one radio with one settings EEPROM.

    nix develop -c python3 mods/cw/t_upgrade.py

One simulated radio runs Yaesu's MAIN image, is set up (frequency, volume), switched off, has
its program flash replaced by the CW image (cosim.Radio.flash_main), and is switched on
again; then the same back to stock with CW left switched on.  Checked each time: the settings
survive, the radio does not fall back to the call-sign prompt of a blank radio, FM voice
works, and CW is there exactly when the CW image is.

Not covered: the update procedure itself (the MCU's boot-mode ROM and Yaesu's updater are
not simulated).
"""
import hashlib
import sys

import numpy as np

from cwlib import *                              # noqa: F401,F403
import morse
from t_cw import beep_pattern, fm_voice

TUNE = 8                                         # DIAL clicks: 145.000 -> 145.040 MHz.  Even on purpose: the
# firmware waits for alternate edges of the encoder and starts over at reset, so after an odd
# number of clicks the first click after the next power-on is not seen (stock handler too).


def main():
    stock_bytes = open(STOCK, "rb").read()
    cw_bytes = open(IMAGE, "rb").read()
    g = Rig(image=None); r, m = g.r, g.mem
    hz = lambda: g.rf.receivers()["A"]["hz"]
    flash = lambda: hashlib.sha256(bytes(m[0:0x100000])).hexdigest()[:16]
    eeprom = lambda: bytes(r.main.nvram)
    tick_rate = lambda: (lambda n0, t0: (g.run(1.0, 0.01), (r.main.irq_counts[110] - n0) / (g.now - t0))[1])(r.main.irq_counts[110], g.now)

    def switch(on):
        r.key("POWER", True); g.run(1.5, 0.02); r.key("POWER", False); g.run(4.0 if on else 2.0, 0.02)
        return r.status()["on"]

    def back_hold():
        g.audio.clear()
        g.press("BACK", 1.3, 0.9)
        return beep_pattern(g, 2.2)

    def volume():
        """The volume DAC level with the squelch held open by MONI (it reads 0 while muted)."""
        r.key("MONI", True); g.run(0.5, 0.01)
        v = g.rf.receivers()["A"]["volume"]
        r.key("MONI", False); g.run(0.5, 0.01)
        return v

    # ---- 1. the radio as bought: Yaesu's firmware --------------------------------------------
    print("== 1. stock firmware", flush=True)
    g.run(1.0, 0.02)
    check("stock: switches on to the VFO screen", switch(True) and g.screen()[:2] == b"\xf1\x00" and r.status()["firmware"]["main"] == "stock",
          (r.status()["on"], g.screen()[:2].hex()))
    check("stock: flash is Yaesu's image", flash() == hashlib.sha256(stock_bytes).hexdigest()[:16], flash())
    check("stock: tick interrupt 200 a second", abs(tick_rate() - 200) < 2)
    p = back_hold()
    check("stock: BACK held does nothing but the triple reject beep (no CW)", len(p) == 3 and all(abs(f - 800) < 100 for _, f in p), p)
    r.turn("DIAL", TUNE); g.run(1.0, 0.01)
    r.turn("VOL", 3); g.run(1.0, 0.01)
    f1, v1 = hz(), volume()
    check("stock: tuned to 145.040 MHz, volume set", f1 == 145_040_000 and v1 > 0, (f1, v1))
    r.turn("DIAL", -TUNE); g.run(0.5, 0.01); fm_voice(g, "stock"); r.turn("DIAL", TUNE); g.run(1.0, 0.01)
    lcd1 = np.frombuffer(r.lcd_rgb(), dtype=np.uint8).copy()
    check("stock: switches off", not switch(False))
    ee1 = eeprom()

    # ---- 2. update to the CW image ------------------------------------------------------------
    print("== 2. update: CW image written to the program flash", flush=True)
    r.flash_main(IMAGE)
    check("flash holds the CW image; battery out, EEPROM untouched",
          flash() == hashlib.sha256(cw_bytes).hexdigest()[:16] and not r.status()["battery"] and eeprom() == ee1, flash())
    r.power(True); g.run(1.0, 0.02)
    check("CW image: switches on to the VFO screen, not the call-sign prompt of a blank radio",
          switch(True) and g.screen()[:2] == b"\xf1\x00", (r.status()["on"], g.screen()[:2].hex()))
    g.run(2.0, 0.02)
    lcd2 = np.frombuffer(r.lcd_rgb(), dtype=np.uint8)
    diff = int((lcd1.reshape(240, 320, 3).astype(int) != lcd2.reshape(240, 320, 3)).any(axis=2).sum())
    check("CW image: frequency (145.040 MHz) and volume as left under the stock firmware", (hz(), volume()) == (f1, v1), (hz(), volume()))
    check("CW image: the LCD shows what it showed before the update, up to the clock and meters (pixels differing < 2 %)", diff < 0.02 * 320 * 240, diff)
    result = lambda **kv: print("RESULT upgrade " + " ".join(f"{k}={v}" for k, v in kv.items()), flush=True)
    result(lcd_pixels_differing=diff, eeprom_bytes_changed_by_first_boot=sum(a != b for a, b in zip(ee1, eeprom())))
    check("CW image: tick interrupt 1000 a second", abs(tick_rate() - 1000) < 5)
    p = back_hold()
    check("CW image: BACK held and released switches CW on (STRAIGHT, one high beep)", g.var("mode") == 1 and len(p) == 1, (g.var("mode"), p))
    g.run(0.5); g.env.clear(); g.tone_env.clear()
    g.key_seq(morse.encode("CQ K", 20), g.ptt, tail=1.5)
    text = morse.decode(g.tone_env)                 # the keyed tone; the carrier stays up for the over
    tx_hz = f1
    check("CW image: 'CQ K' keyed on the straight key comes out of the transmitter as CQ K", text == "CQ K", text)
    r.key("BACK", True); g.run(0.3, 0.01); r.turn("DIAL", 3); g.run(0.5, 0.01); r.key("BACK", False); g.run(0.9, 0.01)
    check("CW image: BACK + DIAL sets the speed (23 WPM), frequency unchanged", g.var("wpm") == 23 and hz() == tx_hz, (g.var("wpm"), hz()))
    check("CW image: IAMBIC on, and left on", g.cw_mode(2))
    check("CW image: switches off with CW on", not switch(False))
    ee2 = eeprom()

    # ---- 3. back to Yaesu's image ---------------------------------------------------------------
    print("== 3. downgrade: Yaesu's image written back", flush=True)
    r.flash_main(None)
    check("flash is Yaesu's image again, byte for byte", flash() == hashlib.sha256(stock_bytes).hexdigest()[:16], flash())
    r.power(True); g.run(1.0, 0.02)
    check("stock again: switches on to the VFO screen", switch(True) and g.screen()[:2] == b"\xf1\x00" and r.status()["firmware"]["main"] == "stock")
    check("stock again: frequency and volume kept", (hz(), volume()) == (f1, v1), (hz(), volume()))
    check("stock again: tick interrupt 200 a second", abs(tick_rate() - 200) < 2)
    check("stock again: the mod's RAM (FF7000-FF7025) is untouched zeros", not any(m[0xFF7000:0xFF7026]), bytes(m[0xFF7000:0xFF7026]).hex())
    p = back_hold()
    check("stock again: BACK held is the triple reject beep, no CW", len(p) == 3, p)
    g.env.clear(); g.ptt(True); g.run(0.5, 0.01); tx = g.rf.tx_state(); g.ptt(False); g.run(0.8, 0.01)
    check("stock again: PTT is PTT (FM on 145.040 MHz, one carrier)", tx.get("mode") == "FM" and tx.get("hz") == tx_hz and len(morse.elements(g.env)) == 1, tx)
    result(eeprom_bytes_differing_stock_vs_after_cw=sum(a != b for a, b in zip(ee1, ee2)))
    check("neither CPU stopped", r.main.stopped is None and r.sub.stopped is None)


if __name__ == "__main__":
    import os
    if not os.path.exists(IMAGE):
        sys.exit("build the image first: nix develop -c make -C mods/cw")
    main()
    print(("FAILED: " + "; ".join(fails)) if fails else "upgrade test: all ok", flush=True)
    sys.exit(1 if fails else 0)
