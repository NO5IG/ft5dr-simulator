<h1 align="center">FT5DR simulator</h1>

<p align="center">
  <b>A Yaesu FT5DR handheld that runs in software: the radio's real, unmodified firmware on two emulated processors,
  with a front panel in your browser.</b>
</p>

<p align="center">
  <a href="docs/images/web-front-panel.png"><img src="docs/images/web-front-panel.png" alt="The web front panel: a drawing of the FT5DR with the live LCD, keys, LEDs and knobs, and the test bench beside it" width="900"></a>
</p>

This is a simulator of the Yaesu FT5DR dual-band C4FM/FM handheld.
It does not imitate the radio's behaviour: it emulates the radio's two processors (MAIN, a Renesas H8SX/1658R, and SUB, a Renesas RX64M-class part) and runs Yaesu's firmware images on them, linked by the same serial protocol the real boards use.
The LCD, the menus, the touch keypad, the key handling, the settings memory, the squelch and S-meter decisions and the transmit sequencing are all the firmware's own doing.
The parts that are not processors (the RF and audio hardware, the SD card, the GPS receiver, the Bluetooth module) are behavioural stand-ins written for the simulator, and this page says which.

It is the sibling of the [FTDX10 simulator](https://github.com/NO5IG/ftdx10-simulator) and is built the same way.
It exists for two jobs: testing how the radio behaves without having one on the bench, and developing firmware patches with a way to try them before any real hardware is involved.

There is no schematic or service manual for this radio.
Every pin, chip and protocol in this repository was read out of the firmware or measured by running it, and the component documents mark what is measured and what is inferred.

## Contents

* [What you can do with it](#what-you-can-do-with-it)
* [Quick start](#quick-start)
* [How the radio is put together](#how-the-radio-is-put-together)
* [Gallery](#gallery)
* [What is real and what is a stand-in](#what-is-real-and-what-is-a-stand-in)
* [The web front panel](#the-web-front-panel)
* [Testing the radio from scripts](#testing-the-radio-from-scripts)
* [Developing firmware patches](#developing-firmware-patches)
* [A worked mod: CW (Morse) transmit](#a-worked-mod-cw-morse-transmit)
* [Putting the CW firmware on a radio](#putting-the-cw-firmware-on-a-radio)
* [Before you flash anything](#before-you-flash-anything)
* [Status and limits](#status-and-limits)
* [Building with the flake](#building-with-the-flake)
* [Repository layout](#repository-layout)
* [Where to read more](#where-to-read-more)
* [Firmware, manuals and borrowed code](#firmware-manuals-and-borrowed-code)

## What you can do with it

* **Use the front panel.** Press the keys, turn DIAL and VOL, touch the LCD, walk through the function menu and the Setup Menu, watch the TX/BUSY LEDs.
* **Receive.** Put carriers on the antenna jack (plain, FM, AM), see the firmware open the squelch and move the S-meter, and listen to the stand-in receiver's audio.
* **Transmit.** Hold PTT and read what the synthesizer and power DAC were programmed to: band, frequency, power, deviation, tone.
* **Use an SD card.** Present a host directory as the card; the firmware creates its folders there and writes its backup file into it.
* **Feed it a position.** A stand-in GPS receiver gives the firmware NMEA sentences for a position you choose.
* **Script it.** One Python object (`Radio`) steps both processors on a virtual clock, takes key, knob and touch input, and gives back the LCD, the LEDs, the transmit state and every byte on the link between the processors.
* **Patch the firmware.** Run a modified MAIN or SUB image in place of Yaesu's and see what it does.

## Quick start

You need Linux and [Nix](https://zero-to-nix.com/).
If you do not have Nix, the [Determinate Nix Installer](https://github.com/DeterminateSystems/nix-installer) gets it with one command:

```shell
curl -fsSL https://install.determinate.systems/nix | sh -s -- install
```

It has been run on x86-64; the flake also declares aarch64, which is untested.
From a checkout:

    nix run .

then open <http://127.0.0.1:8011/>.
The radio switches itself on and is ready in a few seconds.

To work in the tree instead (build the two processor cores once, then run from the checkout):

    nix develop -c make
    nix develop -c python3 system/web/server.py
    nix develop -c python3 system/cosim.py 6 --fresh --screenshot lcd.png

The last line is the scripted form: a new radio, switched on, run for 6 virtual seconds, LCD saved.

A new radio asks for a call sign: press **F MENU**, tap letters on the touch keypad, press **PTT** to save.
After that you are on the dual-band VFO screen.
[QUICKSTART.md](QUICKSTART.md) walks through that and through the things worth trying first.

## How the radio is put together

Two processors run their real firmware.
The dashed boxes are not emulated: stand-ins written for the simulator take their place.
Both processors are stepped against one virtual clock that counts executed instructions, so a run is repeatable and does not depend on the speed of the host.

```mermaid
flowchart LR
    PANEL["Keys, PTT, MONI, SQL,<br/>Power switch,<br/>DIAL and VOL encoders"]
    MEM["Settings EEPROM, 128 KiB<br/>and real-time clock"]
    DATA["DATA jack serial<br/>COM port"]

    subgraph REAL["Real firmware on emulated processors"]
        MAIN["MAIN<br/>Renesas H8SX/1658R<br/>firmware V1.21"]
        SUB["SUB<br/>Renesas RX64M class<br/>firmware V1.10"]
    end

    SCREEN["LCD 320 x 240<br/>resistive touch panel"]
    RF["RF and audio hardware<br/>two synthesizers, receivers,<br/>transmitter, speaker, microphone<br/>behavioural model"]:::standin
    DSP["C4FM modem / vocoder<br/>no firmware, not modelled"]:::standin
    SD["microSD card<br/>a host directory"]:::standin
    GPS["GPS receiver<br/>NMEA generator"]:::standin
    BT["Bluetooth module<br/>AT-command responder"]:::standin

    PANEL --- MAIN
    MEM --- MAIN
    DATA --- MAIN
    MAIN <==>|"SCI6 / SCI0, 500 000 baud<br/>framed, two checksums"| SUB
    SUB --- SCREEN
    MAIN -->|"PLL words, DACs, latches,<br/>port pins"| RF
    RF -->|"S-meter and noise voltages,<br/>lock lines"| MAIN
    MAIN -.-|"SCI1, clocked serial"| DSP
    SUB --- SD
    SUB ---|"SCI2, 9600 baud"| GPS
    SUB ---|"SCI3, 115 200 baud"| BT

    classDef standin stroke-dasharray: 6 4
```

| unit | chip (identified from the firmware) | emulated by | firmware | directory |
|---|---|---|---|---|
| MAIN | Renesas H8SX/1658R (`R5F61658R`, as the chip's boot program names itself) | core derived from GDB's `sim/h8300`, 8 M instructions per virtual second | `FT5D_MAIN_v1.21.bin`, 1 MiB | [`main/`](main/README.md) |
| SUB | Renesas RX64M class | core derived from GDB's `sim/rx`, 24 M instructions per virtual second | `FT5D_SUB_v1.10.bin`, 4 MiB | [`sub/`](sub/README.md) |

* **MAIN owns the radio**: keys, encoders, synthesizers, squelch, memories, and every decision about what is on the screen.
  It sends whole-screen description frames to SUB and does the touch hit-testing itself.
* **SUB is a display server**: it draws what MAIN describes into a frame buffer and copies it to an ILI9342C-class LCD controller, scans the touch panel, and handles the SD card, the GPS receiver and the Bluetooth module.
* **The link** is MAIN SCI6 to SUB SCI0, 500 000 baud, frames of `type, subtype, length, header sum, payload, sum`.
  There is no acknowledge or retry; neither side waits for the other at power-on.
  The frame types are listed in [main/README.md](main/README.md#the-sub-link) and [sub/README.md](sub/README.md#link-to-main).
* **The instruction rates are assumptions**, taken from the clock set-up each firmware does, not measurements of the real chips.

## Gallery

Every LCD picture here is the frame buffer the SUB firmware drew, saved by the simulator at twice life size.

| | |
|---|---|
| <img src="docs/images/lcd-callsign-prompt.png" alt="LCD: the call sign prompt of a new radio" width="400"> | <img src="docs/images/lcd-callsign-keypad.png" alt="LCD: the call sign keypad with AD2B entered" width="400"> |
| **First boot.** With blank settings memory the firmware writes its defaults and asks for a call sign. | **Call sign keypad.** F MENU opens it; the keys are multi-tap, `123` and `ABC` switch between digits and letters, PTT saves. |
| <img src="docs/images/lcd-vfo-receive.png" alt="LCD: dual-band VFO screen, band A receiving" width="400"> | <img src="docs/images/lcd-transmit.png" alt="LCD: transmitting on band A" width="400"> |
| **Receive.** An FM carrier at -100 dBm on 145.000 MHz: the firmware has opened band A's squelch and shows 7 of 10 on the S-meter. | **Transmit.** PTT held on band A: the bar is the power meter, in red. |
| <img src="docs/images/lcd-function-menu.png" alt="LCD: the function menu" width="400"> | <img src="docs/images/lcd-setup-menu.png" alt="LCD: the Setup Menu" width="400"> |
| **Function menu.** One press of F MENU. | **Setup Menu.** F MENU held for a second and a half. |

## What is real and what is a stand-in

**Real**, running the radio's own code: the LCD and every screen, touch, the key and encoder handling, the settings memory and its defaults, the link between the processors, the squelch and S-meter logic (from analog readings the stand-in supplies), the programming of the synthesizers, DACs and latches, the transmit sequencing, the SD card driver and file system, the GPS sentence parsing, the Bluetooth module handshake.

**Stand-ins**:

| stand-in | replaces | what it does |
|---|---|---|
| `system/rfmodel.py` `RfModel` | both synthesizers, both receivers, the transmitter, speaker and microphone | Decodes the LMX2571 register words MAIN shifts out to find each receiver's frequency and whether it is powered, holds the "not locked" lines low, and drives the S-meter and squelch-noise A/D inputs from the signals you put on the antenna. Produces speaker audio (16 kHz) gated by the speaker-amplifier and receiver-switch lines the firmware drives and scaled by its volume DAC, with the firmware's key beeps (a timer square wave) and D/A tones mixed in, and reports transmit frequency, power and deviation from the PLL, the power DAC and the microphone samples. It never reads firmware RAM. Filter shape, dBm-to-reading and DAC-to-watts mappings are chosen, not measured ([docs/rf-audio.md](docs/rf-audio.md)) |
| `system/peripherals.py` `SdCardDir` | the microSD card | A FAT32 image built from a host directory; sectors the radio writes are copied back to the directory one virtual second after the last write |
| `system/peripherals.py` `GpsReceiver` | the GPS receiver on SUB's SCI2 | MediaTek-style NMEA once a second for a position you set, and `$PMTK001` acknowledges to the firmware's commands |
| `system/peripherals.py` `BluetoothModule` | the Bluetooth module on SUB's SCI3 | Answers the firmware's AT commands; headsets "in range" are a list you supply. No audio |
| `main/ft5dmain/board.py` `Board` | the chips on MAIN's bit-banged buses | Decodes DAC, latch and PLL words, answers the real-time clock (which starts at 2026-01-01 12:00 and follows virtual time), maps keys and encoders to pins |
| EEPROM and audio codec models in the H8SX core | the 1 Mbit I2C EEPROM, the I2C audio A/D converter | The EEPROM stores and returns real data (`state/nvram.bin`); the codec acknowledges and logs, and produces nothing |
| battery | the supply | A fixed 8.0 V on the supply-voltage input AN0 (`r.main.set_battery(volts)` changes it); "remove battery" holds both processors |

**Not present at all**: the device on MAIN's SCI1 (taken to be the C4FM modem and vocoder; there is no firmware image for it and nothing answers on that port), USB, the camera microphone, the external-DC and charger circuits, tone squelch (CTCSS/DCS) detection.

`server.py --fake` runs the page against `system/fakeradio.py`, a stand-in with no firmware at all; it exists for working on the page.

## The web front panel

    nix develop -c python3 system/web/server.py            # then open http://127.0.0.1:8011/

| option | effect |
|---|---|
| `--port N`, `--host H` | where to listen (default 127.0.0.1:8011) |
| `--signal HZ:DBM[:MOD[:TONE_HZ]]` | a signal on the air at start, e.g. `145000000:-90:fm:1000`; repeatable; more from the page |
| `--sd DIR` | present a directory as the microSD card |
| `--off` | do not hold the Power switch at start; leave the radio off |
| `--main-image FILE`, `--sub-image FILE` | run a patched firmware image instead of Yaesu's (see [Developing firmware patches](#developing-firmware-patches)) |
| `--cw` | run the CW-patched MAIN image from `mods/cw/build/` (build it first: `nix develop -c make -C mods/cw`) |
| `--nvram FILE` | load and save the settings EEPROM in FILE instead of `state/nvram.bin` |
| `--fake` | the stand-in radio with no firmware |

**The radio.**
Click a key to press it; hold the mouse button for the key's press-and-hold function (the firmware times the press itself).
Shift-click latches a key down, which is how you hold several at once; click it again to release.
Scroll or drag on DIAL or VOL to turn it, or use the arrows beside each knob for single clicks.
Click the LCD to touch it.
The Power switch is the lowest key on the left side: hold it for over a second to switch on or off.
Keyboard: Space is PTT, `F` F MENU, `A` A/B, `B` BAND, `G` GM/X, `V` V/M, `U` PMG, Esc BACK, `M` MONI, `S` SQL, `P` Power, up/down arrows DIAL, right/left arrows VOL.

**The test bench** beside the radio:

| card | what it does |
|---|---|
| Power | Remove or fit the battery. **Reset** is battery out and in. **Erase memory (new radio)** blanks the settings memory and switches on, which brings back the call sign prompt. **Restart holding keys** resets and switches on with a key combination held: All Reset (F MENU + A/B + BAND), Setup Menu Reset (F MENU + A/B), Clone mode (F MENU), memory-only mode (V/M) |
| Transmit monitor | While PTT is held: band, frequency, power, deviation and tone as the stand-in transmitter sees them; the last transmission stays on show |
| RF signal generators | Signals at the antenna jack: frequency, level in dBm, and plain carrier, FM tone, AM tone, FM from a WAV file, or C4FM (a placeholder). Each receiver can be put behind a 20 or 40 dB attenuator or on a dummy load |
| Microphone | Silence, a tone, or the browser's microphone |
| Speaker | **Listen** plays the stand-in receiver's audio in the browser |
| microSD card | Type a host directory and press Insert; Eject takes the card out |
| Log and DATA terminal | The server's log, anything MAIN sends on the DATA jack's serial port, and a box to send text to it |

**First boot.**
With no saved state the radio shows `---CALLSIGN INPUT---`.
Press F MENU for the keypad, tap letters (the keys are multi-tap: `abc` once is A, twice B; `123` switches to digits), and press PTT to save.

**Audio is muted for about a second after power-on.**
The firmware does that itself, around its power-on beep; after that a received signal is heard at the stored volume.

**Where state lives.**
The settings EEPROM is `state/nvram.bin` in a checkout (not tracked), or `~/.local/state/ft5dr-sim/nvram.bin` when run from the Nix store.
It is written about once per virtual second while the radio runs.
Delete it, or use Erase memory, for a factory-fresh radio.

The server's HTTP interface is small enough to drive from any language: `GET /state` (JSON), `GET /lcd.png`, `GET /audio/stream`, and `POST /input` with one JSON action.
The actions are listed in the docstring of `Sim.apply` in [`system/web/server.py`](system/web/server.py).

    curl -s -X POST -d '{"type":"key","name":"F_MENU","tap":0.2}' http://127.0.0.1:8011/input
    curl -s http://127.0.0.1:8011/lcd.png -o lcd.png

## Testing the radio from scripts

[`system/cosim.py`](system/cosim.py) has the class the web server drives, `Radio`.
A test is a Python script that makes one, steps it, pokes it and looks at what comes out.

Save this as `try_radio.py` in the repository root and run it with `nix develop -c python3 try_radio.py` (about 15 seconds):

```python
import sys
import numpy as np
sys.path.insert(0, "system")
import cosim

r = cosim.Radio(nvram=open("system/testdata/defaults.nv", "rb").read(), log=True)
tone = (0.3 * 32767 * np.sin(2 * np.pi * 1000 * np.arange(320) / r.AUDIO_RATE)).astype("<i2").tobytes()


def run(seconds, mic=None):
    for _ in range(round(seconds / 0.02)):          # 20 ms slices, as the web server does
        if mic:
            r.mic_in(mic)                           # 320 samples = 20 ms at 16 kHz
        why = r.step(0.02)                          # None, or why a CPU stopped
        assert why is None, why


def smeter():
    """S-meter fields (A, B), 0-10, of the last dual-band screen frame MAIN sent to SUB."""
    for t, direction, frame in reversed(cosim.frames(r.log)):
        if direction == "M>S" and frame[:2] == b"\xf1\x00" and len(frame) > 6 + 169:
            return frame[6 + 93], frame[6 + 169]


run(1.0)
r.key("POWER", True); run(1.5); r.key("POWER", False)       # hold the Power switch
run(4.0)
rx = r.status()["receivers"]
print("tuned to   ", rx["A"]["hz"], rx["B"]["hz"])
print("no signal  ", smeter(), r.leds()["BUSY_A"])
assert smeter() == (0, 0) and not rx["A"]["squelch_open"]

r.set_signals([{"hz": 145_000_000, "dbm": -100, "mod": "fm", "tone_hz": 1000, "dev_hz": 3000}])
run(1.5)
a = r.status()["receivers"]["A"]
print("with signal", smeter(), r.leds()["BUSY_A"], "squelch open:", a["squelch_open"])
assert a["squelch_open"] and smeter()[0] >= 5
r.sub.lcd.save("rx.png", scale=2)

r.key("PTT", True); run(2.0, mic=tone)
tx = r.tx_state()
print("transmit   ", tx, r.leds()["BUSY_A"])
assert tx["tx"] and tx["band"] == "A" and tx["hz"] == 145_000_000
r.key("PTT", False); run(1.0)
assert r.tx_state() == {"tx": False}
print("ok")
```

It prints:

    tuned to    145000000 433000000
    no signal   (0, 0) (0, 0, 0)
    with signal (7, 0) (40, 230, 90) squelch open: True
    transmit    {'tx': True, 'band': 'A', 'hz': 145000000, 'watts': 5.0, 'mode': 'FM', 'dev_hz': 1499.9, 'tone_hz': 1000.0, 'ctcss_hz': None} (255, 40, 30)
    ok

and `rx.png` is the Receive picture in the gallery.
What each line shows: the frequencies come from the PLL words the firmware shifted out; the S-meter value is the firmware's own, read from the screen frame it sent to SUB; the LED colours are the port lines it drives (green, then red); the transmit state is what the stand-in transmitter derived from the PLL, the power DAC and the microphone samples.

### The `Radio` object

| call | what it does |
|---|---|
| `Radio(nvram=..., log=False, main_image=None, sub_image=None)` | `nvram` is the settings EEPROM: bytes (used as given and never written to disk; `b""` is a blank, new radio) or a file path (loaded, and saved as the radio runs). `log=True` records every byte on the MAIN-SUB link |
| `step(seconds)` | run both processors that much virtual time; returns `None`, or a sentence if a CPU stopped |
| `key(name, down)` | press or release `PTT MONI SQL POWER F_MENU A_B BAND GM_X V_M PMG BACK`. Keys are levels: the firmware times short and long presses |
| `touch(x, y, down)` | finger on the LCD at pixel x 0-319, y 0-239 |
| `turn(knob, clicks)` | `"DIAL"` or `"VOL"`, positive clockwise; the edges are fed in 30 ms apart as `step` runs |
| `set_signals([...])` | replace the signals on the air: dicts with `hz`, `dbm`, `mod` (`none`, `fm`, `am`, `c4fm`, `file`), `tone_hz`, `dev_hz`, `depth`, `file` |
| `set_antenna(band, loss_db)` | put receiver `"A"` or `"B"` behind an attenuator, or on a dummy load with `None` |
| `mic_in(samples)`, `audio_out(n)` | microphone in and speaker out: 16-bit little-endian mono at `AUDIO_RATE` (16 kHz) |
| `tx_state()` | `{"tx": False}`, or band, hz, watts, mode, dev_hz, tone_hz, ctcss_hz |
| `leds()` | `BUSY_A`, `BUSY_B`, `STROBE` as (r, g, b) |
| `lcd_rgb()`, `sub.lcd.save(path, scale=1)` | the LCD as 320 x 240 RGB bytes, or as a PNG |
| `status()` | on/off, backlight level, both receivers (frequency, squelch, volume DAC, signal level), SD, GPS and Bluetooth state |
| `reset()`, `power(on)`, `erase_settings()` | battery out and in; battery removed or fitted; blank the EEPROM (follow with `reset()` and a Power press) |
| `insert_sd(path)` | a card holding that directory's files, or `None` to take it out |
| `peripherals.gps.set_position(lat, lon, alt_m, speed_kn, course)`, `.set_fix(ok)` | move the GPS receiver; take the sky away |
| `peripherals.bt.devices` | list of `(name, address)` headsets in range |
| `serial_in(data)`, `serial_out()` | the DATA jack's serial port (MAIN SCI4) |
| `log`, `cosim.frames(log)` | the link byte log as `(time, "M>S" or "S>M", byte)`, and the same grouped into frames |
| `main`, `sub`, `board`, `rf` | the two machines, MAIN's board decoder and the RF model, for anything not wrapped above |

Things to know:

* **One `Radio` per process.** The processor cores keep global state. Use `reset()` to start again, or a new process.
* **Step in small slices.** The RF model looks at the firmware's pins and updates the A/D inputs once per `step()` call, so `step(0.02)` in a loop behaves like the bench; one `step(5)` does not.
* **Wait about 0.8 s after a reset before pressing Power.** The firmware takes 0.71 virtual seconds to reach standby with the Power-switch interrupt armed, and a press that starts earlier is missed when the stored power state is off or the EEPROM is blank.
* **Pass the EEPROM as bytes in tests.** `Radio()` with no argument loads and saves `state/nvram.bin`, the same file the web server uses. `system/testdata/defaults.nv` is the firmware's own defaults with the call sign `W1AW` filled in, so the prompt is skipped.
* **Runs are repeatable.** Time is counted in executed instructions, the clock chip and the GPS start at fixed dates, and the model's noise generator is seeded. Two runs of the same script gave byte-identical link logs and LCD pictures.
* **Touch coordinates** for the menus that have been walked through are in the test notes at the end of [docs/peripherals.md](docs/peripherals.md).

### The command line

`system/cosim.py` also runs by itself: it switches the radio on, runs, prints the first 80 link frames and can save the LCD.

    nix develop -c python3 system/cosim.py 6 --nvram system/testdata/defaults.nv --screenshot lcd.png
    nix develop -c python3 system/cosim.py 6 --fresh --screenshot prompt.png

| option | effect |
|---|---|
| `SECONDS` | virtual seconds to run after switching on (default 8) |
| `--screenshot PNG` | save the LCD at the end |
| `--fresh` | blank EEPROM, a new radio; nothing is saved |
| `--nvram FILE` | start from a copy of that EEPROM image; nothing is saved |
| `--main-image FILE`, `--sub-image FILE` | run a patched firmware image |

With neither `--fresh` nor `--nvram` it loads and saves `state/nvram.bin`; do not do that while the web server is running on the same checkout.

### The existing tests

    nix develop -c python3 main/t_main.py          # MAIN alone from a blank EEPROM: 9 checks
    nix develop -c python3 main/h8sx/t_insn.py     # H8SX core, instruction level: 27 checks
    nix develop -c python3 system/t_rfmodel.py     # both firmwares and the RF model: receive on A and B, adjacent channel, transmit

Each prints `ok` or `FAIL` per check and they write nothing to disk; the last takes about half a minute.
`system/t_rfmodel.py` is the best model for a new test.
There is no instruction-level test for the RX core.

## Developing firmware patches

### The images

[`ft5dr-firmware/firmware/`](ft5dr-firmware/) holds the two images as the processors load them: `FT5D_MAIN_v1.21.bin` (1 MiB, loaded at address 0) and `FT5D_SUB_v1.10.bin` (4 MiB, loaded at FFC00000).
Yaesu ships them encrypted inside the Windows updater; [ft5dr-firmware/README.md](ft5dr-firmware/README.md) describes the container and the cipher (DES in ECB mode, keyed from a time stamp in the file) and has the script that decrypts them.
The updater package itself is not in the repository; to reproduce the extraction, get `FT5D_USA_MAIN_Ver1.21_SUB_Ver1.10_Firmware_Update_2025_11.zip` from Yaesu.

### Disassembling

The development shell has binutils for both processors.

    mkdir -p work/dis
    nix develop -c h8300-elf-objdump -D -b binary -m h8300sx \
        ft5dr-firmware/firmware/FT5D_MAIN_v1.21.bin > work/dis/main.s
    nix develop -c rx-elf-objdump -D -b binary -m rx --adjust-vma=0xffc00000 \
        ft5dr-firmware/firmware/FT5D_SUB_v1.10.bin > work/dis/sub.s

`work/` is not tracked; `work/dis/main.s` and `work/dis/sub.s` are the files the component documents refer to.
These are linear sweeps of raw images, so tables and strings are decoded as if they were code (MAIN's vector table at 0 comes out as `nop` and `mov.b`); start reading at a known entry point.
MAIN's reset vector points to 0x20AC; SUB's reset code is at FFF00000 and its `main` at FFF8DFDE.
To look at one place:

    nix develop -c h8300-elf-objdump -D -b binary -m h8300sx \
        --start-address=0xf5ae --stop-address=0xf5c4 ft5dr-firmware/firmware/FT5D_MAIN_v1.21.bin
    nix develop -c rx-elf-objdump -s -b binary --adjust-vma=0xffc00000 \
        --start-address=0xfffa46d0 --stop-address=0xfffa4700 ft5dr-firmware/firmware/FT5D_SUB_v1.10.bin

`h8300-elf-strings -t x` and `rx-elf-strings -t x` find text; for SUB add FFC00000 to the file offset to get the address.

### Where things are documented

| document | what is in it |
|---|---|
| [main/README.md](main/README.md) | MAIN: memory map, vectors in use, serial channels, the SUB link as MAIN sees it, pins, keys and their codes, the A/D inputs, the EEPROM layout, the `Machine` API |
| [sub/README.md](sub/README.md) | SUB: clocks, interrupt structure, LCD controller and frame buffer, touch scan, the link as SUB sees it, the fields of the VFO screen frame, ports, the `Machine` API |
| [docs/rf-audio.md](docs/rf-audio.md) | the synthesizer registers and frequency arithmetic, DAC channels and latch bits, S-meter and squelch code, the transmit sequence, tone generation, what is not decoded |
| [docs/peripherals.md](docs/peripherals.md) | SD card traffic between the processors, the GPS command sequence, both Bluetooth module protocols |
| [docs/front-panel.md](docs/front-panel.md) | what the manuals say the radio should do: keys, key combinations, screens, bands, modes, power levels |

Addresses in those documents are for MAIN V1.21 and SUB V1.10.

### Running a modified image

Both machines take an image in their constructors (`Machine(image=bytes)` in `main/ft5dmain/machine.py`, `Machine(firmware=path)` in `sub/ft5dsub/machine.py`), and everything built on them passes it through:

    Radio(nvram=..., main_image="patched/main.bin", sub_image="patched/sub.bin")
    python3 system/cosim.py 6 --fresh --main-image patched/main.bin --sub-image patched/sub.bin --screenshot lcd.png
    python3 system/web/server.py --port 8012 --main-image patched/main.bin

`main_image` may also be the image as bytes.

### A worked example

Two one-place patches: a constant in MAIN and a string in SUB.

**Find them.**
With blank settings memory the radio comes up with band A on 145.000 MHz.
Frequencies are packed BCD in 10 Hz units, so that is `14 50 00 00`, and in the MAIN image those bytes appear at 0xF5B6 as the immediate of an instruction:

        f5b4:	7a 01 14 50 	mov.l	#0x14500000,er1
        f5b8:	00 00

The call sign prompt's text is in SUB:

     fffa46e0 6c656173 6520656e 74657220 796f7572  lease enter your

**Patch them.**
Save as `make_patch.py` in the repository root; it writes two files into `patched/` and leaves Yaesu's images alone.

```python
import os

os.makedirs("patched", exist_ok=True)

main = bytearray(open("ft5dr-firmware/firmware/FT5D_MAIN_v1.21.bin", "rb").read())
assert main[0xF5B4:0xF5BA] == bytes.fromhex("7a01 14500000")      # mov.l #0x14500000,er1
main[0xF5B6:0xF5BA] = bytes.fromhex("14550000")                    # 145.500 MHz
open("patched/main.bin", "wb").write(main)

sub = bytearray(open("ft5dr-firmware/firmware/FT5D_SUB_v1.10.bin", "rb").read())
old, new = b"Please enter your", b"Patched firmware!"              # same length
at = 0xFFFA46DF - 0xFFC00000                                       # address -> file offset
assert sub[at:at + len(old)] == old and len(new) == len(old)
sub[at:at + len(old)] = new
open("patched/sub.bin", "wb").write(sub)
```

The asserts are the point: a patch script that checks the bytes it is about to replace fails loudly on a different firmware version instead of corrupting it.

**Run them.**
Save as `try_patch.py`:

```python
import sys
sys.path.insert(0, "system")
import cosim

r = cosim.Radio(nvram=b"", main_image="patched/main.bin", sub_image="patched/sub.bin")


def run(seconds):
    for _ in range(round(seconds / 0.02)):
        assert r.step(0.02) is None


def press(key, hold=0.2, after=1.0):
    r.key(key, True); run(hold); r.key(key, False); run(after)


run(1.0); press("POWER", 1.5, 4.0)
r.sub.lcd.save("patched-prompt.png", scale=2)        # the call sign prompt, with the new text
press("F_MENU")                                      # open the keypad
r.touch(158, 57, True); run(0.15); r.touch(158, 57, False); run(0.6)      # [abc] once: "A"
press("PTT", 0.3, 3.0)                               # save
r.sub.lcd.save("patched-vfo.png", scale=2)
print(r.status()["receivers"]["A"]["hz"])            # 145500000: the synthesizer follows
assert r.status()["receivers"]["A"]["hz"] == 145_500_000
```

    nix develop -c python3 make_patch.py
    nix develop -c python3 try_patch.py

| | |
|---|---|
| <img src="docs/images/lcd-patched-prompt.png" alt="LCD: the call sign prompt with the patched text" width="400"> | <img src="docs/images/lcd-patched-vfo.png" alt="LCD: the VFO screen on 145.500 MHz" width="400"> |
| `patched-prompt.png`: the SUB patch. | `patched-vfo.png`: the MAIN patch. The last line of the script shows it reached the synthesizer too: the stand-in decodes 145.500 MHz from the PLL words. |

Two things this example teaches about the radio:

* The MAIN constant is a *default*. It is used when the firmware initialises blank settings memory, so the script starts from `nvram=b""`. On the web page, a radio that already has saved state keeps its old frequency until you use Erase memory.
* Neither firmware objected to the changed bytes in the simulator. That says nothing about whether the real radio or Yaesu's updater checks an image; see the next section.

### Debugging aids

* **Virtual time is exact and repeatable**, so a failure happens at the same instruction every time and a `print` does not disturb it.
* **The link log.** `Radio(log=True)` then `cosim.frames(r.log)`: every frame between the processors with its time. The screen MAIN wants shown is the first two bytes of its last `F0`-`F8` frame.
* **Register traces.** `python3 main/run_main.py 3 -t --fresh` and `python3 sub/run_sub.py 1 -t --no-main` print the first read and write of every on-chip register with the program counter. `run_main.py` also has `-p` (count port writes, which finds bit-banged buses) and `-i` (trace EEPROM transactions); `run_sub.py --help` lists its options. Without `--fresh`, `run_main.py` creates and uses `main/nvram.bin`.
* **Watching memory.** On MAIN, route a RAM or register address through a write hook; on SUB, record writes to a RAM range:

  ```python
  m = r.main
  m.cpu.hook(0xFFA999)                       # band A's S-meter reading (AN3)
  m.write_hooks[0xFFA999] = lambda old, new: old != new and print(
      f"[{r.now:7.3f}] FFA999 {old:02x} -> {new:02x}  pc={m.cpu.pc:06x}")

  r.sub.cpu.watch(0x8BF7)                    # the touch panel's scan state; watch(lo, hi) for a range
  # ... run ...
  count, hits = r.sub.cpu.watch_hits()       # (pc after the write, address, size, value), last 256
  ```

  The MAIN hook printed `[  6.554] FFA999 08 -> 36  pc=003410` when a signal was applied: the A/D routine at 0x33E4.
  MAIN hooks work for addresses FF0000-FFFFFF (RAM and registers).
* **Reading state.** `bytes(r.main.cpu.mem[0xFF8D26:0xFF8D30])` is the call sign in MAIN's RAM; `r.sub.cpu.peek(addr, n)` reads SUB's memory; `r.main.cpu.dump()` and `r.sub.cpu.dump()` print the registers; `r.main.nvram` is the EEPROM.
* **The board's view.** `r.board.dac`, `r.board.latch`, `r.board.pll` hold the last words MAIN sent to its DACs, output latches and synthesizers; `r.main.port_out("I")` is a port's output latch and direction.

## A worked mod: CW (Morse) transmit

[`mods/cw/`](mods/cw/README.md) is a complete firmware modification developed and tested entirely in this simulator: it adds Morse transmit to the MAIN firmware, in the spirit of the CW mods for the Quansheng UV-K5.
It has been flashed to a real FT5DR and works well there keyed from the radio's side buttons; the external key wiring is untested and nothing about its RF output has been measured ([status and flashing steps](#putting-the-cw-firmware-on-a-radio)).

<p align="center">
  <a href="docs/images/web-morse-key.png"><img src="docs/images/web-morse-key.png" alt="The Morse key card on the web front panel: key buttons, keying trace and decoded text" width="700"></a>
</p>

* **What it does.** Hold BACK for a second on the VFO screen and let go to cycle off, straight key, iambic paddle; with CW on, hold BACK and turn DIAL to set the keyer speed (5 to 50 WPM).
  The PTT line is the straight key (and the dit paddle); the DATA jack's receive line is the dah paddle; MONI and SQL double as paddles for bench use.
  The first closure starts a normal FM transmission through the firmware's own PTT handling, so band limits, busy-channel lockout and the time-out timer still apply; the mod then keys a 700 Hz tone on that carrier with the firmware's own tone generator, microphone muted, and drops back to receive after a hang time.
  What goes out is a keyed tone on FM (F2A, "MCW"): any FM receiver hears it, and the same tone at the speaker is the sidetone.
* **How it is built.** About 2.3 KiB of H8SX assembly in erased flash plus ten hooks, assembled with the dev shell's binutils and applied to a copy of Yaesu's image by a patcher that refuses if the original bytes differ.
* **How it is tested.** `nix develop -c make -C mods/cw test` builds the image and runs it in the co-simulation: messages are keyed in, the tone's on and off times at the modulator are recorded and decoded back to text, and element timing, sidetone, refusals (out of band, time-out, power-off mid-element) and the stock behaviour with CW off are all checked.
* **Try it.** `nix develop -c make -C mods/cw && nix develop -c python3 system/web/server.py --cw`, hold BACK for a second and release it, then use the Morse key card (or `/`, `[`, `]` on the keyboard) and watch the decoded text.

The two investigation notes behind it, [docs/cw-mod/tx-side.md](docs/cw-mod/tx-side.md) and [docs/cw-mod/hooks.md](docs/cw-mod/hooks.md), are a worked example of finding hook points, free space and a keying method in this firmware.

## Putting the CW firmware on a radio

**Status on hardware.** The CW mod has been flashed to a real radio, a USA FT5DR, and works well keyed from the radio's own side buttons: PTT as a straight key, MONI and SQL as the two paddles of the iambic keyer, BACK + DIAL for the speed, the tone from the speaker as sidetone, and the transmission copied as Morse on a second FM receiver. The radio kept its settings and behaves normally with CW off.
**The external key interface is untested**: no key or paddle has been wired to the microphone or DATA jack, and the wiring in [mods/cw/README.md](mods/cw/README.md#wiring-a-key) is read from the firmware, not tried.
Nothing has been measured with instruments.
[docs/flasher/hardware-log.md](docs/flasher/hardware-log.md) has the record, including one known fault (no beep when the CW mode changes).

The built image is in the repository: [`mods/cw/prebuilt/FT5D_MAIN_v1.21_cw.bin`](mods/cw/prebuilt/FT5D_MAIN_v1.21_cw.bin), Yaesu's MAIN V1.21 with the CW mod applied (20 WPM at power-on).

    sha256  d9a1d6bad09265c762f52998c73997852795355238a0cbe89b6541f1472db37c

This build sends a keyed tone on FM only. The build that was on the radio could also send a keyed carrier; that mode and its BACK + A/B switch have since been removed, and this exact image has been run in the simulator but not yet written to a radio.

Read [Before you flash anything](#before-you-flash-anything) and the mod's [limits and risks](mods/cw/README.md#limits-and-risks-on-real-hardware) first.
Writing erases MAIN before it programs it; if the write fails, the radio does not start until a complete write succeeds.
Only MAIN is written. SUB keeps Yaesu's firmware, and should be V1.10, the version this was developed against.

### What you need

* Linux with [Nix](#quick-start) and a checkout of this repository. The dev shell brings Node and pyusb.
* A plain USB A to mini-B **data** cable. A USB-serial programming cable (one that shows up as a serial port on its own) does not work.
* External DC power for the radio: the battery comes off for this.
* A pin or a small screwdriver for the program switch.
* A microSD card in the radio, for the backup.

### Steps

1. **Back up.** Save the radio's memories and settings to the microSD card (Setup Menu, SD CARD, 1 BACKUP, Write to SD). The radio that was flashed kept its settings, but Yaesu's manual says to expect an All Reset after an update.
2. **Switch the radio off and remove the battery pack** and any external power.
3. **Set the program switch to MAIN.** Lift the microSD / DATA jack cover. Behind the DATA jack is a three-position switch: with the pin, move it **up**.
4. **Connect.** Plug the USB cable into the DATA jack and the computer, then connect external power. Check that the boot device is there:

       lsusb -d 045b:0025

   If nothing is listed, check the cable (it must be a data cable) and the switch position.
5. **Start the USB bridge** in one terminal, from the checkout, and leave it running. It needs root to open the USB device; it opens `045b:0025` and nothing else:

       sudo "$(nix develop -c which python3)" flasher/usb-bridge.py

6. **Probe**, in a second terminal. This asks the chip's boot program to identify itself and erases nothing. It should name the chip `R5F61658R`:

       nix develop -c node flasher/ft5d-flash.mjs probe --main --sim 127.0.0.1:8025

   (`--sim HOST:PORT` is how the flasher reaches the bridge.) Stop here if the probe fails: nothing has been changed.
7. **Write.** The flasher checks the image, asks before erasing, erases, writes and compares the radio's own sum over the flash with the image's:

       nix develop -c node flasher/ft5d-flash.mjs write --main mods/cw/prebuilt/FT5D_MAIN_v1.21_cw.bin --sim 127.0.0.1:8025

   Do not unplug anything until it reports that the sum check passed. If it stops with an error after the erase, leave everything connected, re-enter update mode (power off and on) and run the same command again.
8. **Back to normal.** Stop the bridge (Ctrl-C). Remove power and USB, move the switch back to the **middle**, close the cover, refit the battery, switch on. The radio should start as usual with its settings. If it does not start normally, hold F MENU, A/B and BAND while switching on and confirm ALL RESET, then enter the call sign and press PTT.

### Trying it

On the VFO screen, into a dummy load or on a simplex frequency you may use:

1. Hold **BACK** for a second and let go. The "FM" label of the operating band disappears from the screen: CW is on, in straight-key mode. **PTT is now the key**: each press sends a 700 Hz tone on FM, which you hear from the speaker and any FM receiver on the frequency hears too. The radio stays in transmit between elements and drops back to receive 0.4 s after the last one.
2. Hold BACK again: iambic keyer. **MONI is the dit paddle, SQL the dah paddle**; squeeze both for alternating elements.
3. Hold BACK and turn **DIAL** to change the keyer speed, 5 to 50 WPM.
4. Hold BACK a third time to switch CW off. PTT is PTT again. CW is always off after power-on.

[mods/cw/README.md](mods/cw/README.md#using-it) has the rest, including the (untested) wiring for an external key.

### Going back to Yaesu's firmware

The same steps with `ft5dr-firmware/firmware/FT5D_MAIN_v1.21.bin` as the image, or Yaesu's own updater on Windows.
That direction has been run in the simulator only.

[flasher/README.md](flasher/README.md) has the flasher's other forms (a browser page over WebUSB, macOS, the Node `usb` package, a udev rule instead of `sudo`); none of those has been tried on a radio.
To build the image yourself instead: `nix develop -c make -C mods/cw`, which reproduces the prebuilt file byte for byte in `mods/cw/build/`.

## Before you flash anything

The simulator is a way to find out what a change does to the firmware's logic.
It is not evidence that a modified image is safe on a real radio.

* **The simulator is not the radio.** There is no schematic; every pin assignment is inferred from the firmware. Processor timing is an instruction count, not a cycle count. The H8SX core needed three fixes to run this firmware and the RX core has no instruction-level tests, so a wrong result that does not show on the screen can go unnoticed.
* **RF, audio and the DSP are stand-ins.** The RF model reports what the firmware programmed, not what a transmitter would emit. Nothing here can tell you about deviation, spurious output, power or frequency accuracy. A patch that changes anything on the transmit side must be checked on real hardware with test equipment, into a dummy load.
* **The flashing path is modelled, not emulated.** Yaesu's tool sends the image to each processor's built-in boot program over the DATA jack, with the program switch selecting the processor. [docs/flasher/](docs/flasher/protocol-main.md) describes both conversations as read from the updater, and [flasher/](flasher/README.md) is an open flasher for Linux, macOS and the browser built from that. The simulator has a behavioural model of the two boot programs (`system/bootrom.py`), written from the same reading; the boot ROMs themselves are not in any firmware image and are not emulated. The MAIN half has been used on one real radio ([hardware log](docs/flasher/hardware-log.md)): the probe and a complete write worked as read from the updater. The SUB half has not been tried on hardware.
* **You can brick it, probably not for good.** A bad or half-written image leaves a radio that does not start ([simulated](mods/cw/README.md#measured-results): dark screen, no transmission). The boot program is in ROM and is entered with the program switch, so a complete write afterwards, with Yaesu's updater or the flasher here, should recover it; recovery from a failed write has not been tried on hardware. Yaesu's manual says an update is followed by an All Reset that erases all settings: back up to microSD first.
* **Regulations and warranty.** Transmitting outside the frequencies, power or emissions your licence and the radio's certification allow is illegal in most places, and modified firmware voids the warranty. The firmware is Yaesu's copyright; distributing modified copies is a different matter from studying it.

Flashing modified firmware to a real radio is at your own risk.

## Status and limits

What works, measured against the real firmware (by the tests, the examples on this page, or the component documents where noted):

* Both firmwares boot and run without stopping; power on and off with the Power switch; standby and wake.
* First start from blank settings memory, call sign entry, the dual-band VFO screen, the function menu, the Setup Menu and the screens under it that have been visited.
* All eleven keys, both encoders, touch. The power-on key combinations reach the firmware's ALL RESET confirmation and CLONE screens.
* Receive on band A and band B: the firmware opens its squelch, lights the green LED and moves the S-meter for an on-channel signal, and ignores one 25 kHz away. Speaker audio from the stand-in carries the modulating tone.
* Transmit on band A: the firmware reprograms the synthesizer, lights the red LED and shows the power meter; the stand-in reports 145.000 MHz, 5 W and the microphone tone. Band B transmit has not been run.
* Settings memory: saved, reloaded, erased.
* SD card ([docs/peripherals.md](docs/peripherals.md)): detection, the firmware's own folder set-up (seen again while writing this page), backup to card, memory info, format, hot insert and eject.
* GPS: the firmware's start-up command sequence completes and position, time and satellites appear on its GPS screen (docs/peripherals.md). On this page's runs the GPS powered up, reported a fix and SUB forwarded sentences to MAIN.
* Bluetooth: switching on, searching and connecting against the stand-in module (docs/peripherals.md; not re-run for this page).

What to keep in mind:

* **C4FM and the DSP are not emulated.** There is no firmware for the device on MAIN's SCI1 and nothing answers there. A `c4fm` signal is a placeholder: it moves the S-meter and lights BUSY like any carrier, but is silent: the model raises the lines taken to be the modem's "digital signal detected" inputs (PA7, P2.3; inferred), and in the default AMS mode the firmware then keeps analogue audio off. Nothing is decoded; the firmware will not show a call sign or switch AMS to DN. Digital transmit is equally untested.
* **Tone squelch is not modelled.** The firmware measures CTCSS and DCS through two interrupt inputs the model does not drive, so a tone-squelched channel will not open.
* **The RF model does not know the receiver's mode.** Which lines select FM, AM, wide FM or the digital path is not decoded. The model demodulates each signal the way it is modulated, with one channel width.
* **Levels are placeholders.** The dBm-to-S-meter mapping (full scale at -90 dBm, squelch opening near -119 dBm with the defaults) and the DAC-to-watts mapping (0.3 W to 5 W) are chosen numbers. The S-meter thresholds they are compared with are the firmware's own alignment defaults.
* **Speed.** The design aims at real time, and [sub/README.md](sub/README.md) measured that on an idle machine. While this page was written, on an 8-core host shared with other work, the web server showed 0.5 to 0.8 of real time and the scripts above ran 11 virtual seconds in about 15.
* **No schematic.** Chip types (LMX2571 synthesizers, the audio A/D converter, the clock chip, the LCD controller, the processors themselves) are identified from register use; none is confirmed. Several inputs and outputs are still unexplained, and they are listed under "Open questions" in [main/README.md](main/README.md) and [sub/README.md](sub/README.md).
* **Tones through the D/A converter** (DTMF, 1750 Hz) reach the speaker in the model, but that path was tested only with injected samples, not tones the firmware generated.
* **Not modelled**: USB, the broadcast-band receiver, the 44 MHz reference case, PA temperature, external DC and charging, the camera microphone, Bluetooth audio, voice recording, the clone and firmware-update transfers.
* **Not exercised**: most Setup Menu items, APRS, WIRES-X, GM, memories beyond entering memory mode, scanning, the band scope.
* **The DATA terminal** is wired to MAIN's COM port (SCI4, 9600 baud by default). Nothing was seen on it in the runs for this page.

## Building with the flake

`flake.nix` is the only Nix interface.

**In the tree.** `nix develop` is the shell for working in the checkout: gcc, make, Python with numpy, Pillow, Unicorn and Capstone, dosfstools and mtools (for the SD card), and the cross binutils (`h8300-elf-objdump`, `rx-elf-objdump` and the rest) on `PATH`.
Enter it once, or prefix single commands with `nix develop -c`; every `python3 ...` and `make` line in this repository's documentation assumes it.
`make` at the root builds the two processor cores (`main/h8sx/libh8sx.so`, `sub/rx/librx.so`) in place.

**In the store.** Without a shell, the flake builds the same things into the Nix store:

    nix run .                                           # the web front panel (ft5dr-web)
    nix run .#cosim -- 6 --fresh --screenshot lcd.png   # ft5dr-cosim
    nix build                                           # result/bin/ft5dr-web, result/bin/ft5dr-cosim

* The installed tree is read-only, so the saved state goes to `~/.local/state/ft5dr-sim/`.
* `nix build .#h8-binutils` and `.#rx-binutils` build one of the cross binutils ([`nix/cross-binutils.nix`](nix/cross-binutils.nix)).
* Nix only sees files that are tracked by the version control system.

## Repository layout

| path | what is there |
|---|---|
| [`system/cosim.py`](system/cosim.py) | `Radio`: both processors and the stand-ins on one clock; the command-line tool |
| [`system/rfmodel.py`](system/rfmodel.py), [`system/t_rfmodel.py`](system/t_rfmodel.py) | the RF and audio stand-in, and its test against the firmware |
| [`system/peripherals.py`](system/peripherals.py) | SD card, GPS receiver and Bluetooth module stand-ins |
| [`system/web/`](system/web/) | the web front panel: `server.py`, `index.html` |
| `system/fakeradio.py` | the no-firmware stand-in behind `server.py --fake` |
| `system/testdata/defaults.nv` | an EEPROM image of the firmware's defaults with a call sign, for tests |
| [`main/`](main/README.md) | MAIN: the H8SX core (`h8sx/`), on-chip peripherals (`ft5dmain/machine.py`), the board's buses (`ft5dmain/board.py`), `run_main.py`, `t_main.py` |
| [`sub/`](sub/README.md) | SUB: the RX core (`rx/`), on-chip peripherals, LCD, SD host and link framing (`ft5dsub/`), `run_sub.py` |
| [`mods/cw/`](mods/cw/README.md) | the CW (Morse) mod for MAIN: source, tests, and the built image in `prebuilt/` |
| [`flasher/`](flasher/README.md) | firmware flasher for Linux, macOS and the browser (MAIN written on one radio from Linux; the rest untested on hardware); [`docs/flasher/`](docs/flasher/protocol-main.md) has the two boot-mode protocols; `system/bootrom.py` the simulator's stand-in boot programs |
| [`ft5dr-firmware/`](ft5dr-firmware/README.md) | the two firmware images, and how they were extracted from Yaesu's updater |
| [`docs/`](docs/) | `rf-audio.md`, `peripherals.md`, `front-panel.md`; `manuals/` (Yaesu's operating, advance and APRS manuals); `images/` (the pictures on this page) |
| [`nix/`](nix/cross-binutils.nix), `flake.nix`, `Makefile` | the build |
| `state/` | the saved settings EEPROM (not tracked) |
| `work/` | scratch: disassemblies and exploration scripts (not tracked) |

Each processor directory can also boot its processor alone; its README says how.

## Where to read more

| document | read it for |
|---|---|
| [QUICKSTART.md](QUICKSTART.md) | getting it running, first boot, things to try, troubleshooting |
| [main/README.md](main/README.md) | the MAIN processor and everything on its pins, with the evidence |
| [sub/README.md](sub/README.md) | the SUB processor, the LCD, touch and the link |
| [docs/rf-audio.md](docs/rf-audio.md) | the RF and audio hardware as the firmware shows it, and the model built on that |
| [docs/peripherals.md](docs/peripherals.md) | SD card, GPS and Bluetooth: what the firmware expects and what the stand-ins do |
| [docs/front-panel.md](docs/front-panel.md) | a digest of the manuals: what the radio is supposed to do |
| [ft5dr-firmware/README.md](ft5dr-firmware/README.md) | the updater's container and cipher |

## Firmware, manuals and borrowed code

The firmware images in `ft5dr-firmware/` and the manuals in `docs/manuals/` are Yaesu's.
They are included because the simulator is of no use without them, for the purpose of interoperability research.
This project is not affiliated with or endorsed by Yaesu.

The two processor cores are derived from the simulators in GDB, by way of the FTDX10 simulator: `sim/h8300` for MAIN and `sim/rx` (GDB 17.2) for SUB.
The unmodified upstream sources are in `main/h8sx/upstream/` and `sub/rx/upstream/`, with their original notices.
The RX sources and the H8/300 opcode table are GPL version 3 or later; the H8/300 simulator's main file, `compile.c`, carries Cygnus's older notice placing it in the public domain.
Treat the cores built from them as GPLv3.
