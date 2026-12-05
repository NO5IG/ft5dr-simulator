# FT5DR firmware flasher

Writes a firmware image to a Yaesu FT5DR over USB from Linux, macOS or a browser, doing what
Yaesu's Windows updater does: talking to the boot program built into each of the radio's two
microcontrollers, which the program switch behind the DATA jack cover selects.

> **Hardware status: MAIN has been written twice on one real radio; SUB never.** On 2026-12-03
> the command-line flasher probed and then wrote MAIN on a USA FT5DR through `usb-bridge.py` on
> Linux; the radio's own sum check passed both times and the radio runs the image
> ([hardware log](../docs/flasher/hardware-log.md)). Not yet tried on any radio: the SUB half,
> the browser page, the Node `usb` transport, macOS, and recovery after a failed write. For those,
> the only evidence is a static reading of Yaesu's updater
> ([protocol-main.md](../docs/flasher/protocol-main.md),
> [protocol-sub.md](../docs/flasher/protocol-sub.md)) and tests against a *model* of the boot
> programs written from the same reading. Unofficial; not made or endorsed by Yaesu.

## What can go wrong, and what is left if it does

* Writing **erases the chosen CPU's firmware first**. If the write then fails (cable, power, a
  protocol detail that differs on real hardware), that CPU has no firmware: with MAIN gone the
  radio is dead; with SUB gone it has no display.
* The boot program is in the chip's ROM and is entered with the program switch; nothing this
  tool or Yaesu's sends can erase it (Renesas' description of the boot mode; not tested here).
  So after a failed write, a later complete write, with this tool or with Yaesu's updater on
  Windows, should bring the radio back. Keep Yaesu's updater and a Windows machine within reach
  the first time.
* Everything before the erase is harmless: the `probe` command, a wrong switch position, a wrong
  or damaged image file are all caught before anything is erased (tested in the simulator).
* Yaesu's manual says the radio performs an All Reset after an update. **Back up memories to a
  microSD card first.**
* Flashing modified firmware (such as the [CW mod](../mods/cw/README.md)) has its own risks:
  see that README.

## Images

A plain binary: 1,048,576 bytes for MAIN, 4,194,304 for SUB. Yaesu's `.exe` is not accepted;
[ft5dr-firmware/README.md](../ft5dr-firmware/README.md) shows how to get the image out of it.
The flasher refuses a file of the wrong size or without a plausible reset vector.

## Putting the radio in update mode (from Yaesu's update manual)

1. Switch the radio off. Remove the battery pack and any external power.
2. Lift the microSD / DATA jack cover. With a pin, move the three-position program switch
   behind the DATA jack: **up for MAIN, down for SUB**.
3. Connect the DATA jack to the computer with the USB cable, then connect external power.
   It must be a plain USB A to mini-B data cable. A USB-serial programming cable (one that shows
   up as a serial port on its own) does not work: the boot device never appears.

The computer now sees a USB device `045b:0025` (Renesas "USB Direct" boot device); both CPUs
use the same identifiers. On Linux either run `usb-bridge.py` with `sudo` (the
[step-by-step instructions](../README.md#putting-the-cw-firmware-on-a-radio) do) or give a
normal user access to the device, for example:

    # /etc/udev/rules.d/70-ft5dr-boot.rules
    SUBSYSTEM=="usb", ATTR{idVendor}=="045b", ATTR{idProduct}=="0025", MODE="0660", TAG+="uaccess"

Afterwards: remove power and USB, switch back to the middle position, power on. If the radio
does not reset itself, hold F MENU, A/B and BAND while switching on and confirm ALL RESET; then
enter the call sign and press PTT.

## In the browser

Chrome, Edge or another Chromium browser (WebUSB; not Safari or Firefox). The page must come
from `https://` or `http://localhost`:

    cd flasher && python3 -m http.server 8020        # then open http://localhost:8020/

Choose the CPU and the image, put the radio in update mode, **Connect and check** (asks the boot
program to identify itself; erases nothing), then type `erase` and **Erase and write**. On
Windows, WebUSB needs the generic WinUSB driver on the device rather than the Renesas driver
that Yaesu's updater installs.

## From the command line

Node 20 or later. For USB access, either the `usb` package (`npm install usb` in this
directory; untried) or the bridge that was used for the first hardware write: it needs Python
with pyusb, both of which the dev shell has.

    python3 usb-bridge.py                            # in one terminal: opens 045b:0025 only
    node ft5d-flash.mjs probe --main --sim 127.0.0.1:8025

    node ft5d-flash.mjs probe --main                 # identify the boot program; writes nothing
    node ft5d-flash.mjs write --main IMAGE.bin       # erase and write MAIN
    node ft5d-flash.mjs write --sub  IMAGE.bin       # erase and write SUB
        --yes        do not ask before erasing
        --verbose    show every exchange
        --extended   (probe --main) further inquiries Yaesu's updater never sends
        --force      write an image that fails the plausibility check (the size must still match)
        --sim HOST:PORT   the simulator's boot program instead of USB

If you try this on a radio, the most useful thing to send back is the output of
`probe --main --verbose` and `probe --sub --verbose`, and of `lsusb -v -d 045b:0025` in each
switch position: the real device code, device type and endpoint layout are not known yet
(placeholders in the simulator).

## What the flasher does

MAIN (H8SX/1658R, [h8boot.js](h8boot.js)): start `55`, device inquiry and selection, clock
mode selection, programming-unit inquiry, bit-rate selection with the 16 MHz input clock, then
`40`, at which the boot program erases the whole flash; pages of the size the chip reports (1024 bytes on the real radio) in ascending order,
blank pages skipped; end marker; sum check against the image. The same commands in the same
order as Yaesu's updater. Unlike it, response checksums are verified, the image is checked
before anything is sent, and the erase is given 60 s instead of 10.

SUB (RX64M class, [rxboot.js](rxboot.js)): start `55`, device type inquiry, little-endian
selection, frequency setting with the values the chip reports, synchronisation, then `50 00`
(erase; up to 120 s), one write command for `FFC00000`-`FFFFFFFF` followed by 4096 packets of
1024 bytes, and the sum check. Only the 4 MiB code flash is written: no ID code, option-setting
memory or data flash command is ever sent. What `50 00` erases on a real chip is inferred.

Both: no retry after an error other than a reported checksum error on a MAIN page; any failure
stops with a message saying whether the flash had already been erased.

## Tests

    nix develop -c python3 flasher/t_flash.py        # about 12 minutes

A simulated radio is switched to MAIN and to SUB update mode
(`cosim.Radio.program_switch`, boot programs modelled in [system/bootrom.py](../system/bootrom.py))
and the command-line flasher is run against it: probe changes nothing; wrong images and a wrong
switch position are refused before the erase; a connection lost mid-write leaves a radio that
does not start, and a repeated write revives it; the CW image and Yaesu's images are written
and then run; the browser page's USB code (`transport-usb.js`) is exercised through a fake
WebUSB device with 64-byte packets. The page itself has not been opened against any device.

One thing the simulator showed that may matter on a bench: with SUB's firmware missing, MAIN
still runs, and PTT still transmits, with nothing on the display.
