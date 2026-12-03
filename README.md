# FT5DR simulator

A Yaesu FT5DR handheld that runs in software: the radio's real, unmodified firmware on two
emulated processors, with a front panel in your browser.
It is the sibling of the FTDX10 simulator and is built the same way.

![First boot: the firmware's own call sign prompt](docs/cosim-first-boot.png)

## Quick start

    nix run .            # then open http://127.0.0.1:8011/

or, to work in the tree:

    nix develop -c make
    nix develop -c python3 system/web/server.py
    nix develop -c python3 system/cosim.py 10 --screenshot lcd.png     # scripted: boot, run 10 s, save the LCD

A new radio asks for a call sign: press **F MENU**, tap letters on the touch keyboard, press **PTT** to save.
The settings EEPROM is kept in `state/nvram.bin` (delete it for a factory-fresh radio).
`server.py --fake` runs the page against a stand-in with no firmware.

## How the radio is put together

| unit | chip (identified from the firmware) | emulated by | firmware |
|---|---|---|---|
| MAIN | Renesas H8SX/1668R | core derived from GDB's simulator, `main/` | `FT5D_MAIN_v1.21` |
| SUB | Renesas RX64M class | core derived from GDB's simulator, `sub/` | `FT5D_SUB_v1.10` |

    keys, knobs, PTT, PLLs, DACs, EEPROM, RTC ── MAIN ══ 500 kbaud, framed ══ SUB ── LCD 320x240, touch, microSD, GPS, Bluetooth
                                                  │
                                                  └─ DATA jack serial, DSP link (no firmware available)

* **MAIN** owns the radio: keys, encoders, synthesizers, squelch, memories, and every decision about
  what is on the screen. It sends whole-screen description frames to SUB and does the touch hit-testing.
* **SUB** is a display server: it draws what MAIN describes into a frame buffer and copies it to an
  ILI9342C-class LCD controller, scans the resistive touch panel, and handles the SD card, GPS and Bluetooth.
* The two run against one virtual clock (`system/cosim.py`, class `Radio`), counted in executed
  instructions, so a run is repeatable.

There is no schematic or service manual for this radio: every pin and chip assignment was read out of
the firmware. `main/README.md` and `sub/README.md` give the evidence and say which parts are inferred.

## What is real and what is a stand-in

Real, running Yaesu's code: the LCD and every screen, touch, keys, the settings memory, the link between
the processors.

Stand-ins (not processors, or no firmware available): the RF and audio hardware, the C4FM DSP, the GPS
receiver, the Bluetooth module, the battery.

## Layout

    ft5dr-firmware/   the two firmware images and how they were extracted from Yaesu's updater
    main/             MAIN CPU: H8SX core, on-chip peripherals, the board's buses
    sub/              SUB CPU: RX core, on-chip peripherals, LCD, touch, SD
    system/cosim.py   both processors linked; the object the web page drives
    system/web/       the web front panel (server.py, index.html)
    docs/             manuals, the front-panel digest, notes
