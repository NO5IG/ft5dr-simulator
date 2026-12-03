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
    nvram.bin             the settings EEPROM (128 KiB), loaded and saved by run_main.py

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

Renesas H8SX/1668R group, most likely R5F61668R (1 MB flash, 56 KB RAM, 144 pins). The firmware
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
| P1.6 | written every main-loop pass | |
| TMR2/3 (TMO3) | beep and tone output, period table 0x3BD2 | 0x3A978 |
| TMR0 (TMO0) | 2 MHz square wave (*inferred*: a clock for another chip) | 0x39CFC |
| DA0, DA1 | DTMF and single tones | 0x299E |

`Board` decodes the DAC, latch and PLL words and answers the RTC.

## Inputs

| pin | what | evidence |
|---|---|---|
| P1.3 / IRQ3 low + PF6 high | POWER key | 0x24CE, 0x258A, 0x3314 |
| PD0-PD6, pulled up, low = pressed | seven keys, codes 0x12, 0x1A, 0x0E, 0x0A, 0x0D, 0x11, 0x0C | 0x109C6 |
| PF7 | PTT (key codes 0x17 press, 0x18 release) | 0x1068E |
| PF4, PF5, P2.0, P3.6 | other switches, each debounced separately | 0x10786, 0x10A0A, 0x3B4E8, 0x4125E |
| IRQ7 + PF3, IRQ10 + PF1 | two rotary encoders (DIAL and the other knob) | 0x2A18, 0x2AAE |
| PE3, PE2 (when inputs) | one status line per band | 0x31A28, 0x338E0 |

A/D converter, single conversions, 8 bits used (0x33E4):

| channel | use |
|---|---|
| AN0 | supply voltage, 0.105 V per count; checked at boot (0x35AE) and every 6 ticks |
| AN1 | unknown, every 8 ticks (FFA99C) |
| AN2, AN4 | one band's two levels (FFA998, FFA99A) |
| AN3, AN5 | the other band's (FFA999, FFA99B). *Inferred*: S-meter and squelch noise |

## Machine API

    from ft5dmain.machine import Machine, IPS
    m = Machine(image=None, trace=False, nvram=path_or_bytes)
    m.step(n=2000)             # up to n instructions; m.insns, m.now = m.insns / IPS
    m.run(seconds)             # saves the EEPROM file if it changed
    m.sci[6].on_tx = f(byte)   # called when the byte's stop bit has gone out
    m.sci[6].feed(data)        # received bytes, delivered one byte time apart
    m.power_key(down); m.set_pin(port, bit, level); m.pins[port]; m.on_port(port, cb(old, new))
    m.analog[ch]; m.set_battery(volts); m.irq_pin(n, level); m.nvram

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
* USB, TMR, the D/A converter and the watchdog reset are register storage only.
* The audio ADC model acknowledges and logs; it produces no audio.

## Open questions / what blocks further progress

1. Which legend each PORTD key has, and what PF4, PF5, P2.0 and P3.6 are. Needs the SUB side
   or a photo of the board.
2. What is on SCI1 and SCI2. SCI1 needs a peer that supplies the clock and answers.
3. The field layout of the F1 00 operating screen and most other screens.
4. The meaning of E2, E5, EA and the FF/FE bulk transfer.
5. Which of AN2-AN5 is S-meter and which is squelch, and what AN1 measures.
6. The DAC channel assignments, latch bit meanings and the PLL chip type.
7. The chip part numbers above are inferences from register use; none is confirmed.
8. Which direction of each encoder is "up".
9. USB: what the firmware offers the PC, and whether cloning goes through it.
