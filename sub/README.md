# FT5DR SUB CPU simulator

Runs the unmodified `FT5D_SUB_v1.10.bin` on an emulated Renesas RX CPU with models of the on-chip
peripherals the firmware uses and of the LCD controller, touch panel and SD card behind them.

    rx/                  CPU core (GDB sim/rx) as librx.so + ctypes binding; see "CPU core" below
    ft5dsub/machine.py   `Machine`: CPU, clocks, ICU, timers, SCI, S12AD, DMAC, EXDMAC, ports
    ft5dsub/lcd.py       ILI9342C-class LCD controller on the external bus
    ft5dsub/sdhi.py      SD host interface and an SDHC card
    ft5dsub/link.py      MAIN<->SUB framing, frame decoder, `MainStub` (stand-in for MAIN)
    run_sub.py           boot standalone

    cd /home/grahamc/ft5dr
    nix develop -c python3 sub/run_sub.py 2 --screenshot out.png      # stub MAIN, VFO screen
    nix develop -c python3 sub/run_sub.py 2 -t --no-main              # trace first touch of each I/O register
    nix develop -c python3 sub/run_sub.py 4 --sd card.img --gps --touch 100,60

Everything below was read out of the firmware or measured in the simulator. There is no schematic.
Statements marked *inferred* are deductions that nothing in the firmware proves.
Addresses like `fff8e23c` are firmware code addresses (disassembly: `work/dis/sub.s`).

## What works

* The firmware boots without stalling and reaches its idle state in about 0.21 s of virtual time
  (LCD sleep-out sent; a 20 s run stays there with no stop):
  clocks, ports, timers, three UARTs, both A/D units, SDHI, DMAC3, EXDMAC0, external bus, LCD
  controller initialisation.
* The LCD is modelled end to end. With display messages on the MAIN link the firmware draws its
  real dual-band VFO screen (frequencies, S-meters, VOL bars, mode labels, DG-ID numbers, status
  icons); `--screenshot` saves it.
* Touch: `Machine.touch(x, y)` / `release()` drive the firmware's own resistive-panel scan; it
  sends touch-down and touch-up frames to MAIN with the right coordinates (a few pixels off near
  the edges of the firmware's piecewise calibration).
* SD card: the firmware's SD driver detects an inserted card, initialises it, mounts a FAT32
  image through DMAC3 and writes to it (it creates a 2048-byte file `LMREPAIR`).
* GPS: with the GPS flag set in a display message the firmware powers the receiver (P15), sends
  `$PMTK313,1*2E`, parses NMEA and forwards `$GPRMC` to MAIN.
* Speed: 24 to 29 M instructions per real second on an otherwise idle development machine
  (8 M when it was loaded); `IPS` (instructions
  per virtual second) is set to 24 M, so the simulation runs at about real time. `IPS` is an
  assumption (48 MHz ICLK, unoptimised code full of memory operands), not a measurement of the
  real chip.

What does not exist: MAIN. The picture comes from a stand-in that sends one message type whose
payload is only partly understood (see "display messages").

## The chip

RX64M class, most likely an R5F564ML (4 MiB flash, 512 KiB RAM). Evidence:

| observation | where |
|---|---|
| code flash is 4 MiB at FFC00000 | image size, reset vector FFFFFFFC = FFC00000 |
| stacks at 0006B028 / 0006C028, data up to 0006Axxx: more than 256 KiB of RAM at 0 | `fff00000` reset code (`mvtc #0x6b028, usp`) |
| SDHI at 0008AC00 (SDSTS1 0008AC38, SOFTRST 0008ADC0), buffer interrupt on vector 44 | `fff8a5a9`, `fff8a602`, `fff8a1c2` (DMRSR3 = 44) |
| EXDMAC at 00082800, EDMAST 00082A00, interrupt on vector 126 | `fff472a8` |
| group interrupts GENBL0 00087670 / GENBL1 00087674, software-configurable tables SLIBXR 00087780.. / SLIAR 000879D0.., write-protect SLIPRCR 00087A00 | `fff304b6`, `fff8a17a`, `fff363b7`, `fff6c528`, `fff8e94c` |
| MTU3 at 000C1200.. (MTU6 at 000C1A00), TPU at 00088100, CMT2/3 at 00088010 | `fff6c4fb`, `fff36383`, `fff91202` |
| the vector table has handlers or stubs for 97 (PDC), 100-105 and 114/115 (SCIFA8-11), 32/33 (USBHS FIFO) and none for 40/41 | table at `fff2d89c` |

4 MiB of flash rules out RX65N/RX651. RX64M against RX71M is *inferred* from vectors 40/41 being
empty (RX71M has RSPI1 there); the firmware runs at 48 MHz and never touches a register that
only one of them has. No GLCDC, USB, Ethernet, RSPI, QSPI, RIIC or RTC registers are used.

Clocks (`fff8e1af`..`fff8e294`): sub-clock off, main oscillator on (MOSCWTCR 53h), PLLCR = 1F00h
(main clock x16), SCKCR = 42C22222h (ICLK, PCLKA-D and BCLK = PLL/4, FCLK = PLL/16), SCKCR2 = 0031h
(UCLK = PLL/4), SCKCR3 = PLL. With CMT3 programmed for 100 Hz as PCLKB/8/60000 (`fff91202`) and
SCI BRR values that land on 500 000, 9600 and 115 200 baud, PCLKB is 48 MHz, so the crystal is
12 MHz and the PLL 192 MHz.

## Structure of the firmware

There is no RTOS. `main` (`fff8dfde`) initialises and then loops on `fff9708d`, which only
services the SD card and file work. Everything else runs in interrupt handlers:

| vector | source | rate | handler | what it does |
|---|---|---|---|---|
| 135 | TPU0 TGI0A | 183 Hz (free-running /4) | `fff36406` | touch scan, serial parsers (MAIN `fff31737`, GPS `fff34cbe`), Bluetooth |
| 136 | TPU3 TGI3A | 400 Hz, re-armed after each run | `fff8dfa7` | message queue `fff3133f`, screen state machine `fff341bb` (drawing) |
| 128 | TPU4 TGI4A | 1 kHz | `fff89fa9` | millisecond counter 00069C54 |
| 129 | CMT3 | 100 Hz | `fff91233` | software timers |
| 210 | MTU6 TGIA6 | 16 kHz | `fff6c606` | audio sample clock (playback), also triggers the A/D |
| 134 | S12ADI0 | 16 kHz | `fff6cda3` | records 16-bit samples from AN000 (voice recorder) |
| 58/59, 62/63, 80/81, 110 | SCI0, SCI2, SCI3, GROUPBL0 | | `fff30927`.. | UART receive/transmit/TEI/errors |
| 44, 111, 123 | SDHI, GROUPBL1, DMAC3 | | `fff8a032`, `fff8a024`, `fff8a186` | SD card |
| 126 | EXDMAC0 | | `fff472f6` | end of a frame-buffer transfer |

TPU2 is used as a polled delay timer (`fff3351f`).

## LCD

* **Controller**: on the external bus, CS2 area (06000000), 16-bit bus (CS2CR = 0001h, `fff8e8ef`).
  Commands and parameters are byte writes, pixels are 16-bit writes (`fff334bc`, `fff334d9`,
  `fff334e7`). **P82** is the D/C line (low while a command byte is written), **P73** is reset
  (`fff3349c`: high, 10 ms, low, 1 ms, high).
* **Type**: the initialisation sequence is `01`, `C8 FF 93 42`, `20`, `36 08`, `3A 55`, `C0 09 09`,
  `C1 02`, `21`, `C5 E0`, `B1 00 1C`, `B4 02`, `2A 0000 013F`, `2B 0000 00EF`, `E0`+15, `E1`+15, `11`.
  `C8 FF 93 42` is the ILI9342C extended-command unlock, and 320x240 is that controller's native
  size, so it is an ILI9342C or a clone (*inferred* from that one command).
* **Frame buffer**: the firmware does not draw to the controller. It draws RGB565 into external
  RAM in the CS1 area: pixel (x, y) is the word at 07000000 + 2(320y + x) (`fff45708`,
  `fff45726`). More 320x240 surfaces follow at 07025800, 0704B000, 07096000 and 070BB800, and
  070E1000 is a download buffer (see FF messages). At least 1 MiB of RAM; its size is unknown.
* **Update**: `fff473c8` sets the window (`2A`, `2B`, `2C` via `fff33419`) and starts EXDMAC0 in
  block mode, 16-bit, source incrementing from the frame buffer, destination fixed at 06000000,
  software request (EDMTMD = 8100h, EDMAMD = 8000h, EDMREQ = 11h). It polls EDMSTS.DTIF
  (`fff47331`). A full frame is 76 800 words. The screen is only transferred when something
  changed; widgets are compared with the previous message.
* **On/off**: message F0/01 sends `29` (display on), F0/00 sends `28`.
* **Colours**: MADCTL has BGR set and inversion is on, yet the frame buffer holds ordinary RGB565
  (white text, red "TX", black background). `lcd.py` therefore shows plain RGB565 in that state;
  that the panel is a normally-black BGR type is *inferred*.
* Backlight: not identified. Candidates are P17 (follows bit 2 of byte 1 of every display
  message, `fff320ed`) or something on MAIN.

The EXDMAC transfer time is modelled as 125 ns per pixel (assumed; the CS wait settings are
CS2WCR1 = 05050505h, CS2WCR2 = 12320133h).

## Touch panel

4-wire resistive, read with A/D unit 1 (S12AD1): **AN118 (P00)** and **AN119 (P01)**, driven by
**P54, P55, P56 and P83**. The state machine at `fff366ce` runs on every TPU0 tick (183 Hz), one
A/D scan per tick, started by software:

| state (00008BF7) | drive | reads | meaning |
|---|---|---|---|
| 1 | P56=1 P83=0 P54=1 P55=0 | AN118 | pressed if >= 2800 |
| 2 | P56=0 P83=1 P54=1 P55=0 | AN118 | X: `v<130 -> 0`, `v<1000 -> v-130`, `v>3000 -> v+256`, `>=3840 -> 4095`; x = v*320/4095 |
| 3 | P56=0 P83=0 P54=0 P55=1 | AN119 | Y: same with 120, 276, 3820; y = v*240/4095 |

Four samples are averaged and mirrored (320-x, 240-y). A frame goes to MAIN on touch-down and on
release only (`fff3693c` -> `fff31506`): type E0, payload `flag xh xl yh yl`, flag 1 = down.
SUB does not interpret touches itself.

## Keys

The SUB firmware never reads a port input register (no access to PIDR 0008C040-5F in the code
or in any run). Keys, knobs and PTT must be read by MAIN (*inferred*); SUB's only user input is
the touch panel.

## Link to MAIN

**SCI0** (P20 TXD0, P21 RXD0), asynchronous 8N1, **500 000 baud** (SMR 0, BRR 5, SEMR.ABCS;
`fff3063b` picks the divisor from a table at FFC00100). Receive is interrupt driven into a ring
buffer; the parser is `fff3175e`, the sender `fff323a6`.

    MAIN -> SUB   T S Lh Ll Ch Cl  payload...  Dh Dl
    SUB -> MAIN   T S Lh Ll Ch Cl  01 0A 00 rT rS  payload...  Dh Dl   00 00 00 00 00 00

* T: type. MAIN sends F0..FF (the parser requires the high nibble F). S: sub-type.
* L: big-endian, 4 + payload length (9 + payload length from SUB). Must be below 8000h.
* C: 16-bit sum of the first four bytes. D: 16-bit sum of all bytes before it.
* rT rS: type and sub-type of the last MAIN message that asked for a reply.
* SUB appends six zero bytes after every frame.

**SUB sends nothing at power-up and does not wait for a handshake.** After initialising it is a
display server waiting for frames. It only transmits:

| type | when | payload |
|---|---|---|
| E0 | touch down / up | `flag xh xl yh yl` |
| E1 | a `$GPGGA`/`$GPRMC`-style sentence arrived from the GPS (4th character `G` or `M`) | the sentence |
| E2 | errors: FFF0 header checksum, FFF1 length, FFFE block checksum (only for type FF) | 2 bytes |
| E3 | acknowledge, when bit 6 of payload byte 1 was set | `00 00 00` |
| FE/00 | observed once after an SD card was mounted, 146 bytes | not decoded |
| FF | reply to FE/00 block requests | block number, count, 32-bit sum, data |

Messages from MAIN (dispatch `fff31abf`, screen selection `fff343fc`):

| type | sub-type | effect |
|---|---|---|
| F0 | 00 / 01 | display off (`28`) / on (`29`) |
| F0 | 02..0B | screens 18..27 |
| F0 | 0F | power-down: LCD reset low, P15, P22, P87 low |
| F1 | 00..15h | operating screens: 00 = dual-band VFO, then screens 1, 3..11, 65, 66, 13, 15, 17, 73, 74 |
| F2 | <= 2Ch, 80h | screen 28 (*inferred*: menus), screen 8 |
| F3 | D2, D3, D5, D6, D8, 01, C0, C1 | Bluetooth-related (`fff8f6f4`, `fff321a7`); not decoded |
| F6, FC | | `fff8dea9` / `fff930d1`; not decoded |
| FE | 00 | request block n of the download buffer; answered with FF |
| FF | FE / FF | 256-byte blocks into the buffer at 070E1000 with a 32-bit sum (`fff31be0`) |

Each screen has a handler in the table at `fff28e7c` (76 entries). Screen messages are queued in
four 300-byte slots (`fff322f8`) and copied to 00008E47 for the drawing code.

In every screen message, payload byte 1 carries control bits (`fff32005`..`fff320ff`):
bit 1 GPS on, bit 2 drives P17, bits 3 and 4 and byte 2 bits 0-1 are GPS options, bit 6 asks for
an E3 acknowledge.

### Display messages: F1/00, the VFO screen

Found by changing one payload byte at a time and comparing screenshots, not by reading the
drawing code. Offsets are into the payload (frame byte = offset + 6). The band B block repeats
the band A block 76 bytes later.

| offset A / B | field |
|---|---|
| 3 | 00: A is the large band. FF: B large, key-lock icon |
| 10, 11, 12 | status bar icons: SD card, power/timer, battery |
| 26 | A layout variant (smaller digits) |
| 74 / 150 | frequency, 4 bytes packed BCD in 10 Hz units (`14 45 20 00` = 144.520) |
| 78 | repeater shift icon |
| 80 / 156 | crossed-out marker left of the frequency |
| 88 | a text label (value 01 shows Japanese "0 area") |
| 89 / 165 | mode: 0 DN, 1 DW, 3 VW, 4 FM, 5 AM, 6 WFM, 7..10 digital with AMS bar |
| 90 / 166 | VOL bar |
| 93, 94 / 169 | S-meter bars |
| 99, 100 / 175 | DG-ID digits after TX and RX |

Bytes 180 to 289 showed no effect with the values tried (01, 31h, FF); the three boxes at the
bottom of the screen stay empty. `MainStub` sends F0/01 and then this message five times a second.

## Other serial ports

* **GPS: SCI2** (P12 RXD2, P13 TXD2), 9600 baud. MediaTek receiver (*inferred* from `$PMTK`
  commands). Power is **P15** (`fff34a25`). The parser at `fff34eab` takes `$...*hh` sentences
  and checks the XOR checksum.
* **Bluetooth: SCI3** (P23 TXD3, P25 RXD3), 115 200 baud. The firmware reads text lines
  (`fff914db`) and compares the first four characters with `HELL` and then `+VER`
  (`fff9e793`, `fff9e802`, strings at `fffa4bd0`), setting 00008A85 to 80h and C0h; it sends
  `AT+...` commands (`AT+AUTOLINK` and others near `fffa4bd9`). P22, P24 and P87 are driven only
  from this code (*inferred*: module power, wake and reset). Not exercised in the simulator:
  nothing was sent to it and the module has no model.
* SCI1, SCI4-7, SCI12 and SCIFA are unused.

## SD card

On-chip **SDHI** in 4-bit SD mode (Renesas SD driver), pins on P75-P77, P80, P81 and PC2-PC4
(PFS function 1Ah, `fff8a0bd`). Data is moved by **DMAC3** triggered by SBFAI (vector 44). Card
detect is the SDHI's own CD input: GROUPBL1 bit 3 (`fff89db4`) and SDSTS1 bit 5 polled from the
main loop (`fff8a5a9`). P77 is also set as an output at `fff8a056` (*inferred*: card power).
Flag 00012600 is 1 while a card is mounted.

No SPI flash or EEPROM is accessed by this firmware; settings are presumably held by MAIN.

## Audio

MTU6 (16 kHz) clocks A/D unit 0 (AN000-AN002 on P40-P42) and the handlers at `fff6c606` /
`fff6cda3` play and record 16-bit samples through buffers at 000207AC; P03 is set up as DA0.
*Inferred*: the voice recorder and Bluetooth audio. The A/D inputs read mid-scale in the model
and nothing listens to the D/A.

## Ports (outputs the firmware drives)

| pin | use | evidence |
|---|---|---|
| P15 | GPS power | `fff34a25` |
| P17 | follows bit 2 of display-message byte 1; unknown | `fff320f7` |
| P22, P24, P87 | Bluetooth module control (*inferred*) | `fff90a7a`, `fff924e2`, `fff92a83` |
| P50-P53 | set high at start-up; unknown | `fff8e411` |
| P54, P55, P56, P83 | touch panel drive | `fff36676` |
| P73 | LCD reset | `fff3349c` |
| P77 | SD card power (*inferred*) | `fff8a056` |
| P82 | LCD D/C | `fff334c0` |

`Machine.on_port(port, latch, direction)` is called on every PODR/PDR write; inputs read
`Machine.pin_in[port]` (default FFh), which the firmware never looks at.

## Machine API

    from ft5dsub.machine import Machine, IPS       # IPS = 24_000_000
    m = Machine()                                   # Machine(firmware=path, trace=True)
    m.step(n)        # up to n instructions (fewer if a peripheral event is due); m.insns, m.now
    m.run(seconds)
    m.sci[0].on_tx = fn(byte)     # MAIN link; m.sci[2] GPS, m.sci[3] Bluetooth
    m.sci[0].rx(data)             # inject bytes, delivered at the programmed baud rate
    m.touch(x, y); m.release()
    m.sdhi.insert(SDCard(bytearray(image))); m.sdhi.eject()
    m.lcd.rgb(); m.lcd.save("out.png", scale=2); m.lcd.display_on
    m.after(seconds, fn, *args)   # event on the SUB's virtual clock
    m.adc_source = fn(unit, channel) -> 12-bit sample

Transmit callbacks fire when the byte has finished shifting, and receive is paced at the baud
rate. One `Machine` per process: the CPU core keeps global state. `m.reset()` is a power-on reset of that
one machine (registers, internal RAM, LCD module and card interface as new; an inserted card, the
hooks and the clock are kept) and `m.held = True` stops it while time passes.

## CPU core

`rx/` is the FTDX10 project's RX core (GDB 17.2 `sim/rx` plus its three fixes). Changes made here:

* `rxmem.c`: a second hooked address range (`rx.hook_ext`), used for the LCD controller at
  06000000; hook flags per I/O address now distinguish read and write, so status registers the
  firmware polls in tight loops (TPU TSR, ADCSR, SDSTS1) are read from memory that the model
  keeps current (`rx.poke`). That took the idle speed from 5 to over 24 M instructions/s.
* No unimplemented instruction stopped the core in any run. Wrong results would not be noticed
  unless they showed on screen; the firmware contains float instructions (`utof`, `ftou`, `fdiv`)
  whose paths were not checked.

## Open questions / what blocks further progress

* **MAIN is missing.** Every screen is drawn from MAIN's messages. Only F0/00, F0/01 and part of
  F1/00 are understood; the other 70-odd screens, the soft-key labels, menus and APRS screens
  need either the real MAIN firmware on the link or the drawing code read screen by screen. What
  MAIN sends first, how often, and whether it expects anything from SUB before sending are unknown
  from this side.
* The stand-in's message rate and content are invented. Bytes 180-289 of F1/00 are not understood.
* FE/00 from SUB after a card mount, and the F3, F6 and FC messages, are not decoded.
* Bluetooth module: no model; the handshake strings are known but the power sequence was not run.
* The LCD lamp is not driven from here: MAIN sets it on one of its DAC channels (main/README.md,
  "Indicators"). The functions of P17 and P50-P53 are unknown.
* RX64M versus RX71M, and the exact part number, cannot be settled from the firmware.
* Size and type of the external RAM on CS1.
* `IPS` and the EXDMAC transfer time are assumptions; real frame rate may differ.
* SD: only mount and one file write were exercised; no card removal, no SDHC edge cases, no
  recording or playback.
* The CPU core has no instruction-level tests; an undetected wrong result is possible.
