#!/usr/bin/env python3
"""Test of system/rfmodel.py against the real MAIN and SUB firmware.

    nix develop -c python3 system/t_rfmodel.py [--png DIR]

Boots the co-simulation from system/testdata/defaults.nv (the firmware's own defaults, VFO A
145.000 MHz, VFO B 433.000 MHz, with a call sign patched in at EEPROM 0xD006 so that the
"enter your call sign" prompt is skipped) and measures, on the Radio's own RfModel:

  1. the frequencies the model derives from the PLL words;
  2. with nothing on the air: S-meter 0 in the F1 00 screen frame, squelch closed, silence;
  3. with an FM carrier on receiver A's frequency: the firmware's S-meter field rises, it opens
     the audio gate, and the speaker carries the modulating tone (nothing but the signal is
     needed for that: no volume change, no transmission);
  4. the same on receiver B; a signal 25 kHz off opens nothing;
  5. PTT: tx_state reports band, frequency, power and the mic tone; no receive audio meanwhile;
  6. a key press: the beep (TMR3 square wave) is heard at the pitch the firmware programmed.
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cosim                         # noqa: E402
from rfmodel import AUDIO_RATE       # noqa: E402

STEP = 0.02
fails = []


def check(name, ok, detail=""):
    print(f"{'ok  ' if ok else 'FAIL'} {name}{'  -- ' + str(detail) if detail else ''}")
    if not ok:
        fails.append(name)


def main():
    png = sys.argv[sys.argv.index("--png") + 1] if "--png" in sys.argv else None
    nv = open(os.path.join(HERE, "testdata", "defaults.nv"), "rb").read()
    r = cosim.Radio(nvram=nv, log=True)
    rf = r.rf
    r.main.set_pin("F", 7, 0)        # PTT released: the firmware's scanner (0x1068E) takes PF7 high as pressed
    audio = []

    def run(seconds, mic=None):
        for _ in range(int(round(seconds / STEP))):
            if mic is not None:
                n = int(STEP * AUDIO_RATE)
                t = (run.mic_n + np.arange(n)) / AUDIO_RATE
                run.mic_n += n
                rf.mic((mic(t) * 32767).astype(np.int16))
            why = r.step(STEP)               # (calls rf.update)
            if why:
                raise SystemExit(why)
            audio.append(rf.audio(1 << 16))
    run.mic_n = 0

    def heard(seconds):
        """(rms, strongest frequency) of the last `seconds` of speaker audio."""
        x = np.concatenate(audio)[-int(seconds * AUDIO_RATE):].astype(np.float64)
        rms = float(np.sqrt(np.mean(x * x))) if len(x) else 0.0
        spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
        return rms, float(np.argmax(spec[1:]) + 1) * AUDIO_RATE / len(x)

    def smeter():
        """S-meter fields of the last complete F1 00 frame MAIN sent (payload offsets 93 and 169)."""
        buf = bytes(b for _, d, b in r.log if d == "M>S")
        i = buf.rfind(b"\xf1\x00")
        while i >= 0:
            if (sum(buf[i:i + 4]) & 0xFFFF) == int.from_bytes(buf[i + 4:i + 6], "big") and len(buf) >= i + 6 + 170:
                return buf[i + 6 + 93], buf[i + 6 + 169]
            i = buf.rfind(b"\xf1\x00", 0, i)
        return None

    def shot(name):
        if png:
            r.sub.lcd.save(os.path.join(png, name), scale=2)

    run(1.0)
    r.power_key(True); run(1.5); r.power_key(False)
    rms, f = heard(1.3)              # the two notes of the power-on beep end 1.5 s after the start
    check("power-on beep at the speaker", rms > 300 and 400 < f < 1500, (rms, f))
    run(4.0)
    rx = rf.receivers()
    print("receivers:", rx)
    check("MAIN shows the dual-band screen (F1 00)", smeter() is not None)
    check("receiver A tuned to 145.000 MHz from the PLL words", rx["A"]["hz"] == 145_000_000, rx["A"])
    check("receiver B tuned to 433.000 MHz from the PLL words", rx["B"]["hz"] == 433_000_000, rx["B"])

    # nothing on the air
    run(1.0)
    rms, _ = heard(0.5)
    check("no signal: S-meters 0", smeter() == (0, 0), smeter())
    check("no signal: squelch closed, speaker silent", rms == 0 and not rf.receivers()["A"]["squelch_open"], rms)
    shot("rf-idle.png")

    # FM carrier with a 1 kHz tone on A
    rf.set_signals([{"hz": 145_000_000, "dbm": -80, "mod": "fm", "tone_hz": 1000, "dev_hz": 3000}])
    run(1.5)
    rms, f = heard(0.5)
    sa = smeter()
    print("A signal:", rf.receivers()["A"], "S fields", sa, "audio rms %.0f peak %.0f Hz" % (rms, f))
    check("signal on A: firmware S-meter field rises", sa[0] >= 9 and sa[1] == 0, sa)
    check("signal on A: firmware opened A's squelch and audio gate",
          rf.receivers()["A"]["squelch_open"] and rf.receivers()["A"]["audio"], rf.receivers()["A"])
    check("signal on A: volume DAC set by the firmware itself", rf.receivers()["A"]["volume"] > 0)
    check("signal on A: 1 kHz tone at the speaker", rms > 500 and abs(f - 1000) < 20, (rms, f))
    shot("rf-signal-a.png")

    # weaker, and on B
    rf.set_signals([{"hz": 433_000_000, "dbm": -105, "mod": "fm", "tone_hz": 400, "dev_hz": 3000}])
    run(1.5)
    rms, f = heard(0.5)
    sb = smeter()
    print("B signal:", rf.receivers()["B"], "S fields", sb, "audio rms %.0f peak %.0f Hz" % (rms, f))
    check("signal on B: A's S-meter back to 0, B's partly up", sb[0] == 0 and 1 <= sb[1] <= 9, sb)
    check("signal on B: 400 Hz tone at the speaker", rms > 300 and abs(f - 400) < 20, (rms, f))
    shot("rf-signal-b.png")

    # adjacent channel
    rf.set_signals([{"hz": 145_025_000, "dbm": -80, "mod": "fm", "tone_hz": 1000, "dev_hz": 3000}])
    run(1.5)
    rms, _ = heard(0.5)
    check("signal 25 kHz off: nothing", smeter() == (0, 0) and rms == 0, (smeter(), rms))

    # transmit
    check("receive: tx_state is {'tx': False}", rf.tx_state() == {"tx": False}, rf.tx_state())
    rf.set_signals([{"hz": 145_000_000, "dbm": -80, "mod": "fm", "tone_hz": 1000, "dev_hz": 3000}])
    r.main.set_pin("F", 7, 1)
    run(3.0, mic=lambda t: 0.5 * np.sin(2 * np.pi * 1200 * t))
    tx = rf.tx_state()
    rms, _ = heard(0.5)
    print("tx_state:", tx, "DACs:", {k: hex(v) for k, v in sorted(r.board.dac.items()) if v})
    check("PTT: transmitting on A at 145.000 MHz", tx.get("tx") and tx.get("band") == "A" and tx.get("hz") == 145_000_000, tx)
    check("PTT: power from the power DAC", 0.2 <= tx.get("watts", 0) <= 5.5, tx.get("watts"))
    check("PTT: mic tone and deviation reported", tx.get("tone_hz") and abs(tx["tone_hz"] - 1200) < 10 and 2000 < tx["dev_hz"] <= 5000, tx)
    check("PTT: receiver silent while transmitting", rms == 0, rms)
    shot("rf-tx.png")
    r.main.set_pin("F", 7, 0)
    run(1.5)
    rms, f = heard(0.5)
    check("PTT released: back on receive, signal heard again", rf.tx_state() == {"tx": False} and rms > 500 and abs(f - 1000) < 20,
          (rf.tx_state(), rms, f))

    # key beep: A/B twice (operating band to B and back), with nothing on the air
    rf.set_signals([])
    run(1.0)
    for _ in range(2):
        n0 = sum(len(a) for a in audio)
        r.key("A_B", True); run(0.16); r.key("A_B", False); run(0.5)
        x = np.concatenate(audio)[n0:].astype(np.float64)
        loud = np.flatnonzero(np.abs(x) > 1000)
        beep = x[loud[0]:loud[-1] + 1] if len(loud) else np.zeros(2)
        spec = np.abs(np.fft.rfft(beep * np.hanning(len(beep)), 1 << 17))
        f = float(np.argmax(spec)) * AUDIO_RATE / (1 << 17)
        tcora = r.main.io[0xFFFEC4] << 8 | r.main.io[0xFFFEC5]      # what the firmware left in TMR2/3
        want = 16e6 / 64 / (2 * (tcora + 1))
        print("key beep: %.0f ms at %.1f Hz (TCORA %d: %.1f Hz)" % (len(beep) / AUDIO_RATE * 1e3, f, tcora, want))
        check("key beep heard at the programmed pitch", 0.08 < len(beep) / AUDIO_RATE < 0.14 and abs(f - want) < 5,
              (len(beep), f, want))
    run(0.5)
    check("after the beep: silence again", heard(0.3)[0] == 0, heard(0.3))

    print("FAILED: " + ", ".join(fails) if fails else "all passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
