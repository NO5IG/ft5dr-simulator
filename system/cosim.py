#!/usr/bin/env python3
"""MAIN and SUB firmware running together on one virtual clock.

    cosim.py [SECONDS] [--screenshot out.png] [--fresh | --nvram FILE]
             [--main-image FILE] [--sub-image FILE]

MAIN SCI6 <-> SUB SCI0, 500 000 baud.  RF, audio, SD card, GPS and Bluetooth are the stand-ins
of rfmodel.py and peripherals.py.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "main"))
sys.path.insert(0, os.path.join(ROOT, "sub"))
from ft5dmain.machine import Machine as Main          # noqa: E402
from ft5dsub.machine import Machine as Sub            # noqa: E402
from ft5dmain.board import Board                      # noqa: E402

# Front-panel name -> MAIN input (ft5dmain.board).  Each was found by pressing the input on the
# VFO screen with both firmwares running and comparing the LCD with the manual's description
# (main/README.md, "Keys", has the observations).
KEYMAP = {
    "F_MENU": "PD6", "A_B": "PD5", "BAND": "PD4", "GM_X": "PD3", "V_M": "PD2", "PMG": "PD1", "BACK": "PD0",
    "PTT": "PF7", "MONI": "PF4", "SQL": "PF5",
}
# Knob -> (encoder in ft5dmain.board, sign).  Measured on the VFO screen: positive board steps
# lower the frequency / the volume, so clockwise (positive clicks here = up) is the other way.
# That clockwise is "up" on the real knobs is the manual's convention, not something measured.
KNOBMAP = {"DIAL": ("dial", -1), "VOL": ("vol", -1)}
# External key jacks (for the CW mod, docs/cw-mod/hooks.md section 1).  "KEY" (a straight key)
# and "PADDLE_DIT" close the microphone jack's PTT line, the same PF7 the PTT key drives;
# "PADDLE_DAH" pulls the DATA jack's serial input RxD4 = P6.1 to ground (idle high).  The stock
# firmware sees the first two as PTT and takes the third as a break on an idle serial line.
JACKS = ("KEY", "PADDLE_DIT", "PADDLE_DAH")
DAH_PIN = ("6", 1)

SLICE = 50e-6          # seconds of virtual time each CPU runs before the other catches up


class Radio:
    """The two processors, linked, behind the interface system/web/server.py drives."""

    KEYS = ("PTT", "MONI", "SQL", "POWER", "F_MENU", "A_B", "BAND", "GM_X", "V_M", "PMG", "BACK")
    KNOBS = ("DIAL", "VOL")
    AUDIO_RATE = 16000
    JACKS = JACKS

    def __init__(self, nvram=None, log=False, main_image=None, sub_image=None):
        """nvram: the settings EEPROM, a file to load and save, or its contents as bytes
        (b"" = blank; bytes are never written to disk).  main_image / sub_image: a firmware
        image file to run instead of Yaesu's (a patched copy); main_image may also be bytes."""
        if nvram is None:
            # The settings EEPROM lives in state/ (not tracked); a blank one makes the
            # firmware write its defaults and ask for a call sign, as a new radio does.
            # In a checkout that is ./state; installed (read-only tree), the user's state directory.
            d = os.path.join(ROOT, "state")
            if not os.access(ROOT, os.W_OK):
                d = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "ft5dr-sim")
            os.makedirs(d, exist_ok=True)
            nvram = os.path.join(d, "nvram.bin")
        # What status() reports as running: "stock", or the patched image's path.
        self.firmware = {
            "main": "stock" if main_image is None else os.path.abspath(main_image)
            if isinstance(main_image, (str, os.PathLike)) else f"patched ({len(main_image)} bytes, not from a file)",
            "sub": "stock" if not sub_image else os.path.abspath(sub_image)
            if isinstance(sub_image, (str, os.PathLike)) else "patched (not from a file)"}
        self._ptt_key = False                    # the PTT key on the radio's side
        self._jacks = {name: False for name in JACKS}
        if isinstance(main_image, (str, os.PathLike)):
            with open(main_image, "rb") as f:
                main_image = f.read()
        self.main = Main(image=main_image, nvram=nvram)
        self.sub = Sub(firmware=sub_image) if sub_image else Sub()
        self._saved = 0.0
        self.board = Board(self.main)
        self.now = 0.0
        self.log = [] if log else None           # (time, 'M>S' | 'S>M', byte)
        self.main.sci[6].on_tx = self._m2s
        self.sub.sci[0].on_tx = self._s2m
        self.main.sci[4].on_tx = self._data_tx
        self._data = bytearray()                 # DATA-jack serial output not yet collected
        self._edges = []                         # encoder edges waiting: (knob, direction)
        self._edge_at = 0.0
        self._audio_t = 0.0
        self.signals = []
        self.antenna = {"A": 0.0, "B": 0.0}
        self.battery = True
        from rfmodel import RfModel              # RF and audio hardware, driven by MAIN's pins
        self.rf = RfModel(self.main, self.board)
        import peripherals                       # SD card, GPS receiver, Bluetooth module
        self.peripherals = peripherals.attach_all(self, sd_dir=None, gps=True)

    def _m2s(self, b):
        if self.log is not None:
            self.log.append((self.now, "M>S", b))
        self.sub.sci[0].rx(b)

    def _s2m(self, b):
        if self.log is not None:
            self.log.append((self.now, "S>M", b))
        self.main.sci[6].feed(b)

    def _data_tx(self, b):
        self._data.append(b)

    def _encoders(self):
        """One phase-A edge per 30 ms: the firmware's handlers ignore edges for 20 ms after one."""
        if self._edges and self.now >= self._edge_at:
            knob, d = self._edges.pop(0)
            irq, (port, bit) = __import__("ft5dmain.board", fromlist=["ENCODERS"]).ENCODERS[knob]
            m = self.main
            a = m.irq_pins >> irq & 1
            m.set_pin(port, bit, (not a) if d > 0 else a)
            m.irq_pin(irq, not a)
            self._edge_at = self.now + 0.03

    def step(self, seconds):
        end = self.now + seconds
        main, sub = self.main, self.sub
        while self.now < end:
            self.now += SLICE
            if self._edges:
                self._encoders()
            while main.now < self.now and not main.stopped:
                main.step()
            while sub.now < self.now and not sub.stopped:
                sub.step()
        self.rf.update(self.now, seconds)
        if self.now - self._saved > 1.0:
            self._saved = self.now
            main.save_nvram()
        if main.stopped:
            return f"MAIN CPU stopped: {main.stopped}"
        if sub.stopped:
            return f"SUB CPU stopped: {sub.stopped}"
        return None

    # ---- controls -----------------------------------------------------
    def power_key(self, down):
        self.main.power_key(down)

    def key(self, name, down):
        if name == "POWER":
            self.main.power_key(down)
        elif name == "PTT":
            self._ptt_key = bool(down)
            self._ptt_line()
        elif name in KEYMAP:
            self.board.key(KEYMAP[name], down)

    def _ptt_line(self):
        """PF7 is closed while the PTT key, the straight key or the dit paddle is: releasing
        one does not release the others."""
        self.board.key(KEYMAP["PTT"], self._ptt_key or self._jacks["KEY"] or self._jacks["PADDLE_DIT"])

    def jack(self, name, closed):
        """Close (True) or open (False) a contact plugged into a jack, one of JACKS: "KEY" and
        "PADDLE_DIT" on the microphone jack's PTT line, "PADDLE_DAH" on the DATA jack's RxD."""
        if name not in self._jacks:
            raise KeyError(name)
        self._jacks[name] = bool(closed)
        if name == "PADDLE_DAH":
            self.main.set_pin(*DAH_PIN, not closed)
        else:
            self._ptt_line()

    def _jacks_idle(self):
        self._ptt_key = False
        for name in self._jacks:
            self._jacks[name] = False
        self.main.set_pin(*DAH_PIN, True)
        self._ptt_line()

    def touch(self, x, y, down):
        if down:
            self.sub.touch(x, y)
        else:
            self.sub.release()

    def turn(self, knob, clicks):
        name, sign = KNOBMAP[knob]
        self._edges += [(name, sign if clicks > 0 else -sign)] * abs(clicks)

    def power(self, on):
        """Fit or remove the battery pack.  Without it both CPUs are held (time still passes);
        fitting it again starts both from reset.  The EEPROM keeps its contents."""
        on = bool(on)
        if on and not self.battery:
            self.battery = True
            if getattr(self, "_boot", None) is not None:
                self._boot.connect()                         # the boot program starts; no firmware runs
                return
            self.reset()
        elif not on and self.battery:
            self.battery = False
            self.main.save_nvram()
            self.main.held = self.sub.held = True
            self._edges.clear()
            cb = self.sub.lcd.on_update
            self.sub.lcd.__init__()              # dark panel
            self.sub.lcd.on_update = cb
            self.board.reset()
            self._jacks_idle()

    def flash_main(self, image):
        """Replace MAIN's program flash, as a firmware update leaves it: `image` is a file or
        the 1 MiB of bytes (None = Yaesu's FT5D_MAIN_v1.21.bin).  The battery comes out first
        (the firmware must not be running) and stays out; power(True) starts the new firmware.
        The EEPROM (settings, memories) is not touched, as on the radio.

        What this does not model: the update itself.  A real radio is written through the
        MCU's built-in boot-mode program (a mask ROM that is not part of the firmware image)
        by Yaesu's updater; neither is simulated, so this says nothing about whether the
        updater would accept or correctly write a given image."""
        from ft5dmain.machine import FIRMWARE
        label = "stock" if image is None else os.path.abspath(image) \
            if isinstance(image, (str, os.PathLike)) else f"patched ({len(image)} bytes, not from a file)"
        if image is None:
            image = FIRMWARE
        if isinstance(image, (str, os.PathLike)):
            with open(image, "rb") as f:
                image = f.read()
        if len(image) != 0x100000:
            raise ValueError(f"MAIN's flash is 1 MiB; the image has {len(image)} bytes")
        self.power(False)
        self.main.cpu.load(0, image)
        self.firmware["main"] = label

    def program_switch(self, position):
        """The three-position program switch behind the DATA jack cover: "NORMAL", or "MAIN" /
        "SUB" for a firmware update.  Moving it takes the battery out first, as the update
        manual has it; power(True) afterwards starts the firmware (NORMAL) or the chosen MCU's
        boot program, which `boot_device()` returns.

        In the MAIN and SUB positions neither firmware runs here: the chosen CPU is in its boot
        ROM, modelled by bootrom.H8Boot / bootrom.RXBoot working on a copy of that CPU's program
        flash, and moving the switch back to NORMAL leaves the flash as the boot program left
        it.  What the other CPU does meanwhile on a real radio is not known; here it is held."""
        if position not in ("NORMAL", "MAIN", "SUB"):
            raise ValueError(f"program switch position {position!r}")
        import hashlib
        import bootrom
        self.power(False)
        boot, was = getattr(self, "_boot", None), getattr(self, "switch", "NORMAL")
        if boot is not None and position != was:
            image = bytes(boot.flash)
            self._boot = boot = None
            label = f"written in boot mode (sha256 {hashlib.sha256(image).hexdigest()[:16]})"
            if was == "MAIN" and image != bytes(self.main.cpu.mem[0:0x100000]):
                self.flash_main(image)
                self.firmware["main"] = label
            elif was == "SUB" and image != self.sub.cpu.peek(bootrom.RXBoot.BASE, bootrom.RXBoot.SIZE):
                self.sub.cpu.load(bootrom.RXBoot.BASE, image)
                self.firmware["sub"] = label
        if boot is None and position == "MAIN":
            self._boot = bootrom.H8Boot(bytes(self.main.cpu.mem[0:0x100000]))
        elif boot is None and position == "SUB":
            self._boot = bootrom.RXBoot(self.sub.cpu.peek(bootrom.RXBoot.BASE, bootrom.RXBoot.SIZE))
        self.switch = position

    def boot_device(self):
        """The boot program the USB port reaches: with the switch in MAIN and power applied."""
        return getattr(self, "_boot", None) if self.battery else None

    def reset(self):
        """Battery out and in again: both CPUs restart from their reset vectors with cleared RAM
        and on-chip registers; the EEPROM, the SD card and the clock are kept.  No key is down
        and no jack contact is closed."""
        main, sub = self.main, self.sub
        main.save_nvram()
        for name in KEYMAP.values():
            self.board.key(name, False)
        self._jacks_idle()
        main.power_key(False)
        self._edges.clear()
        main.reset()
        self.board.reset()
        sub.reset()
        self.peripherals.rebind(sub)
        main.held = sub.held = not self.battery

    # ---- outputs ------------------------------------------------------
    def lcd_rgb(self):
        return self.sub.lcd.rgb().tobytes()

    _LED_RGB = ((255, 40, 30), (40, 230, 90), (40, 110, 255))        # red, green, blue element lit

    def leds(self):
        """The TX/BUSY indicators and the white LED, from the lines MAIN drives
        (ft5dmain.board.Board.leds)."""
        lit = self.board.leds() if self.battery and self.board.power_hold else {}
        out = {"STROBE": (255, 255, 255) if lit.get("LIGHT") else (0, 0, 0)}
        for band in "AB":
            on = lit.get(band, (False, False, False))
            out["BUSY_" + band] = tuple(min(255, sum(c[i] for c, f in zip(self._LED_RGB, on) if f))
                                        for i in range(3))
        return out

    def audio_out(self, n):
        return self.rf.audio(n).astype("<i2").tobytes()

    def mic_in(self, samples):
        self.rf.mic(samples)

    def set_signals(self, signals):
        self.signals = list(signals)
        self.rf.set_signals(self.signals)

    def set_antenna(self, band, loss_db):
        self.antenna[band] = loss_db
        self.rf.set_antenna(band, loss_db)

    def tx_state(self):
        return self.rf.tx_state()

    def tx_envelope(self):
        """Remove and return the carrier's on/off transitions since the last call:
        [(virtual seconds, carrier on), ...] in order (RfModel.tx_envelope)."""
        return self.rf.tx_envelope()

    def tone_envelope(self):
        """Remove and return the on/off transitions of the firmware's two-tone generator since
        the last call, like tx_envelope() (RfModel.tone_envelope): the CW mod's keyed tone."""
        return self.rf.tone_envelope()

    def status(self):
        on = bool(self.board.power_hold) and self.battery
        return {"on": on,
                # LCD lamp level MAIN sets on its DAC (full = brightness 6); dark while the
                # panel is off.  The page dims the picture by it.
                "backlight": self.board.backlight() if on and self.sub.lcd.display_on else 0.0,
                "battery": self.battery,
                "firmware": dict(self.firmware),
                "jacks": dict(self._jacks),
                "peripherals": self.peripherals.status(),
                "receivers": self.rf.receivers(),
                "note": "real MAIN and SUB firmware; RF, audio, GPS, SD and Bluetooth are stand-ins"}

    def serial_out(self):
        out, self._data = bytes(self._data), bytearray()
        return out

    def serial_in(self, data):
        self.main.sci[4].feed(bytes(data))

    def erase_settings(self):
        """Blank the EEPROM (all FF, as a new part).  At the next power-on the firmware writes
        its defaults and asks for the call sign."""
        import ctypes
        ctypes.memset(self.main.nvram, 0xFF, len(self.main.nvram))
        self.main.save_nvram()

    def insert_sd(self, path):
        self.peripherals.insert_sd(path)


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
    import argparse
    import time
    ap = argparse.ArgumentParser(description="Run the FT5DR co-simulation: switch on, run, print the link traffic.")
    ap.add_argument("seconds", nargs="?", type=float, default=8,
                    help="virtual seconds to run after switching on (default 8)")
    ap.add_argument("--screenshot", metavar="PNG", help="save the LCD at the end (twice life size)")
    ap.add_argument("--fresh", action="store_true",
                    help="start from a blank settings EEPROM (a new radio); nothing is saved")
    ap.add_argument("--nvram", metavar="FILE",
                    help="start from a copy of this EEPROM image; nothing is saved (default: the saved state, loaded and saved)")
    ap.add_argument("--main-image", metavar="FILE", help="MAIN firmware image to run instead of FT5D_MAIN_v1.21.bin")
    ap.add_argument("--sub-image", metavar="FILE", help="SUB firmware image to run instead of FT5D_SUB_v1.10.bin")
    a = ap.parse_args()
    nv = b"" if a.fresh else open(a.nvram, "rb").read() if a.nvram else None
    r = Radio(nvram=nv, log=True, main_image=a.main_image, sub_image=a.sub_image)
    t0 = time.time()
    r.step(1.0)
    r.power_key(True); r.step(1.5); r.power_key(False)
    why = r.step(a.seconds)
    print(f"ran {r.now:.1f} virtual s in {time.time() - t0:.1f} s; stopped={why}")
    for t, d, buf in frames(r.log)[:80]:
        print(f"[{t:9.4f}] {d} [{len(buf)}] {buf[:48].hex(' ')}{' ...' if len(buf) > 48 else ''}")
    print("bursts:", len(frames(r.log)))
    if a.screenshot:
        r.sub.lcd.save(a.screenshot, scale=2)
        print("screenshot ->", a.screenshot)
