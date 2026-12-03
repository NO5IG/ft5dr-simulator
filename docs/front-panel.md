# FT5DR front panel and I/O: a digest of the manuals

What the simulator has to model on the outside of the radio, taken from the
three manuals in `docs/manuals/`: the Operating Manual (OM), the Advance Manual
(AM) and the APRS manual. Page numbers are the manuals' own printed numbers.
Anything not from the manuals is marked as such.

The key names in `code font` are the ones the web front panel and the `Radio`
interface use (`system/web/server.py`).

## Physical layout

Body 62 x 100 x 34 mm (W x H x D, without knob, antenna and clip), 282 g
(OM p. 72).

| Where | What (OM p. 4) |
|---|---|
| Top, left | Antenna jack (SMA), 50 ohm |
| Top, centre | GPS antenna (internal, under a bump in the case) |
| Top, right | DIAL knob and VOL knob on one shaft; the upper knob is DIAL by default |
| Front, above the LCD | TX/BUSY LED: two windows, marked A (left) and B (right) |
| Front | Full-colour touch-screen display, then the name plate (YAESU, FT5D) |
| Front, below the display | Seven operation keys in two rows: F MENU, A/B, BAND / GM/X, V/M, PMG, BACK |
| Front, bottom | Speaker; microphone hole (MIC) at its upper left |
| Left side, top to bottom | PTT switch, MONI/T-CALL key, SQL key, Power (Lock) switch |
| Right side, top to bottom | MIC/SP jack, DATA terminal, microSD card slot, EXT DC IN jack (all under rubber caps) |
| Back | Battery pack |

There is also a white LED ("LED LIGHT" in the function menu; the APRS manual
calls it the strobe and flashes it on incoming messages, APRS p. 34-35 and 46). The
manuals do not say where it sits.

## Keys

### Side keys (OM p. 4)

| Key | Name here | Press | Press and hold |
|---|---|---|---|
| PTT switch | `PTT` | Transmit while held. Also: saves a setting and leaves the Setup Menu or a function setting; cancels numeric frequency entry | (level, not timed) |
| MONI/T-CALL key | `MONI` | "Press to return to the previous screen" (OM p. 4). Function set by Setup Menu CONFIG 10 MONI/T-CALL: MONI opens the squelch while held; T-CALL transmits a 1750 Hz tone burst while held (OM p. 29, AM p. 60) | same, for as long as it is held |
| SQL key | `SQL` | Squelch adjust: then VOL sets the level; press again or wait about 3 s to save (OM p. 21) | - |
| Power (Lock) switch | `POWER` | With the radio on: toggles the key lock ("LOCK" shows for a second, then the lock icon) | Off: switch on. On: switch off |

MONI/T-CALL default: MONI on the USA version, T-CALL on the European version.
The two manuals disagree about the Asian version (OM p. 4: MONI; AM p. 60:
T-CALL).

### Operation keys (OM p. 5)

| Key | Name here | Press | Press and hold (over one second) |
|---|---|---|---|
| F MENU | `F_MENU` | Function menu screen on / off. In the Setup Menu: select the highlighted item | Setup Menu |
| A/B | `A_B` | Operating band A <-> B | Dual Band Receive <-> Mono Band Receive |
| BAND | `BAND` | Next frequency band (previous band when the function menu is showing; next MAG group in memory mode) | - |
| GM/X | `GM_X` | GM (Group Monitor) function on / off | Start WIRES-X; when WIRES-X is active, back to normal |
| V/M | `V_M` | VFO mode <-> memory mode | Write to memory |
| PMG | `PMG` | PMG (Primary Memory Group activity monitor) <-> memory or VFO mode | Register / remove the current frequency in PMG |
| BACK | `BACK` | Previous screen | - |

The manual prints the GM/X key as a logo; the text calls it the [GM] key, the
[X] key or the [GM/X] key depending on the function.

Which controls the key lock covers is Setup Menu CONFIG 9 LOCK: KEY&DIAL
(default), PTT, KEY&PTT, DIAL&PTT, ALL, KEY, DIAL (AM p. 59).

### Key combinations

| Held | With | Effect | Source |
|---|---|---|---|
| F MENU + A/B + BAND | switching on | All Reset: beep and a confirmation screen, touch [OK] / [CANCEL]; afterwards the call-sign entry prompt | OM p. 69 |
| F MENU + A/B | switching on | Setup Menu Reset: confirmation screen, [OK] / [CANCEL] | OM p. 69, AM p. 37 |
| F MENU | switching on | Clone mode: "CLONE" on the display, touch [SEND] or [RECEIVE]; data goes over the DATA terminal (CT-168 cable); leave by switching off | AM p. 35 |
| V/M | switching on | Memory Channel Only Mode on; the same again turns it off | AM p. 16 |
| PTT | touching [DTMF] | Send a DTMF memory or open the DTMF keypad | AM p. 33 |

"Switching on" means pressing and holding the Power switch while the other
keys are down, so the simulator needs several keys held at once plus a timed
Power press (the web page's "Restart holding keys" does this).

Firmware update mode is not described in the manuals: they only say the radio
is connected to a PC by USB cable at the DATA terminal and refer to Yaesu's
website (OM p. 4). `ft5dr-firmware/README.md` notes that the updater talks the
H8S/2370 serial boot-mode protocol. On that family of MCU boot mode is chosen
by the mode pins at reset, so it is more likely entered by a hardware switch
or the cable than by a key combination; nothing in this tree confirms either,
and Yaesu's update instructions (not in `docs/manuals/`) should be checked.

## Knobs

| Knob | Name here | Function |
|---|---|---|
| DIAL (upper) | `DIAL` | Frequency or memory channel; 1 MHz steps while the function menu shows (OM p. 22); selects items and values in menus and settings |
| VOL (lower ring) | `VOL` | Audio volume; squelch level after the SQL key |

Volume and squelch are stored per band (A, B, and separately for the AM and FM
broadcast bands) and shown as bar graphs on the LCD (OM p. 20-21), so both
knobs are endless encoders, not potentiometers (inference from the manual, not
a statement in it). Setup Menu CONFIG 23 DIAL KNOB CHANGE swaps the two knobs'
functions (AM p. 64). Channel steps: AUTO, 5, 6.25, 8.33 (air band only), 9 (AM
broadcast only), 10, 12.5, 15, 20, 25, 50, 100 kHz.

## Display and touch screen

"Full color 320x240 dot LCD, high resolution TFT touch panel display" (OM p. 2).
Backlight: Setup Menu DISPLAY 4 LAMP (off after 2 to 180 s, or continuous; also
lights the keys) and 6 LCD BRIGHTNESS, levels 1 to 6.

Screen areas of the normal (dual band) screen, top to bottom (OM p. 6-9):

* **Status bar**: battery (8 steps, blinks when empty, charging symbol), LOCK,
  B-band mute, AF DUAL, APO, DTMF, GPS (blinks until satellites are acquired),
  voice recording (pauses about 3 s after the squelch closes), GPS LOG, microSD
  card present, Bluetooth (blinks while not connected).
* **A-band area**, then **B-band area**: display mode (VFO, PMG, memory number,
  home, VDR/MDR/HDR dual receive), repeater shift, skip / specified / priority
  channel marks, ATT, bell, DG-ID (TXnn RXnn) or squelch type and tone, the
  frequency, the communication mode icon (red when digital; a bar above it when
  AMS is on), the band icon (A or B), S meter (10 levels) / PO meter (4 levels
  on transmit), and the VOL or SQL level bar.
  * Touch the sub-band's frequency (grey): make it the operating band.
  * Touch and hold the operating band's frequency (white): numeric keypad for
    frequency entry (digits, [ENT]; in memory mode, a 3-digit channel number).
* **Touch-key row** at the bottom: [M>V] (touch and hold: copy memory data to
  the VFO), [TX AUTO] / [TX FM] / [TX DN] (transmit mode while AMS is on),
  [MODE] (communication mode).

In mono band mode the lower band's place shows the memory tag, DG-ID and
battery voltage.

Function menu (F MENU key), two pages of touch keys (OM p. 9):

* Page 1: TXPWR, HOME, REV, (blank), SCAN, D.RCV, P.RCVR, A.DUAL, DG-ID, REC,
  LOG, [FWD ->]
* Page 2: MEMORY, BCN-TX, S.LIST, M.LIST, SCOPE, CAM, SQTYP, CODE, DISP,
  LED LIGHT, (blank), [BACK <-]

Other full screens: PMG and CAM bar graphs (touch a bar to go to that channel),
band scope (19 / 39 / 79 channels, [SEARCH] / [STOP]), GM list ([APL], [LOG]),
AF DUAL, backtrack / GPS information, Setup Menu (twelve groups: DISPLAY, TX/RX,
MEMORY, SIGNALING, SCAN, GM, WIRES-X, CONFIG, APRS, SD CARD, OPTION, CALLSIGN),
call-sign entry (first power-on and after All Reset; up to 10 characters from
0-9, A-Z, hyphen, slash), and the reset confirmation and clone screens.

## Indicators

**TX/BUSY LED** (OM p. 4, 24):

| State | Colour |
|---|---|
| Transmitting | red |
| Receiving analogue FM | green |
| Receiving C4FM digital | blue |
| Receiving a signal that does not match the DG-ID or tone, or sub-band muted by the mute function | blinking |

The figure shows two indicator windows, A and B, one per band.

**White LED**: LED LIGHT function; APRS message strobe.

**Beeper**: key beep and scan-stop beep (Setup Menu CONFIG, "KEY & SCAN" by
default), alarm tone with "TX INHIBIT" when PTT is pressed outside the amateur
bands, and the standby beep in digital mode.

## Jacks

| Jack | Use |
|---|---|
| Antenna (SMA) | One jack for both receivers and the transmitter |
| MIC/SP | Speaker microphone or earpiece microphone. 500 mW into 8 ohm. Setup Menu TX/RX 3 AUDIO 4 SP SELECT: AUTO / FIX |
| DATA terminal | Camera microphone MH-85A11U (USB camera: 320x240 or 160x120 pictures); clone cable CT-168 to another FT5DR; USB cable to a PC for firmware update; external GPS; serial COM port (APRS 17 COM PORT SETTING: 4800 / 9600 / 19200 / 38400 bps, GPS NMEA input, GPS or waypoint output) |
| microSD | microSD / microSDHC, 2 to 32 GB, formatted by the radio (SD CARD 4 FORMAT) |
| EXT DC IN | 10.5 to 16 V for charging; operates from 4 to 16 V |

Supply: 7.2 V Li-ion pack SBR-14LI (or 7.4 V FNB-101LI), operating range 5.5
to 8.4 V at the battery contacts; alkaline case FBA-39, 3.6 to 4.5 V (limits
transmit power). Setup Menu DISPLAY 9 SENSOR INFO shows the voltage; the mono
band screen shows it too ("Lit 7.7V" in the manual's picture).

Bluetooth 4.2, class 2, for a headset.

### microSD card contents (AM p. 68)

    FT5D/BACKUP/BACKUP.dat            settings backup
    FT5D/GPSLOG/yymmddhhmmss.log      GPS log
    FT5D_MEMORY-CH/MEMORY.dat         memory channels
    PHOTO/H<radio id><nnnnn>.jpg      pictures
    QSOLOG/                           messages
    VOICE/yymmddhhmmss.wav            voice recordings

## Receivers and bands

Two receivers, both always present. In dual band mode both receive at once, on
different bands or the same band (V+V, U+U). The **operating band** (white) is
the one the keys, DIAL and PTT act on; the other is the **sub-band** (grey).

| | A-band | B-band |
|---|---|---|
| Coverage | 520 kHz to 999.995 MHz (cellular blocked on the USA version) | 108 MHz to 579.995 MHz |
| 1st IF | 58.05 MHz | 57.15 MHz |
| 2nd IF | 450 kHz | 450 kHz |

Double-conversion superheterodyne for NFM and AM; direct conversion for AM and
FM broadcast radio (OM p. 73). Selectivity 12 kHz / 35 kHz (-6 / -60 dB).

Bands the BAND key steps through (OM p. 22):

| Band | Range | A | B |
|---|---|---|---|
| AM BC | 520 to 1710 kHz | yes | |
| SW | 1.8 to 30 MHz | yes | |
| 50 MHz | 30 to 76 MHz (to 88 MHz on the European version) | yes | |
| FM BC | 76 (88 European) to 108 MHz | yes | |
| AIR | 108 to 137 MHz | yes | yes |
| 144 MHz | 137 to 174 MHz | yes | yes |
| VHF (1) | 174 to 222 MHz | yes | yes |
| VHF (2) | 222 to 420 MHz | yes | yes |
| 430 MHz | 420 to 470 MHz | yes | yes |
| UHF (1) | 470 to 770 MHz (B: to 579.995 MHz) | yes | yes |
| UHF (2) | 770 to 999.995 MHz | yes | |

Sensitivity (OM p. 73), useful for choosing signal-generator levels: 0.16 uV
(about -123 dBm) for 12 dB SINAD at 140 to 150 MHz, 0.18 uV at 400 to 470 MHz,
0.2 uV at 137 to 140, 150 to 174 and 350 to 400 MHz, 0.5 uV at 222 to 225 and
300 to 350 MHz, 1 uV at 174 to 222 MHz, 1.5 uV at 470 to 580 MHz and on the
air band (AM, 10 dB S/N), 3 uV on AM below 30 MHz; digital 0.19 uV for 1 % BER.
The attenuator (TX/RX 1 MODE 1 ANTENNA ATT) is about 10 dB.

## Modes

| Mode | Icon | Notes |
|---|---|---|
| FM | FM | Analogue; deviation WIDE or NARROW (half), TX/RX 1 MODE 2 FM DEVIATION |
| AM | AM | Receive only; selected automatically on the air band when RX MODE is AUTO |
| V/D | DN | C4FM voice + data, the standard digital mode |
| Voice FR | VW | C4FM full-rate voice; selectable only when TX/RX 2 DIGITAL 4 DIGITAL VW is ON |
| Data FR | DW | C4FM high-speed data; entered automatically for picture transfer |
| AMS | bar over the icon | Receiver follows the incoming signal (FM / DN / VW / DW); transmit follows it (TX AUTO) or is fixed (TX FM, TX DN) |

Emission designators F1D, F2D, F3E, F7W. C4FM is 4-level FSK in a 12.5 kHz
channel. Wide FM broadcast (WFM) is received on 76 to 108 MHz. APRS uses the
B-band only: 1200 bps AFSK or 9600 bps GMSK AX.25 (APRS p. 6).

## Transmitter

Transmit on 144 to 148 MHz (144 to 146 MHz on some versions) and 430 to 450
MHz (430 to 440 MHz). Elsewhere PTT gives an alarm beep and "TX INHIBIT".

| Level (F MENU, [TXPWR], DIAL) | Power |
|---|---|
| HIGH (default) | 5 W |
| LOW3 | 2.5 W |
| LOW2 | 1 W |
| LOW1 | 0.3 W in the specifications (OM p. 72); 0.1 W in the operating text (OM p. 25) |

Set per band. With the alkaline case only LOW2 (about 0.9 W) and LOW1. The PO
meter has four levels. Thermal protection drops to low power, then forces
receive. Time-out timer (CONFIG 20 TOT): off or 30 s to 10 min, default 3 min.
Busy-channel lockout (BCLO) and PTT lock can also refuse to transmit (AM
troubleshooting). Variable-reactance FM modulator; repeater shift and ARS;
1750 Hz tone call; DTMF (manual keypad or 10 autodial memories); VOX (OFF /
LOW / HIGH, delay 0.5 to 3 s); microphone gain levels 1 to 9.

## Squelch and signalling

* Noise squelch level 0 to 15 (default 1; SQL key + VOL), per band; S-meter
  squelch OFF or levels 1 to 10 (SIGNALING 9).
* Squelch types for analogue FM (F MENU, [SQTYP], AM p. 9): OFF, TONE (CTCSS
  encode), TONE SQL (CTCSS), DCS (104 codes, 023 to 754; normal or inverted),
  REV TONE, PR FREQ (no-communication squelch, 300 to 3000 Hz in 100 Hz steps),
  PAGER (two-tone CTCSS), and with SQL EXPANSION on: D CD, TONE-DCS,
  D CD-TONE SQL. Set per band. MONI opens the squelch regardless.
* Digital: DG-ID 00 to 99 for transmit and receive; DP-ID list; GM.
* Bell, tone search, weather alert.

## Audio

* Speaker 1000 mW into 8 ohm (internal), 500 mW external.
* Dual receive: when both bands receive at once, the sub-band is muted by
  TX/RX 3 AUDIO 2 MUTE: OFF, 30 %, 50 % or 100 %.
* AF DUAL (F MENU, [A.DUAL]): listen to AM or FM broadcast radio while the A
  and B bands are monitored; a signal on either mutes the broadcast (resume
  time set by 3 RX AF DUAL).
* Voice recording (F MENU, [REC] / [REC STOP]): received audio of band A
  (default), B or A+B, optionally with the transmit audio (MIC: ON), to
  VOICE/yymmddhhmmss.wav on the card; pauses about 3 s after the squelch
  closes; stops at power-off. Playback from F MENU, [LOG].
* Digital receive audio pitch: FLAT, HIGH BOOST, LOW BOOST.
* Beep, standby beep, Bluetooth audio routing (AUTO / FIX).

## What the simulator's test bench needs from this

* RF in: one antenna jack feeding two receivers, each with its own first IF.
  Test signals: FM (tone, CTCSS, DCS, DTMF, 1200 / 9600 bps packet), AM (air
  band and below 30 MHz), WFM broadcast, C4FM (DN / VW / DW with DG-ID).
* RF out: carrier on 2 m or 70 cm at one of four power levels, FM (wide or
  narrow) with optional CTCSS / DCS / 1750 Hz / DTMF, or C4FM.
* Audio out: speaker (mix of A and B after volume and mute), external speaker
  at the MIC/SP jack, Bluetooth; the recording WAV files on the card.
* Audio in: internal microphone, external microphone at MIC/SP, Bluetooth.
* Serial: the DATA terminal (clone, GPS / waypoint NMEA, camera microphone).
* Other inputs: GPS receiver (internal), battery voltage, temperature
  (thermal protection), real-time clock (date and time used for file names).
