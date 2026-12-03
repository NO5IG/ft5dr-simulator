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
