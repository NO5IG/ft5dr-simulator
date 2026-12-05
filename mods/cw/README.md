# CW (Morse) transmit for the FT5DR: a MAIN firmware mod

> **Runs on a real FT5DR.** The mod has been flashed to a USA FT5DR with the
> [flasher](../../flasher/README.md) and works well there keyed from the radio's own side
> buttons: PTT as a straight key, MONI and SQL as the paddles of the iambic keyer, BACK + DIAL
> for the speed, the tone from the speaker as sidetone, and the keyed tone copied as Morse on a
> second FM receiver (an Icom IC-2730). The radio kept its settings and behaves normally with
> CW off. **The external key interface is untested**: no key or paddle has been wired to the
> microphone or DATA jack, and [Wiring a key](#wiring-a-key) is read from the firmware, not
> tried. Nothing has been measured with instruments (timing, deviation, spectrum, power). One
> fault is known on hardware: no beep when the mode changes
> ([hardware log](../../docs/flasher/hardware-log.md)).
>
> The build that was on the radio could also send a keyed, unmodulated carrier (A1A), switched
> with BACK + A/B. That emission and its switch have been removed; **this tone-only build has
> been run in the simulator and not yet on a radio**. Everything under
> [Measured results](#measured-results) comes from the simulator, which runs the real MAIN and
> SUB firmware on emulated processors with a behavioural model of the RF and audio hardware.
> Step-by-step flashing instructions are in the
> [root README](../../README.md#putting-the-cw-firmware-on-a-radio); read
> [Limits and risks](#limits-and-risks-on-real-hardware) first.

The mod patches a copy of Yaesu's `FT5D_MAIN_v1.21.bin` so that the radio can send Morse code
with a straight key or a paddle. What goes out is **F2A** ("MCW"): a normal FM carrier, held
for the whole over, modulated by a keyed 700 Hz tone. Any FM receiver hears it as Morse, and
the same tone at the radio's speaker is the sidetone.

With CW switched off the radio behaves as before. The mod is about 2.3 KiB of H8SX assembly in
erased flash at `0x80000` and ten small hooks; it keeps its state in RAM the firmware never
uses, so CW is off after every power-on.

Background: [docs/cw-mod/tx-side.md](../../docs/cw-mod/tx-side.md) (how the firmware transmits
and how to key it) and [docs/cw-mod/hooks.md](../../docs/cw-mod/hooks.md) (inputs, hook points,
free space, the build chain).

## Building

    nix develop -c make -C mods/cw                  # build/FT5D_MAIN_v1.21_cw.bin
    nix develop -c make -C mods/cw test             # the image and every test, about 10 minutes
    nix develop -c make -C mods/cw dis              # listing of the mod

| option | default | meaning |
|---|---|---|
| `CW_WPM` | 20 | speed after power-on (change it on the radio with BACK + DIAL). The dit is `1200 / CW_WPM` ms, rounded down to a whole millisecond |
| `CW_HANG` | 7 | hang time: how long the radio stays in transmit after the last element, in dit lengths (420 ms by default) |

A copy of the default build is kept in the repository as `prebuilt/FT5D_MAIN_v1.21_cw.bin`, for
flashing without building ([step by step](../../README.md#putting-the-cw-firmware-on-a-radio));
the build reproduces it byte for byte. After changing the mod, copy the new `build/FT5D_MAIN_v1.21_cw.bin`
over it and update the SHA-256 in the root README.

The stock image is only read. `patch.py` refuses to write unless every hook finds the original
bytes it expects and the mod's area is erased flash. There is no C compiler for this CPU: the
chain is `h8300-elf-as`, `ld`, `objcopy` from the dev shell.

To run the image in the simulator:

    nix develop -c python3 system/cosim.py 6 --nvram system/testdata/defaults.nv \
        --main-image mods/cw/build/FT5D_MAIN_v1.21_cw.bin

## Using it

### Mode key

**Hold BACK for at least one second on the VFO screen** (VFO mode, dual-band display) **and let
go.** Each hold steps OFF -> STRAIGHT -> IAMBIC -> OFF. The mode changes when the key is
*released*, not at the one-second mark, and is announced then by one of the firmware's own beeps.
Nothing sounds while the key is down, however long it is held; a hold during which DIAL was
turned is a speed adjustment (below) and does not step the mode.

| mode | beep (firmware beep number) | measured at the speaker |
|---|---|---|
| STRAIGHT | one high beep (`0x04`, the F MENU key's) | 1 note, 115 ms, about 1300 Hz |
| IAMBIC | two beeps of the same pitch (`0x1A`) | 2 notes, 115 ms each, about 960 Hz |
| OFF | two tones, high then low (`0x18`) | 2 notes, 115 ms each, about 860 Hz then 530 Hz |
| refused | the firmware's "not accepted" triple beep (`0x1D`) | 3 notes, about 780 Hz |

The beeps follow the BEEP setting (with beeps off the mode changes silently). On the one real
radio the mode changed but **no beep was heard**; the cause has not been looked for. The blanked
mode label is the indication to go by. While CW is on,
the operating band's mode label ("FM") is blanked on the LCD: SUB has no "CW" icon.

A change is refused when

* the operating band is in digital mode (DN, or AMS with a digital mode chosen): CW cannot be
  switched on, and if it was on, the hold switches it off;
* MONI or SQL is held while entering or leaving IAMBIC;
* the radio is transmitting.

A short press of BACK does what it did before.

The mode key works on the VFO screen only (memory mode, the mono-band screen and the menus use
other key tables). CW stays on while you are elsewhere, so switch it off before using PTT for
anything else.

### STRAIGHT

The **PTT line** is the key: down = tone. The PTT switch on the side of the radio works as a
key. The first key-down starts an FM transmission through the firmware's own PTT handler;
the tone then follows the key while the carrier stays up; 420 ms (`CW_HANG` dits) after the last key-up the radio
returns to receive (semi-break-in).

### IAMBIC

| input | function |
|---|---|
| PTT line (PF7, high = closed) **or** the MONI key | dit paddle |
| DATA jack serial input RxD4 (P6.1, low = closed) **or** the SQL key | dah paddle |

MONI and SQL are for trying the keyer without any wiring; their normal functions are switched
off while IAMBIC is on, and so is the DATA jack's serial receiver (a closed paddle contact on
RxD would be a continuous break). Both come back when you leave IAMBIC.

The keyer is **iambic mode B**: a held paddle repeats its element; both paddles squeezed
alternate dit and dah (the dit first if both close together); an element once started is
always completed, with its one-dit space; a paddle closed at any time during the opposite
element or the space after it is remembered and sent next, so a squeeze released during an
element is followed by one more of the other element. A tap shorter than a dit gives one whole dit.

### What goes out

| | |
|---|---|
| carrier | FM, on the transmit frequency, up from the first key-down until the hang time after the last element has passed |
| modulation | a 700 Hz tone from the firmware's own two-tone (DTMF) generator while the key is down, nothing while it is up; the microphone is muted for the whole over |
| sub-tone | CTCSS / DCS as configured on the band, so tone-squelched receivers and repeaters open |
| sidetone | the same tone, at the speaker |
| who can hear it | any FM receiver. A receiver in CW or SSB mode hears a continuous carrier, not the keying |

There is no keyed-carrier (A1A) emission in this build, and BACK + A/B does nothing special:
A/B is the firmware's own key again.

### Speed

**With CW on (either mode), hold BACK and turn DIAL**: each click is one WPM, clockwise faster,
from 5 to 50 WPM. Every change sounds the single high beep (`0x04`); a click at either limit
sounds the "not accepted" triple beep. While BACK is down DIAL does not tune, and that hold
neither steps the mode nor does BACK's short-press function, whether it lasted a tenth of a
second or five. DIAL alone tunes as always. With CW off, BACK + DIAL is the firmware's own
(DIAL tunes).

The speed starts at `CW_WPM` the first time CW is switched on after power-on and is kept, across
mode changes and CW off, until the radio is switched off; it is not saved in the EEPROM. There
is no readout: SUB has nothing to show it with, so count clicks from a limit or listen.

The speed is a RAM byte in WPM (`cw_wpm`, `FF7022`); the dit length in milliseconds (`cw_dit`,
`FF7007`) and the hang time (`cw_hang`, `CW_HANG` dits) are derived from it at each change;
dah = 3 dits, space = 1 dit. The keyer's clock is 1 ms, so the dit is `1200 / WPM` rounded down:

| WPM | 12 | 15 | 18 | 20 | 22 | 25 | 28 | 30 | 35 | 40 |
|---|---|---|---|---|---|---|---|---|---|---|
| dit, ms | 100 | 80 | 66 | 60 | 54 | 48 | 42 | 40 | 34 | 30 |
| true WPM | 12.0 | 15.0 | 18.2 | 20.0 | 22.2 | 25.0 | 28.6 | 30.0 | 35.3 | 40.0 |

The straight key has no speed; the WPM setting only sets its hang time.

### What stays the firmware's

The keyer never switches the transmitter on by itself. It presses a *virtual PTT*, and the
firmware's own handlers do the rest, so these all behave as for the PTT switch:

* **band limits / TX inhibit**: outside the transmit bands the firmware refuses with its beep
  and nothing is sent;
* **time-out timer (TOT)**: counts the whole CW transmission including pauses shorter than the
  hang time; when it expires the firmware ends the transmission, and the key must be released
  before anything is sent again;
* **busy-channel lock-out, key lock, PTT delay, repeater shift, power level, temperature
  cut-back**: the firmware's. With a repeater shift set, CW goes out on the shifted frequency
  like speech would; switch the shift off for simplex CW;
* after any refusal the virtual PTT stays pressed until all keys are up, exactly as a held PTT
  switch would, and nothing is retried until then.

## Wiring a key

**Everything in this section is inferred from the firmware. There is no schematic, and nobody
has measured the jacks.** The firmware shows which MCU pins it reads and how; it cannot show
what is between those pins and the connectors.

| what | known from the firmware | inferred, unverified |
|---|---|---|
| straight key / dit paddle | the only PTT input the firmware reads is PF7, high = pressed, no debounce of its own | that the MIC/SP jack's PTT (Yaesu speaker-mics load the microphone line through about 2.2 kOhm to signal PTT) is turned into a logic level by hardware and joins the side switch on PF7. If so, a key between the microphone contact and ground through such a resistor keys the radio. Resistor value and plug pin-out are not known from this work |
| dah paddle | SCI4's receive pin is P6.1; the firmware enables its input buffer; the port bit can be read while the serial function is on | that the DATA jack's serial input is a plain logic-level line to P6.1, idle high, that a contact to ground can pull low without harm. A level shifter or inverter in between would change everything. The jack's pin-out is unknown |
| MONI / SQL as paddles | PF4 / PF5, low = pressed | nothing: these are the radio's own keys |

Before wiring anything to the DATA jack, measure it: with the radio off, check for continuity
and for what the pin idles at; a one-instruction test patch that copies `PORT6` bit 1 to an LED
would settle whether the firmware sees a contact there.

A key on the PTT line is also a PTT: with CW **off** it transmits FM.

## Measured results

All numbers are from `make -C mods/cw test` (`t_cw.py`, `t_hooks.py`): the patched image running
with the real SUB firmware in the co-simulation, started from `system/testdata/defaults.nv`
(band A, 145.000 MHz, AMS with FM chosen, 5 W). Keys are driven in exact 1 ms steps of virtual
time; the keying is observed through `RfModel.tone_envelope()`, which stamps every on / off
transition of the firmware's tone generator (the samples it writes to the modulator's D/A
converter) with the firmware's clock, and the carrier through `RfModel.tx_envelope()`. The
Morse decoder is [`morse.py`](morse.py). "Error" is tone on-time minus keyed time.

### Straight key: "CQ CQ DE N0CALL K" hand-keyed timing (44 elements)

| speed | decoded from the tone | sessions (carriers) | first element error | largest error | mean error | key-down to tone | largest gap error (within a session) |
|---|---|---|---|---|---|---|---|
| 15 WPM | `CQ CQ DE N0CALL K` | 5 | -0.07 ms | -2.01 ms | -0.24 ms | 6.3 to 8.2 ms | -0.75 ms |
| 20 WPM | `CQ CQ DE N0CALL K` | 1 (10.9 s) | -0.20 ms | -1.21 ms | -0.26 ms | 7.3 to 8.3 ms | 0.36 ms |
| 25 WPM | `CQ CQ DE N0CALL K` | 1 (8.8 s) | -0.18 ms | -1.22 ms | -0.21 ms | 7.3 to 8.2 ms | -0.66 ms |

* Tolerance asserted by the test: every on-time within **2.5 ms** of the keyed time; the
  decoder estimates the speed itself. The tone follows the key 6 to 8 ms later (one 1 ms
  sample, the main-loop pass that applies it, and the tone generator's 6552 Hz sample clock),
  so an element can be up to about 2 ms long or short; most are within 1 ms, and one element
  of the 44 at 15 WPM is 2.0 ms short. (Inferred from the spread of the delay; which loop
  pass was late was not traced.)
* The carrier is not keyed: one carrier per session, up for the whole over.
* At 15 WPM the word space (560 ms) is longer than the hang time (420 ms), so the radio
  returns to receive between words and starts a new transmission for each: five sessions,
  every first element intact.
* A single 30 ms element after idle: error -0.17 ms. A single **6 ms** element, shorter than
  the transmitter's start-up: sent whole, error -0.19 ms.
* A contact that chatters for 2 ms at each edge of a 60 ms dit: one clean element.
* Mid-element: carrier on 145.000 MHz, FM, 701 Hz at the modulator as the model names it
  (increment `0x1B5A` = 700 Hz), 3 kHz deviation as the model credits any firmware tone,
  although a loud 1200 Hz microphone tone is fed the whole time; microphone-gain DAC 0.
  Between elements: firmware still in transmit (red LED), carrier on, deviation 0.
* After the hang time: `tx_state` is `{"tx": False}`, the firmware's release handler ran (screen
  frame F1 00, LED off or green), receive audio from a signal on the frequency is back.
* The synthesizer is left as the firmware set it up (R8 = `041F`, FSK_EN set). Afterwards,
  with CW off: PTT gives a normal FM transmission, 2.5 kHz deviation from the microphone.

"Key-down to tone" is 3 ms of debounce plus the firmware's transmit start-up for the first
element of a session, and the same delay for every later one (see "No element is shortened"
below).

### Sidetone

| | measured |
|---|---|
| frequency at the speaker during key-down | 700 Hz (the keyed tone itself, through the firmware's DTMF monitor path) |
| level between elements and after the over | 0 (silent) |
| speaker amplifier (PA2) | on 0.2 ms after the first tone, off after the end of the hang time |
| afterwards | tone generator and TPU1 stopped, amplifier request released; a key beep sounds normally; receive audio normal |

### Iambic keyer (tone on-times and spaces, worst error against the nominal value)

| speed | dit | dit paddle held | dah paddle held | squeeze, released in the 2nd dah |
|---|---|---|---|---|
| 15 WPM | 80 ms | 4 dits, -1.09 ms | 4 dahs of 240 ms, 0.25 ms | `. - . - .` (mode B's extra dit), 0.27 ms |
| 20 WPM | 60 ms | 6 dits, -0.32 ms | 5 dahs of 180 ms, -0.31 ms | `. - . - .`, -0.32 ms |
| 25 WPM | 48 ms | 7 dits, -0.99 ms | 6 dahs of 144 ms, 0.26 ms | `. - . - .`, 0.26 ms |
| 30 WPM | 40 ms | 8 dits, 0.26 ms | 7 dahs of 120 ms, 0.26 ms | `. - . - .`, -1.08 ms |

The test asserts 2 ms here. The keyer's own timing is exact to the millisecond; the spread is
the tone starting and stopping on its generator's sample clock and the main-loop pass.

Paddle held 620 ms (dits) or 1 s (dahs) and released in mid-element: the last element is
completed. Spaces equal the dit length to the same accuracy.

Paddle sequences at 20 WPM, decoded from the tone: **C** (dah, squeeze, both released during
the second dah), **A**, **N**, **K** (dit tapped during the first dah and remembered), **E**
(a 20 ms tap), **U** on MONI / SQL. P6.1 alone gives dahs, PF7 alone dits.

While IAMBIC is on: MONI never opens the squelch, the firmware's MONI and SQL flags never
change, a byte fed to the DATA jack is not received (SCR4 RIE and RE clear). After CW off:
SCR4 as before, the byte is received, MONI and SQL work, RxD4 low does nothing.
(With the default settings the firmware leaves SCI4's receiver off; the test switches it on
first, as the firmware's COM-port set-up would.)

### Refusals

| case | what happens (measured) |
|---|---|
| out of band (BAND to 174 MHz, receive only), key down three times | no carrier and no tone at any time; the firmware sets "refused" (FF94C0 = 2) and sounds its TX-inhibit beep each time; the virtual PTT is held while the key is down and released with it; back on 145.000 MHz keying works |
| time-out timer (the firmware's countdown set to 2 s in the test) with the key held | the firmware ends the transmission (carrier 1.75 s) and the tone with it; with the key still down for another 3 s nothing is keyed; key up releases the virtual PTT; the next key-down transmits |
| power off with the key down and the carrier on | radio off, carrier off, virtual PTT dropped, tone generator flag clear, amplifier request released; the key does nothing while the radio is off; after power-on CW is off, FM works, CW can be switched on again |
| band in digital mode (AMS choosing a digital mode) | BACK held is refused with the reject beep; if CW was already on, the key transmits nothing and BACK held switches CW off |

### Sub-tones

With CTCSS encode configured on the band: FM transmissions carry the sub-tone, and so does a
CW transmission, key down (with the 700 Hz tone on top) and key up inside the hang time; the
next FM transmission carries it as before. (The model only shows that a sub-tone is there: it
names its frequency from less than one cycle.) DCS was not run.

### Stock behaviour and regression

* `t_upgrade.py`: an update in place. One simulated radio runs Yaesu's image, is tuned and
  switched off, has its program flash replaced by the CW image (`cosim.Radio.flash_main`) and
  is switched on again, then the same back to Yaesu's image with CW left on. Each time the
  radio comes up on the VFO screen (not the call-sign prompt of a blank radio) with the
  frequency and volume it had; after the update the LCD is pixel-identical to before it; CW is
  there exactly when the CW image is. (Yaesu's manual says a real update is followed by an All
  Reset that deletes all settings; nothing triggered one here.) The mod has no code that writes the EEPROM; 26 of its
  bytes differ between the power-off under Yaesu's image and the one under the CW image, which
  the firmware saved itself (they were not compared with a stock-only restart). **This
  does not test the update procedure**: the MCU's boot-mode ROM and Yaesu's updater are not
  simulated.
* `t_recover.py`: an update that goes wrong. The program flash is left as a failed write would
  leave it (erased; the image's first 4 KiB, 25 % or 50 % with erased flash after; random
  bytes; the SUB CPU's image), the radio is given power, POWER and PTT, and then Yaesu's image
  is written back. In all six cases the broken image halts within seconds with a dark LCD and
  **the transmitter is never keyed**; SUB keeps running; with Yaesu's image back the radio
  comes up on its old frequency and transmits FM. In the 50 % case (every hook written, the
  mod's code missing) the crashed MAIN had latched the power supply on, so a real radio in
  that state might draw current until the battery is removed. Then the CW image is written
  again and works, and the All Reset of Yaesu's update manual (F MENU + A/B + BAND while
  switching on, [OK], call sign, PTT) ends on the VFO screen with default settings.
  **Whether a real radio can be rewritten after a failed write is not something this can
  show**: that rests on the MCU's boot program being in ROM and selected by the program
  switch (Yaesu's manual, pages 17-22), which is not simulated.
* `t_hooks.py` (CW off): the image differs from stock only in the mod's area and the ten hooks;
  boots to F1 00; 1000 tick interrupts per second with the firmware's handler run every fifth
  (its 1 s long-press timer still takes 1 s); receive with S-meter and audio; PTT transmits FM
  with the microphone tone; PMG and F MENU screens; power off and on; MAIN alone from a blank
  EEPROM (standby, wake, 30136 bytes of defaults written, first frame to SUB).
* `t_cw.py stock`: PTT is a continuous FM carrier with 2.5 kHz deviation; MONI opens the
  squelch; SQL is seen; BACK short gives the reject beep; the LCD changes only in the mode
  label's box (x 292-319, y 45-64) when CW goes on and off.
* `system/t_rfmodel.py` and `main/t_main.py` pass with the stock image (22 and 9 checks).

## Design

### Hooks

| address | original bytes | replaced by | what |
|---|---|---|---|
| `0x0001B8` | `00 00 2A 7E` | address of `cw_tick` | vector 110, TPU5 compare match A: the tick interrupt |
| `0x000128` | `00 00 2A AE` | address of `cw_dial` | vector 74, IRQ10: one edge of the DIAL encoder. With CW on and BACK down the click is counted for the speed; otherwise the firmware's handler `0x2AAE` runs |
| `0x0024BC` | `4E 20` | `0F A0` | TPU5 period, immediate of `mov.w #0x4e20,r4`: 5 ms -> 1 ms. `cw_tick` passes every fifth interrupt to the firmware's handler `0x2A7E`, so the firmware's timers keep their rate |
| `0x00BBAC` | `6B 22 00 FF 3D 72` (`mov.w @0xff3d72:32,r2`) | `jsr cw_frame`, `nop` | top of the frame sender: blanks the mode label while CW is on |
| `0x002D36` | `5E 00 35 D8` (`jsr @0x35d8`) | `jsr cw_loop` | main loop, just before the DAC flush: everything that touches hardware |
| `0x01068E` | `2A 4E EA 80` (`mov.b @0x4e:8,r2l` / `and.b #0x80,r2l`) | `jsr cw_ptt` | PTT scanner: the pin with CW off, the virtual PTT with CW on |
| `0x010786` | `2A 4E EA 10` | `jsr cw_moni` | MONI scanner: "not pressed" in IAMBIC |
| `0x010A0A` | `7E 4E 73 50` (`btst #5,@0x4e:8`) | `jsr cw_sql` | SQL scanner: "not pressed" in IAMBIC |
| `0x012006` | `00 02 35 68` | address of `cw_key_back` | VFO key table, entry 9 (BACK): a long press is noted, the mode steps on release (`cw_back`, from `cw_loop`) |
| `0x037102` | `5E 00 35 D8` (`jsr @0x35d8`) | `jsr cw_txflush` | transmit start, the flush that sends the microphone gain and raises the power DAC: microphone muted first |

`hooks.txt` is the authoritative list; `make` prints the bytes written. Size: **2320 bytes**
at `0x80000`; 2138 bytes of the image differ from stock.

### Who does what

* **`cw_tick`, interrupt, every 1 ms.** Reads the key pins, debounces, runs the keyer and the
  session state machine. It only *reads* firmware RAM and ports and writes the mod's own bytes.
  It saves and restores the two registers it uses (16 bytes of stack with its calls, on a
  stack measured 62 bytes deep in a 3 KiB reserve); CCR comes back through RTE.
* **`cw_loop`, main loop, every pass (0.1 ms in transmit).** Everything with side effects: the
  microphone-gain shadow, the firmware's two-tone generator, the amplifier request. No bus is ever driven from the interrupt.
* The two communicate through single bytes (`cw_vptt`, `cw_out`, `cw_onair`, `cw_state`).
  The mode key masks interrupts for the few instructions in which it changes several of them.

### Why a 1 ms tick

The stock tick is 5 ms. Sampling a straight key every 5 ms would put up to 5 ms of error on
every edge (10 % of a 25 WPM dit), and would limit keyer speeds to dits that are multiples of
5 ms. hooks.md offers a 1 ms option that needs one changed constant (TPU5's period) and a
divide-by-five in the vector hook; nothing else reads TPU5. That is what the mod does: key
sampling, debounce (3 consecutive samples), the keyer and the delay queue all run at 1 ms, and
any WPM is available. The cost is 800 more short interrupts a second, also with CW off (about
a dozen instructions each). Tone timing then has the 1 ms sample grid, one main-loop pass
and the tone generator's own sample clock (0.15 ms); the measured worst case is 2 ms.

### Session state machine (`cw_state`, in the tick)

| state | virtual PTT | leaves when |
|---|---|---|
| 0 IDLE | up | a key closes and the firmware is idle (FF94C0 = 0, PTT scanner idle, no beacon pending, band not digital): START. If the firmware is not idle: LOCK |
| 1 START | **down** | `cw_loop` reports on-air: ON. FF94C0 = 2 (TX inhibit): WAITUP. Digital mode chosen by the press handler, or no transmitter after 256 ms (key lock, busy lock-out): LOCK |
| 2 ON | down | key up for the hang time and the queue empty: IDLE (PTT released, the firmware's release handler returns to receive). The firmware ended the transmission (TOT, temperature, lock loss): WAITUP |
| 3 WAITUP | down | all keys up: IDLE (PTT released) |
| 4 LOCK | up | all keys up: IDLE. Also entered at every mode change, and while the main loop is not running |

### No element is shortened: the key queue

The firmware needs 5 to 7 ms (plus the synthesizer's lock time on a real radio) from PTT to
carrier. The keyer runs in real time from the first key closure, but its output goes into a
256-sample ring buffer (1 ms per sample). The read side stands still until the firmware is on
the air and then plays at the same rate, so the whole key stream is delayed by exactly the
start-up time that occurred, whatever it was, and every element keeps its length. The delay
(and with it the sidetone's lag behind the paddle) stays for the session and is reset at the
next. If the firmware takes more than 256 ms (PTT delay setting at its maximum plus start-up
would still fit), the session is abandoned.

On-air means FF94C0 = 1 and FFAADD = 2, seen by `cw_loop`. Until then the mod does not touch
the transmitter: the carrier comes up with the firmware's own power-DAC flush, silent because
the microphone is muted from the start (`cw_txflush`), and the tone starts once the firmware
is on the air. Every session starts with a key-down, so that is the start of the first element.

### On the air (`cw_loop`)

The transmitter is left exactly as the firmware set it up: FM, FSK_EN set, the power DAC at
the firmware's value (temperature cut-back included), CTCSS or DCS running if configured.
Every pass: microphone-gain shadow FFA9A3 = 0; on a key change the firmware's two-tone (DTMF)
generator is started with both halves at 700 Hz (increment `0x1B5A`, flag FFAADA bit 2,
`fw_tone_start`) or stopped (`fw_dtmf_stop`). The amplifier request is the DTMF one
(FFA9E9 bit 3), so the tone is its own sidetone.

Nothing needs restoring afterwards, and the tests show it: the firmware's release handler
returns to receive as after any transmission, and the next FM transmission has its microphone
audio and sub-tone as before.

### The firmware ends it, or the radio is switched off

`cw_loop` stops touching the transmitter the moment FF94C0 is not 1 or the transmit state is
neither 2 nor 3 ("unlocked", which the firmware may leave again); the tick then waits for all
keys up. `cw_loop` also reloads a 250 ms watchdog byte on every pass. The tick interrupt keeps
running while the radio is "off" and in the firmware's other loops; without main-loop passes
the keyer releases the virtual PTT, the amplifier request and the tone, and does nothing more.
The firmware clears the mod's RAM at every start, so CW is off after power-on.

### RAM map (`FF7000`, zero after reset and wake-up)

| address | name | |
|---|---|---|
| `FF7000` | `cw_mode` | 0 off, 1 straight, 2 iambic |
| `FF7001` | `cw_vptt` | 1 = virtual PTT pressed |
| `FF7002` | `cw_state` | session state, table above |
| `FF7003` | `cw_out` | the delayed key, what the tone follows |
| `FF7004` | `cw_onair` | `cw_loop` owns the transmitter |
| `FF7005` | `cw_alive` | main-loop watchdog, ms |
| `FF7006` | `cw_div` | interrupt divider 0-4 |
| `FF7007` | `cw_dit` | dit length in ms (the speed) |
| `FF7008`-`FF700A` | `cw_deb`, `cw_cnt0`, `cw_cnt1` | debounced inputs (bit 0 dit / key, bit 1 dah) and counters |
| `FF700B`-`FF700D` | `cw_kst`, `cw_klast`, `cw_kmem` | keyer: 0 idle / 1 element / 2 space; element; latched paddle |
| `FF700E` | `cw_quiet` | ms the undelayed key has been up (stops at 255) |
| `FF700F`, `FF7010` | `cw_wr`, `cw_rd` | queue indices |
| `FF7012` | `cw_tone` | the keyed tone is running |
| `FF7013` | `cw_scr4` | SCR4 bits taken away in IAMBIC |
| `FF7014`, `FF7015` | `cw_count`, `cw_sess` | counters for the tests: mode changes, sessions |
| `FF7016`, `FF7018`, `FF701A` | `cw_ktim`, `cw_hang`, `cw_hcnt` | words: keyer timer, hang time, time since the last key-down (ms) |
| `FF701C` | `cw_ticks` | long: interrupts since start |
| `FF7020` | `cw_bk` | BACK hold: bit 0 down, bit 1 long press seen, bit 2 used as a modifier (DIAL) |
| `FF7021` | `cw_dd` | signed: DIAL clicks with BACK down, not yet applied |
| `FF7022` | `cw_wpm` | speed in WPM (0 until CW is first switched on) |
| `FF7024` | `cw_bkt` | word: tick count when BACK was last seen down (20 ms release debounce) |
| `FF7100`-`FF71FF` | `cw_buf` | the key queue |

## Deviations from the brief, and choices made

* **1 ms tick** instead of 5 ms (above).
* **One hook more than the recipe**: `0x37102`, so that the microphone is muted before the
  first power-DAC flush rather than one loop pass after it.
* **The LCD mark** is a blanked mode label. The value hooks.md suggested (`0x0E`) drew a red
  "DN"-style label when the firmware sent it; `0xFF` draws nothing and is used.
* **F2A only.** The brief's keyed carrier (A1A) was built, ran on a radio, and was removed.
  (An FM receiver hears a keyed carrier only as an open squelch with no audio.)
* **CTCSS / DCS are kept** as configured, so tone-squelched receivers and repeaters open.
* **Mode announcements** use beep `0x18` for OFF, not the BACK key's own single beep, so that all
  three are distinct by pattern and not only by pitch.
* **Speed** is set with BACK + DIAL, in RAM only: it returns to `CW_WPM` at power-on, and there is
  no readout. Which bytes of the firmware's EEPROM settings block are spare was not established.
* **The mode steps on release** of a long BACK hold, so that the same hold can carry a speed
  adjustment; the firmware's own long-press event (at one second, key still down) only marks
  the hold. BACK is read raw from PD0 for this, with a 20 ms release debounce.
* **DIAL direction** follows tuning: the click that raises the frequency raises the speed. Which
  way that is on the real knob depends on the encoder's phases, as for tuning.
* **TOT** runs over the whole session including pauses; it is not restarted per element.
* With CW on, **PTT is the key everywhere**, also in the menus and in the firmware's other
  loops (where the keyer is idle and PTT therefore does nothing). Switch CW off first.

## Limits and risks on real hardware

On one radio the mod works by ear, keyed from the side buttons (top of this file). None of
the following has been measured there, and this tone-only build has not been on a radio yet.
From the two investigations and from building this:

* **The external key interface is untested.** See [Wiring a key](#wiring-a-key): the jack
  wiring is inferred from the firmware, and no key or paddle has been connected.
* **Deviation and tone purity.** The tone comes from the firmware's DTMF generator with both
  halves at 700 Hz; its level at the modulator, and so the deviation, is whatever the firmware
  uses for DTMF. The simulator credits any firmware tone with 3 kHz and shows nothing of the
  waveform. The tone starts and stops abruptly; nothing shapes its edges.
* **Synthesizer lock time.** The model locks at once. On a radio the lock time adds to every
  start-up; the queue absorbs it (the delay grows), but the firmware decides when it is "on
  the air", and whether the carrier is clean at that moment is the firmware's judgement.
* **Sidetone level.** The tone is heard from the speaker on the radio that was flashed; its
  level was not measured and probably follows VOL.
* **Timing on the real CPU.** The simulator runs a flat 8 million instructions a second; real
  main-loop passes may take up to twice as long. Tick-bound times (the keyer, debounce, hang)
  are exact; pass-bound ones (key to DAC: one pass) are not.
* **The interrupt runs five times as often**, also with CW off. No effect was seen in the
  simulator (tone generation, serial links, EEPROM writes at first start all pass), but
  interrupt latency on the real chip was not measured.
* **Duty cycle and heat.** The carrier is on for the whole over, key up or down: the duty
  cycle is that of an FM transmission of the same length, not of the Morse. The firmware's
  temperature cut-back and time-out timer still act.
* **Firmware-initiated transmissions.** What happens when an APRS beacon comes due during a CW
  session was not traced (tx-side.md); the keyer does not start while one is pending.
  Digital modes, band B transmit, VOX and Bluetooth PTT were read, not run. VOX and Bluetooth
  PTT still produce FM transmissions while CW is on.
* **Power-off during a transmission**: the firmware's power-off path runs its speaker-amplifier
  state machine once, before the keyer's watchdog has released the amplifier request; in the
  simulator the amplifier line (PA2) is left high when the radio powers down. On hardware the
  supply is cut at that point; untested.
* **DATA-jack wiring** and **mic-jack PTT** are inferences (see Wiring). The firmware may
  re-enable the DATA jack's receiver if its COM-port set-up runs while IAMBIC is on (a setting
  changed in a menu); a closed dah contact then produces break characters until IAMBIC is left.
* **Flashing.** The firmware itself has no image check that was found, and the patched image
  boots in the simulator. Yaesu's updater carries a 4-byte trailer field that could not be
  identified (it matches no common checksum of the image); the updater **may or may not accept
  a modified image**, and writing through the Renesas boot mode directly is equally untested.
  A bad flash of MAIN can leave the radio unusable. (The image has since been written to one
  radio with this project's own flasher, through the boot mode directly: see the top of this file
  and [docs/flasher/hardware-log.md](../../docs/flasher/hardware-log.md).)
* **Licence and emission.** Transmitting requires an amateur licence. F2A (a keyed tone on
  FM) must be permitted on the frequency used; it is an FM signal as wide as speech, so it
  belongs where FM does, not in a band plan's narrow CW segment. The radio's type approval does not cover modified firmware.

## Files

    cw.S          the mod (assembly, commented)
    fw.ld         the firmware addresses it uses
    cw.ld         linker script
    hooks.txt     the hooks
    patch.py      patcher
    chkbr.py      listing check: the assembler truncates out-of-range 8-bit branches silently
    morse.py      encode(text, wpm) -> [(key_down, seconds)], decode(transitions, wpm=None) -> text
    cwlib.py      test helper: a radio keyed in exact 1 ms steps
    t_cw.py       keyer tests (scenarios stock, straight15/20/25, iambic, speed, refuse, ctcss)
    t_hooks.py    stock behaviour of the patched image
    t_upgrade.py  stock -> CW image -> stock on one radio, settings kept
    t_recover.py  failed writes of the image and recovery; All Reset
    run_tests.py  runs all of them and the simulator's own tests in parallel
    prebuilt/     the default build's image, ready to flash
    measure/      scripts behind the measurements in docs/cw-mod/hooks.md (stock image)
