# What a real FT5DR answered

Exchanges with real hardware, verbatim. Everything else in this directory was read from Yaesu's
updater or Renesas documents; this file is what the radio itself said.

## 2026-12-03: MAIN, USB descriptors and the read-only probe

FT5DR (USA), MAIN firmware 1.21 as shipped by Yaesu's updater. Battery out, program switch up
(MAIN), USB A to mini-B cable in the DATA jack, external DC applied. Host: Linux.

**The cable matters.** With a USB-serial programming cable (it enumerates as a Prolific bridge,
`067b:23a3`, whether or not a radio is attached) nothing appears. With a plain USB cable the
boot device enumerates within a second of DC being applied.

USB descriptors (`lsusb -v`): `045b:0025`, full speed, bcdDevice 1.00, no strings, one
configuration, self powered, one interface (class 0, subclass 0, protocol 0) with two bulk
endpoints: **OUT 0x01, 64 bytes; IN 0x82, 64 bytes**. As in Renesas' table.

`ft5d-flash.mjs probe --main --verbose` through `usb-bridge.py` (bytes as seen on the endpoints;
the IN lines are separate bulk packets):

    OUT 55
    IN  e6
    OUT 20
    IN  30 0f 01 0d 34 43 30 31 52 35 46 36 31 36 35 38 52
    IN  b2
    OUT 10 04 34 43 30 31 14
    IN  06
    OUT 21
    IN  31 03 02 00 01
    IN  c9
    OUT 11 01 01 ed
    IN  06
    OUT 27
    IN  37 02 04 00
    IN  c3

What that settles:

| question | answer |
|---|---|
| device code | `4C01` (ASCII) |
| product name | **`R5F61658R`**: the chip names itself an H8SX/1658R, not a 1668R as inferred from the register map (the two groups are close relatives) |
| clock modes offered | reply `31 03 02 00 01`: a count (2) and modes 0 and 1; mode 1 (what Yaesu selects) is accepted |
| programming unit | **1024 bytes** (`04 00`), not 128. A programming command is therefore 1030 bytes, and the 1 MiB image is 1024 units |
| response checksums | all three sized responses sum to zero: verifying them is safe |
| packetisation | a sized response arrives as its body in one IN packet and the SUM byte in another |

Nothing beyond the programming-unit inquiry was sent: no bit-rate selection, no `40`. The radio
was not erased.

## 2026-12-03: MAIN, first write (the CW image)

Same radio and set-up, after a power cycle of the boot program. Image:
`mods/cw/build/FT5D_MAIN_v1.21_cw.bin`, SHA-256 `0bb26c7aa9f6e06c…`.
`ft5d-flash.mjs write --main … --verbose` through `usb-bridge.py`:

    start: 55  ->  e6
    supported device inquiry: 20  ->  30 0f 01 0d 34 43 30 31 52 35 46 36 31 36 35 38 52 b2
    device selection: 10 04 34 43 30 31 14  ->  06
    clock mode inquiry: 21  ->  31 03 02 00 01 c9
    clock mode selection: 11 01 01 ed  ->  06
    programming unit inquiry: 27  ->  37 02 04 00 c3
    new bit rate selection: 3f 07 04 80 06 40 02 01 01 ec  ->  06
    bit rate confirmation: 06  ->  06
    transition to programming state (erase): 40  ->  06
    user MAT programming selection: 43  ->  06
    (506 programming commands of 1030 bytes, each answered 06)
    end of programming: 50 ff ff ff ff b4  ->  06
    sum check: 4b  ->  5b 04 0a a3 c0 14 20

The boot program's sum over the flash, `0x0AA3C014`, equals the byte sum of the image: every
step of the write path worked on hardware as read from Yaesu's updater, including the erase,
1024-byte pages with blank pages skipped, and the sum check.

Afterwards (switch back to the centre, power on), as reported by the radio's owner: the radio
starts; **it did not perform an All Reset** and kept its settings; it behaves normally with CW
off; the CW modes work. No measurements were taken.

Tried on the radio by its owner, all reported working: STRAIGHT mode keyed with PTT; IAMBIC
mode with MONI (dit) and SQL (dah); BACK held + DIAL changing the paddle speed; the sidetone
is audible from the speaker while keying. Not yet done: listening on a second receiver, any
measurement, any external key or paddle.

## 2026-12-03: MAIN, second write (CW image with the emission switch)

Same radio, a fresh entry into update mode. Image `mods/cw/build/FT5D_MAIN_v1.21_cw.bin`,
SHA-256 `16c15e6dd49507be…` (both emissions, BACK + A/B). The exchange was identical to the
first write up to the data; 506 programming commands, then

    sum check: 4b  ->  5b 04 0a a2 81 5c 18

`0x0AA2815C`, the byte sum of the image. Second complete write of MAIN with this flasher.

Afterwards, as reported by the owner: both emissions work on the air, heard on an FM receiver
(Icom IC-2730): keyed carrier opens the squelch with no audio, keyed tone is heard as Morse.
One fault: holding BACK and releasing it changes the CW mode but gives no beep.

## 2026-12-05: summary so far, and the tone-only build

The owner's summary of the CW mod on this radio: it works well keyed from the side buttons
(PTT as the straight key, MONI and SQL as paddles). **No external key or paddle has been
connected**: the microphone-jack and DATA-jack key inputs are untested. No instrument has been
on the radio's output.

The keyed-carrier emission and the BACK + A/B switch were then removed from the mod, leaving
the keyed tone on FM. That build (`mods/cw/prebuilt/FT5D_MAIN_v1.21_cw.bin`, SHA-256
`d9a1d6bad09265c7…`) passes the simulator's tests and **has not been written to the radio
yet**; the two writes above were of the earlier builds.
