# CW (Morse) transmit for the FT5DR: a MAIN firmware mod

> **Flashed to one real FT5DR, not measured.** On 2026-12-03 this image was written to a USA
> FT5DR with the [flasher](../../flasher/README.md). The owner reports that the radio starts,
> did not reset its settings, behaves normally with CW off, and that straight keying on PTT,
> iambic keying on MONI / SQL, the BACK + DIAL speed control and the sidetone all work. That is
> one radio and an operator's impression: no timing, spectrum, key-click, power or temperature
> measurement has been made on hardware, and no external key or paddle has been wired.
> Everything else below was built and measured in this project's simulator, which runs the real
> MAIN and SUB firmware on emulated processors with a behavioural model of the RF and audio
> hardware. Read [Limits and risks](#limits-and-risks-on-real-hardware) before flashing it.

The mod patches a copy of Yaesu's `FT5D_MAIN_v1.21.bin` so that the radio can send Morse code
with a straight key or a paddle:

* **A1A** (the default): an unmodulated carrier keyed on and off, on the VFO frequency;
* **F2A** ("MCW"): an FM carrier held for the whole over, modulated by a keyed
  700 Hz tone, readable on any FM receiver.

With CW switched off the radio behaves as before. The mod is about 3 KiB of H8SX assembly in
erased flash at `0x80000` and eleven small hooks; it keeps its state in RAM the firmware never
uses, so CW is off after every power-on.

Background: [docs/cw-mod/tx-side.md](../../docs/cw-mod/tx-side.md) (how the firmware transmits
and how to key it) and [docs/cw-mod/hooks.md](../../docs/cw-mod/hooks.md) (inputs, hook points,
free space, the build chain).

## Building

    nix develop -c make -C mods/cw                  # build/FT5D_MAIN_v1.21_cw.bin         (starts in A1A)
    nix develop -c make -C mods/cw CW_MCW=1         # build/mcw/FT5D_MAIN_v1.21_cw_mcw.bin (starts in F2A)
    nix develop -c make -C mods/cw test             # both images and every test, about 5 minutes
    nix develop -c make -C mods/cw dis              # listing of the mod

| option | default | meaning |
|---|---|---|
| `CW_WPM` | 20 | speed after power-on (change it on the radio with BACK + DIAL). The dit is `1200 / CW_WPM` ms, rounded down to a whole millisecond |
| `CW_HANG` | 7 | hang time: how long the radio stays in transmit after the last element, in dit lengths (420 ms by default) |
| `CW_MCW` | 0 | the emission after power-on: 0 = A1A, 1 = F2A (that image goes to `build/mcw/`). Every image contains both; BACK + A/B switches on the radio |

A copy of the default build is kept in the repository as `prebuilt/FT5D_MAIN_v1.21_cw.bin`, for
flashing without building ([how](../../README.md#putting-the-cw-firmware-on-a-radio)); the build
reproduces it byte for byte. After changing the mod, copy the new `build/FT5D_MAIN_v1.21_cw.bin`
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

The beeps follow the BEEP setting (with beeps off the mode changes silently). While CW is on,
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

The **PTT line** is the key: down = carrier. The PTT switch on the side of the radio works as a
(poor) key. The first key-down starts a transmission through the firmware's own PTT handler;
the carrier then follows the key; 420 ms (`CW_HANG` dits) after the last key-up the radio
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

### Emission: keyed carrier or keyed tone

**With CW on, hold BACK and press A/B** to switch between the two emissions:

| emission | beep | what goes out | who can hear it |
|---|---|---|---|
| A1A, keyed carrier | one high beep (`0x04`) | an unmodulated carrier, on only while the key is down; no sub-tone | receivers in CW or SSB mode. An FM receiver opens its squelch and stays silent |
| F2A, keyed tone ("MCW") | two beeps (`0x1A`) | an FM carrier held for the whole over, with a keyed 700 Hz tone; CTCSS / DCS as configured | any FM receiver, tone-squelched ones and repeaters included. A CW receiver hears a continuous carrier |

The choice is kept across mode changes and CW off until the radio is switched off; after
power-on it is the build's `CW_MCW` (A1A by default). The switch is refused, with the reject
beep, while the radio is transmitting. That BACK hold does not step the mode, whichever key is
released first, and A/B does not switch the band; A/B alone works as always. With CW off, BACK +
A/B does nothing, as in Yaesu's firmware (which ignores a second key while one is down).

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
time; the carrier is observed through `RfModel.tx_envelope()`, which stamps every on / off
transition with the firmware's clock (resolution 0.25 ms). The Morse decoder is
[`morse.py`](morse.py). "Error" is carrier on-time minus keyed time.

### Straight key: "CQ CQ DE N0CALL K" hand-keyed timing (44 elements)

| speed | decoded from the carrier | sessions | first element error | largest error | mean error | key-down to carrier | largest gap error (within a session) |
|---|---|---|---|---|---|---|---|
| 15 WPM | `CQ CQ DE N0CALL K` | 5 | -0.06 ms | -1.83 ms | -0.02 ms | 6.1 to 8.0 ms | -1.0 ms |
| 20 WPM | `CQ CQ DE N0CALL K` | 1 | -0.07 ms | -0.96 ms | -0.04 ms | 7.1 to 8.0 ms | 0.1 ms |
| 25 WPM | `CQ CQ DE N0CALL K` | 1 | 0.00 ms | -0.97 ms | 0.00 ms | 7.1 to 8.0 ms | -0.9 ms |

* Tolerance asserted by the test: every on-time within **2 ms** of the keyed time; the
  decoder estimates the speed itself. The carrier follows the key 6 to 8 ms later (one 1 ms
  sample and the main-loop pass that applies it), so an element can be up to about 2 ms long
  or short; most are within 1 ms, and one element of the 44 at 15 WPM is 1.8 ms short.
  (Inferred from the spread of the delay; which loop pass was late was not traced.)
* At 15 WPM the word space (560 ms) is longer than the hang time (420 ms), so the radio
  returns to receive between words and starts a new transmission for each: five sessions,
  every first element intact.
* A single 30 ms element after idle: error -0.01 ms. A single **6 ms** element, shorter than
  the transmitter's start-up: sent whole, error -0.84 ms.
* A contact that chatters for 2 ms at each edge of a 60 ms dit: one clean element.
* Mid-element: carrier on 145.000 MHz, `dev_hz` 0 and no tone although a loud 1200 Hz
  microphone tone is fed the whole time; microphone-gain DAC 0. Between elements: firmware
  still in transmit (red LED), carrier off.
* After the hang time: `tx_state` is `{"tx": False}`, the firmware's release handler ran (screen
  frame F1 00, LED off or green), receive audio from a signal on the frequency is back.
* Afterwards, with CW off: PTT gives a normal FM transmission, 2.5 kHz deviation from the
  microphone, synthesizer R8 = `041F` again.

"Key-down to carrier" is 3 ms of debounce plus the firmware's transmit start-up (5 ms; 7 ms the
first time after power-on) for the first element of a session, and the same delay for every
later one (see "No element is shortened" below).

### Sidetone (A1A build)

| | measured |
|---|---|
| frequency at the speaker during key-down | 698 Hz (TMR2/3 square wave, 250 kHz / 358) |
| level between elements and after the over | 0 (silent) |
| speaker amplifier (PA2) | on 0.5 ms after the first carrier, off 4 ms after the end of the hang time |
| afterwards | beep timer output off, amplifier request released; a key beep sounds normally; receive audio normal |

### Iambic keyer (carrier on-times and spaces, worst error against the nominal value)

| speed | dit | dit paddle held | dah paddle held | squeeze, released in the 2nd dah |
|---|---|---|---|---|
| 15 WPM | 80 ms | 4 dits, 0.04 ms | 4 dahs of 240 ms, -0.06 ms | `. - . - .` (mode B's extra dit), 0.27 ms |
| 20 WPM | 60 ms | 6 dits, -0.13 ms | 5 dahs of 180 ms, 0.05 ms | `. - . - .`, 0.05 ms |
| 25 WPM | 48 ms | 7 dits, -0.89 ms | 6 dahs of 144 ms, -0.08 ms | `. - . - .`, 0.04 ms |
| 30 WPM | 40 ms | 8 dits, 0.26 ms | 7 dahs of 120 ms, 0.07 ms | `. - . - .`, 0.09 ms |

Paddle held 620 ms (dits) or 1 s (dahs) and released in mid-element: the last element is
completed. Spaces equal the dit length to the same accuracy.

Paddle sequences at 20 WPM, decoded from the carrier: **C** (dah, squeeze, both released during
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
| out of band (BAND to 174 MHz, receive only), key down three times | no carrier at any time; the firmware sets "refused" (FF94C0 = 2) and sounds its TX-inhibit beep each time; the virtual PTT is held while the key is down and released with it; back on 145.000 MHz keying works |
| time-out timer (the firmware's countdown set to 2 s in the test) with the key held | the firmware ends the transmission (carrier 1.75 s); with the key still down for another 3 s nothing is keyed; key up releases the virtual PTT; the next key-down transmits |
| power off with the key down and the carrier on | radio off, carrier off, virtual PTT dropped, beep timer stopped; the key does nothing while the radio is off; after power-on CW is off, FM works, CW can be switched on again |
| band in digital mode (AMS choosing a digital mode) | BACK held is refused with the reject beep; if CW was already on, the key transmits nothing and BACK held switches CW off |

### MCW build (`CW_MCW=1`), "CQ DE N0CALL" at 20 WPM (33 elements)

| | measured |
|---|---|
| carrier | one continuous carrier for the whole over (7.9 s), 145.000 MHz, FM |
| tone at the modulator | 704 Hz reported by the model (increment `0x1B5A` = 700 Hz), deviation 3 kHz as the model credits any firmware tone |
| decoded from the tone's on / off times | `CQ DE N0CALL` |
| tone element error | first +0.54 ms, largest -1.21 ms (tolerance 2 ms: the tone starts with the 6552 Hz sample clock) |
| key-down to tone | 9.3 to 10.3 ms |
| between elements | carrier on, deviation 0 with the microphone tone still fed (microphone muted) |
| sidetone | the tone itself at the speaker, about 700 Hz |
| afterwards | tone generator and TPU1 stopped, amplifier request released, key beep normal, FM voice normal |

`RfModel.tone_envelope()` was added to `system/rfmodel.py` for this: on / off transitions of the
firmware's two-tone generator, stamped like `tx_envelope()`.

### Sub-tones

With CTCSS encode configured on the band: FM transmissions carry the sub-tone; a CW (A1A)
transmission does not (generator flag clear, TPU1 stopped, tone-level DACs 0, no samples to
the D/A converter); the next FM transmission carries it again.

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
* `t_hooks.py` (CW off): the image differs from stock only in the mod's area and the eleven hooks;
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
| `0x012002` | `00 02 15 06` | address of `cw_key_ab` | VFO key table, entry 8 (A/B): the firmware's handler, except that the event of an A/B press already used with BACK is dropped |
| `0x012006` | `00 02 35 68` | address of `cw_key_back` | VFO key table, entry 9 (BACK): a long press is noted, the mode steps on release (`cw_back`, from `cw_loop`) |
| `0x037102` | `5E 00 35 D8` (`jsr @0x35d8`) | `jsr cw_txflush` | transmit start, the flush that sends the microphone gain and raises the power DAC: microphone muted first |

`hooks.txt` is the authoritative list; `make` prints the bytes written. Size: **3006 bytes**
at `0x80000` (both builds: they differ in one constant); 2750 bytes of the image differ from stock.

### Who does what

* **`cw_tick`, interrupt, every 1 ms.** Reads the key pins, debounces, runs the keyer and the
  session state machine. It only *reads* firmware RAM and ports and writes the mod's own bytes.
  It saves and restores the two registers it uses (16 bytes of stack with its calls, on a
  stack measured 62 bytes deep in a 3 KiB reserve); CCR comes back through RTE.
* **`cw_loop`, main loop, every pass (0.1 ms in transmit).** Everything with side effects: the
  power-DAC shadow, the synthesizer word, the microphone-gain shadow, the tone generators, the
  beep timer, the amplifier request. No bus is ever driven from the interrupt.
* The two communicate through single bytes (`cw_vptt`, `cw_out`, `cw_onair`, `cw_state`).
  The mode key masks interrupts for the few instructions in which it changes several of them.

### Why a 1 ms tick

The stock tick is 5 ms. Sampling a straight key every 5 ms would put up to 5 ms of error on
every edge (10 % of a 25 WPM dit), and would limit keyer speeds to dits that are multiples of
5 ms. hooks.md offers a 1 ms option that needs one changed constant (TPU5's period) and a
divide-by-five in the vector hook; nothing else reads TPU5. That is what the mod does: key
sampling, debounce (3 consecutive samples), the keyer and the delay queue all run at 1 ms, and
any WPM is available. The cost is 800 more short interrupts a second, also with CW off (about
a dozen instructions each). Carrier timing then has the 1 ms sample grid plus one main-loop
pass; the measured worst case is under 1 ms.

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
the transmitter, so no carrier can appear early. The carrier comes up with the firmware's own
power-DAC flush; every session starts with a key-down, so that is the start of the first element.

### On the air (`cw_loop`)

First pass of a session: one synthesizer word, R8 with FSK_EN clear (`0x001F`, through the
firmware's word routine `0x3A6A0` with its PEDDR handling), CTCSS and DCS generators stopped
the way the firmware's release handler stops them, the firmware's power value remembered,
amplifier requested. Every pass: microphone-gain shadow FFA9A3 = 0; any new non-zero value the
firmware put into the power shadow FFA9B0 is adopted (temperature cut-back); then FFA9B0 = that
value or 0 by the key, which the firmware's own flush sends in the same pass; the sidetone
timer is started or stopped on key changes.

Nothing needs restoring afterwards, and the tests show it: the firmware's release handler zeroes
FFA9B0 and FFA9A3 and sets them again at the next transmit start; receive runs on the
synthesizer's register set F2 and never looks at R8; the next transmit start rewrites R8 =
`041F` and restarts the sub-tone (measured: R8 = `001F` while receiving after CW, `041F` and
2.5 kHz deviation in the next FM transmission; sub-tone back).

The MCW build leaves FSK_EN, the power DAC and the sub-tones alone (a tone-squelched FM
receiver still opens) and instead starts and stops the firmware's two-tone (DTMF) generator
with both halves at 700 Hz; the amplifier request is the DTMF one, so the tone is its own sidetone.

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
| `FF7003` | `cw_out` | the delayed key, what the carrier follows |
| `FF7004` | `cw_onair` | `cw_loop` owns the transmitter |
| `FF7005` | `cw_alive` | main-loop watchdog, ms |
| `FF7006` | `cw_div` | interrupt divider 0-4 |
| `FF7007` | `cw_dit` | dit length in ms (the speed) |
| `FF7008`-`FF700A` | `cw_deb`, `cw_cnt0`, `cw_cnt1` | debounced inputs (bit 0 dit / key, bit 1 dah) and counters |
| `FF700B`-`FF700D` | `cw_kst`, `cw_klast`, `cw_kmem` | keyer: 0 idle / 1 element / 2 space; element; latched paddle |
| `FF700E` | `cw_quiet` | ms the undelayed key has been up (stops at 255) |
| `FF700F`, `FF7010` | `cw_wr`, `cw_rd` | queue indices |
| `FF7011` | `cw_saved` | the firmware's power-DAC value |
| `FF7012` | `cw_tone` | sidetone / MCW tone running |
| `FF7013` | `cw_scr4` | SCR4 bits taken away in IAMBIC |
| `FF7014`, `FF7015` | `cw_count`, `cw_sess` | counters for the tests: mode changes, sessions |
| `FF7016`, `FF7018`, `FF701A` | `cw_ktim`, `cw_hang`, `cw_hcnt` | words: keyer timer, hang time, time since the last carrier (ms) |
| `FF701C` | `cw_ticks` | long: interrupts since start |
| `FF7020` | `cw_bk` | BACK hold: bit 0 down, bit 1 long press seen, bit 2 used as a modifier (DIAL or A/B). A/B: bit 3 down, bit 4 acted on, bit 5 drop its next key event |
| `FF7021` | `cw_dd` | signed: DIAL clicks with BACK down, not yet applied |
| `FF7022` | `cw_wpm` | speed in WPM (0 until CW is first switched on) |
| `FF7023` | `cw_em` | emission: 0 A1A, 1 F2A |
| `FF7026` | `cw_abt` | word: tick count when A/B last changed (debounce, and the 300 ms in which its key event is dropped) |
| `FF7024` | `cw_bkt` | word: tick count when BACK was last seen down (20 ms release debounce) |
| `FF7100`-`FF71FF` | `cw_buf` | the key queue |

## Deviations from the brief, and choices made

* **1 ms tick** instead of 5 ms (above).
* **One hook more than the recipe**: `0x37102`, so that the microphone is muted before the
  first power-DAC flush rather than one loop pass after it.
* **The LCD mark** is a blanked mode label. The value hooks.md suggested (`0x0E`) drew a red
  "DN"-style label when the firmware sent it; `0xFF` draws nothing and is used.
* **F2A keeps CTCSS / DCS** as configured (A1A stops them): the point of F2A is
  to be heard on FM receivers, tone-squelched ones included.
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

Nothing here has been confirmed on a radio. From the two investigations and from building this:

* **Carrier off may not be off.** The mod keys the power-control DAC (dacB channel 2) to 0 with
  the transmitter otherwise fully on (PI7 high, synthesizer's transmit buffer driving the PA
  chain). Whether reference 0 means no RF or a residual carrier ("backwave") is unknown; the
  lowest value the firmware itself uses is `0x0B` (about 0.3 W). tx-side.md describes a second
  gate (the LMX2571's R7 buffer bit) that is **not** implemented here.
* **Key clicks and chirp.** The envelope's rise and fall are whatever the power-control loop
  does with a step in its reference; nothing shapes it. The simulator switches instantly and
  shows none of this. The MCW build avoids the question (the carrier is not keyed).
* **Synthesizer lock time.** The model locks at once. On a radio the lock time adds to every
  start-up; the queue absorbs it (the delay grows), but the firmware decides when it is "on
  the air", and whether the carrier is clean at that moment is the firmware's judgement.
* **Unmodulated?** That clearing FSK_EN removes all modulation rests on the inference that
  microphone, tones and C4FM all enter through the LMX2571's FSK port, and that clearing it
  does not shift the carrier. The firmware has a state of its own with FSK_EN clear, which is
  some evidence. The microphone is also muted by its gain DAC, as the firmware's DTMF code does.
* **Sidetone audibility.** The firmware beeps while transmitting (TOT warning), which suggests
  the beep path works in transmit, but whether TMO3 is heard, and how loud, is unknown; the
  level probably follows VOL. In the MCW build the sidetone is the DTMF path.
* **Timing on the real CPU.** The simulator runs a flat 8 million instructions a second; real
  main-loop passes may take up to twice as long. Tick-bound times (the keyer, debounce, hang)
  are exact; pass-bound ones (key to DAC: one pass) are not.
* **The interrupt runs five times as often**, also with CW off. No effect was seen in the
  simulator (tone generation, serial links, EEPROM writes at first start all pass), but
  interrupt latency on the real chip was not measured.
* **Duty cycle and heat.** The transmitter stays in transmit state for the whole over; the
  firmware's temperature cut-back still acts, and the mod follows its power value.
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
* **Licence and emission.** Transmitting requires an amateur licence. A1A (keyed carrier) and
  F2A (keyed tone on FM) must each be permitted on the frequency used; many band plans keep CW
  to particular segments, and an unshaped keyed carrier from a hand-held may be wider than a
  band plan's CW segment expects. The radio's type approval does not cover modified firmware.

## Files

    cw.S          the mod (assembly, commented)
    fw.ld         the firmware addresses it uses
    cw.ld         linker script
    hooks.txt     the hooks
    patch.py      patcher
    chkbr.py      listing check: the assembler truncates out-of-range 8-bit branches silently
    morse.py      encode(text, wpm) -> [(key_down, seconds)], decode(transitions, wpm=None) -> text
    cwlib.py      test helper: a radio keyed in exact 1 ms steps
    t_cw.py       keyer tests (scenarios stock, straight15/20/25, iambic, refuse, mcw, ctcss)
    t_hooks.py    stock behaviour of the patched image
    t_upgrade.py  stock -> CW image -> stock on one radio, settings kept
    t_recover.py  failed writes of the image and recovery; All Reset
    run_tests.py  runs all of them and the simulator's own tests in parallel
    prebuilt/     the default build's image, as flashed to a real radio
    measure/      scripts behind the measurements in docs/cw-mod/hooks.md (stock image)
