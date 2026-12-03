# CW mod: key inputs, hook points, free space, patch build

What a Morse-key mod of the FT5DR MAIN firmware can read, where it can hook in, where its code
and variables can live, and how a patched image is built and tested.
The transmit side (carrier keying, sidetone) is in [tx-side.md](tx-side.md).

Addresses are for MAIN V1.21 (`FT5D_MAIN_v1.21.bin`), disassembly in `work/dis/main.s`.
Every statement carries one of three marks:

* **read**: taken from the disassembly;
* **measured**: seen in the co-simulation running the real firmware (the script or test is named);
* **inferred**: a deduction nothing has confirmed. There is no schematic, so everything about
  connector wiring is inferred.

Nothing here has been tried on a real radio.

## Summary

| item | recommendation |
|---|---|
| straight key | the PTT line, **PF7**, high = key down (the mic jack's PTT contact; inferred to be the same line as the side PTT switch) |
| paddle, real hardware | dit = **PF7** (PTT line), dah = **P6.1** (RxD4, the DATA jack's serial input, idle high, low = closed). The second input's wiring is a guess until someone measures the jack |
| paddle, bench and simulator | dit = **PF4** (MONI), dah = **PF5** (SQL), both low = pressed, read raw from PORTF |
| CW mode on / off | **BACK held for one second on the VFO screen**: data-only hook, the 4 bytes at `0x12006`. Not PMG: its short press is in use |
| show the mode | request a beep (`FFAAE8`); optionally overwrite two bytes of the F1 00 frame before `0xBBAC` sends it. SUB has no "CW" label |
| keyer time base | the tick interrupt: vector 110 at `0x1B8`. For 1 ms: change TPU5's period word at `0x24BC` and divide by five in the hook (this is what the mod does), or use the unused TMR1 |
| code | erased flash `0x7DA8A`-`0xFFFFF`; the build uses `0x80000` |
| variables | RAM `FF6500`-`FF72FF` (never touched by the firmware, zeroed at reset and at wake-up); the build uses `FF7000` |
| integrity | no check found in the firmware; the patched image boots and runs in the simulator. Yaesu's updater has an unidentified 4-byte field that may be a checksum |

## 1. Key inputs

### 1a. PTT: pin to "pressed"

The input scanner `0x1058C` runs once per main-loop pass (called from `0x2C56` and from the
other loops at `0x2B54`, `0x31AE`, `0x394A`, `0x3A6C`). (read)

1. `0x1068E` reads PORTF (`FFFF4E`) and keeps bit 7: `mov.b @0x4e:8,r2l` / `and.b #0x80,r2l`.
   **High is pressed.** (read; measured: `Radio.key("PTT", True)` drives PF7 high and the radio transmits)
2. A state byte `FFA9F0` selects one of four routines through the table at `0x106A8`: (read)

   | state | routine | does |
   |---|---|---|
   | 0 | `0x106B8` | wait for the pin to be low, then state 1 (a PTT held at power-on does nothing) |
   | 1 | `0x106C4` | idle. Pin high: if setting `FF89B0` is 0, clear `FFAADA` bits 0 and 1, write key code `0x17` to `FFA9F3`, state 2. Otherwise load timer `FF953C` from the table at `0x10704` (0, 2, 5, 10, 20 in 10 ms units) and go to state 3 |
   | 2 | `0x1070A` | pressed. Pin low: key code `0x18`, state 1 |
   | 3 | `0x1071C` | delay running. Pin still high and timer 0: key code `0x17`, state 2. Pin low: back to state 1 |

   `FF89B0` matches the manual's PTT DELAY setting (off, 20, 50, 100, 200 ms). (inferred from the table)
   **There is no debounce** besides that optional delay: with the setting off, one main-loop pass
   with PF7 high starts a transmission, one pass low ends it. (read)
3. Back in `0x1058C`, a key code of 10 or more has 9 subtracted (`0x1066A`) and is left in
   `FFA9F3` as the *event*: **`0x0E` = PTT pressed, `0x0F` = PTT released**. (read; measured with `mods/cw/measure/keys.py`:
   writes of `0x17` at `0x106F8` then `0x0E` at `0x1066E`)
4. The dispatcher `0x110C8` (next call in the main loop, `0x2C7C`) picks a handler table for the
   current screen and calls `table[event]` (section 2). On the VFO screen event `0x0E` goes to
   `0x23FF8` and `0x0F` to `0x242CA`: the transmit entry and exit, see tx-side.md. (measured)

Who else looks at the PTT state (read):

* `FFA9F0 == 2` ("PTT is held") is tested at `0x10EF0` (VOX), `0x201F4`, `0x204DC`, `0x2465A`, `0x3722E`.
* `FFAADA` bit 0 = "transmission was started by the Bluetooth headset" (`0x1077A`); bit 1 is cleared with it.
* `0x1058C` skips the PTT scanner entirely while `FF8004 >= 2`, and while VOX is on and has
  the transmitter (`FF89BB != 0`, `FFBBB1 != 0`).

Other sources of the same two key codes (read):

* **VOX**, `0x10EBA`: setting `FF89BB`, enable output P1.6, detector input **PF0** (high = voice),
  hang time from the table at `0x11008` indexed by `FF89BC`. Writes `0x17` / `0x18` itself.
  That PF0 is a voice detector is inferred from this use.
* **Bluetooth headset PTT**, `0x1074A`: flag `FFBAB0.3` and level `FFBBAF.0`, set by SUB's E6 frame.

**Best place to substitute a virtual PTT level:** the first four bytes of the scanner.

    1068e:  2a 4e        mov.b  @0x4e:8,r2l        <- replace these 4 bytes with  jsr @patch:24
    10690:  ea 80        and.b  #0x80,r2l
    10692:  6a 0b a9 f0  mov.b  @0xa9f0:16,r3l     <- the patch's rts lands here

The patch returns `r2l` = `0x80` (pressed) or 0. Nothing else is live: `r3`, `r4` and `er6` are
loaded after it, and every state routine does its own `cmp.b #0,r2l`, so the flags do not matter.
`er0` (band record) must be kept. Everything downstream (PTT delay, TX inhibit, time-out timer,
the screen) then behaves as for the real switch. (read; measured with the CW mod: `cw_ptt`, mods/cw/t_cw.py)

A keyer should hold this virtual PTT for the whole transmission (with a hang time) and key the
carrier separately: the firmware's transmit entry and exit are far too slow to follow Morse
elements (tx-side.md).

### The external microphone's PTT

No second PTT input exists in the firmware: every read of a port pin was looked at, and the only
transmit sources are PF7, the VOX detector on PF0 and the Bluetooth frame. (read)
Yaesu speaker-microphones signal PTT by loading the microphone line; the firmware never
measures that line (no A/D channel is used for it: AN0-AN5 are supply, AN1, and the two
receivers' noise and S-meter). So the jack's PTT must be turned into a logic level by hardware
and joined to the PTT switch on **PF7**. (inferred)
Consequence: a straight key between the MIC/SP jack's microphone contact and ground through the
usual resistor (2.2 kOhm on Yaesu hand-helds) should read as PF7 with stock hardware. The
resistor value and the plug's contact assignment are not known from this work.

### P2.0 and P3.6

* **P2.0** (read at `0x3B4E8`): copied to bit 3 of the 16-bit output expander on every main-loop
  pass, unless setting `FF89C3.4` is set or `FF8DDE` selects another mode, which force the bit.
  Nothing else reads it, and it produces no key code. A pin that only steers an output and can
  be overridden by a two-way setting fits the MIC/SP jack's plug switch with Setup Menu
  SP SELECT AUTO / FIX. (inferred) Not usable as a key input unless the plug switch can be
  toggled from the plug, which is unknown.
* **P3.6** (read at `0x4125E`, `0x41276`): only looked at while the supply reading `FFA9C2` is
  `0x87` or more (9.3 V, more than a battery gives), in a state machine (`0x411FA`, state
  `FFAA36`) that drives P3.7 low, waits for P3.6 low, then waits for AN1 >= `0xAE` or a timer of
  39600 ticks and raises P3.7. That is a charger: P3.7 enable, P3.6 status. (inferred) It is an
  on-board signal, not a connector input.

Neither is a PTT. Both can be read by patch code (`PORT2` `FFFF41` bit 0, `PORT3` `FFFF42` bit 6)
and driven in the simulator (`Board.key("P20", ...)`, `"P36"`).

### 1b. The DATA jack

SCI4 is the COM port (front-panel.md). Its pins:

* **RxD4 = P6.1, TxD4 = P6.0.** The SCI4 set-up routine `0x46F7A` enables P6.1's input buffer
  (`bset #1,@0xFB95` = P6ICR bit 1 at `0x46F86`) before setting SCR4, exactly as the SCI6 set-up
  does for PM1 (`0x464B8`) and the SCI2 set-up for P1.1 (`0x47378`). (read) This agrees with the
  H8SX/1668R pin table as I remember it (P60/TxD4, P61/RxD4, P62/SCK4); the manual was not
  available to check. The firmware writes no PFCR register that would move SCI4 elsewhere:
  at reset it writes PFCR2 = 0, PFCR6 = `0xA0`, PFCRB = `0x0C`, PFCRC = 0, PFCRD = 0 (`0x2120`-`0x2138`). (read)
* **Readable as a port pin while SCI4 is on:** `btst #1,@0x45:8` (PORT6, `FFFF45`). On this chip
  family PORTn returns the pin level whatever the pin's function. The firmware relies on the
  same thing for IRQ pins (`0x23D8` reads P6.2, `0x40A96` reads P6.3). (read; that the read
  works with the receiver enabled is from the manual, not measured on hardware)
* **Idle level: high** (a UART line rests at mark). Whether the jack has a pull-up when nothing
  is plugged in, and whether the jack carries logic levels or goes through a level shifter that
  inverts, is unknown. (inferred)
* **Side effect of a key on RxD4:** a closed key is a continuous break. With the receiver
  enabled each "character" raises the error interrupt (vector 160, handler `0x47268`) and feeds
  zeros to the COM-port parser. A mod that uses the pin should clear SCR4.RE and RIE
  (`FFFE92` bits 4 and 6) while CW mode is on and restore them (or call `0x46F7A`) when it ends.
  (inferred from the SCI's documented break behaviour)
* **In the simulator** the pin can already be driven: `r.main.set_pin("6", 1, level)`; port
  reads return it (`Machine._rb`). The SCI model does not take bytes from the pin, so holding it
  low causes no framing errors there. No simulator change was needed.

Other channels (read):

* **SCI2** (38400 baud, RxD2 = P1.1) is switched on only by `0x4AD26` / `0x4AD3A` when setting
  `FF8AA0` is 1 or 2, which also sets a flag to `FF8AA0 == 2`. A three-valued off / A / B setting
  suggests APRS MODEM off / 1200 / 9600 and a modem chip on that channel. (inferred) It is not
  the camera microphone and nothing shows it reaching a connector.
* **Camera microphone MH-85A11U:** no separate channel found. SCI4 has a second set-up
  (`0x46FE4`, taken when `FF8DDE != 0`) at a fixed 38400 baud that first calls `0x6D708`; the
  main loop changes to the reduced loop at `0x3910` in that mode. Whether that mode is the
  camera, WIRES-X or the PC link was not worked out. (inferred: the camera shares SCI4)
* **PF0** is an input (VOX detector, above); **PF2** is the version strap, read once.
  No unused input pin reaching a connector was found.

### 1c. The side keys as a bench paddle

| key | pin | scanned at | 4 bytes to replace | what the firmware does with it |
|---|---|---|---|---|
| MONI | PF4, low = pressed | `0x10786` | `2a 4e ea 10` (`mov.b @0x4e:8,r2l` / `and.b #0x10,r2l`) | state `FFA9F1`; event `0x10` on press and on release; `FFAA38.0` while held |
| SQL | PF5, low = pressed | `0x10A0A` | `7e 4e 73 50` (`btst #5,@0x4e:8`) | flags `FFBC28.6` / `.7`; no key code |

(read; measured that the keys reach the firmware: MONI gives event `0x10` twice, handler `0x245D6`)

* **Raw read:** `PORTF` (`FFFF4E`) bits 4 and 5, from any context, including the tick interrupt.
* **Suppress MONI:** replace the four bytes at `0x10786` with `jsr @patch:24`; the patch returns
  `r2l` = `0x10` ("not pressed") while CW mode is on, else `PORTF & 0x10`. Flags do not matter,
  `r3`, `r4`, `er6` are free.
* **Suppress SQL:** replace the four bytes at `0x10A0A` with `jsr @patch:24`. The next
  instruction is `bne` ("not pressed"), so the patch must return with Z clear while CW mode is
  on (`andc #0xfb,ccr` / `rts`) and otherwise execute `btst #5,@0x4e:8` / `rts` (`rts` keeps the flags).
* Switch the mode only while both keys are up, so that neither state machine is left "pressed".

These two hooks were read, not built.

### Honest status of the wiring

Known from the firmware: which MCU pins it reads and how. Not known: anything between those
pins and the jacks. In particular (1) that the mic jack's PTT arrives on PF7, (2) that the
DATA jack's serial input is a plain logic-level line on P6.1 that a contact to ground can pull
low without harm, (3) the pin-out of either jack. A continuity check with the radio off, or
watching `PORT6` bit 1 with a one-instruction test patch, settles (2).

## 2. Switching CW mode on and off

### Key events

`0x109B2` reads PORTD (`FFFF4C`, low = pressed) and turns one pressed key into a code; `0x10840`
runs it every 35 ms (counter `FF94BA`, reload 7 ticks) through a state machine (`FFA9F2`) that
tells short from long presses with the 1 s timer `FF953D` (100 x 10 ms). Then `0x1065E`
subtracts 9. (read) The result is in `FFA9F3` (`0xFF` = nothing) with **`FFA9F4` bit 7 = long press**:

| key | pin | raw | event | VFO-screen handler |
|---|---|---|---|---|
| GM/X | PD3 | `0x0A` | 1 | `0x1D164` |
| F MENU | PD6 | `0x0C` | 3 | `0x22E66` |
| BAND | PD4 | `0x0D` | 4 | `0x1C336` |
| V/M | PD2 | `0x0E` | 5 | `0x1C8FC` |
| A/B | PD5 | `0x11` | 8 | `0x21506` |
| BACK | PD0 | `0x12` | 9 | `0x23568` |
| PTT press / release | PF7 | `0x17` / `0x18` | `0x0E` / `0x0F` | `0x23FF8` / `0x426E4` (`0x242CA` from the transmit table `0x12342`) |
| MONI | PF4 | `0x19` | `0x10` | `0x245D6` |
| PMG | PD1 | `0x1A` | `0x11` | `0x22964` |

A short press produces its event on release, a long press after one second while the key is
still down, and then nothing on release. (measured: one dispatch per press, `mods/cw/measure/keys.py`)

The dispatcher `0x110C8` chooses a table of 18 handler addresses (`0x48` bytes each) in `er5`
and calls the entry (`0x1129E`-`0x112B6`: `jsr @er6`). On the VFO screen in VFO mode the table
is **`0x11FE2`**. (measured) Two stubs mark unused entries: **`0x426E4`** "nothing" (cancels the
key beep, consumes the event) and **`0x426E0`** "not accepted" (beep 0x1D, consumes the event).
Before the call `0x11548` has already requested the key's own beep (`FFAAE8` = event + 1).

### PMG short press is not free

The brief for this work assumed it was, because it shows nothing on a radio with no PMG entries.
The handler `0x22964` tests the long-press flag: long registers the frequency (the PMG screen
F1 12, measured); short calls `0x229B2`, which returns at once when no PMG channel exists
(`0x1CA3A`) and otherwise starts the PMG monitor, as the manual says ("PMG <-> memory or VFO
mode"). (read) Taking it would remove a documented function.

### Recommended: BACK held for one second

BACK has no hold function in the manual, and on the VFO screen both its short and its long
press go to `0x23568`, which, unless `FF8EA0.7` is set, only jumps to the "not accepted" stub.
(read; measured: BACK short and long both dispatch to `0x23568`, the screen stays F1 00)

**Hook: the table entry, 4 bytes of data, no instruction is displaced.**

    address   0x12006  (table 0x11FE2 + 4 * 9)
    original  00 02 35 68
    new       address of the mod's handler

At entry (called by `jsr @er6` at `0x112B6`, main-loop context): `er0` = the operating band's
record (`FF8EE0` or `FF8FE8`), `er4` = 0, `er5` = the table, `er6` = the handler, `FFA9F3` = 9,
`FFA9F4.7` = long. Stock handlers use every register freely; `0x112B8` goes on with `er0`, and
reloads it at `0x112E0`, so keep `er0`. To finish: write `0xFF` to `FFA9F3` and `rts`
(or `jmp @0x426E4`). For a short press: `jmp @0x23568`, the old handler. (measured: this is the
first patch built here, and the CW mod's `cw_key_back`)

Limits: the entry belongs to the VFO-mode table only. Memory mode, the mono-band screen and the
menus use other tables (`0x11F9A + 0x48 * n`, selected at `0x1160A`-`0x117E2`), so the toggle
works only on the VFO screen unless their entry 9 is patched too. With `FF8EA0.7` set (its
meaning is not decoded) a long BACK press stops doing what a short one does.

### Showing the mode

* **Beep (works today):** write a beep number to **`FFAAE8`**; `0x3A7A6`, called every main-loop
  pass, plays it (TMR2/3 square wave; honours the BEEP setting `FF8997`). 1-21 are the key
  beeps (`0x04` = F MENU's 1302 Hz, `0x0A` = BACK's 1042 Hz), `0x1D` the reject beep, `0xFF`
  stops. (read; measured: the beeps requested by patch code are heard: 0x04 at 1302 Hz, 0x0A at 1042 Hz; the CW mod uses 0x04, 0x1A and 0x18)
* **LCD:** MAIN builds every frame for SUB at **`FF3D74`** (type, screen, length; payload from
  `FF3D7A`; length word at `FF3D72`) and `0xBBAC` checksums it, compares it with the last frame
  sent and sends it. Patch code can edit the buffer at the top of `0xBBAC`: replace its first
  six bytes `6b 22 00 ff 3d 72` (`mov.w @0xff3d72:32,r2`) with `jsr @patch:24` + `nop`; the patch
  edits when `FF3D74` holds `F1 00`, executes the `mov.w` (the `beq` at `0xBBB2` uses its flags)
  and returns. The checksum and the "changed?" test come later, so they stay right. On a
  mode change set `FF817E` bit 1 so that a frame is built. (read; not built)
* **What SUB can draw there** (measured by rewriting the byte on the link,
  `mods/cw/measure/frame_field.py`): the mode label at payload 89 (band A, `FF3DD3`) / 165 (band B, `FF3E1F`) is an
  icon: 0 DN, 1 DW, 2 DN, 3 VW, 4 FM, 5 AM, 6 WFM, 7-10 the digital ones with a bar, `0x0B`-`0x0D`
  FM / AM / WFM with a bar, `0x13` AM with a bar, and `0x0E`-`0x12` and `0x14` up drew nothing in that experiment (but see the correction in section 5: sent by the firmware itself, only `0x20` and `0xFF` were found blank).
  There is no "CW". Payload 78: 1 "-", 2 "+", **3 "±"** (repeater shift icon above the
  frequency). Payload 88: 1-8 a Japanese call-area label, other values nothing.
* **Recommendation:** beep on every toggle (different pitch for on and off), and if a visible
  mark is wanted blank the mode label (`0xFF`, not `0x0E`: see the correction in section 5) on the operating band and put "±" in byte 78
  (only for band A; the band B position was not tried). A real "CW" label needs a SUB patch.

## 3. Time base

### The 5 ms tick

TPU5 is set up at `0x249A`: TCR = `0x21` (clear on compare A, Pclk / 4), TIER = `0x41`,
TGRA = `0x4E20` (20000 counts = 5.000 ms), started with TSTR = `0x20`. Vector 110 (table
address **`0x1B8`**) holds **`0x00002A7E`**: (read)

    2a7e:  mov.w r4,@-er7 / bclr #0,@TSR5 / three bytes FF94B8, B9, BA counted down to 0 / rte

**Hook: the vector.** Put the mod's address at `0x1B8` and end the mod's routine with
`jmp @0x2a7e:24`. Nothing is displaced. Rules: interrupt context (control mode 0: CCR and PC on
the stack, I set), save every register used, leave by the jump. Stack cost: what the routine
pushes; the CW mod pushes 8 bytes and one return address. (measured with the first patch: exactly one count per interrupt, 200.0 Hz; with the CW mod and the 1 ms period: 1000 Hz)

The tick also runs during start-up before the Power switch is pressed and went on after
power-off in the test (100 ticks in 0.5 s), while the mod's RAM is cleared only at the next
start. A keyer in the tick must test that the radio is on (its own flag is not enough). (measured, `t_hooks.py`)

### The 10 ms software tick and the main loop

`0x36BE` is called at the top of every main loop (`0x2C1A` and four others). It returns unless
`FF94B8` has reached 0; then it reloads 2 (`0x36C4`) and, from `0x36CA`, counts down 95 byte
timers at `FF9536` and 13 word timers at `FF95BA`, and every tenth time 37 + 14 slower ones. (read)

| hook | address | original bytes | replay | free registers |
|---|---|---|---|---|
| every main-loop pass | `0x36BE` | `6a 0c 94 b8` (`mov.b @0x94b8:16,r4l`) | `jmp @patch:24`; patch ends with `mov.b @0xff94b8:32,r4l` / `jmp @0x36c2:24` (the `bne` there needs the flags of the `mov.b`) | `er4`, `er5`, `er6` |
| every 10 ms, main-loop context | `0x36CA` | `79 06 00 5f` (`mov.w #0x5f,r6`) | `jsr @patch:24`; patch ends with `mov.w #0x5f,r6` / `rts` | `er4`, `er5`, `e6` |

(read; not built) Keep `er0`. The main loop itself is `0x2C14`-`0x2D4C`.

**Do not time Morse in the main loop.** Measured over a scripted session (boot, receive,
transmit, menus, key presses, knobs, PMG, power off and on; `mods/cw/measure/ram_tick.py`):

| | value |
|---|---|
| main-loop passes | 3900 to 7300 per second (7300 while transmitting) |
| longest gap between passes | 5.5 ms routinely; **38 ms** during a band / memory key; 12.5 ms on the PMG key |
| 10 ms software tick | 10.0 ms, stretched to **42.75 ms** by the same events |
| 5 ms tick interrupt, lateness | 0 median, **2 us maximum** over 12300 ticks (resolution: a masked tick would show as up to 250 us more) |
| tick with a blank EEPROM (first start, 30136 bytes written) | the same: 2 us maximum |

So nothing masked interrupts across a tick in these runs: the EEPROM and the bit-banged buses
run with interrupts open. Only 14 `orc #0x80,ccr` exist in the image (`0x27EA`, `0x2A78`,
`0x2DCE`, `0x31BC`, `0x3388`, `0x12C2C`, `0x1F6C2`, `0x3A024`, `0x40AD0`, `0x412A8`, `0x6D7E8`,
`0x6DB1A`, `0x75972`, `0x7636C`); the ones looked at are power-down and standby paths. (read)
Limits of the measurement: the simulator counts instructions, not bus cycles, and its EEPROM
answers at once; interrupt handlers of other sources (tone synthesis on TPU1, the serial
channels) can still delay a tick by their own length.

### One millisecond

All six TPU channels are used (TSTR bits 0-5 are all set somewhere: `0x3157A`, `0x3769A`,
`0x33460`, `0x58A2C`, `0x58940`, `0x24C4`). (read) Two ways to a finer tick:

1. **Speed up TPU5 and divide.** TGRA's immediate is the word at **`0x24BC`** (`4e 20`, inside
   `79 04 4e 20` at `0x24BA`); `0f a0` gives 1.000 ms. The vector hook then runs the keyer every
   interrupt and jumps to `0x2A7E` every fifth time (otherwise clears TGFA itself:
   `bclr #0,@0xfef5`, and `rte`). Nothing else writes or reads TPU5's registers (`FFFEF0`-`FFFEF9`
   appear only at `0x249C`-`0x24BE` and `0x2A80`). Works in the simulator as it is. (read; not built)
2. **TMR1** (8-bit timer unit 0, channel 1) is unused: the firmware touches only TMR0
   (`0x39CFC`, the 2 MHz output) and TMR2/3 (beep). Registers TCR_1 `FFFFB1`, TCSR_1 `FFFFB3`,
   TCORA_1 `FFFFB5`, TCNT_1 `FFFFB9`, TCCR_1 `FFFFBB`; Pclk / 64 with TCORA = 249 is 1 ms (the
   beep timer is programmed the same way: CKS = 010). Its compare-match-A vector (119 on this
   family, from memory; table address `0x1DC`) holds the default `0x20AC` like every unused
   slot. (read) The simulator does not model TMR interrupts, so this needs a small addition to
   `main/ft5dmain/machine.py`, and the vector number should be checked against the manual.

Option 1 is the one to try first.

## 4. Free space and integrity

### 4a. Flash

`0x7DA8A`-`0xFFFFF` is all `0xFF`: 533 878 bytes (the last used byte is `0x7DA89`; the
initialised-data image `0x7D5DC` + `0x4AE` ends there). (measured: scan of the image) Inside
the used area the only runs of 64 or more `0xFF` are tables' filler (`0x4260`, `0x4360`,
`0x4460`, `0x10138` (copied as a 32-byte blank pattern by `0x2B32`, `0xED6A`, `0x4650E`: do not
use), `0x10266`, and nine 64-78 byte runs in `0x7AC62`-`0x7D456`); none is worth using.
The build links at **`0x80000`**, reachable with `jsr @aa:24` / `jmp @aa:24` from anywhere.

### 4b. Does anything check the image?

* **The firmware itself: no check found.** Nothing in the reset path (`0x20AC`, `0x2114`), the
  wake-up path (`0x24CE`) or the start-up (`0xE796`) reads the code area as data; there is no
  "SUM" / "CRC" text; and the patched image (a vector, a table entry and code at `0x80000`
  changed) boots, receives, transmits and powers down in the co-simulation, which runs the real
  code. (measured, `t_hooks.py`) A check reachable only from an untested menu (a factory
  self-test) cannot be excluded: the search was for constants bounding the image and for the
  strings, not a proof.
* **The boot ROM:** per `ft5dr-firmware/README.md` the updater sends the plaintext image through
  the chip's boot mode. Renesas boot mode writes what it is given. (inferred)
* **Yaesu's updater: open.** The 96-byte trailer (`FT5D_MAIN_v1.21_trailer.bin`) is
  `15 bd b0 11 | 00 00 10 00 (size) | 01 00 00 00 | "FT5DR(MAIN)" | "USA" | "1.21" | ...`.
  The first four bytes are not described in the README and differ between MAIN and SUB
  (`c3 85 db 0b`). They match none of: byte, 16-bit or 32-bit sums (either byte order), XOR,
  CRC-32 (zlib and MPEG-2), Adler-32 of the plaintext, the ciphertext, or the plaintext cut at
  the used length. (measured) They may be a checksum the updater verifies before flashing, or
  after it against the chip's own sum. The updater was not disassembled for this.

**Verdict:** nothing in the radio is known to reject a patched image. Whether Yaesu's updater
would accept a re-encrypted patched body with the old trailer is unknown; flashing through the
Renesas boot-mode tools directly avoids the question but is untested here too.

### 4c. RAM

Layout (read): RAM is `FEE000`-`FFBFFF`. The reset code clears **`FEE000`-`FF72FF`** (`0x2152`-`0x216A`,
and again in the wake-up path at `0x2522`); the stack starts at `FF7F00` and grows down;
`FF6034`-`FF64E1` is initialised data; `FF8000` up is settings and state loaded from the EEPROM
or cleared piecemeal.

| region | size | static references | measured |
|---|---|---|---|
| **`FF6500`-`FF72FF`** | 3584 | none (the last referenced address below is `FF63F8`) | written only by the two clear loops (pc `0x2162`, `0x252C`), never read, all zero at the end |
| `FF7300`-`FF7EFF` | 3072 | stack | deepest stack byte written: `FF7EC2`, **62 bytes** |
| `FF7F00`-`FF7FFF` | 256 | none | never read or written (so not cleared either) |
| `FFBEB5`-`FFBFFF` | 331 | none | never read or written (not cleared) |
| `FF8188`-`FF85DB`, `FF9311`-`FF949F` | | none direct | **in use** (indexed: written at `0x3CD86`, `0x3D1CC`, `0x2063A`, `0xE876`) |

Measured (`mods/cw/measure/ram_tick.py`, with and without `--fresh`) with read and write hooks on
every byte of the regions through two sessions (one from
`defaults.nv`, one from a blank EEPROM with the call-sign entry): boot, receive, transmit,
function menu, Setup Menu, all keys, both knobs, squelch, PMG, mono band, power off, power on.
Not covered: APRS, GM, WIRES-X, memories, scanning, clone, SD card, Bluetooth.

**Use `FF6500`-`FF72FF`; the build puts the mod's variables at `FF7000`.** The firmware zeroes
them at every start, so the mod needs no initialisation and CW mode is off after power-on.
`FF7000` is not reachable with `@aa:16` (that form sign-extends, only `FF8000` up); use
`@aa:32`. An interrupt in the mod adds its pushes to a 62-byte deep stack with 3 KB reserved.

### 4d. EEPROM

Not needed. The settings block is RAM `FF8920`-`FF8A9F` saved as a whole to EEPROM `0x580`;
which of its bytes are spare was not established, and a mod writing the EEPROM adds a way to
corrupt settings. Recommendation: keep mode and speed in RAM (off and a default speed after
power-on); revisit if users want the speed remembered.

## 5. Building and testing a patch

    mods/cw/cw.S        the mod's code: the CW keyer (mods/cw/README.md)
    mods/cw/fw.ld       firmware addresses as linker symbols (fw_..., cw_ram)
    mods/cw/cw.ld       linker script: code at 0x80000
    mods/cw/hooks.txt   hook list: address, expected original bytes, replacement
    mods/cw/patch.py    generic patcher
    mods/cw/chkbr.py    checks the listing: every branch must land on a label (see below)
    mods/cw/Makefile    as -> ld -> chkbr.py -> objcopy / nm -> patch.py
    mods/cw/morse.py    Morse coder and decoder used by the tests
    mods/cw/t_hooks.py  stock behaviour of the patched image, in the co-simulation
    mods/cw/t_cw.py     the keyer's tests; cwlib.py is their helper, run_tests.py runs everything
    mods/cw/measure/    the scripts behind the "measured" statements above (stock image)
    mods/cw/build/      output (git-ignored): cw.elf, cw.map, cw.sym, FT5D_MAIN_v1.21_cw.bin,
                        mcw/FT5D_MAIN_v1.21_cw_mcw.bin, test logs

    nix develop -c make -C mods/cw          # build/FT5D_MAIN_v1.21_cw.bin
    nix develop -c make -C mods/cw CW_MCW=1 # build/mcw/FT5D_MAIN_v1.21_cw_mcw.bin
    nix develop -c make -C mods/cw dis      # disassembly of the mod
    nix develop -c make -C mods/cw test     # everything, about 5 minutes on 8 cores
    nix develop -c python3 system/cosim.py 6 --nvram system/testdata/defaults.nv \
        --main-image mods/cw/build/FT5D_MAIN_v1.21_cw.bin

* The assembler needs no option: `cw.S` starts with `.h8300sx`. The linker is run with
  `-m h8300sxelf`.
* **The assembler does not diagnose an 8-bit branch that is out of range: it truncates the
  displacement.** (measured: the first build of the keyer had 30 such branches and jumped into
  the vector table.) `cw.S` therefore writes every branch with `:16`, and the build pipes the
  listing through `chkbr.py`, which fails unless every branch lands on a label.
* `patch.py` reads the stock image and writes a copy. It refuses if the blob's area is not all
  `0xFF`, if any hook's original bytes differ (wrong version, or already patched), if hooks
  overlap, or if a replacement has a different length. Replacement forms: hex bytes,
  `long:symbol`, `word:value`, `jsr:symbol`, `jmp:symbol` (padded with `nop`); symbols come from
  `nm`. `python3 mods/cw/patch.py --help` has the details.
* To add a hook: write the routine in `cw.S` with `.global`, add the firmware addresses it
  needs to `fw.ld`, add a line to `hooks.txt`.

### From the proof patch to the mod

The first patch built with this chain was a proof: 96 bytes, a tick counter on vector 110 and a
flag toggled by BACK held for a second (two hooks: `0x1B8` and `0x12006`). It showed that the
chain works, that a patched image boots and runs, and what the tick does while the radio is
"off". It has been **replaced by the CW mod** in the same files; `mods/cw/README.md` describes
the mod, its hooks with original bytes, its RAM map and its measured results. What the mod
built of this document's hook points, and what it found (all measured in the co-simulation,
`mods/cw/t_hooks.py` and `mods/cw/t_cw.py`):

| hook point of this document | status |
|---|---|
| vector 110 (`0x1B8`) and the 1 ms option (`0x24BC`: `4E20` -> `0FA0`) | built. 1000 interrupts a second, the firmware's handler gets every fifth; its software timers keep their rate (the 1 s long-press timer still takes 1 s) |
| BACK table entry `0x12006` | built: cycles the CW mode |
| virtual PTT at `0x1068E` | built. The firmware's press and release handlers run as for the switch: TX inhibit, TOT and the return to receive were exercised |
| MONI at `0x10786`, SQL at `0x10A0A` | built: neither key reaches the firmware in iambic mode, both work again afterwards |
| frame override at the top of `0xBBAC` (6 bytes `6B 22 00 FF 3D 72`) | built: blanks the operating band's mode label (payload 89 / 165 = `0xFF`) while CW is on; the LCD changes nowhere else. **Correction to section 2:** `0x0E`, `0x0F` and `0x10` in that byte drew a red "DN"-style label when the firmware sent them (measured, `mods/cw/t_cw.py` development runs), `0x12` drew the old label and `0x14` a white one; `0x20` and `0xFF` drew nothing. The mod uses `0xFF` |
| main-loop hooks at `0x36BE` / `0x36CA` | not used. The mod hooks the main loop's DAC flush call at `0x2D36` instead (tx-side.md), and the flush at `0x37102` |
| RAM `FF7000` up | used: `FF7000`-`FF701F` and a 256-byte buffer at `FF7100` |
| "the tick goes on while the radio is off" | handled: the main-loop hook reloads a 250 ms watchdog byte; without it the keyer does nothing |

## Open points

1. Connector wiring: PF7 from the mic jack, P6.1 from the DATA jack, levels and pull-ups (section 1).
2. The updater's 4-byte trailer field (section 4b).
3. The main-loop hooks at `0x36BE` / `0x36CA` were read but not built (the mod did not need them);
   every other hook point of this document is now built and tested in the simulator (section 5).
4. `FF8EA0.7`, `FF8DDE` and `FF8004`: states in which the BACK toggle or the PTT scanner behave differently.
5. The toggle in memory mode and on the mono-band screen (other key tables).
6. Vector number and clock-select bits of TMR1, quoted from memory.
7. RAM coverage: the features listed under 4c were not run with the watch on.
