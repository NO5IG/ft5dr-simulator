#!/usr/bin/env python3
"""Tests of the CW mod on the real MAIN and SUB firmware in co-simulation.

    nix develop -c make -C mods/cw test                 everything, scenarios in parallel
    nix develop -c python3 mods/cw/t_cw.py NAME ...     single scenarios (after make)

Scenarios (each boots its own radio from system/testdata/defaults.nv; nothing is written to disk):

    stock       CW off: PTT is FM voice, MONI and SQL work, BACK short rejects, mode beeps,
                digital mode refuses CW
    straight15, straight20, straight25
                "CQ CQ DE N0CALL K" hand-keyed on the PTT line, decoded from the carrier;
                element timing; unmodulated; back to receive.  straight20 also: sidetone,
                key beep afterwards, FSK_EN / R8 restored for the next FM transmission
    iambic      dit / dah strings, squeeze, letters, speeds, MONI / SQL / RxD4, SCI4
    refuse      out of band (TX inhibit), time-out timer, power off in the middle of an element
    mcw         the CW_MCW=1 image: carrier up for the over, keyed 700 Hz tone
    ctcss       with sub-tone encode configured: FM carries it, CW does not

The transmitter is observed through system/rfmodel.py: tx_envelope() gives every carrier
transition with the firmware's clock (0.25 ms steps), tx_state() the deviation and tone.
Keys are driven in exact 1 ms steps of virtual time.
"""
import sys

from cwlib import *                              # noqa: F401,F403
import morse

TEXT = "CQ CQ DE N0CALL K"
RED = (255, 40, 30)
SIGNAL = [{"hz": 145_000_000, "dbm": -80, "mod": "fm", "tone_hz": 1000, "dev_hz": 3000}]


def result(name, **kv):
    """A line the README's tables are made from."""
    print("RESULT " + name + " " + " ".join(f"{k}={v}" for k, v in kv.items()), flush=True)


def ms(x):
    return round(x * 1e3, 2)


def beep_pattern(g, seconds):
    """[(milliseconds, Hz), ...] of the notes in the last `seconds` of speaker audio."""
    x = np.concatenate(g.audio).astype(np.float64)[-int(seconds * AUDIO_RATE):]
    fr, notes, start = 80, [], None
    loud = [np.sqrt(np.mean(x[i:i + fr] ** 2)) > 50 for i in range(0, len(x) - fr, fr)]
    for i, on in enumerate(loud + [False]):
        if on and start is None:
            start = i
        elif not on and start is not None:
            w = x[start * fr:i * fr]
            zc = int(np.sum((w[:-1] < 0) & (w[1:] >= 0)))
            notes.append((round((i - start) * fr * 1000 / AUDIO_RATE), round(zc * AUDIO_RATE / len(w))))
            start = None
    return notes


def audio_slice(g, t0, t1):
    x = np.concatenate(g.audio).astype(np.float64)
    a0 = g.audio_t0()
    return x[max(0, int((t0 - a0) * AUDIO_RATE)):max(0, int((t1 - a0) * AUDIO_RATE))]


def rms(x):
    return float(np.sqrt(np.mean(x * x))) if len(x) else 0.0


def peak_hz(x):
    """Frequency of the strongest component (zero-padded FFT, 1 Hz bins)."""
    if len(x) < 64:
        return 0.0
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x)), AUDIO_RATE))
    return float(np.argmax(spec[20:]) + 20)


def compare(sent, env, tol_ms, what):
    """Keyed elements against carrier elements.  Returns statistics (ms) or None."""
    els = morse.elements(env)
    if not check(f"{what}: one carrier element per keyed element", len(els) == len(sent), (len(sent), len(els))):
        return None
    err = [ms(e[1] - s[1]) for s, e in zip(sent, els)]
    lat = [ms(e[0] - s[0]) for s, e in zip(sent, els)]
    gap_err = [ms((e2[0] - (e1[0] + e1[1])) - (s2[0] - (s1[0] + s1[1])))
               for (s1, e1), (s2, e2) in zip(zip(sent, els), zip(sent[1:], els[1:]))]
    st = {"n": len(els), "first_err": err[0], "max_err": max(err, key=abs), "mean_err": round(float(np.mean(err)), 3),
          "lat_min": min(lat), "lat_max": max(lat), "gap_err_max": max(gap_err, key=abs) if gap_err else 0}
    check(f"{what}: every on-time within {tol_ms} ms of the keyed time", max(abs(e) for e in err) <= tol_ms, st)
    check(f"{what}: no carrier outside the elements (each starts 0-20 ms after its key-down, none extra)",
          0 <= st["lat_min"] and st["lat_max"] <= 20, (st["lat_min"], st["lat_max"]))
    return st


def back_to_receive(g, what, signal=True):
    m = g.mem
    check(f"{what}: receiving again (tx_state, FF94C0 = 0, virtual PTT up, scanner idle)",
          g.rf.tx_state() == {"tx": False} and m[0xFF94C0] == 0 and g.var("vptt") == 0 and g.var("state") == 0
          and m[0xFFA9F0] == 1, (g.rf.tx_state(), m[0xFF94C0], g.var("vptt"), g.var("state"), m[0xFFA9F0]))
    check(f"{what}: the firmware's release path ran: screen frame F1 00, TX LED off",
          g.screen()[:2] == b"\xf1\x00" and g.r.leds()["BUSY_A"] != RED, (g.screen()[:2].hex(), g.r.leds()["BUSY_A"]))
    if signal:
        r, f = g.heard(0.3)
        check(f"{what}: receive audio is back (1 kHz from the signal on 145.000)", r > 500 and abs(f - 1000) < 20, (round(r), round(f)))


def fm_voice(g, what):
    """A stock FM transmission with a 1200 Hz microphone tone; returns tx_state in the middle."""
    g.env.clear()
    g.mic_tone = 1200
    g.ptt(True); g.run(1.0, 0.01)
    tx = g.rf.tx_state()
    g.run(0.5, 0.01)
    g.ptt(False); g.run(0.8, 0.01)
    g.mic_tone = None
    els = morse.elements(g.env)
    check(f"{what}: PTT gives one continuous carrier on 145.000 MHz", len(els) == 1 and 1.45 < els[0][1] < 1.55
          and tx.get("hz") == 145_000_000 and tx.get("carrier"), (len(els), els[:2], tx))
    check(f"{what}: FM, modulated by the microphone (1200 Hz, deviation > 1 kHz), R8 = 041F (FSK_EN)",
          tx.get("mode") == "FM" and (tx.get("dev_hz") or 0) > 1000 and abs((tx.get("tone_hz") or 0) - 1200) < 10
          and g.rf.rx["A"].regs.get(8) == 0x041F, (tx, hex(g.rf.rx["A"].regs.get(8, 0))))
    check(f"{what}: receiving again afterwards", g.rf.tx_state() == {"tx": False} and g.mem[0xFF94C0] == 0)
    return tx


# =============================================================================================
def stock():
    g = Rig(); g.boot(); m = g.mem
    check("boots to the VFO screen, CW off", g.screen()[:2] == b"\xf1\x00" and g.var("mode") == 0, g.screen()[:2].hex())
    t0, n0, i0 = g.now, g.ticks(), g.r.main.irq_counts[110]
    f0 = m[0xFF94B8]
    g.run(2.0, 0.02)
    n = g.ticks() - n0
    check("tick: 1000 interrupts a second, the firmware's handler gets every fifth",
          abs(n / (g.now - t0) - 1000) < 2 and g.r.main.irq_counts[110] - i0 == n and m[0xFF94B8] <= 2, (n, g.now - t0))
    fm_voice(g, "CW off")
    g.press("BACK", 0.2, 0.8)
    p = beep_pattern(g, 1.0)
    check("CW off: BACK short is still 'not accepted' (triple reject beep), mode stays off",
          g.var("mode") == 0 and len(p) == 3 and all(abs(f - 800) < 100 for _, f in p), p)

    # the mode key and its announcements; the mode label on the LCD
    lcd = lambda: np.frombuffer(g.r.lcd_rgb(), dtype=np.uint8).reshape(240, 320, 3).astype(int)
    g.run(3.0, 0.02)
    label0 = g.screen()[6 + 89]
    pats = {}
    for want, name in ((1, "STRAIGHT"), (2, "IAMBIC"), (0, "OFF")):
        lcd0 = lcd()
        before, count0 = g.var("mode"), g.var("count")
        g.r.key("BACK", True); g.run(1.3, 0.01)
        held = g.var("mode")
        g.r.key("BACK", False); g.run(0.9, 0.01)
        pats[name] = beep_pattern(g, 2.2)
        check(f"BACK held 1.3 s: nothing while the key is down, mode {name} on release, one change",
              held == before and g.var("mode") == want and g.var("count") == count0 + 1, (before, held, g.var("mode"), g.var("count")))
        result("beep", mode=name, notes=str(pats[name]).replace(" ", ""))
        f, d = g.screen(), np.argwhere(np.abs(lcd() - lcd0).sum(axis=2) > 0)
        box = (int(d[:, 1].min()), int(d[:, 0].min()), int(d[:, 1].max()), int(d[:, 0].max())) if len(d) else None
        inside = box is not None and box[0] >= 280 and box[1] >= 40 and box[3] <= 70
        lit = int((lcd()[40:70, 285:320].sum(axis=2) > 100).sum())
        if want == 1:
            check(f"{name}: band A's mode label is blanked (frame F1 00 payload 89 = FF, was {label0:02X}): no pixel lit there, the LCD changes nowhere else",
                  f[:2] == b"\xf1\x00" and f[6 + 89] == 0xFF and inside and lit == 0, (f[6 + 89], box, lit))
            result("lcd", mode=name, changed_box=str(box).replace(" ", ""), lit_pixels=lit)
        elif want == 2:
            check("IAMBIC: label still blank, LCD unchanged", f[6 + 89] == 0xFF and box is None and lit == 0, (f[6 + 89], box, lit))
        else:
            check("OFF: the mode label is back, the LCD changes only there", f[6 + 89] == label0 and inside and lit > 0, (f[6 + 89], box, lit))
    check("three different announcements: STRAIGHT one beep (1302 Hz), IAMBIC two beeps, OFF two tones falling",
          len(pats["STRAIGHT"]) == 1 and abs(pats["STRAIGHT"][0][1] - 1302) < 40
          and len(pats["IAMBIC"]) == 2 and abs(pats["IAMBIC"][0][1] - pats["IAMBIC"][1][1]) < 40
          and len(pats["OFF"]) == 2 and pats["OFF"][0][1] > pats["OFF"][1][1] + 200, pats)

    g.r.key("MONI", True); g.run(0.6, 0.01)
    a = g.rf.receivers()["A"]
    r, _ = g.heard(0.3)
    g.r.key("MONI", False); g.run(0.6, 0.01)
    check("CW off: MONI opens the squelch (noise at the speaker), closed again on release",
          a["squelch_open"] and r > 300 and not g.rf.receivers()["A"]["squelch_open"], (a["squelch_open"], round(r)))
    g.r.key("SQL", True); g.run(0.3, 0.01)
    v = m[0xFFBC28]
    g.r.key("SQL", False); g.run(1.0, 0.01)
    check("CW off: SQL key is seen by the firmware (FFBC28 bit 6 while held)", v & 0x40 and not m[0xFFBC28] & 0x40, (hex(v), hex(m[0xFFBC28])))

    # digital mode: no CW.  With the default settings band A is in AMS (FF8D20 = 2) and the
    # firmware's choice FF8EB6 is 4 (FM); below 4 means digital.  The test holds FF8EB6 at 2.
    def digital(seconds):
        for _ in range(int(round(seconds / 0.01))):
            m[0xFF8EB6] = 2
            g.run(0.01, 0.01)
    check("defaults: band A in AMS, analogue chosen", (m[0xFF8D20], m[0xFF8EB6]) == (2, 4), (m[0xFF8D20], m[0xFF8EB6]))
    g.r.key("BACK", True); digital(1.3); g.r.key("BACK", False); digital(0.9)
    p = beep_pattern(g, 2.2)
    check("band in digital mode (AMS choice FF8EB6 = 2): BACK held is refused with the reject beep, CW stays off",
          g.var("mode") == 0 and len(p) == 3 and all(abs(f - 800) < 100 for _, f in p), (g.var("mode"), p))
    m[0xFF8EB6] = 4
    check("analogue again: CW can be switched on", g.cw_mode(1))
    digital(0.1)
    g.ptt(True); digital(0.3)
    check("CW on and the band turned digital since: the key does not transmit",
          m[0xFF94C0] == 0 and g.var("vptt") == 0 and g.rf.tx_state() == {"tx": False}, (m[0xFF94C0], g.var("state")))
    g.ptt(False); digital(0.2)
    g.r.key("BACK", True); digital(1.3); g.r.key("BACK", False); digital(0.9)
    check("... and BACK held switches CW off instead of going on to IAMBIC", g.var("mode") == 0, g.var("mode"))
    m[0xFF8EB6] = 4
    g.run(0.5, 0.01)
    fm_voice(g, "after CW was on and off again")
    check("neither CPU stopped", g.r.main.stopped is None and g.r.sub.stopped is None)


# =============================================================================================
def straight(wpm):
    g = Rig(); g.boot(); m = g.mem
    check("STRAIGHT mode on", g.cw_mode(1) and g.var("dit") == 60 and g.word(0x18) == 420, (g.var("mode"), g.var("dit"), g.word(0x18)))
    tol = 2.0                                    # the spread of the key-to-carrier delay, see README

    if wpm == 20:
        # ---- sidetone, with no signal on the air so that the speaker is otherwise silent
        g.audio.clear(); g.env.clear()
        g.audio.append(np.zeros(int(round(g.now * AUDIO_RATE)), dtype=np.int16))    # keep time alignment simple
        amp_log = []
        hook = g.r.main.port_hooks.get("A")

        def amp_watch(old, new):
            if (old ^ new) & 4:
                amp_log.append((g.r.main.now, bool(new & 4)))
            hook(old, new)
        g.r.main.on_port("A", amp_watch)
        sent = g.key_seq(morse.encode("ET", 20) + [(False, 0.18), (True, 0.18)], g.ptt, tail=1.2)
        g.r.main.on_port("A", hook)
        els = morse.elements(g.env)
        check("sidetone run: 3 elements", len(els) == 3, len(els))
        on = [audio_slice(g, t + 0.004, t + d - 0.004) for t, d, _ in els]
        off = [audio_slice(g, t + d + 0.006, t + d + gap - 0.006) for t, d, gap in els if gap]
        after = audio_slice(g, els[-1][0] + els[-1][1] + 0.006, g.now)
        f = [peak_hz(x) for x in on]
        check("sidetone: speaker carries about 700 Hz while the carrier is keyed",
              all(rms(x) > 500 for x in on) and all(abs(v - 698) < 12 for v in f), ([round(rms(x)) for x in on], f))
        check("sidetone: silent between elements and after the last one",
              all(rms(x) < 20 for x in off) and rms(after) < 20, ([round(rms(x), 1) for x in off], round(rms(after), 1)))
        amp = [(ms(t - els[0][0]), o) for t, o in amp_log]
        check("speaker amplifier: on for the session, off after the hang time", [o for _, o in amp] == [True, False], amp)
        check("beep timer stopped, amplifier request released (TCSR_3 output off, FFA9E9 bit 2 clear)",
              m[0xFFFEC3] & 3 == 0 and m[0xFFA9E9] & 0x0C == 0, (hex(m[0xFFFEC3]), hex(m[0xFFA9E9])))
        result("sidetone", hz=round(float(np.mean(f)), 1), rms_on=round(float(np.mean([rms(x) for x in on]))),
               rms_gap=round(max(rms(x) for x in off), 1), amp_on_ms=amp[0][0], amp_off_ms=amp[-1][0])
        back_to_receive(g, "after the sidetone run", signal=False)
        g.press("BACK", 0.2, 0.8)
        p = beep_pattern(g, 1.0)
        check("a normal key beep still works afterwards (BACK short: triple reject beep)",
              len(p) == 3 and all(abs(v - 800) < 100 for _, v in p), p)

    # ---- the message, with a signal on the frequency (so receive audio must come back)
    g.r.set_signals(SIGNAL); g.run(1.0, 0.01)
    r0, f0 = g.heard(0.3)
    check("before keying: receiving the 1 kHz signal", r0 > 500 and abs(f0 - 1000) < 20, (round(r0), round(f0)))
    g.env.clear()
    g.mic_tone = 1200                              # a loud microphone the whole time
    keying = morse.encode(TEXT, wpm)
    probes = []
    sent = []
    for i, (down, sec) in enumerate(keying):
        g.ptt(bool(down))
        t = g.now
        half = round(sec / 2 / SLICE) * SLICE
        g.run(half)
        if i >= 2:
            probes.append((bool(down), g.rf.tx_state(), m[0xFFA9A3], g.r.leds()["BUSY_A"]))
        g.run(sec - half)
        if down:
            sent.append((t, g.now - t))
    g.ptt(False)
    g.run(1.2)
    g.mic_tone = None
    got = morse.decode(g.env)
    check(f"{wpm} WPM: carrier envelope decodes to {TEXT!r} (speed estimated by the decoder)", got == TEXT, repr(got))
    st = compare(sent, g.env, tol, f"{wpm} WPM")
    dn = [p for p in probes if p[0]]
    up = [p for p in probes if not p[0]]
    check("key down: carrier on 145.000 MHz, unmodulated (dev_hz 0, no tone) despite the microphone, mic gain 0",
          all(p[1].get("carrier") and p[1].get("hz") == 145_000_000 and p[1].get("dev_hz") == 0 and p[1].get("tone_hz") is None
              and p[2] == 0 for p in dn), dn[:1])
    in_tx = [p for p in up if p[1].get("tx")]
    check("key up inside the over: the firmware is still in transmit (LED red) with the carrier off",
          in_tx and all(p[1].get("carrier") is False and p[3] == RED for p in in_tx), (len(in_tx), len(up), in_tx[:1]))
    back_to_receive(g, f"{wpm} WPM, after the hang time")
    last = morse.elements(g.env)[-1]
    if st:
        result("straight", wpm=wpm, elements=st["n"], sessions=g.var("sess") - (1 if wpm == 20 else 0), first_err_ms=st["first_err"],
               max_err_ms=st["max_err"], mean_err_ms=st["mean_err"], latency_ms=f"{st['lat_min']}..{st['lat_max']}",
               gap_err_max_ms=st["gap_err_max"], decoded=got.replace(" ", "_"))
    check("R8 of register set F1 was left at 001F (FSK_EN clear); receive runs on set F2",
          g.rf.rx["A"].regs.get(8) == 0x001F and g.rf.rx["A"].regs.get(0, 0) & 0x40, {k: hex(v) for k, v in g.rf.rx["A"].regs.items() if k in (0, 8, 24)})

    if wpm == 20:
        # a single short element after idle, and the very first transmission is not special
        g.env.clear()
        sent = g.key_seq([(True, 0.030)], g.ptt, tail=1.0)
        st = compare(sent, g.env, tol, "single 30 ms element after idle")
        # shorter than the transmitter's start-up: still sent whole
        g.env.clear()
        sent = g.key_seq([(True, 0.006)], g.ptt, tail=1.0)
        st2 = compare(sent, g.env, tol, "single 6 ms element (shorter than the start-up time)")
        if st and st2:
            result("short", err30_ms=st["first_err"], lat30_ms=st["lat_min"], err6_ms=st2["first_err"], lat6_ms=st2["lat_min"])
        # contact bounce: 1 ms chatter at both edges
        g.env.clear()
        bounce = [(True, .001), (False, .001), (True, .001), (False, .001), (True, .060), (False, .001), (True, .001), (False, .001)]
        g.key_seq(bounce, g.ptt, tail=1.0)
        els = morse.elements(g.env)
        check("bouncing contact (1 ms chatter on both edges of a 60 ms dit): one clean element",
              len(els) == 1 and abs(els[0][1] - 0.062) < 0.004, [ms(e[1]) for e in els])
        # CW off again: FM as before, R8 rewritten by the firmware
        check("CW off again", g.cw_mode(0))
        g.r.set_signals([])
        fm_voice(g, "CW off after CW transmissions")
    check("neither CPU stopped", g.r.main.stopped is None and g.r.sub.stopped is None)


# =============================================================================================
def iambic():
    g = Rig(); g.boot(); m = g.mem
    sci4 = g.r.main.sci[4]
    print(f"     (SCR4 after boot with the default settings: {m[0xFFFE92]:#04x}; the test switches the receiver on)")
    sci4.r[2] |= 0x50                              # RIE | RE, as the firmware's SCI4 set-up 0x46F7A leaves them
    scr0 = sci4.r[2]
    rxi0 = g.r.main.irq_counts[sci4.rxi]
    g.r.serial_in(b"\x55"); g.run(0.05)
    check("before: the DATA jack's receiver takes a byte (SCR4 RIE | RE set, RXI interrupt)",
          scr0 & 0x50 == 0x50 and not sci4.rx and g.r.main.irq_counts[sci4.rxi] == rxi0 + 1, (hex(scr0), len(sci4.rx)))
    check("IAMBIC mode on", g.cw_mode(2))
    check("IAMBIC: SCI4 receive off (SCR4 RIE and RE clear)", sci4.r[2] & 0x50 == 0 and sci4.r[2] | 0x50 == scr0, hex(sci4.r[2]))
    side = {"sq": False, "bc28": 0, "aa38": 0, "a9f1": m[0xFFA9F1]}
    frame0 = g.screen()

    def watch():
        side["sq"] |= g.rf.receivers()["A"]["squelch_open"]
        side["bc28"] |= m[0xFFBC28]
        side["aa38"] |= m[0xFFAA38] & 1

    def hold(keys, seconds, tail=1.0):
        """Close the named inputs for `seconds`, then release; returns the carrier elements."""
        g.env.clear()
        for k in keys:
            k(True)
        for _ in range(int(round(seconds / 0.01))):
            g.run(0.01); watch()
        for k in keys:
            k(False)
        g.run(tail); watch()
        return morse.elements(g.env)

    moni = lambda d: g.r.key("MONI", d)
    sql = lambda d: g.r.key("SQL", d)
    pf7, rxd = g.ptt, g.rxd

    def timing(els, what, dit, kinds):
        on = [ms(e[1]) for e in els]
        gaps = [ms(e[2]) for e in els if e[2] is not None]
        want = [dit * (3 if k == "-" else 1) for k in kinds]
        ok = len(on) == len(want) and all(abs(a - b) <= 1.5 for a, b in zip(on, want)) and all(abs(x - dit) <= 1.5 for x in gaps)
        check(what, ok, f"on {on} gaps {gaps}")
        if ok:
            err = [a - b for a, b in zip(on, want)] + [x - dit for x in gaps]
            return round(max(err, key=abs), 2)

    for dit, wpm in ((60, 20), (80, 15), (40, 30), (48, 25)):
        g.poke("dit", dit)
        n = int(0.62 * 1000 / (2 * dit)) + 1          # elements started within 620 ms
        e1 = timing(hold([moni], 0.62), f"{wpm} WPM: dit paddle (MONI) held 620 ms: {n} dits of {dit} ms, spaces {dit} ms, the last one completed",
                    dit, "." * n)
        n = int(1.0 * 1000 / (4 * dit)) + 1
        e2 = timing(hold([sql], 1.0), f"{wpm} WPM: dah paddle (SQL) held 1 s: {n} dahs of {3 * dit} ms (3:1), spaces {dit} ms", dit, "-" * n)
        # squeeze: alternate, starting with the dit; released in a dah -> mode B adds a dit
        t_rel = 9.5 * dit                            # . - . -  : the second dah runs from 8 to 11 dits
        els = hold([pf7, rxd], t_rel / 1000)
        e3 = timing(els, f"{wpm} WPM: squeeze (PTT line + RxD4) released in the 2nd dah: . - . - and one more dit (mode B)", dit, ".-.-.")
        result("iambic", wpm=wpm, dit_ms=dit, dits_err_ms=e1, dahs_err_ms=e2, squeeze_err_ms=e3)
    g.poke("dit", 60)
    check("dah on RxD4 alone (P6.1 low): dahs", [round(e[1] / 0.06) for e in hold([rxd], 0.5)] == [3, 3, 3], "")
    check("dit on the PTT line alone: dits", [round(e[1] / 0.06) for e in hold([pf7], 0.3)] == [1, 1, 1], "")

    def letter(events, name):
        """events: [(ms, input, closed)], sorted; plays them and decodes the carrier at 20 WPM."""
        g.env.clear()
        t = 0
        for at, k, d in events:
            g.run((at - t) / 1000); t = at
            k(d)
        g.run(1.3); watch()
        got = morse.decode(g.env, wpm=20)
        check(f"paddle sequence for {name}: decoded {got!r}", got == name, [ms(e[1]) for e in morse.elements(g.env)])

    # dit 60 ms.  C: dah first, squeeze, let go during the second dah (mode B supplies the last dit)
    letter([(0, rxd, True), (40, pf7, True), (450, rxd, False), (450, pf7, False)], "C")
    letter([(0, pf7, True), (20, rxd, True), (40, pf7, False), (160, rxd, False)], "A")
    letter([(0, rxd, True), (60, pf7, True), (110, rxd, False), (270, pf7, False)], "N")
    letter([(0, rxd, True), (60, pf7, True), (110, pf7, False), (420, rxd, False)], "K")      # dit tapped during the dah: remembered
    letter([(0, pf7, True), (20, pf7, False)], "E")                                         # a tap shorter than a dit: one whole dit
    letter([(0, moni, True), (200, moni, False), (200, sql, True), (330, sql, False)], "U")   # . . - on the side keys
    check("MONI and SQL as paddles: squelch never opened, SQL flags FFBC28 never set, MONI flag FFAA38.0 never set, MONI scanner state unchanged",
          not side["sq"] and side["bc28"] == 0 and side["aa38"] == 0 and m[0xFFA9F1] == side["a9f1"], side)
    back_to_receive(g, "IAMBIC, after the last letter", signal=False)

    # the DATA jack while IAMBIC is on, and after
    n = g.r.main.irq_counts[g.r.main.sci[4].rxi]
    g.r.serial_in(b"\x55"); g.run(0.05)
    check("IAMBIC: a byte on the DATA jack is not received", len(g.r.main.sci[4].rx) == 1 and g.r.main.irq_counts[g.r.main.sci[4].rxi] == n)
    g.r.main.sci[4].rx.clear()
    check("CW off", g.cw_mode(0))
    check("CW off: SCR4 as it was before", sci4.r[2] == scr0, (hex(sci4.r[2]), hex(scr0)))
    g.r.serial_in(b"\x55"); g.run(0.05)
    check("CW off: the DATA jack's receiver takes a byte again",
          not g.r.main.sci[4].rx and g.r.main.irq_counts[g.r.main.sci[4].rxi] == n + 1)
    g.r.key("MONI", True); g.run(0.6, 0.01)
    a = g.rf.receivers()["A"]["squelch_open"]
    g.r.key("MONI", False); g.run(0.6, 0.01)
    g.r.key("SQL", True); g.run(0.3, 0.01)
    v = m[0xFFBC28]
    g.r.key("SQL", False); g.run(1.0, 0.01)
    check("CW off: MONI opens the squelch and SQL is seen again", a and v & 0x40, (a, hex(v)))
    g.env.clear()
    rxd(True); g.run(0.3); rxd(False)
    check("CW off: RxD4 low transmits nothing", not g.env and m[0xFF94C0] == 0)
    fm_voice(g, "CW off after IAMBIC")
    check("neither CPU stopped", g.r.main.stopped is None and g.r.sub.stopped is None)


# =============================================================================================
def refuse():
    g = Rig(); g.boot(); m = g.mem
    check("STRAIGHT mode on", g.cw_mode(1))

    # ---- out of band: BAND goes to 174 MHz, receive only
    g.press("BAND", 0.2, 1.0)
    hz = g.rf.receivers()["A"]["hz"]
    g.env.clear()
    seen, beeps = [], []
    for i in range(3):
        g.ptt(True); g.run(0.5)
        beeps.append(g.heard(0.4))
        seen.append((m[0xFF94C0], g.var("vptt"), g.var("state"), g.rf.tx_state().get("tx")))
        g.ptt(False); g.run(0.5)
        seen.append((m[0xFF94C0], g.var("vptt"), g.var("state"), m[0xFFA9F0]))
    check(f"out of band ({hz / 1e6:.3f} MHz): key down is refused by the firmware (FF94C0 = 2), no transmitter; "
          "the virtual PTT is held while the key is, like the PTT switch",
          hz != 145_000_000 and all(s == (2, 1, 3, False) for s in seen[0::2]), seen[0::2])
    check("out of band: key up releases everything (FF94C0 = 0, virtual PTT up, keyer idle, scanner idle)",
          all(s == (0, 0, 0, 1) for s in seen[1::2]), seen[1::2])
    check("out of band: no carrier at any time, the firmware's TX-inhibit beep on each attempt",
          not g.env and all(r > 500 and abs(f - 782) < 30 for r, f in beeps), (g.env, [(round(r), round(f)) for r, f in beeps]))
    for _ in range(12):
        if g.rf.receivers()["A"]["hz"] == 145_000_000:
            break
        g.press("BAND", 0.2, 1.0)
    g.env.clear()
    g.key_seq(morse.encode("K", 20), g.ptt, tail=1.0)
    got = morse.decode(g.env)
    check("back on 145.000 MHz: keying works again", got == "K" and g.rf.receivers()["A"]["hz"] == 145_000_000, repr(got))
    back_to_receive(g, "after the out-of-band attempts", signal=False)

    # ---- time-out timer: key held, the firmware's TOT ends the transmission
    g.env.clear()
    g.ptt(True); g.run(0.5)
    tot0 = m[0xFF95F0] << 8 | m[0xFF95F1]
    tot_state = m[0xFFAAE2]
    m[0xFF95F0], m[0xFF95F1] = 0, 2                # two seconds left on the firmware's countdown,
    m[0xFFAAE2] = 2                                # in its last stage (after the warning beep at 10 s)
    t0 = g.now
    g.run(4.0, 0.002)
    held = (m[0xFF94C0], g.var("vptt"), g.var("state"), g.var("out"), g.rf.tx_state().get("tx"))
    els = morse.elements(g.env)
    check(f"TOT (countdown {tot0} s in state {tot_state}, set to 2 s in state 2): the firmware ends the transmission: one carrier element, 1.5 to 3.6 s",
          len(els) == 1 and 1.5 < els[0][1] < 3.6, [ms(e[1]) for e in els])
    check("TOT: with the key still down nothing is keyed again (no carrier for the rest of 4 s; state 'wait for key up')",
          held[2] == 3 and held[3] == 0 and not held[4] and g.env[-1][1] is False and len(g.env) == 2, held)
    g.run(1.0, 0.002)
    g.ptt(False); g.run(0.5)
    check("TOT: key up releases the virtual PTT, the firmware is back in receive",
          (m[0xFF94C0], g.var("vptt"), g.var("state"), m[0xFFA9F0]) == (0, 0, 0, 1) and len(g.env) == 2,
          (m[0xFF94C0], g.var("vptt"), g.var("state"), m[0xFFA9F0]))
    result("tot", carrier_s=round(els[0][1], 2) if els else None)
    g.env.clear()
    g.key_seq(morse.encode("R", 20), g.ptt, tail=1.0)
    check("after the time-out: keying works again", morse.decode(g.env) == "R", morse.decode(g.env))
    back_to_receive(g, "after the time-out", signal=False)

    # ---- power off in the middle of an element
    g.env.clear()
    g.ptt(True); g.run(0.3)
    on_air = g.rf.tx_state().get("carrier")
    g.r.key("POWER", True); g.run(3.0, 0.005); g.r.key("POWER", False)
    g.run(1.0, 0.005)
    off = (g.r.status()["on"], g.rf.tx_state(), g.rf._carrier_now(), g.var("vptt"), g.var("out"))
    g.ptt(False); g.run(1.0, 0.01)
    check("power off with the key down and the carrier on: radio off, no carrier, virtual PTT dropped",
          on_air and off == (False, {"tx": False}, False, 0, 0) and g.env and g.env[-1][1] is False, (on_air, off, g.env[-3:]))
    check("power off: beep timer output off, amplifier request released",
          m[0xFFFEC3] & 3 == 0 and m[0xFFA9E9] & 4 == 0, (hex(m[0xFFFEC3]), hex(m[0xFFA9E9])))
    print(f"     (PA2, the speaker amplifier line, after power-off: {'high' if g.rf._amp[-1][1] else 'low'}; the firmware's power-off"
          " path runs its amplifier state machine once, before the keyer's watchdog releases the request)")
    g.env.clear()
    g.ptt(True); g.run(0.3); g.ptt(False); g.run(0.3)
    check("while the radio is off the key does nothing", not g.env and g.var("vptt") == 0, g.env)
    g.r.key("POWER", True); g.run(1.5, 0.02); g.r.key("POWER", False); g.run(4.0, 0.02)
    check("power on again: VFO screen, CW off (the firmware cleared the mod's RAM), 145.000 MHz",
          g.screen()[:2] == b"\xf1\x00" and g.var("mode") == 0 and g.var("state") == 0 and g.rf.receivers()["A"]["hz"] == 145_000_000,
          (g.screen()[:2].hex(), g.var("mode")))
    fm_voice(g, "after power off / on")
    check("CW can be switched on again and keys", g.cw_mode(1))
    g.env.clear()
    g.key_seq(morse.encode("OK", 20), g.ptt, tail=1.0)
    check("... 'OK' decodes", morse.decode(g.env) == "OK", morse.decode(g.env))
    check("neither CPU stopped", g.r.main.stopped is None and g.r.sub.stopped is None)


# =============================================================================================
def mcw():
    import os
    if not os.path.exists(IMAGE_MCW):
        sys.exit("build the MCW image first: nix develop -c make -C mods/cw CW_MCW=1")
    g = Rig(image=IMAGE_MCW); g.boot(); m = g.mem
    check("MCW image: STRAIGHT mode on", g.cw_mode(1))
    g.audio.clear()
    g.audio.append(np.zeros(int(round(g.now * AUDIO_RATE)), dtype=np.int16))
    g.env.clear(); g.tone_env.clear()
    g.mic_tone = 1200
    text = "CQ DE N0CALL"
    probes, sent = [], []
    for down, sec in morse.encode(text, 20):
        g.ptt(bool(down))
        t = g.now
        half = round(sec / 2 / SLICE) * SLICE
        g.run(half - 0.010)
        g.run(0.010, 0.010)                        # one 10 ms step: the model needs 32 D/A samples to name a tone
        probes.append((bool(down), g.rf.tx_state(), m[0xFFA9A3]))
        g.run(sec - half)
        if down:
            sent.append((t, g.now - t))
    g.ptt(False); g.run(1.2)
    g.mic_tone = None
    els = morse.elements(g.env)
    sess = g.var("sess")
    check("MCW: the carrier stays up for the whole over (one carrier element per session, 145.000 MHz)",
          len(els) == sess and sess >= 1, (len(els), sess, [ms(e[1]) for e in els]))
    got = morse.decode(g.tone_env)
    check(f"MCW: the tone's on / off times decode to {text!r}", got == text, repr(got))
    st = compare(sent, g.tone_env, 2.0, "MCW tone")
    dn = [p for p in probes[2:] if p[0]]
    up = [p for p in probes[2:] if not p[0] and p[1].get("tx")]
    check("MCW key down: carrier on, FM, tone about 700 Hz at the modulator (deviation 3 kHz), microphone muted",
          all(p[1].get("carrier") and p[1].get("hz") == 145_000_000 and abs((p[1].get("tone_hz") or 0) - 700) < 15
              and p[1].get("dev_hz", 0) >= 2500 and p[2] == 0 for p in dn), dn[:1])
    check("MCW key up inside the over: carrier still on, no deviation (no tone, microphone muted)",
          up and all(p[1].get("carrier") and p[1].get("dev_hz") == 0 for p in up), up[:1])
    tel = morse.elements(g.tone_env)
    on = [audio_slice(g, t + 0.006, t + d - 0.004) for t, d, _ in tel if d > 0.1]
    f = [peak_hz(x) for x in on]
    check("MCW: the tone is heard as sidetone (about 700 Hz at the speaker during dahs)",
          on and all(rms(x) > 300 for x in on) and all(abs(v - 700) < 15 for v in f), ([round(rms(x)) for x in on[:4]], f[:4]))
    if st:
        result("mcw", elements=st["n"], sessions=sess, carrier_elements=len(els), first_err_ms=st["first_err"], max_err_ms=st["max_err"],
               latency_ms=f"{st['lat_min']}..{st['lat_max']}", tone_hz=dn[0][1].get("tone_hz"), decoded=got.replace(" ", "_"))
    back_to_receive(g, "MCW, after the hang time", signal=False)
    check("MCW: tone generator and its amplifier request released (FFAADA bit 2, FFA9E9 bit 3 clear; TPU1 stopped)",
          m[0xFFAADA] & 0x04 == 0 and m[0xFFA9E9] & 0x08 == 0 and m[0xFFFFBC] & 2 == 0, (hex(m[0xFFAADA]), hex(m[0xFFA9E9]), hex(m[0xFFFFBC])))
    g.press("BACK", 0.2, 0.8)
    p = beep_pattern(g, 1.0)
    check("MCW: a normal key beep still works afterwards", len(p) == 3 and all(abs(v - 800) < 100 for _, v in p), p)
    check("CW off", g.cw_mode(0))
    fm_voice(g, "MCW image, CW off")
    check("neither CPU stopped", g.r.main.stopped is None and g.r.sub.stopped is None)


# =============================================================================================
def ctcss():
    """Sub-tone encode on (band record + 0x16, the squelch-type byte the firmware's 0x415C2
    looks up): FM transmissions carry the tone, CW ones do not, FM afterwards does again."""
    g = Rig(); g.boot(); m = g.mem
    rec = 0xFF8EE0 + 0x16
    old = m[rec]
    m[rec] = 1                                     # tone encoder (table 0x3D94: 1 -> a CTCSS type)
    g.run(0.2, 0.01)
    tx = fm_voice(g, "CTCSS on, CW off")
    hz = tx.get("ctcss_hz")
    check("CTCSS on, CW off: the FM transmission carries the sub-tone", hz is not None and 60 < hz < 260, tx)
    check("STRAIGHT mode on", g.cw_mode(1))
    g.env.clear()
    g.mic_tone = 1200
    g.ptt(True); g.run(0.2); g.run(0.3, 0.01)
    tx = g.rf.tx_state()
    st = (m[0xFFAADA] & 0x80, m[0xFFFFBC] & 2, m[0xFFA99E], m[0xFFA9A2], g.rf._da_tone[1])
    g.ptt(False); g.run(1.0)
    g.mic_tone = None
    check("CW key down with CTCSS configured: carrier, no sub-tone, no deviation",
          tx.get("carrier") and tx.get("ctcss_hz") is None and tx.get("dev_hz") == 0 and tx.get("tone_hz") is None, tx)
    check("... the firmware's tone generator is stopped (FFAADA bit 7 clear, TPU1 stopped, tone-level DACs 0, no samples to DADR1)",
          st == (0, 0, 0, 0, None), st)
    back_to_receive(g, "CTCSS, after the CW transmission", signal=False)
    check("CW off", g.cw_mode(0))
    tx = fm_voice(g, "CTCSS on, CW off again")
    check("CW off again: the FM transmission carries the sub-tone again (the firmware set it up itself)",
          tx.get("ctcss_hz") is not None and 60 < tx["ctcss_hz"] < 260, (hz, tx.get("ctcss_hz")))
    # (the model names the sub-tone from the 65 D/A samples of one 10 ms step: a rough figure)
    result("ctcss", fm_has_subtone=True, cw_has_subtone=False, fm_again_has_subtone=tx.get("ctcss_hz") is not None)
    m[rec] = old
    check("neither CPU stopped", g.r.main.stopped is None and g.r.sub.stopped is None)


def speed():
    CW_WPM = 20
    """BACK held + DIAL: the keyer speed.  BACK held alone: the mode, on release."""
    g = Rig(); g.boot(); m = g.mem
    hz = lambda: g.rf.receivers()["A"]["hz"]
    f0 = hz()
    g.r.key("BACK", True); g.run(0.3, 0.01)
    g.r.turn("DIAL", 1); g.run(0.3, 0.01)
    g.r.key("BACK", False); g.run(0.9, 0.01)
    check("CW off: DIAL with BACK held tunes as always (one 5 kHz step up), no speed set",
          hz() == f0 + 5000 and g.var("wpm") == 0 and g.var("mode") == 0, (hz() - f0, g.var("wpm"), g.var("mode")))
    g.r.turn("DIAL", -1); g.run(0.5, 0.01)
    check("IAMBIC mode on, default speed", g.cw_mode(2) and (g.var("wpm"), g.var("dit"), g.word(0x18)) == (CW_WPM, 1200 // CW_WPM, 7 * (1200 // CW_WPM)),
          (g.var("mode"), g.var("wpm"), g.var("dit"), g.word(0x18)))
    f0 = hz()

    def dits(seconds=0.6):
        """Hold the dit paddle (MONI); returns the lengths of the carrier elements and spaces, ms."""
        g.run(0.3, 0.001); g.env.clear()
        g.r.key("MONI", True); g.run(seconds, 0.001); g.r.key("MONI", False); g.run(2.2, 0.001)
        t = [x for x, _ in g.env]
        return [round((b - a) * 1000, 1) for a, b in zip(t, t[1:])]

    def adjust(clicks, hold_before=0.3, hold_after=0.3):
        count0 = g.var("count")
        g.r.key("BACK", True); g.run(hold_before, 0.01)
        for _ in range(abs(clicks)):
            g.r.turn("DIAL", 1 if clicks > 0 else -1); g.run(0.05, 0.01)
        g.run(hold_after, 0.01)
        g.r.key("BACK", False); g.run(0.9, 0.01)
        return g.var("count") - count0

    d = dits()
    check(f"{CW_WPM} WPM: dit paddle held sends dits of {1200 // CW_WPM} ms with {1200 // CW_WPM} ms spaces",
          len(d) >= 5 and all(abs(x - 1200 // CW_WPM) <= 1.1 for x in d), d)
    n = adjust(+5, 0.3, 0.3)
    p = beep_pattern(g, 2.0)
    check("BACK held (short, 0.85 s) + DIAL 5 clicks clockwise: 25 WPM (dit 48 ms, hang 336 ms); frequency, mode unchanged; no reject beep on release",
          (g.var("wpm"), g.var("dit"), g.word(0x18)) == (25, 48, 336) and hz() == f0 and g.var("mode") == 2 and n == 0
          and all(abs(f - 1302) < 60 for _, f in p) and p, (g.var("wpm"), g.var("dit"), g.word(0x18), hz() - f0, g.var("mode"), n, p))
    result("speed", wpm=25, beeps=str(p).replace(" ", ""))
    d = dits()
    check("25 WPM: dits of 48 ms with 48 ms spaces", len(d) >= 7 and all(abs(x - 48) <= 1.1 for x in d), d)
    result("speed", wpm=25, elements_ms=str(d).replace(" ", ""))
    n = adjust(-10, 0.3, 1.5)
    check("BACK held long (2.3 s) + DIAL 10 clicks back: 15 WPM (dit 80 ms); the long press does not step the mode",
          (g.var("wpm"), g.var("dit")) == (15, 80) and g.var("mode") == 2 and n == 0 and hz() == f0, (g.var("wpm"), g.var("dit"), g.var("mode"), n))
    d = dits(0.8)
    check("15 WPM: dits of 80 ms with 80 ms spaces", len(d) >= 5 and all(abs(x - 80) <= 1.1 for x in d), d)
    n = adjust(-2, 1.4, 0.3)
    check("DIAL turned after the one-second mark of a hold: still a speed change (13 WPM), no mode step",
          g.var("wpm") == 13 and g.var("mode") == 2 and n == 0, (g.var("wpm"), g.var("mode"), n))
    adjust(+60)
    hi = (g.var("wpm"), g.var("dit"))
    p_hi = beep_pattern(g, 1.0)
    d = dits(0.4)
    check("upper limit 50 WPM (dit 24 ms): further clicks give the reject beep; dits of 24 ms",
          hi == (50, 24) and p_hi and all(abs(f - 780) < 80 for _, f in p_hi) and len(d) >= 7 and all(abs(x - 24) <= 1.1 for x in d), (hi, p_hi, d))
    adjust(-60)
    check("lower limit 5 WPM (dit 240 ms, hang 1680 ms)", (g.var("wpm"), g.var("dit"), g.word(0x18)) == (5, 240, 1680),
          (g.var("wpm"), g.var("dit"), g.word(0x18)))
    adjust(+15)
    g.r.turn("DIAL", 1); g.run(0.5, 0.01)
    check("DIAL alone still tunes (5 kHz up), speed stays 20 WPM", hz() == f0 + 5000 and g.var("wpm") == 20, (hz() - f0, g.var("wpm")))
    g.r.turn("DIAL", -1); g.run(0.5, 0.01)
    g.press("BACK", 1.3, 0.9)
    check("BACK held alone after all that: mode steps (IAMBIC -> OFF) on release", g.var("mode") == 0, g.var("mode"))
    check("STRAIGHT again: the speed set earlier is kept", g.cw_mode(1) and g.var("wpm") == 20, (g.var("mode"), g.var("wpm")))
    adjust(+2)
    check("speed can be set in STRAIGHT mode too (22 WPM)", g.var("wpm") == 22 and g.var("mode") == 1, (g.var("wpm"), g.var("mode")))
    check("CW off", g.cw_mode(0))
    g.press("BACK", 0.2, 0.8)
    p = beep_pattern(g, 1.0)
    check("CW off: BACK short is the firmware's own again (triple reject beep)", len(p) == 3, p)
    fm_voice(g, "after speed changes")
    check("neither CPU stopped", g.r.main.stopped is None and g.r.sub.stopped is None)


def emission():
    """BACK held + A/B: keyed carrier (A1A) <-> keyed tone on FM (F2A), in one image."""
    g = Rig(); g.boot(); m = g.mem
    opband = lambda: m[0xFF8EA0] & 0x40

    def combo(first_up="A_B", back_before=0.3, after=0.9):
        """BACK down, A/B tapped while it is down; returns (mode changes, beeps)."""
        count0 = g.var("count")
        g.audio.clear()
        g.r.key("BACK", True); g.run(back_before, 0.01)
        g.r.key("A_B", True); g.run(0.15, 0.01)
        other = "BACK" if first_up == "A_B" else "A_B"
        g.r.key(first_up, False); g.run(0.15, 0.01)
        g.r.key(other, False); g.run(after, 0.01)
        return g.var("count") - count0, beep_pattern(g, after + 0.3)

    def send(text):
        """Key `text` on the straight key; returns (carrier elements, text from the carrier, text from the tone, probes)."""
        g.run(0.3); g.env.clear(); g.tone_env.clear()
        probes = []
        for down, sec in morse.encode(text, 20):
            g.ptt(bool(down))
            half = round(sec / 2 / SLICE) * SLICE
            g.run(half - 0.010); g.run(0.010, 0.010)
            probes.append((bool(down), g.rf.tx_state()))
            g.run(sec - half)
        g.ptt(False); g.run(1.2)
        return morse.elements(g.env), morse.decode(g.env), morse.decode(g.tone_env) if g.tone_env else "", probes

    band0 = opband()
    n, p = combo()
    check("CW off: BACK + A/B does nothing of the mod's (emission, mode, band unchanged)",
          g.var("em") == 0 and g.var("mode") == 0 and n == 0 and opband() == band0, (g.var("em"), g.var("mode"), n))
    check("STRAIGHT mode on; emission starts as keyed carrier", g.cw_mode(1) and g.var("em") == 0, (g.var("mode"), g.var("em")))
    els, car, tone, pr = send("K")
    dn = [x for d, x in pr if d]
    check("keyed carrier: three carrier elements decode to K; no deviation",
          len(els) == 3 and car == "K" and all(x.get("carrier") and not x.get("dev_hz") for x in dn), (len(els), car, dn[:1]))

    n, p = combo()
    check("BACK held + A/B: emission is now keyed tone (two beeps); mode, band unchanged; no BACK or A/B function ran",
          g.var("em") == 1 and g.var("mode") == 1 and n == 0 and opband() == band0 and len(p) == 2, (g.var("em"), g.var("mode"), n, p))
    sess0 = g.var("sess")
    els, car, tone, pr = send("CQ")
    dn = [x for d, x in pr[2:] if d]
    check("keyed tone: the carrier stays up for the over (one element a session), the tone decodes to CQ",
          len(els) == g.var("sess") - sess0 and len(els) >= 1 and tone == "CQ", (len(els), g.var("sess") - sess0, repr(tone)))
    check("keyed tone: FM with about 700 Hz at the modulator while the key is down",
          dn and all(x.get("carrier") and abs((x.get("tone_hz") or 0) - 700) < 15 and x.get("dev_hz", 0) >= 2500 for x in dn), dn[:1])

    g.ptt(True); g.run(0.4, 0.01)
    n, p = combo(after=0.2)
    still = g.var("em")
    g.ptt(False); g.run(1.5, 0.01)
    check("while transmitting: BACK + A/B is refused (reject beep), emission unchanged", still == 1 and n == 0, (still, n, p))

    n, p = combo(first_up="BACK")
    check("BACK + A/B with BACK released first: keyed carrier again (one beep); the band does not switch",
          g.var("em") == 0 and g.var("mode") == 1 and n == 0 and opband() == band0 and len(p) == 1, (g.var("em"), n, opband(), p))
    els, car, tone, pr = send("K")
    check("keyed carrier again: K from the carrier", car == "K" and len(els) == 3, (car, len(els)))

    n, p = combo(back_before=1.4)
    check("A/B during a long BACK hold (past one second): emission switches, the mode does not step",
          g.var("em") == 1 and g.var("mode") == 1 and n == 0, (g.var("em"), g.var("mode"), n))
    g.press("A_B", 0.2, 1.0)
    b1 = opband()
    g.press("A_B", 0.2, 1.0)
    check("A/B alone still switches the operating band, and back", b1 != band0 and opband() == band0, (band0, b1, opband()))
    check("IAMBIC: the emission is kept across the mode change", g.cw_mode(2) and g.var("em") == 1, (g.var("mode"), g.var("em")))
    g.run(0.3); g.env.clear(); g.tone_env.clear()
    g.r.key("MONI", True); g.run(0.4, 0.001); g.r.key("MONI", False); g.run(1.5, 0.001)
    t = [x for x, _ in g.tone_env]
    d = [round((b - a) * 1000, 1) for a, b in zip(t, t[1:])]
    check("IAMBIC with keyed tone: the dit paddle sends 60 ms tone dits", len(d) >= 5 and all(abs(x - 60) <= 2.1 for x in d), d)
    check("CW off", g.cw_mode(0))
    check("CW on again: the emission chosen is still there", g.cw_mode(1) and g.var("em") == 1, g.var("em"))
    check("CW off", g.cw_mode(0))
    fm_voice(g, "after emission changes")
    check("neither CPU stopped", g.r.main.stopped is None and g.r.sub.stopped is None)


SCENARIOS = {"emission": emission, "speed": speed, "ctcss": ctcss, "stock": stock, "straight15": lambda: straight(15), "straight20": lambda: straight(20),
             "straight25": lambda: straight(25), "iambic": iambic, "refuse": refuse, "mcw": mcw}

if __name__ == "__main__":
    names = sys.argv[1:] or list(SCENARIOS)
    if len(names) > 1:                           # the CPU core allows one machine per process
        import subprocess
        rc = [subprocess.run([sys.executable, __file__, n]).returncode for n in names]
        sys.exit(1 if any(rc) else 0)
    import os
    if not os.path.exists(IMAGE):
        sys.exit("build the image first: nix develop -c make -C mods/cw")
    print(f"== scenario {names[0]}", flush=True)
    SCENARIOS[names[0]]()
    print(("FAILED: " + "; ".join(fails)) if fails else f"scenario {names[0]}: all ok", flush=True)
    sys.exit(1 if fails else 0)
