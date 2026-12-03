# Yaesu FT5D firmware extraction & decryption

Source: `FT5D_USA_MAIN_Ver1.21_SUB_Ver1.10_Firmware_Update_2025_11.zip`
(Yaesu "Firmware Updater", internal project `firmware_updater_v1.350`).

## Result

| File | Size | SHA-256 | Notes |
|------|------|---------|-------|
| `firmware/FT5D_MAIN_v1.21.bin` | 1 MiB | `701c8394…a3b6` | **Decrypted** MAIN CPU image (Renesas H8SX/1658R) |
| `firmware/FT5D_SUB_v1.10.bin`  | 4 MiB | `56fcb452…e527` | **Decrypted** SUB CPU image (Renesas RX64M class; UI/APRS) |
| `firmware/*_body.enc`          | —    | —       | Raw DES-ECB ciphertext as shipped |
| `firmware/*_trailer.bin`       | —    | —       | Plaintext metadata trailer |

Validation: MAIN entropy 6.34→4.21, 52% `0xFF` erased flash, valid H8SX interrupt
vector table (reset = `0x20AC`). SUB entropy 6.85→3.91, real menu strings
(`BAND SCOPE`, `APRS DESTINATION`, `CALLSIGN (APRS)`…), full CTCSS tone + DCS tables.

## How the updater stores firmware

Each `FT5D_*_ver*.exe` embeds the image as PE resource `HTML / RES_UPDATE_INFO`:

```
[ 4 bytes  little-endian time_t ]   <- also the decryption key material
[ N bytes  DES-ECB ciphertext   ]   <- N = 0x100000 (MAIN) or 0x400000 (SUB)
[ trailer: u32 size, u32 flags, model string, region, version, params ]
```

The host updater decrypts the body and streams **plaintext** to the radio via the
Renesas serial boot-mode protocol (the MCU itself does no decryption).

The chips are identified from the registers each firmware uses, not from markings:
MAIN's boot program names the chip `R5F61658R`, an H8SX/1658R ([hardware log](../docs/flasher/hardware-log.md); the
register map had pointed at the closely related 1668R, see [main/README.md](../main/README.md#the-chip)), SUB an
RX64M-class part mapped at `0xFFC00000` ([evidence](../sub/README.md)). An earlier
version of this file called MAIN an H8S/2370; that was a guess and is wrong.

## The cipher (reversed from the exe)

* Custom **bit-sliced DES, ECB mode**, implemented in the updater's `.text`
  (`FUN_00407980` core; `FUN_00408350` block loop; `FUN_004082c0`/`FUN_00407850`
  key schedule; top-level `FUN_004047b0`).
* **Key = the embedded 4-byte timestamp formatted as `YYYYMMDDHHMMSS` in UTC**,
  then run through the updater's key-schedule construction.
  * MAIN: `0x68C3D241` → `20250912075649`
  * SUB:  `0x67E60F0B` → `20250328025259`

## Reproducing

`tools/ft5d_decrypt.py` emulates the updater's *own* key-schedule and decrypt
functions with Unicorn (no re-implementation of the cipher), so it is byte-exact.

```
nix shell --impure --expr 'with import <nixpkgs> {}; python3.withPackages(ps: [ps.unicorn ps.pefile])' \
  -c python3 -I tools/ft5d_decrypt.py <updater.exe> <RES_UPDATE_INFO> <out.bin> <0x100000|0x400000>
```

The script reads the timestamp from the resource header, derives the UTC key
string, and runs `FUN_004082c0` + `FUN_00408350`. (Function addresses are the
MAIN v1.21 updater's; the SUB updater shares the same cipher tables.)
