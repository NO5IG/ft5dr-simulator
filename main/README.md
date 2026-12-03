# FT5DR MAIN CPU simulator

Runs `FT5D_MAIN_v1.21.bin` unmodified on an H8SX core. There is no schematic or service manual:
everything below was read out of the firmware or measured in the emulator. Statements marked
*inferred* are deductions that nothing has confirmed. Addresses are in MAIN v1.21.

    h8sx/                 CPU core as a shared library (GDB's sim/h8300, see "Core changes")
    ft5dmain/machine.py   Machine: CPU + on-chip peripherals, hooks for a co-simulation
    ft5dmain/board.py     Board: decoders for the bit-banged buses, RTC stand-in, keys and encoders
    run_main.py           boot standalone; -t first touch of every I/O register, -p port write
                          counts, -i I2C trace, --fresh blank EEPROM, --off do not press POWER
    t_main.py             smoke test (9 checks, blank EEPROM, writes nothing)
    nvram.bin             the settings EEPROM (128 KiB), created, loaded and saved by run_main.py

Run inside the dev shell: `nix develop -c python3 main/run_main.py 10 -t`.

## What works (measured)

* Reset: the firmware initialises, reads its power-state byte from the EEPROM and enters software
  standby at 0x2898 with only IRQ3 enabled.
* `power_key(True)` for 1.5 s wakes it (IRQ3, handler 0x24CE), it sees PF6 high for 12 polls and
  starts at 0xE796. With a blank EEPROM it writes 30136 bytes of defaults.
* It sets up the audio ADC (20 register writes), both PLLs, the DACs and latches, reads the RTC,
  and runs its main loop at about 6500 passes per second with the 5 ms tick (TPU5, vector 110)
  running. No halt in 40 virtual seconds.
* On SCI6 it sends screen frame F0 02 (40 bytes) and, 1.85 s later, the SD-card status query FC 00
  (160 bytes). Then it is silent because nothing on the screen changes.
* Fed a SUB version frame (E3) it latches the version (FF813E = 1) and resends F0 02 with header
  bit 6 cleared. Fed a "no card" FE frame it does not send FC 00. Pressing the key on PD6 moves it
  to screen F0 03 (the callsign keyboard).
* Holding POWER for 3 s while running: it sends F0 00, writes 0xC8 to EEPROM 0xFFFE and returns to
  standby. It can be turned on again.
* About 2.5 virtual seconds per real second.

## The chip

**`R5F61658R`, an H8SX/1658R**: that is what the chip's boot program answers on a real radio
([docs/flasher/hardware-log.md](../docs/flasher/hardware-log.md)). What follows is the earlier
identification from the firmware alone, which had it as the closely related H8SX/1668R group,
"most likely R5F61668R (1 MB flash, 56 KB RAM, 144 pins)"; the pin-count argument below is
therefore wrong somewhere. The firmware
README's "H8S/2370" is wrong. Evidence:

* RAM is cleared from FEE000 (0x2158), stack starts at FF7F00: 56 KB at FEE000-FFBFFF.
* Port M registers at FFEE50-FFEE53 (PMDDR, PMDR, PMICR; 0x22D4, 0x464B8) and the USB function
  module at FFEE00-FFEE44 (0x56E98...), vectors 234, 235, 238 populated.
* SCI5/6 register block at FFF610, with vectors 224 (RXI6), 225 (TXI6), 226 (ERI6).
* DMAC at FFFC00 with DMRSR at FFFD20, vectors 128-130; TMR2/3 at FFFEC0; TPU4/5 at FFFEE0/FFFEF0.
* Port C direction register is written (PCDDR = 0x0C at 0x21DE) and port function registers
  PFCR2/6/B/C/D are used. *Inferred*: this points at the 144-pin 1668R and not the 120-pin 1658R.

Interrupt control mode 0 (INTCR = 0 at 0x214A and 0x2514): only CCR.I masks, EXR is not stacked.
SBR and VBR are never changed.

### Clock

SCKCR = 0x0111 (0x211A). The COM-port BRR table at 0x470B6 is 0x67, 0x33, 0x19, 0x0C, and the
manual lists 4800/9600/19200/38400 for that port, which only fits **Pclk = 16 MHz**. The system
clock has the same multiplier. *Inferred*: an 8 MHz crystal times 2. The tone table at 0x3BD2
then gives a chromatic scale from C4 (261 Hz).

The simulator counts time in instructions: `IPS = 8_000_000` per virtual second (2 states each).

### Memory map

| range | what |
|---|---|
| 000000-0003FF | vector table (32-bit entries, default 0x20AC) |
| 000400-07DFFF | code and data; 0x7D5DC (0x4AE bytes) is copied to FF6034 at start |
| FEE000-FFBFFF | RAM |
| FFEA00-FFFFFF | on-chip I/O |

### Vectors in use

| vector | source | handler | use |
|---|---|---|---|
| 7 | NMI | 0x26AA | save and go to standby (*inferred*: supply lost) |
| 66 | IRQ2 | 0x58458 | both edges, level stored in FFB0AA.7, timed with TPU4; purpose unknown |
| 67 | IRQ3 | 0x24CE | wake from standby: POWER key |
| 68, 69 | IRQ4, IRQ5 | 0x2942, 0x2970 | read and zero TPU0 / TPU2 TCNT: period of two input signals |
| 71 | IRQ7 | 0x2A18 | encoder 1, phase B on PF3 |
| 74 | IRQ10 | 0x2AAE | encoder 2, phase B on PF1 |
| 75 | IRQ11 | 0x2A6C | second wake source (armed when SSIER = 0x0808), pin P6.3 |
| 88, 97 | TPU0, TPU2 TGIA | 0x291E, 0x2930 | same RAM-vectored handlers as IRQ4/IRQ5 |
| 93 | TPU1 TGIA | 0x299E | tone synthesis: sine table 0x379E to the on-chip D/A (DADR1 one tone, DADR0 sum of two) |
| 110 | TPU5 TGIA | 0x2A7E | 5 ms tick (TGRA = 20000, Pclk/4) |
| 128-130 | DMTEND0-2 | 0x4A2CC, 0x4A376, 0x6D98E | end of DMA transmit on SCI6, SCI1, and one more |
| 148-150 | SCI1 | 0x583F2, 0x4A374 | |
| 152-154 | SCI2 | 0x47326, 0x472E8 | |
| 160-162 | SCI4 | 0x47268, 0x4720C | |
| 224-226 | SCI6 | 0x46864, 0x4A2CA | |
| 234, 235, 238 | USB | 0x56FE6, 0x57158, 0x56F90 | |

## Serial channels

| SCI | mode | goes to | evidence |
|---|---|---|---|
| 6 | async 8N1, BRR 0 = 500 000 baud | **SUB CPU** | frames below; TX by DMAC0 (0x4A278), RX ring FF306A-FF3C6A (0x46864) |
| 4 | async, 4800-38400, default 9600 | DATA jack COM port | BRR from table 0x470B6 indexed by setting FF8C27 (0x46F90) |
| 1 | clocked synchronous, external clock (SMR 0x80, SCR.CKE = 10) | *inferred*: DSP (C4FM modem / vocoder) | TX by DMAC1 (0x4A2F2) in 32- or 96-byte blocks chosen by the first byte; P3.1 lowered before each; P3.0-P3.3 sequenced at 0x58736-0x587C4 |
| 2 | async, BRR 0x0C = 38400 | unidentified (*inferred*: Bluetooth unit or camera microphone) | 0x47374; not enabled during the boot seen so far |
| 0, 3, 5 | unused | | |

The GPS receiver is **not** on MAIN: there are no `$PMTK` strings in this image. MAIN holds
`$GPRMC`/`$GPGGA`/`$GPWPL` templates (0x476DC, 0x481EC) for the COM port, and receives NMEA
sentences from SUB in E1 frames.

USB is initialised (0x56E98) but not modelled; its registers are plain memory.

## The SUB link

Decoded from the disassembly; items checked in the emulator are marked *verified*.

### Frame format, both directions

    0      type        MAIN->SUB: F0-F8, FC, FD, FE, FF     SUB->MAIN: E0-E8, EA, FE, FF
    1      subtype     (screen id for MAIN->SUB)
    2-3    LEN, big-endian: bytes after this field, including both checksums
    4-5    16-bit sum of bytes 0-3
    6..    payload
    last 2 16-bit sum of every byte before it

MAIN appends 6 zero bytes to each frame (0xBC44). The parser skips zeros between frames. There is
no acknowledge, sequence number or retry. *Verified*: both checksums on frames F0 02 and FC 00.

MAIN only sends a screen frame when the display is marked dirty (FF817E.1) and the frame differs
from the last one sent (0xBBAC; FFBC19 forces it). So MAIN is not waiting in a handshake.

### MAIN to SUB

Byte 0 is a screen family, byte 1 the screen. Every F0-F8/FD frame starts with 26 status bytes
(built at 0x7E34): byte 7 bit 6 is set until a SUB version has arrived, byte 31 is always 0x99,
bytes 10-15 carry the RTC date and time.

| type | builder | meaning |
|---|---|---|
| F0 00 | 0x82AC | header only; sent forced from the power-off path 0x25D2 |
| F0 02 | 0x8358 | "callsign not set" prompt, chosen at 0x3272 when FF8D26 is 0xFF |
| F0 03, F0 04 | 0x837C | callsign keyboard |
| F1 00 | 0x8986 | main dual-band screen: two 0x4C-byte band blocks at 0x20 and 0x6C (fields not decoded) |
| F1-F8 others, FD 00 | 0x8C7E-0xBA36 | other screens, menus, lists (not decoded) |
| FC 00 | 0xDEE6, 0x72992 | microSD request: counter at 6-7, opcode at 24-25 (0x64 = status), file name at 0x5E |
| FE 00, FF FF | 0xBAC4, 0xBB06 | bulk transfer control and data blocks |

### SUB to MAIN

Parser: state byte FF9D33, dispatcher 0x4936C, called once per main-loop pass.

| type | length | meaning |
|---|---|---|
| E0 | 18 | touch: SUB version at 6-8, screen SUB is showing at 9-10, pressed at 11, X at 12-13 (0-319), Y at 14-15 (0-239). MAIN does the hit-testing (0x28060) |
| E1 | LEN+4 | an NMEA sentence from the GPS, text from offset 11 |
| E3 | 16 | SUB version at 6-8 (*verified*) |
| E4, E7, E8 | 42, 42, 238 | *inferred*: Bluetooth status and device list |
| E6 | 14 | Bluetooth headset PTT |
| E2, E5, EA | 17, 14, 14 | unknown; EA is a result code |
| FE | LEN+4 | reply to FC: card state word at 0x0C, error at 0x0E, 0xC8/0xC9 at 0x18, file data from 0x98 (*verified* for "no card") |
| FF | LEN+4 | bulk data block |

If the screen in an E0 frame differs from MAIN's current one, MAIN resends its screen.

### What MAIN needs from SUB after power-on

Nothing blocks. To look normal a SUB stand-in sends:

    E3 00 00 0C 00 EF 01 01 00 00 00 00 00 00 01 E0             version 1.1.0
    FE 00 00 96 01 94 00 01 <16 x 00> 00 C9 <126 x 00> 02 F3    no SD card

Sending FE within 234 loop ticks of boot stops MAIN from asking (FC 00). Answering "card present"
makes MAIN probe files with timeouts and retries (state machine at 0x71570).

With a blank EEPROM MAIN sits on F0 02 until a key on its own pins is pressed (PD6, *verified*).

## Settings memory

A 1 Mbit I2C EEPROM bit-banged on **PH0 = SDA, PH1 = SCL** (0x3D0FA read, 0x3D29A write). Device
address 0xA0 for the lower 64 KiB and 0xA2 for the upper (0x3E926), two address bytes, writes of up
to 256 bytes in one go. *Inferred*: M24M01 class. Modelled in the CPU core, kept in `nvram.bin`.

Byte 0xFFFE is the power state: 0xC9 on, 0xC8 off, 0xC7 off with IRQ11 wake armed (0x20C2, 0x2622).
On reset with 0xC9 the firmware turns straight on.

## Other buses and chips

| pins | what | evidence |
|---|---|---|
| PH6 = SDA, PH7 = SCL | I2C device at 0x30, written as register, value. Register 0 selects a page; the values match a TI TLV320ADC3101 audio ADC (*inferred*) | 0x39E5E; probed up to 500 times (0x39EFC) |
| PB1 clock, PB0 data | serial bus, MSB first | 0x39CCA, 0x35FC, 0x364C |
| PB5, PB4 | chip selects of two 8-channel 8-bit DACs (12-bit words) | 0x35EE, 0x363E; table at 0x36B4 |
| PB3, PB7, PB2 | latch strobes of 12-, 12- and 16-bit output expanders | 0x39CE8 |
| PE2 clock, PE3 data, PE7 and PE6 selects | two PLL synthesizers, 24-bit words (bands A and B) | 0x3A6A2 |
| PE5 = CE, PB1 clock, PE4 data | real-time clock: command 0x65 then 6 bytes LSB first. *Inferred*: Seiko S-35190A; its interrupt is P6.3 / IRQ11 | 0x40DAA read, 0x40E50 write |
| PB6 | high from power-on to just before standby (*inferred*: power hold) | 0x2410, 0x266E |
| PI0, PI1, PI2 | band A TX/BUSY LED: red, green, blue | 0x32FC4, 0x33060, 0x33068; see "Indicators" |
| PI3 | white LED (with expander bit 9) | measured, see "Indicators" |
| P3.7 | driven by the P3.6 / AN1 state machine (*inferred*: charger control) | 0x41252-0x412A0 |
| P1.6 | written every main-loop pass | |
| TMR2/3 (TMO3) | beep: square wave, 250 kHz / (2 x (word + 1)), note table 0x3BD2 | 0x233E, 0x3A978; docs/rf-audio.md "Beeps" |
| PA2 | speaker amplifier on | 0x3B5E2, 0x3B634; measured |
| TMR0 (TMO0) | 2 MHz square wave (*inferred*: a clock for another chip) | 0x39CFC |
| DA0, DA1 | DTMF and single tones | 0x299E |

`Board` decodes the DAC, latch and PLL words and answers the RTC.

## The 16-bit expander (PB2 strobe)

Its shadow is the word at FF817A; 0x39CA8 shifts it out when it differs from the copy at FF817C.

| bit | use | evidence |
|---|---|---|
| 3 | copy of pin P2.0 (forced to 1 when FF89C3.4 is set) | 0x3B4D8-0x3B4EC; measured: P2.0 low clears it |
| 4 | inverse of setting FF8996 bit 0, written before each beep (*inferred*: beep level) | 0x3A85C |
| 5 | set when the radio starts | 0xE7A2 |
| 8, 10, 11 | band B TX/BUSY LED: green, blue, red | 0x34982, 0x3498A, 0x348FA |
| 9 | white LED (with PI3) | measured |

The other bits and the two 12-bit expanders are not decoded. Idle on the VFO screen the three
hold 0x038 (16-bit), 0x542 (PB3) and 0x902 (PB7); on transmit the PB7 one goes to 0.

## Indicators (measured in the co-simulation unless marked)

* **TX/BUSY LEDs.** 0x32FBC (band A) and 0x348F2 (band B) put a colour byte out: bit 6 on PI0 /
  expander bit 11, bit 7 on PI1 / expander bit 8, bit 5 on PI2 / expander bit 10. Opening band A's
  squelch on FM raises PI1 only, band B's raises expander bit 8 only, MONI raises both, and
  transmitting on band A raises PI0. With the manual's colours that makes bit 6 red, bit 7 green
  and bit 5 blue; the blue line was not seen active (*inferred* by elimination).
* **White LED.** Touching [LED LIGHT] (function menu, second page) raises PI3 and expander bit 9
  together; touching it again lowers both. Which of the two is the LED itself is not known.
* **LCD lamp.** DAC A channel 2 (address nibble 4 as sent; RAM copy FFA99F). 0x168A4 loads it from
  the table at 0x3C46 (28 50 78 A0 C8 FF) indexed by setting FF89A4 (EEPROM 0x604, default 5:
  *inferred* LCD BRIGHTNESS 1-6). With no key touched it dropped to 0x3C (0x168D0, table entry 6) 29 s
  after POWER was released, and the next key press restored it. Nothing is sent to SUB when it changes. Whether the key
  lamps have a line of their own is not known: no other output changed with it.
* `Board.leds()` and `Board.backlight()` return these.

## Inputs

| pin | what | evidence |
|---|---|---|
| P1.3 / IRQ3 low + PF6 high | POWER key | 0x24CE, 0x258A, 0x3314 |
| PD0-PD6, pulled up, low = pressed | seven keys, see "Keys" | 0x109C6 |
| PF7, **high** = pressed | PTT (key codes 0x17 press, 0x18 release) | 0x1068E: waits for low, then high gives 0x17, low again 0x18 |
| PF4, low = pressed | MONI/T-CALL (key code 0x19 on press and on release) | 0x10786 |
| PF5, low = pressed | SQL | 0x10A0A |
| P2.0 | copied to expander bit 3. *Inferred*: MIC/SP jack switch | 0x3B4E8 |
| PA7 (band A), P2.3 (band B) | read while the band's mode is AMS: high keeps the receiver's analogue audio off (250 ms hold-off). *Inferred*: "digital signal" from the C4FM modem. `Board` holds them low; left high, no FM signal is ever heard | 0x31C46, 0x31D26; 0x33BD2, 0x33C94 |
| P3.6 | low starts a timed sequence on P3.7 that ends when AN1 reaches 0xAE. *Inferred*: external DC present, charger | 0x4125E |
| PF2 | version strap, read once at the first start | 0xE924, see "Version strap" |
| IRQ7 + PF3 | VOL encoder | 0x2A18 |
| IRQ10 + PF1 | DIAL encoder | 0x2AAE |
| PE3, PE2 (when inputs) | band A / band B status, low = good. *Inferred*: PLL unlock | 0x31A28, 0x338E0 |

### Keys

Found by pressing each input on the VFO screen with both firmwares running (`system/cosim.py`)
and comparing the LCD and the frames with the manual:

| pin | code | key | what was seen |
|---|---|---|---|
| PD6 | 0x0C | F MENU | function menu (F1 06); held 1.5 s: Setup Menu (F3 00); held while switching on: CLONE screen (F0 09) |
| PD5 | 0x11 | A/B | band B becomes the large one (payload byte 3 = 0x10); held: mono band screen F1 01 with the supply voltage |
| PD4 | 0x0D | BAND | A: 145.000 -> 174.000 -> 222.000 |
| PD3 | 0x0A | GM/X | GM screen (F7 01) with [APL] and [LOG]; mode becomes DN |
| PD2 | 0x0E | V/M | memory mode ("ALL", channel 1, [M>V] lit), again: back to VFO; held: memory write screen with [PRI.CH] |
| PD1 | 0x1A | PMG | short: nothing visible; held: PMG screen F1 12, "ACTIVE MONITOR", P-1 |
| PD0 | 0x12 | BACK | nothing on the VFO screen; leaves the GM screen, the function menu and the Setup Menu |
| PF4 | 0x19 | MONI | while low both squelches open (S-meter 1, green LEDs), closed again on release |
| PF5 | | SQL | "VOL" under the frequency becomes "SQL" (payload byte 27 = 1); again: back |
| PF7 | 0x17 / 0x18 | PTT | transmits while high (see below); on the callsign screen it saves |

P2.0 and P3.6 changed nothing on the screen, short or long.

Encoders: one edge on IRQ10 with PF1 equal to the new level of the IRQ pin (code 0x80) lowers the
frequency by one 5 kHz step, the other phase (0x81) raises it; with the function menu showing the
step is 1 MHz. The same on IRQ7 / PF3 lowers and raises the VOL bar. `Radio.turn` takes clockwise
as "up" (the manual's wording); the physical sense of the two phases cannot be had from the firmware.

Transmit (band A, 145.000, PTT high): the PB7 expander goes to 0, DAC A addresses 1, 6, E and
DAC B address C (nibbles as sent) are loaded, DAC B addresses 8 and 2 go to 0, PI0 and PI7 go
high, PI6 low, PA4 high, and F1 00 carries 0x8A in the S-meter byte (the power meter). The
screen and the LED go back when PTT goes low.

### Version strap

At the first start (0xE93E, 0xEA76) the firmware sets FF800F = FF8010 = 1 and stores PF2, read
through the debouncer at 0xE924, in FF8011. The three bytes are kept at EEPROM 0x21-0x23 and are
not read from the pin again. FF8011 picks the name " A2 " (0) or " A3 " (1) from the table at
0x69E6 (0x69CC) and the transmit limits (0x41BA6): 0 uses the table at 0xFB10, 1 the one at
0x100D4 (140-174 and 420-470 MHz).

*Measured* with a blank EEPROM: PF2 low gives "TX INHIBIT" on 143.000 MHz, transmits on 445.000
and on 147.000 with an automatic +600 kHz shift (147.600); PF2 high transmits on 143.000. The
low setting agrees with the manual's USA version, so `Machine` holds PF2 low. Both settings start
with A on 145.000 and B on 433.000 MHz, FM.

### Receiver inputs

A/D converter, single conversions, 8 bits used (0x33E4):

| channel | RAM | use |
|---|---|---|
| AN0 | | supply voltage, 0.06875 V per count (*measured* on the mono band screen: 108 reads "Lit 7.4V", 160 "Ext 11.0V", 48 "Dry 3.3V"); checked at boot (0x35AE) and every 6 ticks |
| AN1 | FFA99C | every 8 ticks; compared with 0xAE by the P3.6 sequence (0x4127C). *Inferred*: charge or temperature |
| AN2 | FFA998 | band A noise level for the squelch (0x3275C): high = closed |
| AN3 | FFA999 | band A S-meter (0x4056C), scaled between two bytes of the alignment data (FF8162 + 3, + 4) into 0-10 |
| AN4 | FFA99A | band B noise level (0x345B0) |
| AN5 | FFA99B | band B S-meter (0x407A2) |

*Measured*: with PE3 / PE2 high the band's status byte (record + 0x8F) keeps bit 3 set, the
squelch is never evaluated and the S-meter stays empty. With them low from power-on, AN2 = 0xFF
gives S 0 and LED off; AN2 = 0 opens the squelch and the bar follows AN3 (0 -> 1, 0x40 -> 9,
0xFF -> 10); band B does the same with AN4 / AN5 (0x40 -> 7). `Board` therefore holds PE3 and PE2 low and
starts with AN2 = AN4 = 0xFF, AN3 = AN5 = 0 (no signal).

## EEPROM

The firmware keeps blocks of RAM in the EEPROM (read 0x3D0FA, write 0x3D29A; a write skips bytes
that already hold the value). Some of the blocks:

| EEPROM | RAM | what |
|---|---|---|
| 0x0010 | | "TAIS": initialised marker |
| 0x0020, 8 bytes | FF800E | 0x21-0x23 are the version bytes above |
| 0x0040, 2 x 128 | FF8016 | alignment data, two copies ending 96 69; written from ROM defaults when blank (0xE960) |
| 0x0580, 0x180 | FF8920 | settings |
| 0x0780, 0x0880, 0x0980 (each twice, 128 bytes, sum in the last byte) | FF8EE0, FF8FE8, FF90F0 (0x108 apart) | band A, band B and broadcast-receiver state; + 0x12.. is the current VFO, frequency as BCD at + 0x1A |
| 0x1200, 0x1380, 0x1500 | | three tables of 12 band entries, 32 bytes each (146.520 / 446.000 in the first, 145.000 / 433.000 in the other two) |
| 0xD006 | FF8D26 | callsign |
| 0xFFFE | | power state: C9 on, C8 off. With C9 the firmware starts by itself after a reset |

**A blank EEPROM must really read back.** The first start writes the band tables and then builds
the band records from what it reads back from the EEPROM. An image made while the EEPROM model's
read path returned zeros has valid check sums but zeros in the VFO fields (0x793-0x7B9, 0x893-...)
and at 0x20 and 0x24-0x27, and the VFO screen then shows no frequency digits (F1 00 frequency
bytes 00 00 00 00) on every later start, because the marker says the EEPROM is initialised.
*Verified*: a core built with EEPROM reads forced to 0 reproduces such an image byte for byte
(apart from the callsign and the power byte), and the current core, started blank, gives 145.000 /
433.000. The cure for such an image is to delete it (or All Reset).

## Machine API

    from ft5dmain.machine import Machine, IPS
    m = Machine(image=None, trace=False, nvram=path_or_bytes)
    m.step(n=2000)             # up to n instructions; m.insns, m.now = m.insns / IPS
    m.run(seconds)             # saves the EEPROM file if it changed
    m.sci[6].on_tx = f(byte)   # called when the byte's stop bit has gone out
    m.sci[6].feed(data)        # received bytes, delivered one byte time apart
    m.power_key(down); m.set_pin(port, bit, level); m.pins[port]; m.on_port(port, cb(old, new))
    m.analog[ch]; m.set_battery(volts); m.irq_pin(n, level); m.nvram
    m.reset()                  # power-on reset: RAM and registers cleared, EEPROM, pins and clock kept
    m.held = True              # no supply: step() only lets time pass

`Machine.reset()` can be called any number of times (the core library keeps one CPU per process,
so a second `Machine` cannot be made instead). `Board.reset()` forgets what the external chips held.

## Core changes

Three faults in the copied core showed up with this firmware and are fixed in `h8sx/`:

* `@aa:16` was zero-extended; the CPU sign-extends it (`gen_core.py`, seventh pass).
* SBR was 0 after reset, so `@aa:8` hit the vector table; it is now FFFFFF00 (`h8sx.py`).
* RTE and TRAPA always used the mode 2 frame; they now follow INTCR (`INT_MODE2` in `shim.h`).

The FTDX10 built-ins (SPI memory on port E, analog mux) are replaced by the FT5DR's: both I2C
buses on port H and a plain 8-channel A/D converter.

## Limits

* Time is instruction-count based. Only compare match A of the TPU channels is modelled.
* SCI1 is a clocked slave on the real chip; here its bytes go out at an assumed rate.
* The DMAC does single transfers per request with fixed or incrementing addresses only.
* USB, TMR, the D/A converter and the watchdog reset are register storage only (the firmware
  enables no TMR2/3 interrupt and never reads their counters; system/rfmodel.py turns the TMR2/3 and
  D/A register writes into sound).
* The audio ADC model acknowledges and logs; it produces no audio.

## Open questions / what blocks further progress

1. What P2.0 and P3.6 really are (jack switch and external DC are inferences), and what AN1 measures.
2. What is on SCI1 and SCI2. SCI1 needs a peer that supplies the clock and answers.
3. Most of the F1 00 field layout beyond what sub/README.md lists, and most other screens.
4. The meaning of E2, E5, EA and the FF/FE bulk transfer.
5. The DAC channel assignments other than the LCD lamp, the bits of the two 12-bit expanders, the
   rest of the 16-bit one, and the PLL chip type.
6. The polarity of PE3 / PE2 is taken from behaviour (low lets the receiver run), not from a data sheet.
7. The blue LED line and the key lamps were not seen switching.
8. Which way round each encoder's phases are on the real knob.
9. The chip part numbers above are inferences from register use; none is confirmed.
10. USB: what the firmware offers the PC, and whether cloning goes through it.
