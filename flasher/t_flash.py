#!/usr/bin/env python3
"""The flasher against the simulated radio, end to end.

    nix develop -c python3 flasher/t_flash.py

A simulated radio runs Yaesu's MAIN firmware.  It is switched off, its program switch is moved
to MAIN, and the command-line flasher (Node, flasher/ft5d-flash.mjs) talks to the simulator's
stand-in for the MCU's boot program over TCP.  Checked: a probe changes nothing; a write puts
exactly the image into the flash and the radio then runs it; refused images erase nothing; a
connection lost in the middle leaves a dead radio that a second write revives.

The boot program here is a model (system/bootrom.py), written from the same reading of the
protocol as the flasher.  This test shows the two agree and that the right bytes land at the
right addresses.  It does not show that a real radio answers the same way.
"""
import hashlib
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "mods", "cw"))
from cwlib import *                              # noqa: E402,F401,F403
import bootrom                                   # noqa: E402

FDIR = os.path.dirname(os.path.abspath(__file__))   # (cwlib exports its own HERE)
CLI = os.path.join(FDIR, "ft5d-flash.mjs")
SUB_FW = os.path.join(ROOT, "ft5dr-firmware", "firmware", "FT5D_SUB_v1.10.bin")
sha = lambda b: hashlib.sha256(bytes(b)).hexdigest()[:16]


def main():
    stock, cw = open(STOCK, "rb").read(), open(IMAGE, "rb").read()
    g = Rig(image=None); r = g.r
    hz = lambda: g.rf.receivers()["A"]["hz"]

    def run(seconds):
        for _ in range(int(round(seconds / 0.02))):
            r.step(0.02)
            g.audio.append(g.rf.audio(1 << 16)); g.env += g.rf.tx_envelope()

    def power_key(after):
        r.key("POWER", True); run(1.5); r.key("POWER", False); run(after)

    def flasher(*args, drop_after=None, via="--sim"):
        """Run the CLI against the boot program now reachable; returns (exit code, output).
        via="--sim-usb": through transport-usb.js (the browser page's USB code) and a fake
        WebUSB device, instead of the plain TCP transport."""
        srv, _ = bootrom.serve(r.boot_device(), drop_after=drop_after)
        port = srv.getsockname()[1]
        p = subprocess.run(["node", CLI, *args, via, f"127.0.0.1:{port}"], capture_output=True, text=True, timeout=300)
        srv.close()
        out = (p.stdout + p.stderr).strip()
        print("     | " + out.replace("\r", "\n").replace("\n", "\n     | "), flush=True)
        return p.returncode, out

    print("== the radio before: Yaesu's MAIN firmware", flush=True)
    run(1.0); power_key(4.0)
    r.turn("DIAL", 8); run(1.0)
    check("running on 145.040 MHz", r.status()["on"] and hz() == 145_040_000, hz())
    power_key(2.0)

    print("== program switch to MAIN, power applied: the boot program answers, no firmware runs", flush=True)
    r.program_switch("MAIN"); r.power(True); run(1.0)
    boot = r.boot_device()
    check("boot device present; LCD dark; MAIN's CPU not running", boot is not None and not r.status()["on"] and r.main.held)
    rc, out = flasher("probe", "--main", "--extended")
    check("probe: answers, reports a 1024-byte programming unit, and changes nothing",
          rc == 0 and '"pageSize": 1024' in out and sha(boot.flash) == sha(stock) and not boot.erased, rc)

    print("== images the flasher must refuse (before anything is erased)", flush=True)
    tmp = os.path.dirname(IMAGE)
    for name, data in (("the SUB CPU's image (4 MiB)", open(SUB_FW, "rb").read()),
                       ("1 MiB of the SUB image", open(SUB_FW, "rb").read()[-0x100000:]),
                       ("a truncated MAIN image", cw[:0x80000]),
                       ("an erased image", b"\xff" * 0x100000)):
        path = os.path.join(tmp, "t_flash_bad.bin")
        open(path, "wb").write(data)
        rc, out = flasher("write", "--main", path, "--yes")
        check(f"refused: {name}; nothing erased", rc != 0 and not boot.erased and sha(boot.flash) == sha(stock), rc)
    os.remove(path)

    print("== a write that loses its connection part-way", flush=True)
    rc, out = flasher("write", "--main", IMAGE, "--yes", drop_after=300_000)
    check("the flasher reports the failure", rc != 0 and "ERROR" in out or "FAILED" in out, rc)
    check("the flash is erased and partly written", boot.erased and 0 < boot.pages < 500 and sha(boot.flash) not in (sha(stock), sha(cw)), boot.pages)
    r.program_switch("NORMAL"); r.power(True); run(1.0); power_key(5.0)
    lit = int((np.frombuffer(r.lcd_rgb(), dtype=np.uint8) > 40).sum())
    check("switch back to NORMAL: the radio is dead (dark LCD), and does not transmit", lit == 0 and not g.env, (lit, len(g.env)))

    print("== the write repeated", flush=True)
    r.program_switch("MAIN"); r.power(True); run(1.0)
    boot = r.boot_device()
    rc, out = flasher("write", "--main", IMAGE, "--yes", "--verbose")
    check("the flasher reports success (sum check ok)", rc == 0 and "sum check ok" in out, rc)
    check("the flash holds the CW image, byte for byte", sha(boot.flash) == sha(cw), sha(boot.flash))
    skipped = sum(1 for a in range(0, 0x100000, 1024) if cw[a:a + 1024] == b"\xff" * 1024)
    check("blank pages were skipped, every other page written once", boot.pages == 1024 - skipped, (boot.pages, 1024 - skipped))
    r.program_switch("NORMAL"); r.power(True); run(1.0); power_key(4.0)
    check("switch back to NORMAL: the radio runs the CW firmware, still on 145.040 MHz",
          r.status()["on"] and g.screen()[:2] == b"\xf1\x00" and hz() == 145_040_000, (g.screen()[:2].hex(), hz()))
    r.key("BACK", True); run(1.3); r.key("BACK", False); run(0.9)
    check("BACK held and released: CW on", g.var("mode") == 1, g.var("mode"))
    power_key(2.0)

    print("== and back: Yaesu's image written with the flasher", flush=True)
    r.program_switch("MAIN"); r.power(True); run(1.0)
    boot = r.boot_device()
    rc, out = flasher("write", "--main", STOCK, "--yes", via="--sim-usb")
    check("written through the browser page's USB code (64-byte IN packets), sum check ok (0x0aa9e123, the value Yaesu's updater expects for v1.21)", rc == 0 and "0xaa9e123" in out, rc)
    r.program_switch("NORMAL"); r.power(True); run(1.0); power_key(4.0)
    check("the radio runs Yaesu's firmware again", r.status()["on"] and g.screen()[:2] == b"\xf1\x00" and sha(g.mem[0:0x100000]) == sha(stock))
    power_key(2.0)

    print("== program switch to SUB: the other MCU's boot program, a different protocol", flush=True)
    sub_fw = open(SUB_FW, "rb").read()
    sub_now = lambda: r.sub.cpu.peek(bootrom.RXBoot.BASE, bootrom.RXBoot.SIZE)
    r.program_switch("SUB"); r.power(True); run(1.0)
    boot = r.boot_device()
    rc, out = flasher("probe", "--sub", "--verbose")
    check("probe --sub: answers with a device type; nothing changed", rc == 0 and '"deviceType"' in out and sha(boot.flash) == sha(sub_fw) and not boot.erased, rc)
    rc, out = flasher("probe", "--main")
    check("probe --main with the switch at SUB: fails at the first byte, nothing changed", rc != 0 and not boot.erased, rc)
    rc, out = flasher("write", "--main", STOCK, "--yes")
    check("write --main with the switch at SUB: fails before anything is erased", rc != 0 and not boot.erased and sha(boot.flash) == sha(sub_fw), rc)
    rc, out = flasher("write", "--sub", STOCK, "--yes")
    check("write --sub with MAIN's image: refused, nothing erased", rc != 0 and not boot.erased, rc)
    rc, out = flasher("write", "--sub", SUB_FW, "--yes", drop_after=1_000_000)
    check("a SUB write that loses its connection: reported; flash erased and partly written",
          rc != 0 and boot.erased and 0 < boot.pages < 4096 and sha(boot.flash) != sha(sub_fw), (rc, boot.pages))
    r.program_switch("NORMAL"); r.power(True); run(1.0)
    g.env.clear(); power_key(5.0)
    lit = int((np.frombuffer(r.lcd_rgb(), dtype=np.uint8) > 40).sum())
    print(f"     SUB: {r.sub.stopped or 'still executing'}; MAIN: {r.main.stopped or 'still executing'}; LCD pixels lit {lit}", flush=True)
    check("switch back to NORMAL: nothing on the LCD (no SUB firmware)", lit == 0, lit)
    r.key("PTT", True); run(0.5); tx = g.rf.tx_state(); r.key("PTT", False); run(0.8)
    print(f"     PTT with a dead SUB: {tx}", flush=True)
    if r.status()["on"]:
        power_key(2.0)
    r.program_switch("SUB"); r.power(True); run(1.0)
    boot = r.boot_device()
    rc, out = flasher("write", "--sub", SUB_FW, "--yes", via="--sim-usb")
    check("the SUB write repeated, through the browser page's USB code: success, sum check ok (0x174a9642, the value Yaesu's updater expects for v1.10)",
          rc == 0 and "0x174a9642" in out and sha(boot.flash) == sha(sub_fw) and boot.pages >= 4096, (rc, boot.pages))
    r.program_switch("NORMAL"); r.power(True); run(1.0); power_key(4.0)
    check("switch back to NORMAL: display and radio work again", r.status()["on"] and g.screen()[:2] == b"\xf1\x00"
          and sha(sub_now()) == sha(sub_fw) and int((np.frombuffer(r.lcd_rgb(), dtype=np.uint8) > 40).sum()) > 50000, g.screen()[:2].hex())
    check("neither CPU stopped", r.main.stopped is None and r.sub.stopped is None)


if __name__ == "__main__":
    if not os.path.exists(IMAGE):
        sys.exit("build the CW image first: nix develop -c make -C mods/cw")
    main()
    print(("FAILED: " + "; ".join(fails)) if fails else "flasher test: all ok", flush=True)
    sys.exit(1 if fails else 0)
