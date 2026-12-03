# The three devices outside the SUB CPU: microSD, GPS, Bluetooth

What the SUB firmware (`FT5D_SUB_v1.10`) expects of the SD card, the GPS receiver and the
Bluetooth module, and how `system/peripherals.py` stands in for them. Addresses like `fff34eab`
are SUB firmware code addresses (`work/dis/sub.s`); RAM addresses are five hex digits.
Everything was read from the disassembly or measured by running both firmwares in co-simulation
(`system/cosim.py`). Statements marked *inferred* or *guess* are not proven by the firmware.

"Payload byte n" means byte n of a MAIN -> SUB frame's payload (frame byte n + 6).

## Summary

| device | on | what the model does | measured with the real firmware |
|---|---|---|---|
| microSD | SDHI, 4-bit | `SdCardDir(path)`: FAT32 image of a host directory, sectors written by the radio copied back to the directory 1 s (virtual) after the last write, and on eject | card detected, SD icon; firmware creates its folders; Setup Menu -> SD CARD -> BACKUP -> Write to SD produces `FT5D/BACKUP/BACKUP.dat` on the host; MEMORY INFO; FORMAT; hot eject / insert |
| GPS | SCI2, 9600 baud, power P15 | `GpsReceiver`: MT33xx-style NMEA once a second, `$PMTK001` acks | whole `$PMTK` start-up sequence acknowledged; position, time, altitude, speed and satellites correct on the GPS information screen; status-bar icon steady with a fix, blinking without; GGA and RMC forwarded to MAIN (E1) |
| Bluetooth | SCI3, 115200 baud, power P22, reset P87 | `BluetoothModule`: the AT-command module variant | Bluetooth ON in the Setup Menu: handshake and initialisation complete, "ON / Not Connected"; SEARCH lists devices; CONNECT pairs, "Connected", Bluetooth icon |

All three run from events on SUB's virtual clock. Nothing needs to be called per step.

## microSD

### What the firmware does

* Hardware side (unchanged, see `sub/README.md`): on-chip SDHI in 4-bit mode, data through DMAC3,
  card detect from the SDHI's CD input. `sub/ft5dsub/sdhi.py` models the host and an SDHC card;
  the only change made for this work is a callback, `SDCard.on_write`, called after each block
  written.
* The card is driven entirely by SUB (the Renesas SD driver and a FAT library; drive letter `I:`,
  strings at `fffa4800`..`fffa4ab2`), from the main loop `fff9708d`.
* On detecting a card SUB mounts it, creates what is missing and reports to MAIN. On an empty
  FAT32 card it creates (measured; 208 block writes, done about 2 s after power-on):

      LMREPAIR                      2048 bytes
      FT5D/BACKUP/  FT5D/GPSLOG/  FT5D_MEMORY-CH/  PHOTO/  VOICE/
      QSOLOG/QSOMNG.dat, WAVMNG.dat (32 bytes each), QSOMSG.dat, QSOMSGDIR.dat, QSOMSGFAT.dat,
             QSOPCTDIR.dat, QSOPCTFAT.dat, QSOWAVDIR.dat, QSOWAVFAT.dat (empty)

  Files already on the card are left alone.
* The status-bar SD icon is drawn from MAIN's screen messages, after SUB has told MAIN that a card
  is mounted (FE frames, below). It appears about 2 s after insertion and disappears within 3 s of
  removal (measured, hot insertion and removal both work).
* MEMORY INFO on a 256 MiB image shows Capacity 252 MB, Free 252 MB, Used 0 MB.
* File timestamps written by the firmware are 2026-01-01 in the co-simulation: SUB has no clock of
  its own, so the time must come from MAIN (*inferred*; not traced).

### The link while a file is saved (MAIN orchestrates, SUB owns the file system)

MAIN -> SUB **FC/00**, SUB -> MAIN **FE/00** (FC handler `fff930d1`; one FE answers each FC,
and SUB also sends FE frames on its own for card events). Both payloads carry the same header of
big-endian 16-bit fields. The decoding below is from watching the frames of a backup, a format
and a card change, not from reading `fff930d1`, so the meanings are *inferred*:

    FC payload:           seq  len  0001 0003 0000  26 01 01 00 12 00  0000  op  arg1  arg2  ...
    FE payload:  rT rS 00      len  0001 0003 res   2A 01 01 00 1C 00  0000  op  arg1  arg2  ...

* `seq` counts FC frames; the reply has the type and sub-type of MAIN's last screen message in
  its place. `len` is the number of bytes after it: 0090h (144) for most frames, 0390h (912)
  for file data, 00B0h / 0110h for directory traffic. `res` is 0000, or FFFF when the request
  failed (seen for a folder that did not exist yet).
* In a 914-byte file-data frame the file name is at payload offset 88 (`BACKUP.dat`) and 768
  bytes of file contents start at offset 146.
* Operations seen:

  | op | direction | when | meaning (*inferred*) |
  |---|---|---|---|
  | 0005 | FC, FE | first frame of a save | create the file in the folder selected by `arg` (0001 0001 -> `FT5D\BACKUP`, which the FE repeats as text) and write the first 768 bytes |
  | 0006 | FC, FE | 168 times in a backup | append 768 bytes |
  | 0008 | FC, FE | last frame of a save | write the rest and close |
  | 0014 | FC, FE | before and after file work | select / check a folder: arg2 1 = `FT5D\BACKUP`, 3 = `FT5D_MEMORY-CH`, 4 = `QSOLOG`; the FE names it |
  | 000A | FC, FE | after 0014 | read the folder (178-byte answer) |
  | 0001 | FC, FE | after a format | write small files in `QSOLOG` (the 32-byte `*MNG.dat` files) |
  | 0050 | FC, FE | FORMAT | format the card; the FE comes 1.35 s later (format and the files re-created after it: 4982 block writes) |
  | 0064 | FC | answer to 00CD | acknowledged by FE 00C9 |
  | 00C8 | FE, unsolicited | card inserted and mounted | MAIN then walks the folders (0014, 000A) and shows the SD icon |
  | 00CD | FE, unsolicited | card removed | MAIN removes the SD icon |

* A backup (Setup Menu -> SD CARD -> 1 BACKUP -> 1 Write to SD, F MENU key, OK, OK): 170 data
  frames, 130 496 bytes, about 24 s of virtual time (7 to 8 frames a second; the pace is
  MAIN's), "Waiting" on the screen and then "COMPLETED". The file equals MAIN's settings EEPROM
  from offset 140h on except for 1041 bytes (compared with the EEPROM image at the end of the
  run; which bytes MAIN changes was not looked into).
* FORMAT (SD CARD -> 4 FORMAT, OK, OK) shows "COMPLETED" within 3 s; afterwards the card holds
  only the folders and `QSOLOG` files the firmware re-creates (not `LMREPAIR`, which is made at
  mount time). `fsck.fat` on the result reports "FATs differ but appear to be intact": the
  firmware's FAT code leaves the second FAT copy behind (not investigated further).
* Nothing on MAIN's side blocks SD operations in co-simulation.
* **Reset**: the firmware mounts a card only when the SDHI raises its card-insertion flag.
  `Machine.reset()` keeps the card in the slot but does not raise the flag, so
  `Peripherals.rebind()` raises it (`SdCardDir.rebind`); without that the card is not seen
  after a reset. A real SDHI sets the flag when it comes out of reset with a card present
  (*inferred*; the model's behaviour at construction, where it works, is the same).

### The model: `SdCardDir(path, size_mb=256, sync_delay=1.0, mirror_deletes=False)`

* `attach(sub)` builds a FAT32 image (`mkfs.fat -F 32`, then `mcopy -s` of the directory's
  contents, skipping dot-files and `__MACOSX`) in memory and inserts it. `eject()` removes the
  card and copies outstanding writes back first.
* After the radio writes a sector, a check is scheduled `sync_delay` virtual seconds later; when
  the card has been quiet for that long (and no transfer is in progress) the image is read back
  with `mcopy` and files that are new or changed are copied into the directory, with the FAT
  timestamps. Files are never deleted from the host directory unless `mirror_deletes=True`
  (then files that were on the card at the previous sync and are gone now are removed; this is
  what a FORMAT from the menu needs if the host directory is to follow it).
* The image is rebuilt from the directory on every `attach`, so files added on the host are seen
  after taking the card out and putting it back (verified: a file added while the card was out
  is on the card after re-insertion).
* 256 MiB is arbitrary. `mkfs.fat -F 32` needs at least about 33 MiB; the firmware's driver
  accepted both 64 MiB and 256 MiB images. FAT16 / SDSC cards were not tried.
* The temporary image files are made with `tempfile` (they exist only during build and sync).

## GPS

### What the firmware does

* **Port**: SCI2, 9600 baud 8N1. **Power**: P15 high (`fff34a25` on, `fff34a52` off). MAIN
  switches the receiver on with bit 1 of payload byte 1 of every screen message (`fff32090`);
  in co-simulation that is 0.3 s after the Power key has been held for 1.5 s.
* **Receive**: `fff34eab` collects `$...*hh\r`, checks the XOR checksum and classifies the
  sentence in `fff353df` by characters 3..5 of a six-character first field, so any talker
  (`GP`, `GN`, ...) is accepted:

  | sentence | handler | use |
  |---|---|---|
  | `xxRMC` | `fff3513e` | time, date, status, position, speed, course; forwarded to MAIN |
  | `xxGGA` | `fff3529e` | fix quality, satellites, altitude; forwarded to MAIN |
  | `xxGSA` | `fff35388` | fix mode and the satellites used (`fff35da2`..`fff35e30`) |
  | `xxVTG` | `fff353ba` | not parsed here; passed to the forwarding routine only |
  | `xxGSV` | `fff353cd` -> `fff35aa1` | satellites in view (the sky plot and bar graph) |
  | `$PMTKnnn` (8-character field) | `fff353d1` -> `fff36289` | acknowledge, see below |

  ZDA and GLL are not recognised (and the firmware switches GLL off).
* **Forwarding** (`fff3142a`): every RMC/GGA/GSA/VTG sentence goes through it, but only those
  whose fifth character is `G` or `M` (GGA, RMC) are sent to MAIN, as **E1/00** with the whole
  sentence (up to the `\r`) as payload, and only while flag 08A87 is 0. The second half of the
  routine writes sentences to the GPS log file when logging is on (0010C66; `fff6c315`).
  MAIN does the position arithmetic and tells SUB what to draw; the GPS information screen's
  numbers come back in MAIN's screen messages.
* **Commands** (`fff35f9b`, sender `fff361f1`, which appends `*hh\r\n`): one command at a time,
  the next only after a sentence whose first field is `$PMTK001` arrives while the firmware is
  waiting (the command number and flag in the acknowledge are not looked at). Without an
  acknowledge the command is repeated about once a second for ever (`$PMTK313,1*2E` is what an
  unconnected SCI2 shows). Sequence (tables at `fff290b4`..`fff290f4`), as measured:

      $PMTK313,1                                         SBAS on
      $PMTK314,0,1,1,1,1,1,0,0,0,0,0,0,0,0,0,0,0,0,0     GLL off; RMC VTG GGA GSA GSV every fix
      $PMTK225,0                                         periodic (power-save) mode off
      $PMTK286,1                                         interference cancellation on
      $PMTK330,0     (or 1, 2, 212, 213)                 datum, from MAIN's setting
      $PMTK386,0.6   (or 1.0)                            static navigation speed threshold
      $PMTK301,2     (or 0, 1)                           DGPS source: 2 = SBAS

  The whole sequence completed in 0.6 s against the model. The firmware can also send
  `$PMTK103` (cold start; flag 08A92, set when the datum setting changes) and `$PMTK102` (warm
  start; flag 08A93, set by a countdown that is reloaded with 180 at power-up and 60 by a GGA
  with a fix) (`fff360d7`..`fff3615d`). When exactly these fire is *inferred* from the code and
  was not provoked in a run. The firmware does not wait for an acknowledge to them.
* That these are MediaTek commands is certain; the exact receiver (MT3333/MT3339 module) is
  *inferred*.

### The model: `GpsReceiver(sub, lat, lon, alt_m, utc_start=None, ttff=3.0, speed_kn=0, course=0)`

* Follows P15. 0.3 s after power-up it sends `$PMTK011,MTKGPS*08` and `$PMTK010,001*2E` (what an
  MT33xx prints at start; the firmware ignores them), then once a second, on the virtual clock:
  GGA, GSA, GSV (3 sentences, 10 satellites, 9 used), RMC, VTG, in the receiver's `hhmmss.sss` /
  `ddmm.mmmm` formats with valid checksums. Rates follow `$PMTK314`.
* No fix for `ttff` seconds after power-up or a restart command (RMC status `V`, GGA quality 0,
  GSA mode 1), then a 3-D fix. `set_fix(False)` takes the sky away (no satellites, no fix);
  `set_fix(True)` brings it back after `ttff`. `set_position(lat, lon, alt_m, speed_kn, course)`
  takes effect at the next second.
* UTC is `utc_start` (default 2026-01-01 12:00:00; pass `datetime.datetime.now(datetime.timezone.utc)`
  for today's date) plus virtual time since the object was made.
* `$PMTK` commands with a good checksum are answered 20 ms later with `$PMTK001,<cmd>,3`
  (flag 1 for a command the model does not know, 2 for a malformed 314). 101..104 restart the
  receiver without an acknowledge; 605 answers with a `$PMTK705` firmware string. The acknowledge
  behaviour is from MediaTek's published protocol, not from a receiver on the bench.
* Not modelled: SBAS/DGPS fix quality 2, satellite motion, the 1PPS output, baud-rate change
  commands, leap seconds.

## Bluetooth

### What the firmware does

* **Port**: SCI3, 115200 baud 8N1. Lines end in `\r\n`; the line reader is `fff914db`.
* **Pins** (set up at reset as outputs, all low): **P22** goes high when Bluetooth is switched
  on and **P87** 10 ms later (`fff92a7e`); both go low when it is switched off (`fff9dbfe`).
  *Inferred*: P22 is the module's supply or enable, P87 its reset. **P24** is driven low and
  never changed in any run (function unknown).
* **MAIN gates it**: Bluetooth is switched on and off by MAIN, in every screen message:
  payload byte 22, bit 1 = "this field is valid", bit 0 = on (`fff32135` -> `fff9cc43` /
  `fff9cc57`), and for the older module payload byte 18 bit 7 (`fff3211f` -> `fff8f075` /
  `fff8f0b0`). MAIN sets both when the Setup Menu's OPTION -> 2 Bluetooth is turned to ON.
  The Bluetooth screens are F3 messages: **F3/D2** the Bluetooth item (state, device name and
  address), **F3/D3** the device list, **F3/D8** a command to the module code
  (payload byte 27: 08 = search, 20 = stop, 01 = connect to the name/address that follows;
  `fff9ea76`). SUB reports to MAIN with **E7/00** (sender `fff9e88d`): one status byte, a
  16-byte name and a 12-character address:

  | E7 status byte | when |
  |---|---|
  | 04 | module answered (after the version line), and after a search was stopped |
  | 08 | a device found by a search (name, address) |
  | 02 | connected (name, address) |

  The task description also mentions E4/E6/E8 frames; none were seen in these runs (*not
  investigated*: they are probably the older module's and the audio path's).
* **Two module types.** The first complete line received after power-up decides
  (`fff92b0a`..`fff92b53`), by its first four characters:

  | first line starts | 08A85 | protocol |
  |---|---|---|
  | `HELL` | 80h | older module: bare commands without `AT+` (`SCAN=%d`, `LINK=...`, `PAIR=...`, `FIND=...`, `SCOL=1/0`, `TXAT=%d`, `PINF=...`; replies `HELL`, `PAIR`, `FIND`, `ERAT`, `RXAT`, `SCOI`, `PINF`, `ERRO`; strings `fffa4931`..`fffa4a57`, code `fff90b79`..`fff92482`) |
  | `+VER` | C0h | newer module: `AT+` commands (below; code `fff9cc43`..`fff9eb8c`) |

  Until one of the two has been seen, lines that are just `\r\n` or start with `+HFP` or `+DEV`
  are skipped (table at `ffc3e9c1`, `fff9e725`), which suggests the newer module prints status
  lines before its version line (*inferred*). The firmware never sends `AT+VER`: the module
  must print `+VER...` by itself after reset (*inferred*; what a real one prints after `+VER=`
  is unknown, the firmware does not read it).
  The model implements the newer type only.
* **The AT set of the newer module** (dispatcher `fff9d767`; commands are sent with the printf
  at `fff929df`). The names and formats are those of Feasycom's FSC-BT dual-mode modules; that
  Yaesu fits one of those is *inferred* from the command set.

  | firmware sends | when | expects |
  |---|---|---|
  | `AT+AUTOLINK=1` | first, after `+DEVSTAT=1` (`fff9e01f`); also `=0` (`fff9eab9`) | `OK` |
  | `AT+MICGAIN=15` | after that `OK` | `OK` |
  | `AT+SPKGAIN=13` | after that `OK` | `OK` |
  | `AT+HFPCONN` | after that `OK`: reconnect the last headset | `OK` or `ERROR` (treated alike) |
  | `AT+SCAN=1` | SEARCH (`fff9ddb5`); sent again each time a search ends, until STOP | `OK`, `+DEVSTAT=9`, `+SCAN=...` lines, `+DEVSTAT=1` |
  | `AT+SCAN=0` | STOP, and before connecting (`fff9d5ca`) | `OK` |
  | `AT+HFPCONN=<12 hex>` | CONNECT (`fff9e6f5`) | `OK`, later `+HFPDEV=`, `+HFPSTAT=3` |
  | `AT+HFPAUDIO=1` | when connected and not in state 6 (`fff9e123`) | `OK`, `+HFPSTAT=6` |
  | `AT+MICEN=1` / `AT+MICEN=0` | microphone to the headset on / off, in state 6 (`fff9e258`) | `OK` |
  | `AT+PLIST` | DEVICE LIST (`fff9e438`) | `+PLIST=n,...` lines, `+PLIST=E` |
  | `AT+DSCA` | DISCON (`fff9eafb`) | `OK` |
  | `AT+RESTORE` | delete pairings (`fff9d715`); waits 250 ticks for `OK` | `OK` |

  | module sends | parser | format the parser needs |
  |---|---|---|
  | `OK` / `ERROR` | `fff9e149` | advances whichever command is waiting |
  | `+DEVSTAT=d` | `fff9df04` | one digit, then `\r`. `1` = idle: starts the initialisation above the first time, and ends a search when the previous value was `9` |
  | `+HFPSTAT=d` | `fff9ddef` | one digit `1`..`6`, then `\r`. 1 = not connected (clears the device), 3 = connected, 6 = audio link up |
  | `+HFPDEV=<12 hex>,<name>` | `fff9e5cd` | comma at offset 20; name up to 16 characters, ends at `\r` |
  | `+SCAN=i,t,<12 hex>,<rssi>,<len>,<name>` | `fff9d33a` / `fff9d436` | exactly 10 characters before the address (one-digit index and type); name up to 16 characters; up to 8 devices; duplicates by address are dropped |
  | `+PLIST=n,<12 hex>,<name>` / `+PLIST=E` | `fff9e4ed` | n = `1`..`8`; address at offset 9, name at offset 22 |
  | `+HFPAUDIO=d` | `fff9dfca` | digit at offset 10 |
  | `+HFVGS`, `+HFPHUNG` | `fff9d741`, `fff9d751` | accepted; volume ignored |

  A `+SCAN` line shorter than 10 characters (Feasycom's documented `+SCAN=E` end marker) would
  make `fff9d436` read past the end of the line, so the model never sends one; the end of a
  search is `+DEVSTAT=1`.
* If nothing answers (no module on SCI3), the firmware raises P22 and P87 and then sends
  nothing; the menu stays usable (measured in the first experiments, before the model existed).

### The model: `BluetoothModule(sub, devices=(), paired=())`

* 0.35 s after P22 and P87 are both high it prints `+VER=6.1.5,FSC-BT1026` (*invented* text
  after `+VER`), `+DEVSTAT=1`, `+HFPSTAT=1`; the firmware then runs its initialisation
  (measured: AUTOLINK, MICGAIN, SPKGAIN, HFPCONN, each answered `OK`, done 60 ms later) and
  the menu shows "ON / Not Connected". Every command gets its answer 5 ms after its line ends.
* `devices` is a list of `(name, address)` headsets in range. A search reports them
  (`+DEVSTAT=9`, `+SCAN=` lines after 1.3 s, 2.0 s, ..., `+DEVSTAT=1` after 10.24 s);
  `AT+HFPCONN=addr` connects after 1.5 s (`+HFPSTAT=2`, `+HFPDEV=`, `+HFPSTAT=3`) and remembers
  the pairing; `AT+HFPAUDIO=1` answers `+HFPAUDIO=1`, `+HFPSTAT=6`. `drop_link()` is the headset
  going away. With no devices (the default) a search finds nothing and Bluetooth stays
  "Not Connected", icon blinking.
* The timings, the unsolicited lines at power-up and the `OK`-for-everything policy are *guesses*
  that satisfy the firmware; they are not taken from a real module. There is no audio: SUB's
  audio path to the module (A/D, D/A, P03) is not connected to anything.
* `lines` keeps the conversation (time, direction, text) for debugging.

## Test notes

Everything in the "measured" column was run in co-simulation with both real firmwares
(`cosim.Radio` with an EEPROM image passed as bytes), and the LCD pictures were saved with
`r.sub.lcd.save()` and looked at.

Navigation that worked (touch coordinates are LCD pixels):

* Setup Menu: hold `F_MENU` 1.5 s. Groups: SD CARD at (50, 210), OPTION at (145, 210). Items in
  a list are 36 pixels apart: first at y = 40, second 78, third 112, fourth 148. `PTT` leaves
  the Setup Menu. (`BACK` jumped all the way out to the VFO screen when tried.)
* Backup: touch "1 BACKUP", press `F_MENU` briefly (the "WRITE?" pop-up takes about a second to
  appear), touch OK at (60, 140) twice.
* Format: touch "4 FORMAT", touch OK twice.
* Bluetooth: OPTION -> "2 Bluetooth", one click of `DIAL` switches it ON; SEARCH at (270, 210),
  CONNECT at (50, 210).
* GPS information: `F_MENU` briefly, FWD at (280, 210), DISP at (40, 210), then touch the
  compass (120, 150) to change from the backtrack screen to the GPS information screen.

Numbers seen on the GPS information screen: model at 51.4779 N 0.0015 W, 46 m, 10:21 UTC ->
"N 51 28.674' W 0 00.090'", "ALTI 150ft", "10:21AM Dec 03"; at -33.8568, 151.2153, 10 kn ->
"S 33 51.408' E 151 12.918'", "11mph". Satellites not used for the fix are drawn grey.
