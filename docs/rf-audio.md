# FT5DR RF and audio hardware, as the MAIN firmware shows it

There is no schematic. Everything here was read out of `FT5D_MAIN_v1.21.bin` (addresses are code
addresses in that image, disassembly `work/dis/main.s`) or observed by running it in the
co-simulation and watching its pins. Each statement is tagged:

* **measured**: seen in the running simulation (the firmware did it);
* **read**: read in the disassembly, not exercised;
* **inferred**: a deduction about hardware that nothing confirms;
* **chosen**: a number in `system/rfmodel.py` that nothing pins down.

`system/rfmodel.py` is the behavioural stand-in built on this; `system/t_rfmodel.py` tests it
against the real firmware. Integration notes are at the end.

## Summary

| function | where | status |
|---|---|---|
| synthesizer A, B | two TI LMX2571 on PE2 (clock), PE3 (data), PE7 / PE6 (enables) | chip identified from the register map; frequencies measured |
| reference | 57.6 MHz, or 44 MHz on listed channels; trim on dacB ch 1 | read + measured (57.6), read (44) |
| "not locked" inputs | PE3 (A), PE2 (B) read back as inputs, high = stop | measured |
| receive on/off (battery save) | LMX2571 POWERDOWN every 100 ms | measured |
| S-meter | AN3 (A), AN5 (B) | measured |
| squelch noise | AN2 (A), AN4 (B); low = quiet | measured |
| squelch-open (BUSY) lines | PI1 (A), latch2 bit 8 (B) | measured |
| audio mute per receiver | latch3 bit 1 (A), latch7 bit 1 (B), low = heard | measured |
| speaker amplifier | PA2, high = on | measured |
| "digital signal" inputs | PA7 (A), P2.3 (B); high keeps analogue audio off in AMS | read + measured; source inferred |
| beeps | TMR2/3 square wave on TMO3, level bit latch2 bit 4 | read + measured |
| volume | dacA ch 3 (A), dacA ch 2 (B), table 0x3B6C | measured |
| transmit | PI7, PA4, PC2 high, PI6 low; LMX2571 set F1 with the TX buffer on | measured on band A |
| transmit power | dacB ch 2 | measured (two values), watts chosen |
| microphone gain | dacA ch 5, table 0x3716A; codec register 0x54 | measured / read |
| modulation path | LMX2571 FSK port in I2S mode (R34 = 0xD101, FSK_EN in transmit) | read; what feeds it is inferred |
| sine tones (DTMF, single tone) | on-chip D/A, 6552 Hz sample rate, TPU1 interrupt 0x299E | read |
| PA temperature | AN1 (inferred), power cut-back at 0xEB / 0xEF / 0xF4 | read |
| CTCSS / DCS decode | IRQ4 / IRQ5 period capture with TPU0 / TPU2 | read, purpose inferred |
| demodulator selection (FM / AM / WFM / digital) | not decoded | open |
| band filters | not decoded (latch3 / latch7 high bits) | open |
| SCI1 device (C4FM modem / vocoder) | framing only | open |

## Synthesizers: two LMX2571

`0x3A6A0` shifts 24 bits out on PE3 with PE2 as clock and PE7 (A) or PE6 (B) low: one bit of zero,
7 bits of register number, 16 bits of data. The initialisation at `0x3A06C` writes R60 = A000,
R58 = 8C00, R53 = 7806, R47, R46 = 001A, R42 = 0210, R41, R40, R39, R34, then R33..R25, the F1 or
F2 block, and R16..R9. Register numbers, reset values and the two blocks F1 (R1..R8) and F2
(R17..R24) are those of the **TI LMX2571** ("PLLatinum synthesizer with FSK modulation";
datasheet SNAS654). *Inferred* from the map, but the fit is exact, including the firmware's
channel-divider table.

What the firmware programs (*read* at `0x3A1A6`, *measured* on the bus):

| register | value | meaning (datasheet fields) |
|---|---|---|
| R0 | 2003 | RESET. Then 0243 / 0203: FCAL_EN, F1F2_INIT, F1F2_SEL = F2 (receive) / F1 (transmit); then 0043 / 0003 to clear F1F2_INIT. 1002 = POWERDOWN |
| R34 | D101 | differential reference input with termination, FSK_I2S_FS_POL = 1, FSK mode I2S |
| R35 | 2403 or 1B83 | MULT_WAIT = 1152 or 880 OSCin cycles = 20 us at **57.6 MHz** or **44 MHz**; push-pull outputs |
| R39 | 11FB | MUXout = lock detect, enabled |
| R40, R41 | 011C, 0101 | charge pump 156 uA |
| R4 / R20 | 30nn | prescaler /2, third-order modulator, N = nn |
| R1-R3 / R17-R19 | | NUM (24 bits), DEN = 0, which the chip takes as 2^24 |
| R5 / R21 | 0101 | no reference division |
| R6 / R22 | 80 + table, 81 | CHDIV2, CHDIV1 from the table at `0x3A66C`, PFD_DELAY 4, MULT bypassed |
| R7 / R23 | 0084 transmit, 1F44 receive | transmit buffer on / receive buffer on at full power |
| R8 / R24 | 041F transmit, 001F receive | FSK_EN (transmit; conditions at `0x3A344`), transmit buffer power 31 |

Frequency (*read* at `0x3A260`-`0x3A32C`, *measured*): the firmware converts the wanted output
frequency from BCD (FFAA52, 10 Hz units) to Hz, picks one of 17 ranges (`0x3A58C`), and divides
twice the frequency by a per-range constant (table `0x3A478`) into N and a 24-bit fraction.

    f_out = f_ref x 2 x (N + NUM / 2^24) / (CHDIV1 x CHDIV2)

| output MHz | divider | | output MHz | divider |
|---|---|---|---|---|
| below 67.2 | 80 | | 220 - 268.8 | 20 |
| 67.2 - 80 | 64 | | 268.8 - 310 | 16 |
| 80 - 90 | 56 | | 310 - 360 | 14 |
| 90 - 108 | 48 | | 360 - 430 | 12 |
| 108 - 134.375 | 40 | | 430 - 537.5 | 10 |
| 134.375 - 160 | 32 | | 537.5 - 660 | 8 |
| 160 - 180 | 28 | | 660 - 760 | 7 |
| 180 - 220 | 24 | | 760 - 860 | 6 |
| | | | 860 and up | 5 |

These keep the internal VCO between 4300 and 5376 MHz, which is the LMX2571's range.

**Reference.** With the first table the constant is 115.2 MHz / divider, so f_ref = 57.6 MHz
(*measured*: N = 42.3020833, divider 24 gives 203.050 MHz for VFO A on 145.000). 57.6 MHz is also
58.05 - 0.45 and 57.15 + 0.45, so the same oscillator can serve as second local oscillator for
both receivers' 450 kHz second IF (*inferred*). A second table (`0x3A4BC`, used when FFAAE7 bit 0
is set) fits f_ref = **44 MHz**, with R35 = 1B83. That flag is set for frequencies inside the 17
ranges of the table at `0x39BDA` (140.500-140.700, 141.350-141.550, 143.080-143.300, ...,
171.500-174.000,
431.400-432.600, 438.900-439.500, 445.800-447.100, 453.400-453.800, 459.000-462.600 MHz) or by
FF94FE. Latch3 bit 6 is the inverse of the flag (`0x39A44`) and dacB channel 1 gets a different
trim value (FF8068 instead of FF8056, `0x39A54`). *Inferred*: latch3 bit 6 switches the reference
oscillator to dodge receiver spurs, and dacB channel 1 is the reference's frequency trim. *Read*
only: the 44 MHz case was not exercised. The model takes f_ref from MULT_WAIT, so it follows.

**Receive frequency.** The firmware adds or subtracts the first IF before programming
(`0x39ACA`): band-block flag +0x8F bit 4 set means LO = f + IF. The flag is set (`0x34B74`) below
300 MHz and from 448 to 455 MHz, and clear elsewhere. IFs are 58.05 MHz (A) and 57.15 MHz (B)
(operating manual; *measured*: A on 145.000 has its LO at 203.050, B on 433.000 at 375.850).
Receive uses register set F2 with the RFoutRx buffer.

The model sees only the LO. It picks the candidate (LO - IF or LO + IF) that the rule above would
have produced. Where both fit (LO within one IF of 300 MHz, e.g. tuned to 200-300 MHz) it takes
the lower one. That is a guess; the real receiver is told by its band filters.

**Transmit frequency.** *Measured* on band A: PLL A is reset and reprogrammed in set F1 with the
transmit frequency itself (R6 = 8C81, N = 40.2777 for 145.000 MHz), RFoutTx on, FSK_EN set; PLL B
is powered down and latch7 cleared. Band B transmit (`0x3A6E4`, same code with PE6) was not
exercised.

**Power control.** Latch3 bit 8 and latch7 bit 8 are raised before each PLL's reset word
(`0x3A02C`, `0x3A04C`): *inferred* chip enables or supplies. With the squelch closed the firmware
powers both PLLs down (R0 = 1002) and re-initialises them every 100 ms (*measured*, default
settings): the receive battery saver. The receiver is on for about half of each cycle.

**"Not locked" inputs.** After programming, PEDDR goes from FF to F3 and the firmware reads PE3
(band A, `0x31A28`) and PE2 (band B, `0x338E0`) as inputs. If the line is high when the tuning
delay ends, the band's state machine (state byte at band block +0x93, handlers at `0x312AA`) goes
to state 2 and does nothing more: no squelch, no S-meter. With the lines low it reaches state 3
(receive). *Measured*: with the simulator's default of all inputs high, both receivers were dead;
that is the reason nothing reacted before this model existed. *Inferred*: the lines carry the
LMX2571 lock detect, inverted. The model drives them low while the PLL is powered and calibrated.

## The serial bus on port B

| device | shadow in RAM | notes |
|---|---|---|
| latch3 (strobe PB3), 12 bits | FF8172 wanted, FF8174 sent | `0x39C70` |
| latch7 (strobe PB7), 12 bits | FF8176, FF8178 | `0x39C8C` |
| latch2 (strobe PB2), 16 bits | FF817A, FF817C | `0x39CA8` |
| dacA (select PB5), 8 channels | FFA99E-FFA9A5 wanted, FFA9A6.. sent | `0x35D8` |
| dacB (select PB4), 8 channels | FFA9AE-FFA9B5, FFA9B6.. | `0x3628` |

The DAC word is 4 address bits and 8 data bits; the address is the channel number + 1 with its
bits reversed (table `0x36B4`: 8, 4, C, 2, A, 6, E, 1), so `Board.dac[(chip, address)]` maps to
channel 0..7 through that table.

| DAC channel | use | evidence |
|---|---|---|
| dacA 0, 4 | transmit only, 0 otherwise; ch 0 gets FF / 96 / high byte of 8CDC, 8CC8, A082 by band | *read* `0x36FF4`; purpose unknown (*inferred*: tone or modulation balance) |
| dacA 1 | FF after start-up | *measured*; unknown |
| dacA 2 | volume, receiver B | *read* `0x1EC34`, *measured* at the end of a transmission |
| dacA 3 | volume, receiver A | *read* `0x1EBFE`, *measured* with the VOL knob |
| dacA 5 | microphone gain: table `0x3716A` (08 20 40 60 80 A0 C0 E0 FF) indexed by the MIC GAIN setting FF89AD; 0 on receive | *read* `0x37130`, *measured* 80 in transmit |
| dacA 6, 7 | set per band at transmit start (97 and 5D on 145 MHz) | *measured*; `0x376BE`; unknown (*inferred*: deviation and a tuning voltage) |
| dacB 0 | receiver A front-end tuning voltage, computed from the frequency | *read* `0x31960`, *measured* 6D at 145 MHz, 0 in transmit |
| dacB 1 | reference trim (above) | *read* |
| dacB 2 | transmit power reference | *measured*, below |
| dacB 3 | receiver B front-end tuning voltage | *read* `0x33840`, *measured* 9E at 433 MHz |
| dacB 4, 5 | set by the code at `0x3B53E`-`0x3B910` | not examined |

Latch bits identified:

| bit | meaning | status |
|---|---|---|
| latch3 bit 8, latch7 bit 8 | PLL A / B enable | inferred from the sequence |
| latch3 bit 6 | reference select: 1 = 57.6 MHz | read |
| latch2 bit 8 | receiver B squelch open (green LED) | measured: follows B's squelch |
| latch2 bit 4 | inverse of setting FF8996 bit 0, written before each beep (`0x3A85C`) | read; *inferred*: beep level |
| latch3 bit 1, latch7 bit 1 | low = receiver A / B audio switched to the amplifier | measured, see "Audio path" |
| latch3 bits 0, 2 | set and cleared by the receive state machine (`0x31AFA`-`0x31B92`) | read; purpose unknown |

Idle values with the defaults (145 / 433 MHz, FM): latch3 = 542, latch7 = 902 (912 after a
transmission), latch2 = 0038. The remaining bits (band filters, demodulator selection, LEDs) are
**not decoded**.

Port bits:

| pin | behaviour | status |
|---|---|---|
| PI1 | high while receiver A's squelch is open | measured |
| PI7 | high in transmit on band A, also selects which register block the PLL code writes (`0x3A0EA`) | measured |
| PI6 | high on receive, low in transmit | measured |
| PI0, PA4, PC2 | high in transmit | measured. PI0 is the red LED; PC2 / PC3 are the battery saver's receiver B / A lines (`0x365EA`: PC2 is high because receiver B is off) and PA4 is set only in analogue mode (`0x3693E`): none is a PA enable. See docs/cw-mod/tx-side.md |
| PA2 | speaker amplifier: high while anything is to be heard (a receiver, the monitor switch, a beep) | measured |
| PA7, P2.3 (inputs) | "digital signal" for receiver A / B, see "AMS" below | read + measured |
| PF7 | PTT, **active high** (`0x1068E`: state 0 waits for low, then high gives key code 0x17) | read + measured |

## S-meter and squelch

The A/D routine at `0x33E4` converts, every 5 ms tick: AN2 to FFA998, AN3 to FFA999, and (unless
mono-band, FF8DDE) AN4 to FFA99A, AN5 to FFA99B; AN1 every 8th tick to FFA99C; AN0 (battery)
every 6th. Eight bits are used.

Each receiver has an alignment record (pointer FF8162 for A, FF8166 for B; the records live in
the alignment area copied from the EEPROM, a different record per frequency range):

    [0] squelch hysteresis   [1] noise threshold at SQL level 1   [2] at SQL level 15
    [3] S-meter first segment   [4] S-meter full scale

Defaults seen: A at 145 MHz `00 8A 4B 1C 43`, B at 433 MHz `00 8B 4F 1E 48`.

**S-meter** (`0x40542` for A reading FFA999 = AN3, `0x407A2` for B reading FFA99B = AN5):
10 if the reading is at least [4]; otherwise the number of thresholds [3], [3] + step, ...
(step = ([4] - [3]) / 8, nine thresholds) it reaches. The result goes to band block +0x80 / +0x81
and from there to payload offset 93 (A) / 169 (B) of the F1 00 screen frame. It is forced to 0
while the squelch is closed. *Measured*: AN3 = 0x50 gives 10, AN5 = 0x30 gives 4.

**Noise squelch** (`0x32718` for A reading FFA998 = AN2, the same code for B with FFA99A = AN4):
the threshold is [1] at SQL level 1 and moves linearly to [2] at level 15 (level in FF8970,
default 1), both minus half of [0]. The squelch **opens when the reading is at or below the
threshold** and closes when it rises above threshold + [0]. So the input is a noise voltage: high
with no signal, low with quieting. The result is band block +0x90: 0 open, 2 closed.
*Measured*: AN2 = 0x18 opens A, 0xD0 closes it. SQL level 0 takes a separate path (`0x3277E`).

**Squelch-open lines.** *Measured*: when A's squelch opens, PI1 goes high; when B's opens, latch2
bit 8 goes high. These are the green BUSY LEDs (main/README.md, "Indicators"); they follow the
carrier squelch and do **not** switch the audio.

**Audio path.** The state machine at `0x3B4C0` (state FFA9EB, called every main-loop pass) owns
the speaker. Its requests are the bits of FFA9E9: bit 0 / 1 = receiver A / B wants to be heard
(set and cleared by the receive state machines through `0x32936`, `0x32A76` and the like), bit 2
= a beep (`0x3A90C`), bit 3 = DTMF (`0x3B0E0`), bit 7 = "something changed". *Measured*, with a
-70 dBm FM signal put on one receiver and then the other:

| | PA | latch3 | latch7 | dacA 3 / 2 |
|---|---|---|---|---|
| idle | 09 | 542 | 902 | as left |
| A heard | 0D | 540 | 902 | A's volume written |
| B heard | 0D | 542 | 900 | B's volume written |

So **PA2 is the speaker amplifier** (switched on 20 ms before the sound, timer FF953B,
`0x3B600`; it is also high for a beep with both receivers quiet), and **latch3 bit 1 / latch7
bit 1 low switch receiver A / B through** (the same bits drop while the monitor switch is held).
While the machine is in its "on" state (2) it calls `0x3B656` on every pass, which re-applies the
volume of each receiver that is heard (`0x1EBFE`, `0x1EC34`).

**AMS and the "digital signal" inputs.** With a band's mode at AMS (FF8D20 for A, FF8DD5 for B
= 2, the default; *inferred* from the code that sets them: 0 = analogue, 1 = digital), the
receive state machine reads an input pin before it asks for audio: **PA7** for A (`0x31C46`,
`0x31D26`), **P2.3** for B (`0x33BD2`, `0x33C94`). High restarts a 250 ms timer (FF9582 / FF9593
= 0x19) and takes the "audio off" exit (`0x31D48` -> `0x32A76`); only when the pin has been low
for 250 ms is bit 0 / 1 of FFA9E9 set. *Measured*: with PA7 high and a strong FM signal on A,
PI1 (BUSY) is high and the S-meter moves, but FFA9E9 bit 0 stays clear, the amplifier stays off
and A's volume DAC is never written; with PA7 low the audio comes on by itself. The same for B
with P2.3. *Inferred*: the lines come from the C4FM modem and mean "this is a digital signal".
The simulator used to leave them floating high, which is why nothing was heard after power-on
until the volume was changed or the transmitter keyed; `Board` now holds them low and the model
raises one only for a `c4fm` signal.

**Volume.** `0x1EBD8` looks the volume step (band block +0x6C, 0..32) up in the table at `0x3B6C`
(00 01 02 03 04 05 07 09 0B 0D 10 13 16 1A 1E 22 28 2E 35 3A 42 4B 57 65 78 ...) and writes dacA
channel 3 (A) or 2 (B). *Measured*: VOL clicks move dacA channel 3 through 13, 16, 1A.
The model takes speaker amplitude proportional to the DAC value (*chosen*).

**The power-on mute.** The volume routine returns step 0 while timer FF9565 runs (`0x6B6C`). The
start-up code sets it to 1 s (`0x10AE4`, called once from `0x2BA0`; ordinary key presses do not
come this way), so the volume written at the end of the power-on beep (`0x3AAA4`, 0.3 s later) is
0. Nothing is scheduled for the moment the timer ends; the volume comes back because the audio
state machine re-applies it on every pass while a receiver is heard (above). *Measured* with a
signal on A from the start: dacA 3 is 0 from 1.22 s to 2.19 s after the reset and 0x10 from then
on, with no key or knob touched. With no signal the DACs stay at 0 until a squelch opens, which
is harmless.

The audio codec at I2C 0x30 (TLV320ADC3101 by its register use) is an A/D converter only. It is
written once at start-up and at transmit start (register 0x05 = 0x91: PLL on; 0x54 = 0x0A: right
channel +5 dB), never for volume. *Inferred*: it digitises the microphone for the modulator.

## Transmit

*Measured* on band A, 145.000 MHz, FM, pressing PTT (PF7 high):

1. PLL B powered down, latch7 = 000, receiver tuning DACs (dacB 0, 3) to 0;
2. PLL A reset and programmed in set F1 on the transmit frequency, transmit buffer on, FSK_EN;
3. PI = 91 (PI7, PI0 high, PI6 low), PA4 and PC2 high;
4. dacA 5 = 80 (mic gain), dacA 6 = 97, dacA 7 = 5D, dacB 2 = power;
5. codec registers 0x05 and 0x54;
6. the screen frame shows the power bar.

Release reverses it: dacB 2, dacA 5, 6 to 0 (`0x34AC2`), both PLLs back to set F2.

**Power.** `0x376A4` writes dacB channel 2 from a per-band table (`0x377DE`, table `0x38514`,
scaled by alignment bytes at FF803D..) indexed by the power setting at band block +0x13.
*Measured* values at 145 MHz: 98 with the default (HIGH) setting in the current simulation, 3C in
earlier runs with the same setting (the supply-voltage handling changed in between; the firmware
derates on battery type and voltage), 0B with the setting forced to 0. The model maps 0B to 0.3 W
and 98 to 5 W with a power law between (*chosen*).

**Power cut-back.** `0x37FE2` reads AN1 (FFA99C) during transmit: at 0xEB the power setting is
limited to 1, at 0xEF to 0, at 0xF4 transmission is stopped (`0x37424`). *Inferred*: AN1 is the
PA temperature. `0x4127C` also compares it with 0xAE elsewhere. The simulator's default of 0x80
keeps it out of the way; the model does not drive it. No forward-power or SWR reading is used.

**Modulation.** R34 puts the LMX2571's FSK port in I2S mode and FSK_EN is set in transmit, so
the carrier is modulated by a digital sample stream clocked into the synthesizer. *Inferred*:
the stream comes from the device on SCI1 (below), which gets the microphone from the codec, for
FM and for C4FM alike. Nothing in MAIN touches the samples.

**Tones.** The TPU1 compare interrupt (`0x299E`, TGRA = 0x989: 16 MHz / 2442 = 6552 Hz) runs two
phase-accumulator generators over the sine table at `0x379E`:

* one tone to DADR1 when FFAADA bit 7 is set: phase FFAABA, increment FFAABC
  (Hz = increment x 6552 / 65536);
* two tones summed to DADR0 when FFAADA bit 2 is set (DTMF): phases FFAAC2 / FFAAC4, increments
  FFAAC6 / FFAAC8.

*Read*; the firmware was not made to run them (the model's D/A path was tested with samples
written straight to the registers). Which of 1750 Hz tone call and CTCSS use the single-tone
generator was not traced. The DTMF sequencer (`0x3AFDE`) asks for the speaker amplifier (FFA9E9
bit 3), so DTMF is heard as a sidetone. The model hooks writes to DADR0 / DADR1, reports the
frequency it finds there (below 300 Hz as `ctcss_hz`, otherwise as `tone_hz`), and plays both
channels into the speaker while PA2 is high. What switches the D/A outputs between the modulator
and the speaker was **not found**; the model sends them to both.

**Beeps.** Not the D/A: a square wave on the **TMO3** pin from 8-bit timers TMR2 / TMR3 run as
one 16-bit counter (`0x233E`: TCR_2 = 0x0C, counting TCNT_3 overflows and clearing on compare
match A; TCR_3 = 0x02, 16 MHz / 64 = 250 kHz). The sequencer at `0x3A7A6` (command FFAAE8,
state FFAAF0) takes (note, length) pairs from a pattern (key beeps: table `0x3ABCE`, others
through `0x3AC3A`), writes the note's word from `0x3BD2` to TCORA_2:TCORA_3, clears TCNT and
sets TCSR_3 = 03 (TMO3 toggles at compare match A, `0x3A978`); the length runs in timer FF9541
(10 ms units, 0x0B = 110 ms); clearing the low bits of TCSR_3 ends the note. The pitch is
250 kHz / (2 x (word + 1)): the table is a chromatic scale from C4 (478: 261 Hz) to C7
(60: 2049 Hz). By the chip manual TMO3 follows the low byte only, so words above 255 would
toggle twice per period; the key-beep patterns use note 12 (239) and higher. Before each beep
`0x3A85C` copies the inverse of setting FF8996 bit 0 into latch2 bit 4 (*inferred*: beep level;
1 with the defaults). *Measured* (pitch from an FFT of the model's speaker output, against the
timer word): power-on beep 520.8 Hz then 1388.9 Hz, 110 ms each; F MENU 1302.1 Hz; BACK and A/B
1041.7 Hz. The receive audio is **not** muted for a key beep: the beep is added to it (the
volume routine is called at the start and end of every beep, `0x3A8EC` / `0x3AAA4`, but returns
the same step unless the power-on timer runs or the pattern asks for fixed step 0x18).

**Tone squelch decode.** IRQ4 and IRQ5 (`0x2942`, `0x2970`) read and clear TPU0 / TPU2 counters
and jump through RAM vectors FF811A / FF811E, which the receive state machine points at
`0x171C`, `0x1784` or `0x181A` (`0x31ACC`-`0x31B16`) depending on the squelch type. *Inferred*:
each receiver has a tone filter and comparator whose output period MAIN measures; CTCSS and DCS
are decoded in MAIN, not by an external decoder chip. The model does not generate these edges, so
tone squelch will not open.

## The SCI1 device

SCI1 is clocked synchronous with an external clock (SMR = 80, SCR = 52 on receive). *Read*:

* MAIN sends blocks by DMAC1 (`0x4A2F2`): 96 bytes when the first byte is 0x15, 0x16 or 0x19
  (or 0x0C-0x0E in mono-band), else 32 bytes; P3.1 is lowered for the block.
* Received bytes go to a ring at FF23C8-FF27C7 (`0x583F2`).
* IRQ2 (`0x58458`), both edges, is a handshake from the device (level in FFB0AA bit 7); a pulse
  shorter than 0x7D00 counts of TPU4 sets FFB134.
* P3.0-P3.3 and PH2 are sequenced at `0x58736`-`0x587C4` (*inferred*: reset and boot of the
  device).

*Measured*: in FM receive and transmit MAIN sends nothing on SCI1. What the blocks contain, and
what MAIN needs back before it shows a digital (DN / VW) signal as received, was **not decoded**.
C4FM in the model is a placeholder: a `c4fm` signal moves the S-meter and opens the noise squelch
like any carrier; nothing is decoded and the firmware will not show a call sign or switch AMS to
DN. In AMS it is silent (see "AMS and the digital signal inputs"), with the mode fixed to FM it
sounds like hiss.

## Not found

* Which latch or port bits select AM, FM, wide FM and the digital path, the band filters and
  the earphone / microphone jacks.
* What drives PA7 and P2.3 (taken to be the C4FM modem), and what switches the D/A tones between
  the modulator and the speaker.
* The broadcast-band receiver (the manual says direct conversion for AM / FM broadcast).
* DCS generation, and the path of CTCSS on transmit.
* Band B transmit was read, not run.

## The model (`system/rfmodel.py`)

`RfModel(main_machine, board)` uses only `Board.on_word` (chained, an existing callback is kept),
`Board.pll / dac / latch`, `Machine.port_out`, `Machine.set_pin`, `Machine.analog`,
`Machine.sci[1].tx_log`, and hooks of its own on the on-chip D/A registers, on TMR_3's TCSR
(`main.cpu.hook(...)` + `main.write_hooks`) and on port A's output latch (`Machine.on_port`,
chained). `Board` holds PA7 and P2.3 low when there is no model. It never reads firmware RAM.

| it does | from |
|---|---|
| tuned frequency per receiver, transmit frequency | LMX2571 register words, formula above |
| receiver powered or not | R0 POWERDOWN / RESET, RFoutRx enable |
| drives PE3 / PE2 low when the PLL is powered | |
| drives AN3 / AN5 (RSSI) and AN2 / AN4 (noise) | signals within the IF passband of the tuned frequency |
| drives PA7 / P2.3 high for a `c4fm` signal half-way out of the noise, low otherwise | |
| speaker audio, 16 kHz int16 | demodulated tone or WAV, noise by quieting, gated by latch3 / latch7 bit 1 and PA2, scaled by dacA 3 / 2 |
| beeps | every write to TMR_3 TCSR starts or ends a note; the square wave is integrated exactly over 1/64000 s steps, low-passed (63-tap FIR, 7 kHz) and decimated by 4 |
| D/A tones at the speaker | the bytes written to DADR0 / DADR1, taken as 1 / 6552 s apart (TPU1's TGRA), cubic interpolation to 16 kHz, 6 samples of delay against arrival jitter |
| tx_state | PLL set with the receive buffer off and the transmit buffer on or PI7 high; dacB 2 for watts; mic samples and DADR tones for deviation and tone; `carrier`, below |
| tx_envelope | carrier on / off transitions, stamped at the write that made them |
| tone_envelope | on / off transitions of the firmware's two-tone generator (samples to D/A channel 0: DTMF, or the keyed tone of the CW mod's MCW build), stamped like tx_envelope |

Chosen numbers (class attributes): IF filter flat to +-7.5 kHz then 60 dB down over 5 kHz; image
60 dB down; RSSI reading 0x1C at -120 dBm and 0x43 at -90 dBm, linear in dB (so the default
S-meter is full at -90 dBm); noise reading 0xD0 at -127 dBm falling to 0x18 at -107 dBm (so the
default squelch, level 1, opens near -119 dBm); full audio at 5 kHz deviation; a full-scale
microphone gives 5 kHz deviation at mic-gain DAC 0x80; a firmware tone counts as 3 kHz; a beep
is 0.1 of full scale (0.04 with latch2 bit 4 low), a full-swing D/A tone 0.25; beeps and D/A
tones pass a 300 Hz high-pass (AC coupling, and it keeps CTCSS out of the speaker).

Placeholders and limits: the receiver's mode is not known to the model (`receivers()[x]["mode"]`
is None), so it demodulates each signal the way it is modulated, with one channel width; AM and
wide FM are not distinguished; `tx_state()["mode"]` is "FM" unless SCI1 traffic is seen while
keyed ("DN", untested); C4FM as above, and because the model raises the "digital signal" line
for it, a `c4fm` signal is silent while the band is in AMS (the firmware waits for the modem) and
is hiss only with the mode fixed to FM; lock is immediate. `receivers()[x]["squelch_open"]` is
the BUSY line, `["audio"]` says whether the receiver is switched through to a running amplifier.
The speaker sample count follows the clock passed to `update()`, not the sum of the requested
step lengths (Radio.step runs whole 50 us slices).

### Carrier

`tx_state()` has `"carrier": bool` whenever `"tx"` is true, and `RfModel.tx_envelope()` returns
and clears a list of `(virtual_time, carrier_on)` transitions. The model treats the carrier as
**on** when all three hold, which are the three things the firmware itself switches on the way
into and out of transmit (docs/cw-mod/tx-side.md has the sequence):

* a synthesizer is powered, with the transmit buffer on (R7 / R23 bit 7) and the receive buffer
  off in the register set in use;
* the transmit line **PI7** is high (*inferred*: transmit supply or antenna switch; the firmware
  raises it first on PTT and drops it first on release, `0x39AE8` / `0x24508`);
* the power reference, dacB channel 2, is above 0.

Transitions are noted in the hooks for PLL words, dacB words and port I, with `Machine.now` at
that moment, not at `update()`. `Machine.now` advances once per `Machine.step` (2000
instructions), so the stamp is up to 0.25 ms early. Lock time, the power loop's rise and fall
and any carrier leaking through at reference 0 are not modelled: the edge is instant.

`"tx"` stays true while the firmware is in transmit with the carrier keyed off by any of the
three (so `{"tx": True, "carrier": False}` is "key up"); `"watts"` is what the power DAC asks
for. R7 / R8 written by themselves take effect at once (output buffers, FSK_EN); with FSK_EN
clear `dev_hz` is 0 and no tone is reported. A mic-gain DAC (dacA ch 5) of 0 mutes the
microphone; before that channel is first written the gain counts as the default.

### Integrating into `cosim.Radio`

    from rfmodel import RfModel
    # in __init__, after self.board = Board(self.main):
    self.rf = RfModel(self.main, self.board)
    self.main.set_pin("F", 7, 0)          # PTT is active high; released = low

    # in step(), after the while loop (once per call, with the seconds just run):
    self.rf.update(self.now, seconds)

    def audio_out(self, n):      return self.rf.audio(n).astype("<i2").tobytes()
    def mic_in(self, samples):   self.rf.mic(samples)          # bytes are accepted
    def set_signals(self, s):    self.rf.set_signals(s)
    def set_antenna(self, b, l): self.rf.set_antenna(b, l)
    def tx_state(self):          return self.rf.tx_state()

`update()` produces `seconds x 16000` speaker samples per call (it carries the fraction), so
`audio_out` stays in step with virtual time and `_audio_t` is no longer needed. If something
else sets `board.on_word` after the model is made, it must call the model's `_on_word` too.
`Board.key("PF7", down)` currently drives PF7 low for "down"; for PTT that is inverted.
