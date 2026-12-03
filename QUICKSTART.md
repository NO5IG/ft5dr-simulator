# Quick start

A simulator of the Yaesu FT5DR that runs the radio's real firmware on two emulated processors.
You get the radio's own LCD, menus, keys, knobs and touch screen, with stand-ins for the RF and audio hardware, the SD card, the GPS receiver and the Bluetooth module.

Everything below was run on x86-64 Linux with [Nix](https://zero-to-nix.com/) installed.
If you do not have Nix, get it with the [Determinate Nix Installer](https://github.com/DeterminateSystems/nix-installer):

    curl -fsSL https://install.determinate.systems/nix | sh -s -- install

It sets Nix up with flakes enabled, so the `nix develop` and `nix run` commands below need no further configuration.

## 1. Run it

The short way, from the repository root:

    nix run .
    # then open http://127.0.0.1:8011/

That builds the simulator into the Nix store and starts the web front panel.
Saved settings go to `~/.local/state/ft5dr-sim/`.

To work in the tree instead, build the two processor cores once (about ten seconds):

    nix develop -c make

`nix develop` is the flake's development shell: compiler, make, Python with the modules the simulator needs, the SD-card tools, and disassemblers for the radio's two processors (built once, then cached).
Nothing is installed; you run from the checkout, and saved settings go to `state/` in it.
Every command after this runs inside that shell.
Either prefix each with `nix develop -c`, or enter it once with `nix develop`.

    python3 system/web/server.py
    # then open http://127.0.0.1:8011/

| option | effect |
|---|---|
| `--port N`, `--host H` | where to listen (default 127.0.0.1:8011) |
| `--signal HZ:DBM[:MOD[:TONE_HZ]]` | a signal on the air at start, e.g. `145000000:-90:fm:1000` |
| `--sd DIR` | present a directory as the microSD card |
| `--off` | leave the radio switched off at start |
| `--main-image FILE`, `--sub-image FILE` | run a patched firmware image |
| `--fake` | a stand-in radio with no firmware, for working on the page |

## 2. First boot

The page shows a drawing of the radio with the live LCD in it.
The radio switches itself on.
The first time, with no saved settings, the firmware writes its defaults and shows:

    ---CALLSIGN INPUT---
    Please enter your
    Callsign.
    (Max 10 letters)

1. Click **F MENU** (or press `F`). A keypad appears.
2. Click the letter keys on the LCD. They are multi-tap: `abc` once is A, twice is B. `123` switches to digits and `ABC` back to letters; the arrow keys move the cursor.
3. Click **PTT** on the left side of the radio (or press Space) to save.

You are now on the dual-band screen: band A on 145.000 MHz, band B on 433.000 MHz, both FM.
The call sign and everything else you change are kept in `state/nvram.bin` and loaded again on the next start.

## 3. Things to try

* **Keys.** Click a key to press it. Hold the mouse button for the press-and-hold function: F MENU held for over a second opens the Setup Menu. BACK leaves a menu.
* **Knobs.** Scroll over DIAL to change frequency in 5 kHz steps, or use the arrows beside the knob. With the function menu showing, DIAL steps 1 MHz.
* **Receive a signal.** In **RF signal generators**, tick Gen 1 (145 MHz, -90 dBm, FM tone). The A LED goes green and the S-meter fills. Set the level to -100 and the meter drops to 7; untick it and the squelch closes.
* **Hear it.** Click **Listen** in the Speaker card: with the signal generator on the tuned frequency you hear its tone, and key presses beep.
* **Transmit.** Set the Microphone source to "tone" and hold PTT. The A LED goes red, the LCD shows the power meter, and the **Transmit monitor** card shows band, frequency, power, deviation and tone.
* **Function menu.** F MENU, then touch a tile; `FWD` goes to the second page.
* **SD card.** Type a directory into the microSD card box and press Insert. The SD icon appears on the status bar within a few seconds, and the firmware creates its folders (`FT5D/`, `FT5D_MEMORY-CH/`, `PHOTO/`, `QSOLOG/`, `VOICE/`) in that directory.
* **A new radio again.** **Erase memory (new radio)** in the Power card blanks the settings and brings back the call sign prompt.
* **Power-on key combinations.** Choose one under the Power card and press **Restart holding keys**: All Reset shows `ALL RESET?` with OK and CANCEL, Clone mode shows `CLONE` with RECEIVE and SEND.
* **Several keys at once.** Shift-click a key to latch it down; click it again to release it.

Keyboard: Space PTT, `F` F MENU, `A` A/B, `B` BAND, `G` GM/X, `V` V/M, `U` PMG, Esc BACK, `M` MONI, `S` SQL, `P` Power, up/down DIAL, right/left VOL.

## 4. The command line

`system/cosim.py` switches the radio on, runs it for a number of virtual seconds, prints the first frames exchanged between the two processors and can save the LCD:

    # a new radio: the call sign prompt
    python3 system/cosim.py 6 --fresh --screenshot prompt.png

    # the firmware's defaults with a call sign already entered: the VFO screen
    python3 system/cosim.py 6 --nvram system/testdata/defaults.nv --screenshot lcd.png

`--fresh` and `--nvram FILE` save nothing.
Without either, `cosim.py` uses the same `state/nvram.bin` as the web server, so do not run it that way while the server is up.

## 5. From Python

    import sys; sys.path.insert(0, "system")
    import cosim

    r = cosim.Radio(nvram=open("system/testdata/defaults.nv", "rb").read())

    def run(seconds):
        for _ in range(round(seconds / 0.02)):
            assert r.step(0.02) is None

    run(1.0)
    r.key("POWER", True); run(1.5); r.key("POWER", False); run(4.0)     # switch on
    r.key("F_MENU", True); run(0.2); r.key("F_MENU", False); run(1.0)   # function menu
    r.sub.lcd.save("menu.png", scale=2)
    r.turn("DIAL", 1); run(1.0)                                         # 1 MHz up while the menu shows
    print(r.status()["receivers"]["A"]["hz"])                           # 146000000

The README has a longer example that puts a signal on the air, checks the squelch and S-meter and keys the transmitter ([Testing the radio from scripts](README.md#testing-the-radio-from-scripts)), the table of everything `Radio` offers, and a worked firmware patch ([Developing firmware patches](README.md#developing-firmware-patches)).

## 6. The tests

    python3 main/t_main.py
    python3 main/h8sx/t_insn.py
    python3 system/t_rfmodel.py

## Troubleshooting

* `python3: command not found`: you are outside the shell; use `nix develop`.
* `cannot open shared object file` (`libh8sx.so` or `librx.so`): step 1's `make` was not run in this checkout.
* `Address already in use`: another server is on port 8011; give `--port`.
* `mkfs.fat` or `mcopy` not found when inserting an SD card: you are outside `nix develop` (it has dosfstools and mtools).
* The LCD stays dark: the radio is off. Hold the Power key (lowest on the left side, or `P`) for over a second.
* The VFO screen shows no frequency digits: the saved settings are from an older, faulty build ([main/README.md](main/README.md#eeprom) explains). Use **Erase memory (new radio)**, or stop the server and delete `state/nvram.bin`.
* No sound after pressing Listen: turn VOL one click.
* The page's status line says `stopped: MAIN CPU stopped ...` or `SUB CPU stopped ...`: a processor core hit something it could not run; the message has the address. **Reset** in the Power card starts the radio again.

What is real and what is a stand-in, and what does not work, is in [README.md](README.md#what-is-real-and-what-is-a-stand-in).
