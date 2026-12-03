# CW mod, transmit side: what the MAIN firmware does and how to key it

Investigation for a CW (Morse) transmit mod of `FT5D_MAIN_v1.21.bin`. Nothing here is the mod;
it is what an assembly programmer needs to write its transmit half. Addresses are code or RAM
addresses of MAIN V1.21 (disassembly `work/dis/main.s`). Each statement is tagged as in
[docs/rf-audio.md](../rf-audio.md):

* **measured**: seen in the running co-simulation (band A, 145.000 MHz, FM, `system/testdata/defaults.nv`);
* **read**: read in the disassembly, not exercised;
* **inferred**: a deduction about hardware that nothing confirms.

The measurement scripts are in `work/cw-tx/` (untracked scratch): `ptt_sequence.py`,
`ptt_morse.py`, `dac_keying.py`, `pll_keying.py`, helper `tl.py`. Run them with
`nix develop -c python3 work/cw-tx/NAME.py`.

**Two limits of every time below.** The simulator runs 8 million instructions per second flat,
so anything that is code-bound (bit-banged words, main-loop passes) may take up to about twice as
long on the real chip; timer-bound waits (5 ms tick) are exact. And the model's synthesizer locks
at once: the real LMX2571 lock time adds to every "PLL programmed, then carrier" figure.

## Summary

| question | answer |
|---|---|
| PTT down to carrier | 7.1 ms the first time after power-on, 4.9-5.2 ms afterwards (*measured*), plus real lock time |
| PTT up to carrier off | 0.1-0.2 ms (*measured*): one main-loop pass |
| can Morse be keyed through the PTT path? | It follows 60 ms and 30 ms dits in the simulator, but every element re-calibrates PLL A, resets PLL B, writes the codec and sends two screen frames. Crude fallback only |
| primary keying method | power-DAC shadow byte **FFA9B0** (dacB channel 2) with the firmware held in transmit; the main loop's own DAC flush sends it within one pass |
| fallback / addition | LMX2571 **R7** (0x0084 transmit buffer on, 0x0004 off), one 24-bit word through `0x3A6A0` |
| unmodulated carrier | clear FSK_EN: **R8 = 0x001F** once after transmit starts; or the firmware's own mic mute, FFA9A3 = 0 |
| sidetone | TMR2/3 square wave, three register writes to start, one to stop; amplifier through FFA9E9 bits 7 and 2. Works in transmit (*measured*) |
| entering and leaving transmit | drive the firmware's own PTT path (a virtual PTT), so lock, busy lock-out, band limits, repeater shift and TOT stay the firmware's |

## 1. The transmit state machine

### Who does what

| piece | address | state | notes |
|---|---|---|---|
| PTT scanner | `0x1068E` | FFA9F0: 0 wait for low, 1 idle, 2 pressed, 3 PTT-delay running | reads PF7 (`@0x4e:8` bit 7). **No debounce.** Writes key code 0x17 (press) / 0x18 (release) to FFA9F3. Setting FF89B0 (PTT DELAY, default 0) indexes the table at `0x10704` (0, 2, 5, 10, 20) into timer FF953C. *read + measured* |
| Bluetooth PTT | `0x1074A` | FFBAB0 bit 3, FFBBAF bit 0 | produces the same codes. *read* |
| key dispatcher | `0x110C8` -> `0x112B8` | | *measured* from return addresses |
| press handler | `0x23FF8` | | checks below, then FFAAB2 = transmit frequency, **FFAAD7 = 1**, **FF94C0 = 1**. *read + measured* |
| release handler | `0x242CA` -> `0x2436E` | | tones off, `0x244FA` drops PI7, **FF94C0 = 0**. *read + measured* |
| main loop | `0x2C14`-`0x2D4C` | FF94C0: 0 receive, 1 transmit, 2 refused | FF94C0 = 1 takes the transmit branch at `0x2D12` |
| transmit state machine | `0x36A0A` | command FFAAD7, state FFAADD, table `0x36B22` | once per pass in the transmit branch |
| TOT | `0x3739E` | FFAAE2, timer word FF95F0 (seconds) | section 5 |

The transmit branch of the main loop calls, in order: `0x36A0A` (transmit), `0x3A7A6` (beeps),
`0x3AFDE` (DTMF), `0x3750C`, `0x4B41A`, `0x3739E` (TOT), `0x584CC`; then the tail common to both
branches: `0x3B4C0` (speaker), `0x40BBC`, **`0x35D8` (DAC flush, called at `0x2D36`)**, `0x40860`,
`0x40B36`, `0x470A`. *Read.* The receive branch instead runs the band state machines (`0x2EB2`,
`0x3114`) and the battery saver (`0x365EA`).

A pass of the loop in steady transmit takes 0.11 ms (median), 0.5 ms at most over 3 s
(*measured*, 29 600 passes). In steady transmit the firmware sends **nothing**: no PLL word, no
DAC word, no screen frame in 3 s (*measured*).

### Checks in the press handler (`0x23FF8`, *read*; the order is the code's)

1. digital mode and the SCI1 device not ready (FFB0AC bit 2 clear): refused, beep 0x1D;
2. key lock (`0x24114`: FF89C1 bit 3 set and FF89AB >= 3): `0x115F0`, no transmission;
3. busy-channel lock-out (FF89BF bit 4) and the band's squelch not closed (band block +0x90 != 2): refused;
4. dual watch / priority bookkeeping (FF8EA6, `0x353CC`, `0x35560`);
5. `0x37272`: transmit frequency = band block +0x1A, plus or minus the offset at +0x1E by the
   shift byte +0x15 (0 none, 1 and 2 the two directions, 3 = +0x1E is the frequency itself;
   skipped when +0x46 bit 0 is set), into FFAAB6; then `0x372F2` compares it with the two
   allowed ranges at FF92CE and FF92D6 (low, high, BCD longs; filled by `0x41BA6` from the
   tables at `0xFB10` / `0xFB20` or `0x100D4` by the version byte FF8011). Outside: FF94C0 = 2,
   beep 0x1D ("TX INHIBIT"; *measured* in main/README.md, "Version strap");
6. `0x2412C` (AMS: picks the transmit mode into FF8EB6 / FF8EC5 from FF8DD2), FFAAE8 = 0xFF
   (cancel any beep), FF817E bit 1 (screen dirty), FFAAB2 = FFAAB6, FFAAD7 = 1, FF94C0 = 1.

### States of `0x36A0A` (FFAADD)

| state | handler | what it does |
|---|---|---|
| 0 | `0x36BA8` | on command 1: stop receiving (`0x3155C`, `0x332EE`, `0x3551A`), band limits again (outside: state 3), band index FFAAD8, `0x36CDA` (pins, PLL B off, latches), FF956F = 4 (40 ms), band block +0x94 = 2 (asks for the synthesizer), state 1 |
| 1 | `0x36DE0` | waits for +0x94 = 0 (`0x39ADE` has programmed PLL A), then 8 passes (FF9522), then PE3 low = locked (if still high when FF956F runs out: `0x374A4`, transmission abandoned). Then `0x3A52C` (R0 = 0003), 8 more passes, codec (`0x39E2E`, `0x39D14`, `0x39E42`), **power `0x36F2C` -> `0x376A4`**, LED `0x36FE0`, FFAA38 bit 2 (starts TOT), tones `0x36FF4`, mic gain `0x370E4`, state 2 |
| 2 | `0x3717E` | on the air. Each pass: PE3 high -> state 3; two-tone handling; FFAADF = 1, which makes `0x36B1C` call the temperature check `0x37FE2` |
| 3 | `0x371F2` | unlocked: back to 2 when PE3 is low, `0x374A4` (stop) when the 40 ms timer FF956F is out |
| 0x0D-0x14 | | beeps and sequences of firmware-initiated transmissions (APRS, FFAADB); not traced |

Commands in FFAAD7 (*read*): 1 start, 4 redo the tone set-up (`0x36FF4`), 7 and 8 stop
(`0x374A4` / the digital path).

### Key-down, in order (*measured*, `ptt_sequence.py`, 10 us resolution; ms after PF7 rose)

| ms | action | by |
|---|---|---|
| 0.07 | key code 0x17, FFAAD7 = 1, FF94C0 = 1 | `0x106F8`, `0x240EE` |
| 0.31-0.46 | PLL B: R0 = 1002 (POWERDOWN), three times | `0x3A51E` |
| 0.38 | latch7 = 000 | `0x39C8C` |
| 0.41 | PC3 low, PC2 high (first time: 0C -> 04; later 00 -> 04) | `0x36CEE`, `0x36CF6` |
| 0.46 | PA4 high | `0x3693E` |
| 0.48 | **PI7 high**, then PI6 low | `0x39AE8`, `0x39B40` |
| 0.52-0.62 | dacB ch 0 and ch 3 = 0 (receiver tuning), dacA ch 2 and ch 3 = 10 (volume) | `0x35D8` |
| 1.34 | PLL A: R0 = 2003 (RESET), then the 30 initialisation words (first transmission after power-on only, flag FF9530) | `0x3A02C`, `0x3A06C` |
| 3.25-3.65 | PLL A: R35 = 2403, **R8 = 041F** (FSK_EN, buffer power 31), **R7 = 0084** (transmit buffer on), R6 = 8C81, R5, R4 = 3028, R3, R2 = 1C71, R1 = 0047 (145.000 MHz in set F1), **R0 = 0203** (FCAL_EN, F1F2_INIT, set F1) | `0x3A1A6`, `0x3A32E` |
| 4.60 | PLL A: R0 = 0003 (F1F2_INIT off) | `0x3A52C` |
| 6.6, 7.15 | codec register 0x05 = 91, 0x54 = 0A | `0x39E2E`.. |
| 7.19 | PI0 high (red LED) | `0x32FC4` |
| 7.22-7.25 | dacA ch 5 = 80 (mic gain), ch 6 = 97, ch 7 = 5D | `0x35D8` from `0x37102` |
| **7.27** | **dacB ch 2 = 98: power reference up. Carrier.** | same flush |
| 1.1, 87 | two F1 00 screen frames to SUB (410 and 205 bytes on the wire) | |

Later key-downs skip the reset and initialisation (PLL A gets the 10 frequency words and the two
R0 words: 22 words with the R35 word and repeats) and reach the power DAC at **4.9-5.2 ms**.
Of that, about 1.7 ms is the codec's I2C writes and about 1.8 ms the two 8-pass waits.

### Key-up, in order (*measured*; ms after PF7 fell)

| ms | action | by |
|---|---|---|
| 0.09 | **PI7 low**, PI6 high; FF94C0 = 0 | `0x24508`, `0x2450E` |
| 0.15-0.19 | dacA ch 5 = 0 (mic gain), ch 6 = 0, **dacB ch 2 = 0** | `0x34AC2` -> `0x35D8` |
| 1.03-1.05 | PI0 low (LED), PC2 low, PA4 low | `0x32FC4`, `0x36696`, `0x3692A` |
| 1.1 | codec register 0x05 = 11 | |
| 1.14, 1.33 | dacB ch 0 = 6D, ch 3 = 9E (receiver tuning back) | |
| 1.30, 2.33 | latch7 = 812, then 912 | |
| 1.87-2.27 | PLL A: R35, R24 = 001F, R23 = 1F44, R22..R17, **R0 = 0243** (FCAL_EN, set F2: receive LO 203.050 MHz) | `0x39A22` |
| 2.65-4.97 | PLL B: RESET, 30 initialisation words, set F2, R0 = 0243 | `0x3A04C`, `0x3A06C` |
| 6.4 | R0 = 0043 on both | |
| 1.95 | one F1 00 frame | |

The firmware drops PI7 **before** it takes the power DAC down, with the PA at full power.

### Is the PTT path fast enough for Morse?

*Measured* (`ptt_morse.py`): eight dits of 60 ms and eight of 30 ms keyed on PF7. Every element
came out: key-down to carrier 4.9-5.2 ms (7.1 ms for the very first), key-up to carrier off
0.1-0.2 ms. So in the simulator the firmware's own path follows 20 and 40 WPM.

What each element costs, per PTT cycle (*measured*, 8 dits):

* PLL A re-programmed twice with FCAL_EN (to 145.000 in set F1, back to 203.050 in set F2):
  212 words for 8 dits. The VCO is re-calibrated and re-locked at every key-down;
* PLL B powered down, then reset and fully re-initialised: 400 words for 8 dits;
* codec registers 0x05 and 0x54 written (I2C), codec PLL off again at key-up;
* red LED, PA4, PC2, latch7 toggled; 6 DAC words each way;
* two F1 00 screen frames per element (16 for 8 dits, about 4.9 kB on the link): the display
  flips between the receive screen and the power meter;
* TOT restarted at every key-down (FFAA38 bit 2);
* no beep (the handler cancels beeps; no TMR write seen), no EEPROM write.

On a real radio the 5 ms plus lock time comes off the front of every element (about 10-15 % of
a 60 ms dit), and the PA comes up on a synthesizer that was re-calibrated a few milliseconds
before (the firmware waits 16 loop passes and one look at the lock line). *Inferred*: chirp and
a shortened, hard-edged element. It is a fallback that needs no knowledge of the RF hardware,
not the method to choose.

## 2. Fast carrier keying while the firmware stays in transmit

The firmware is in "transmit, on the air" while FF94C0 = 1 and FFAADD = 2. In that state it
touches none of the three things below unless something changes (*measured*: nothing sent in
3 s), so patch code can own them.

### (a) Port pins

| pin | what the firmware does with it | verdict |
|---|---|---|
| **PI7** | Raised first of all on PTT (`0x39AE8`), dropped first of all on release with the power DAC still up (`0x24508`). The synthesizer code reads the latch back as "transmitting": `0x39ADE`, `0x3A0EA` (which register set gets the real values), `0x3A34A` (FSK_EN). *Inferred*: transmit supply and/or antenna switch | It would gate RF, but toggling it per element switches the T/R path at speed and makes the latch lie to the PLL code. **Do not key it.** |
| PI6 | Low only in analogue FM transmit (`0x39B40`); set in digital transmit and on receive | not a carrier gate |
| PC2, PC3 | The battery saver's lines (`0x365EA`, `0x36952`): PC3 goes with PLL A's power-down `0x3A508`, PC2 with PLL B's `0x3A51E`. In transmit PC2 is set because receiver B is switched off | **receiver power-save lines, not transmit enables.** docs/rf-audio.md lists PC2 as "high in transmit"; that is the reason |
| PA4 | Set by `0x3693E` together with FFB0B4 = 3, only in analogue mode; cleared in digital | belongs to the SCI1 device / analogue path, not the PA |
| PI0 | red LED | |

No pin was found that gates only the PA or its driver.

### (b) The power DAC, dacB channel 2: **primary method**

* The DAC routines do not take arguments. `0x35D8` walks the eight "wanted" bytes of dacA
  (FFA99E..FFA9A5) and then falls through into `0x3628` for dacB (FFA9AE..FFA9B5), and shifts
  out every channel whose wanted byte differs from its "sent" byte (FFA9A6.., FFA9B6..). It
  clobbers er1, r2 and r6l. One 12-bit word is about 120 instructions: 15 us in the simulator.
  *Read.*
* The main loop calls `0x35D8` on **every pass** (`0x2D36`), in transmit and in receive.
* So keying is one byte store: **FFA9B0 = 0** for key-up, **FFA9B0 = the transmit value** for
  key-down. No bus access from patch code, nothing to do in an interrupt.
* The firmware writes FFA9B0 in three places only (*read*, the only references): `0x376BA`
  (transmit start, and again through `0x36FB6` when the temperature check `0x37FE2` cuts the
  power back), `0x34AD6` (transmit end, 0), `0x76294` (not traced; not reached in these runs).
* *Measured* (`dac_keying.py`, the store done by the test harness between CPU steps, 20 dits
  each of 60, 30 and 12 ms): every transition appeared on the DAC within 0.25 ms (the
  timestamp resolution; median 0.10-0.14 ms). Nothing else happened: no other word, no pin, no
  screen frame, state FFAADD stayed 2.

Because `0x37FE2` may rewrite FFA9B0 at any pass (PA temperature), do the store in a hook that
runs every pass just before the flush (section 6): remember any non-zero value the firmware put
there, and force 0 while the key is up.

Bus safety: bus B (PB0 data, PB1 clock) is shared by both DACs, the three latches and the RTC's
clock, all bit-banged from the main loop with `bset` / `bclr` on PBDR. Calling `0x35D8` from an
interrupt could land in the middle of another word. **Main loop only.** The byte store itself
is safe anywhere.

Real-hardware risk (*inferred*): dacB ch 2 is taken to be the reference of a power-control
loop, because the firmware uses it alone to set the level and raises it last. If so, the loop's
time constant shapes the rise and fall, which is what a clean CW envelope wants, and the
synthesizer keeps running locked. What is not known: whether reference 0 means no RF or a small
residual carrier (the driver stays powered and the LMX2571 buffer keeps driving), and how fast
the loop is. The lowest reference the firmware itself uses on 145 MHz is 0x0B (about 0.3 W).

### (c) The LMX2571: **fallback, or a second gate on top of (b)**

Word routine **`0x3A6A0`** (*read*; *measured* through the test stub `work/cw-tx/stub.s`):

    r1l = chip-select bit of port E: 7 = PLL A, 6 = PLL B
    r2l = register number (bit 7 clear)
    r3  = 16-bit data
    clobbers er3 and r6l; keeps r1l and r2l
    before: PEDDR (FFFB8D) = 0xFF, PE2 and PE3 low      (bclr #2 / #3, @0x5d:8)
    after:  PEDDR = 0xF3                                 (PE2 / PE3 are the lock inputs again)

`0x3A550` is the firmware's own wrapper for a single R0 word (r1l and r3 set by the entries at
`0x3A51E`, `0x3A52C`, `0x3A53A`, `0x3A544`); it shows the PEDDR handling. One word is 24 bits
of 13 instructions: about 40 us in the simulator (*measured* spacing in the firmware's bursts:
40-50 us). **All transmitting is done by PLL A** (`0x39BA4` loads r1l = 7 whatever the band;
*read*).

| word | effect | use |
|---|---|---|
| **R7 = 0x0004 / 0x0084** | transmit buffer off / on (OUTBUF_TX_EN, bit 7); the VCO stays locked, no calibration | keying |
| R8 = 0x001F / 0x041F | FSK_EN off / on (bit 10); the firmware's base value is the word at FF9514 | unmodulated carrier, section 3 |
| R0 with FCAL_EN, set F1 / F2 | what the PTT path does | re-calibrates: not for keying |
| R0 = 1002 (POWERDOWN) | | re-lock at every element: not for keying |

*Measured* (`pll_keying.py`, a test-only stub in place of the call at `0x2D36`, 20 dits each of
60 and 30 ms): the R7 word went out within 0.25 ms of the request, the only activity was the 40
R7 words, PEDDR was back at F3, FFAADD stayed 2 (PE3 is read as "locked" throughout), and after
PTT release the radio went back to receive on both bands.

Real-hardware risk (*inferred*): the buffer switches abruptly, so the edge is as hard as the PA
chain lets it be. If dacB ch 2 feeds a control loop, removing the drive makes the loop run to
its maximum while the key is up and overshoot when the drive returns (a click on every
element). Used alone it is therefore the worse choice. Used **inside** the DAC envelope (DAC to
0, then buffer off; buffer on, then DAC up) it removes any residual carrier without hard
switching at power.

Must run in the main loop, for the same reason as bus B: port E's data register also carries
the RTC lines and is changed with read-modify-write instructions.

### Decision

1. **Primary: power DAC shadow FFA9B0**, firmware held in transmit. One byte store, sent by
   the firmware's own flush within a loop pass, shaped by whatever shapes the firmware's own
   power steps, no synthesizer disturbance.
2. **Fallback / option: add the R7 word** if a real radio shows carrier between elements with
   the reference at 0. Sequence it inside the DAC envelope.
3. Last resort, needing no RF knowledge: the firmware's PTT path per element (section 1).

## 3. A clean, unmodulated carrier

What reaches the modulator (docs/rf-audio.md, "Modulation": the LMX2571's FSK port in I2S mode;
*inferred* that microphone, tones and C4FM all arrive there):

| source | firmware state | how to silence it |
|---|---|---|
| everything | FSK_EN in R8 | **R8 = 0x001F** (the word at FF9514 without bit 10) once, after FFAADD reaches 2. The firmware writes R8 again by itself at the next transmit start (`0x3A384`), and receive uses set F2, so nothing needs restoring. *Measured* in the model: with a microphone tone, `dev_hz` 2500 -> 0 |
| microphone | mic-gain DAC, dacA ch 5, shadow **FFA9A3** (table `0x3716A` by setting FF89AD, set by `0x370E4` at transmit start) | **FFA9A3 = 0**; the per-pass flush sends it. This is the firmware's own mic mute: the DTMF sequencer does exactly this at `0x3B056`, and the stop commands at `0x2433E` / `0x2435A` (*read*). *Measured* in the model: `dev_hz` 2500 -> 0 |
| CTCSS | single-tone generator: FFAADA bit 7, increment FFAABC (table `0x37608`, 50 tones), level dacA ch 0 (FFA99E) and ch 4 (FFA9A2), started by `0x3707A` from `0x36FF4` | as the release handler does (`0x243E2`): `bclr #7,@FFAADA`, `jsr 0x3766C`, DADR1 (`@0x69:8`) = 0x7F, FFA99E = FFA9A2 = 0 |
| DCS | `0x370CA` (TPU0, `0x31566`) | `jsr 0x3155C` |
| DTMF | two-tone generator: FFAADA bit 2, sequencer `0x3AFDE` (state FFAC12) | only runs when asked; `0x3B470` stops it |

The tone type comes from `0x415C2` (r4l: 0 none, 3 DCS, 7 two alternating tones, else CTCSS).

The firmware has a case of its own where it transmits **without** FSK_EN (`0x3A344`-`0x3A37A`,
*read*): with FFAA3B bit 0 set (a special mode entered from the power-on key handler at
`0x10BC2`; *inferred*: alignment), FF97FE = 0 and FFAA39 bit 0 set. The same flag FFAA3B bit 0
switches TOT off (`0x373DE`). That is evidence that "carrier with FSK_EN clear" is a state the
hardware is meant to be in.

Recommendation: clear FSK_EN (one word, covers every source), and also set FFA9A3 = 0 (free,
and it is the documented mute if the FSK inference is wrong for the microphone). With FSK_EN
clear the tone generators may be left alone.

### MCW (F2A) as an option

There is **no 1750 Hz tone call** in this image: the single-tone generator's increment FFAABC
is written in one place only (`0x370B2`, from the CTCSS table), and no 1750 Hz increment
(0x4460) is used as one. What exists (*read*, ISR `0x299E` on TPU1 at 6552 Hz, sine table
`0x379E`):

* **two-tone generator (DTMF) to DADR0**: phases FFAAC2 / FFAAC4 (words), increments FFAAC6 /
  FFAAC8, enabled by FFAADA bit 2; output = sine1 / 2 + sine2 / 2. Digit table `0x3B480`
  (pairs of increments);
* single tone to DADR1: phase FFAABA, increment FFAABC, FFAADA bit 7 (the CTCSS path).

increment = Hz x 65536 / 6552 (800 Hz = 0x1F42).

To send a tone of any pitch at speech deviation, use the DTMF generator with both increments
equal:

    start:  FFAAC6 = FFAAC8 = increment; FFAAC2 = FFAAC4 = 0;
            bset #2,@0xaada:16;  jsr @0x37686     ; TPU1: TCR 0x20, TCNT 0, TGRA 0x989, TIER.0, TSTR.1
    stop:   jsr @0x3b470                          ; clears the bit, stops TPU1 if no tone is left, DADR0 = 0x7F

`0x37686` clobbers r4. FSK_EN must stay set and the microphone muted (FFA9A3 = 0). *Measured*
by poking the same RAM and registers from the harness: the model reports `tone_hz` 800.1 at the
modulator and 800 Hz at the speaker (with FFA9E9 bit 3 set, as the DTMF sequencer does at
`0x3B0E0`). For MCW either key the tone and leave the carrier up, or key both. *Inferred*: the
DTMF path is at speech deviation and is heard as its own sidetone; the DADR1 path is at
sub-tone level and filtered for sub-tones, so it is the wrong one for MCW.

## 4. Sidetone

The beep is a square wave on TMO3 from TMR2/3 cascaded (set up once at `0x233E`: TCR_2 = 0x0C,
TCR_3 = 0x02, 250 kHz count). Starting a note is what `0x3A978` does, stopping what `0x3A752`
does (*read*):

    start:  mov.w #178,r4 ; mov.w r4,@0xfec4:16      ; TCORA_2:TCORA_3.  Hz = 250000 / (2 x (word + 1)): 178 -> 698.3
            mov.w #0,r4   ; mov.w r4,@0xfec8:16      ; TCNT_2:TCNT_3
            mov.b @0xfec3:16,r4l ; or.b #3,r4l ; mov.b r4l,@0xfec3:16     ; TCSR_3: TMO3 toggles on compare match A
    stop:   mov.b @0xfec3:16,r4l ; and.b #0xf0,r4l ; mov.b r4l,@0xfec3:16

Keep the word at or below 255 (490 Hz and up): TMO3 follows the low byte only.

The speaker amplifier belongs to the state machine at `0x3B4C0` (state FFA9EB), which runs in
both branches of the main loop. Requests are bits of FFA9E9: bit 2 beep, bit 3 DTMF, bit 7
"something changed". To hold the amplifier on for a CW session:

    on:     bset #7,@0xa9e9:16 ; bset #2,@0xa9e9:16      ; PA2 rises on the next pass; FFAAE9 bit 7 = ready 20 ms later (timer FF953B)
    off:    bset #7,@0xa9e9:16 ; bclr #2,@0xa9e9:16      ; PA2 falls on the next pass (state 4, 0x3B5A6)

*Measured* (`dac_keying.py`, firmware in transmit, the writes done by the harness): PA2 went
high (PA 19 -> 1D, FFA9EB = 2), the model's speaker carried 697.6 Hz gated with the key (50-52 %
of the time during 60, 30 and 12 ms dits), and PA2 dropped when the bit was released.

Does the firmware force the amplifier off in transmit? **No** (*read*): `0x3B4C0` has no test
of FF94C0 or PI7; PA2 follows FFA9E9 bits 2, 3, 5 (`and.b #0x2c`) and the receivers' bits, with
FF8920 bit 6 / FFBB8E (Bluetooth audio) choosing whether PA2 itself is used. The firmware
itself beeps in transmit: the TOT warning (`0x37410`, beep 0x1B) and the temperature warning
(`0x3802A`), and DTMF sidetone. Whether the real audio path passes TMO3 while the transmitter
is on can only be heard on a radio; the firmware's own transmit beeps say it should.

Things that touch the same registers:

* the beep sequencer `0x3A7A6` stops the timer and clears FFA9E9 bit 2 when a beep ends or
  FFAAE8 = 0xFF arrives (`0x3A768`). Nothing starts a beep in steady transmit except the TOT
  and temperature warnings; after one of those, set bit 2 again;
* level: latch2 bit 4 is the inverse of setting FF8996 bit 0, written by `0x3A85C` before each
  firmware beep, and stays as left; the volume routine `0x1EBD8` is called around every beep,
  and in transmit the firmware writes both volume DACs (dacA ch 2, ch 3 = 0x10 at key-down,
  *measured*). *Inferred*: sidetone loudness follows the VOL knob;
* the MCW tone (section 3) is its own sidetone: use FFA9E9 bit 3 for the amplifier and no TMR tone.

## 5. Things that will fight a keyer

| thing | where | what to do |
|---|---|---|
| **TOT** | `0x3739E`, state FFAAE2, countdown word FF95F0 in seconds = setting FF89BA x 30 (default 6 = 180 s; *measured* 180 at start, 172 eight seconds later). Started by FFAA38 bit 2 at transmit start. At 10: beep 0x1B. At 0: `0x374A4` (transmission ended). Off when FF89BA = 0 or FFAA3B bit 0 | Held in transmit, it runs over the whole CW session including hang time, which respects it. To count key-down time only, restart it at each element with `bset #2,@0xaa38:16` |
| battery saver | `0x365EA` (setting FF89B1, state FFA9EE, timer FF95BA), receive branch only | does not run while FF94C0 = 1. Nothing to do |
| busy-channel lock-out | press handler, FF89BF bit 4 (default off) | applied once, when the session starts, if the session starts through the press handler |
| TX inhibit outside the bands | `0x372F2` in the press handler and again in state 0 (`0x36C36`); ranges at FF92CE, FF92D6 | **start the session through the press handler** and the check is the firmware's. If FF94C0 comes back 2, do not key |
| power level | band block +0x13 -> `0x36F82` -> `0x376A4` -> FFA9B0 (per-band tables `0x38458`-`0x38514`, alignment bytes FF801D..). Temperature cut-back `0x37FE2` (AN1 at 0xEB / 0xEF limits the level, 0xF4 stops) | key with the value the firmware computed; never a constant |
| repeater shift, ARS | `0x37278`: the transmit frequency is band block +0x1A shifted by +0x15 / +0x1E. ARS only fills those fields when the frequency is tuned (*measured* in main/README.md: 147.000 transmits on 147.600) | a session started through the press handler keys the **shifted** frequency, as PTT would. For simplex CW on a repeater sub-band the user turns the shift off; the mod should not bypass `0x37278` |
| AMS / DN | "digital" predicate, inlined everywhere (e.g. `0x23FF8`-`0x2402A`): mode = FF8D20 (band A) or FF8DD5 (band B, when FF8EA0 bit 6); 0 -> analogue; 1 -> digital; 2 (AMS) -> digital when FF8EB6 / FF8EC5 < 4. `0x2412C` sets FF8EB6 from the AMS transmit setting FF8DD2 at each PTT. Digital transmit takes other paths (`0x37CAA` from state 1, FFBBB3 / FFB0C3 requests to the SCI1 device, PA4 low, PI6 high) and has not been run | CW only when the predicate is 0 after the press handler has run (FF8EB6 = 4 with the defaults, *measured*). Otherwise release at once, or refuse before pressing. Forcing FM by writing the mode bytes was not tried |
| SCI1 in DN | blocks to the modem by DMAC1 | *measured*: none in FM transmit. Not examined for DN |
| APRS beacon, firmware-initiated transmit | requests in FFAADB (bit 0 set at `0x24734`, bit 2 at `0x24902`..), started through `0x24228`, which sets FFAAD7 = 1 and FF94C0 = 1 like the press handler; states 0x0D.. | **not traced**: what happens when a beacon comes due while FF94C0 is already 1. Do not start a CW session while FFAADB is non-zero, and treat this as open |
| dual watch / priority | FF8EA6, handled at `0x2405E`-`0x240B2` | the press handler's business |
| lock loss | state 2 -> 3 on PE3 high; 40 ms later `0x374A4` | keying by DAC or R7 does not unlock the synthesizer. If the firmware ends the transmission (FF94C0 = 0) the keyer must stop |
| key lock | `0x24114` | press handler |

## 6. Recommendation for the transmit half

**Principle.** Let the firmware enter and leave transmit through its own PTT path, and key only
inside its state 2. Everything in section 5 then stays the firmware's.

### Hook

One hook in the main loop in place of `jsr @0x35d8` at **`0x2D36`** (bytes `5E 00 35 D8`), ending
with `jmp @0x35d8`. It runs every pass, in receive and in transmit, just before the DAC flush,
so a store to a DAC shadow goes out in the same pass. At this point er0 need not be kept (the
loop reloads it from FF812A at `0x2C80`); `0x35D8` itself destroys er1, r2 and r6l. *Measured*:
the test stub destroyed r1l, r2l, er3, r4l, r5l and r6l there on every pass through boot,
transmit, keying and the return to receive, with no effect. Keep er7 and the interrupt mask as
found.

Virtual PTT: where the key state is injected is the input side's question (the scanner reads
PF7 at `0x1068E` with `mov.b @0x4e:8,r2l` / `and.b #0x80,r2l`; OR-ing a RAM flag in there makes
the firmware see a held PTT, with its own state FFA9F0, key codes and release).

### Enter CW transmit (once, at the first key-down)

1. Refuse if FF94C0 != 0, or FFAADB != 0, or the digital predicate (section 5) is true.
2. Assert the virtual PTT. The firmware does the rest: `0x23FF8`, state 0, 1, 2.
3. If FF94C0 becomes 2 (refused: band limits, lock-out), drop the virtual PTT and stop.
4. Each pass, in the hook, while FF94C0 = 1 and **FFAADD = 2**:
   * first pass in state 2: one synthesizer word R8 with FSK_EN clear, FFA9A3 = 0 (mic),
     amplifier request (section 4), `saved = FFA9B0`:

         mov.b #0xff,r4l ; mov.b r4l,@0xfb8d:16          ; PEDDR: PE2 / PE3 outputs
         bclr #2,@0x5d:8 ; bclr #3,@0x5d:8
         mov.b #7,r1l ; mov.b #8,r2l
         mov.w @0x9514:16,r3 ; bclr #2,r3h               ; base R8 word, FSK_EN (bit 10) off: 0x001F
         jsr @0x3a6a0
         mov.b #0xf3,r4l ; mov.b r4l,@0xfb8d:16

   * every pass: `v = FFA9B0; if v != 0: saved = v` (catches the firmware's own power changes),
     then `FFA9B0 = key down ? saved : 0`.

   The first element is late by the firmware's start-up (5-7 ms plus lock): the carrier cannot
   appear before FFAADD = 2.

### Key down / key up (inside the session)

    key down:   FFA9B0 = saved          (the hook's per-pass store does it)
                sidetone start          (three TMR writes, section 4)
                optional: bset #2,@0xaa38:16   (restart TOT per element)
    key up:     FFA9B0 = 0
                sidetone stop

With the R7 option: key down = R7 word 0x0084 one pass **before** the DAC store; key up = DAC
store, R7 word 0x0004 one or more passes later. Same PEDDR handling as above, r2l = 7.

Registers: the byte stores need none. `0x3A6A0` destroys er3 and r6l and needs r1l, r2l, r3 and
PEDDR as shown. TMR registers are plain stores.

### Leave CW transmit (after the hang time)

1. Sidetone stop; amplifier release (`bset #7`, `bclr #2` on FFA9E9).
2. Drop the virtual PTT. The firmware's release handler `0x2436E` and `0x34AC2` do everything:
   PI7, DACs to 0 (including FFA9B0 and FFA9A3), synthesizers back to receive, screen, LED.
   Nothing the session changed needs restoring: R8 is rewritten at the next transmit start,
   FFA9A3 by `0x370E4`, FFA9B0 by `0x376A4`. With the R7 option leave R7 at 0x0084 or not, it
   does not matter: set F1 is rewritten at the next transmit and receive uses set F2.
3. Stop the hook's stores as soon as FF94C0 != 1 or FFAADD != 2, whoever ended the
   transmission (TOT, temperature, lock loss): after that FFA9B0 belongs to the firmware.

Hang time is the mod's choice; while it runs the radio is in transmit with the carrier at 0
and does not receive. Full break-in would need the PTT path per element and is what section 1
advises against.

## What the simulator can and cannot show

`system/rfmodel.py` now reports the carrier: `tx_state()["carrier"]` and
`RfModel.tx_envelope()`; see "Carrier" in docs/rf-audio.md. It takes carrier = PLL transmit
buffer on, PI7 high, power DAC above 0, switching at the instant of the write.

Open on a real radio:

* whether power reference 0 gives no RF, and the rise and fall times (clicks);
* whether the LMX2571 buffer-off state is enough isolation, and what the PA does without drive;
* the real lock time, and with it the true PTT-to-carrier delay;
* that clearing FSK_EN silences microphone and tones (it rests on the inference that all
  modulation enters through the FSK port), and that it does not shift the carrier;
* that TMO3 is audible while transmitting, and its loudness;
* the real main-loop period (keying resolution) and bit-bang times;
* APRS beacons during a session; DN / AMS-digital transmit; band B transmit (all *read* only);
* what PA4, PI6, dacA channels 6 and 7 and P3.5 (set at `0x36CDA`) really switch.
