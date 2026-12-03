# FT5DR SUB CPU firmware update: the USB conversation

What Yaesu's Windows updater `FT5D_SUB_ver110(ENG).exe` says to the radio when the program
switch is in the SUB position, reverse-engineered from the updater binaries. Nothing here was
tested against a radio. This is a specification, not a flasher.

Every statement carries one of three labels:

* **[code `file:address`]** read out of the binary at that virtual address. `exe` is
  `FT5D_SUB_ver110(ENG).exe` (image base 0x00400000), `RFP` is `RFP_USB_VB.dll` (methods named
  as ILSpy prints them, since it is a mixed-mode .NET assembly), `RComms` is `RComms.dll`
  (image base 0x10000000), `INF` is the `hmseusb.inf` stored uncompressed inside
  `HMSEUSBDRIVER.exe`.
* **[doc ...]** from the named document.
* **[inferred]** a deduction. Nothing in the binaries proves it.

SHA-256 of the files analysed:

    436284d2700b1b9bfaecab57416f52aa82b99459aa9e12d405daff6767ad87e3  FT5D_SUB_ver110(ENG).exe
    84269ab3dd56af80a0b0e8dbe4c24f3052dc62a4e186e9045fe309042c683b12  RFP_USB_VB.dll
    09631ae5bb856bbe4e1fbfdb39a005b9d513abe2d896635c562363eb8443fb58  RComms.dll
    d936e1715610d150fa32cecbb96fced4942319d9fb395dafe5a9244794b5c262  HMSEUSBDRIVER.exe

## Summary

* The updater speaks the framed **RX64M-generation boot-mode protocol** (SOH/SOD, 16-bit
  length, command, data, checksum, ETX/ETB), not the older RX62/RX63 one. Its own state names
  say "RX64M" [code exe:0x424944..0x424a30].
* Sequence: `55` → device type `38` → endian `36` → frequency `32` → sync `00` → `50 00`
  (erase, 80 s timeout) → write `13` over FFC00000..FFFFFFFF in 4096 packets of 1024 bytes →
  `4D 00` (32-bit byte sum, compared with the image).
* The host never sends an ID-code, OFS, lock-bit, blank-check, read-back, baud-rate or reset
  command.
* Commands `50` and `4D` are not in any public description of this protocol that I found. Their
  meaning is inferred from the updater's state names, timeouts and what it does with the reply.
* On USB the DLLs use no vendor control requests for this device. They treat the first IN and
  first OUT endpoint of the device as a byte stream. The endpoint addresses are read from the
  device's descriptors at run time, so they are **not in the binaries**; see open questions.

## 1. USB level

### Identifiers

| fact | value | source |
|---|---|---|
| vendor ID | 0x045B (Renesas) | [code INF, at file offsets 0x30f2.., 0x3122ca.., 0x315472.., 0x31620e.. of `HMSEUSBDRIVER.exe`] |
| product ID | 0x0025, INF name "Generic Boot USB Direct" | [code INF `HmseUsb.DeviceDesc5`]; Yaesu's manual p.13 tells the user to look for exactly that name [doc Yaesu `FT5DR_DE_MAIN_SUB_Firmware_Ver_Up_Manual_ENG_2409-E.pdf`] |
| other PIDs the same driver binds | 000A "FDM", 000B "CE 2148", 000C "CE 3664", 000D "USB Direct", 823F "E8Direct", 8236 "E8a" (64-bit INF only) | [code INF] |
| Windows driver | `HmseUsb.sys`, class "Renesas USB Development Tools", GUID {4E95F166-78F1-4c09-A93C-0EF5ACB45B4A} | [code INF] |

The DLLs do not check VID or PID. `RComms` opens `\\.\HmseUsb0` .. `\\.\HmseUsb31`, that is,
whatever devices the kernel driver has claimed, and offers them in a "Select USB Device" dialog
[code RComms:0x10002510, 0x100020d0; strings at 0x10022040, 0x1002204c]. So 045B:0025 is what
the INF and Yaesu's manual say, not something the updater enforces.

That the SUB position shows the *same* PID as the MAIN position is **[inferred]** from the
manual ("the same USB driver will be installed"); the manual's Device Manager check is described
for the MAIN position only. The INF would also bind the other PIDs above.

### Which DLL does what

    exe  --LoadLibrary/GetProcAddress-->  RFP_USB_VB.dll  --LoadLibrary "RComms.dll", QueryInterface-->  RComms.dll  --CreateFile/DeviceIoControl-->  HmseUsb.sys

`RFP_USB_VB.dll` (a Renesas Flash Programmer V2 component, C++/CLI; this is why the manual asks
for .NET 3.5 and the VC++ 2008 runtime) exports six functions. The exe resolves them by name
[code exe:0x402c90] and calls five of them through thunks at exe:0x402be0..0x402c20:

| export | signature | behaviour | source |
|---|---|---|---|
| `Open_RE` | `HRESULT Open_RE(void)` | loads `RComms.dll`, gets `IHCommsDevice3`, sets config string `<INTERFACE\|USB><BUSID\|0>`, enumerates ports, opens the first port whose type field is 1, then `Sleep(500)`. If the first enumeration fails it calls `IHCommsDevice3` vtable slot +44 once and retries; that this slot is the "Select USB Device" dialog of Yaesu's manual steps 9-10 is **[inferred]**. 0 = success | [code RFP `CRFP_USB_MyIF.Open`, `LoadUSBDriverLibrary`, `CUSB_Operation.Connect`/`OpenLink`/`GetAvailablePort`/`SetConfigString`] |
| `SetTimeout_RE` | `HRESULT SetTimeout_RE(DWORD recv_ms)` | stores the receive timeout. A send timeout of 3000 is passed along and ignored | [code RFP `SetTimeout_RE`, `CRFP_USB_MyIF.SetTimeout`] |
| `WriteData_RE` | `HRESULT WriteData_RE(BYTE *buf, DWORD len)` | queues `len` bytes for the OUT endpoint and returns; 0 = success | [code RFP `CUSB_Operation.WriteBuffer`; RComms:0x10008ac0] |
| `ReadData_RE` | `HRESULT ReadData_RE(BYTE *buf, DWORD len)` | busy-polls "bytes available" until `len` bytes are buffered or `GetTickCount()` passes start + timeout, then copies exactly `len` bytes. Timeout with nothing received = failure (0x80004005) plus a message box | [code RFP `CUSB_Operation.ReadBuffer`; RComms:0x10008a40, 0x10008a60] |
| `Close_RE` | `HRESULT Close_RE(void)` | closes the port, frees `RComms.dll`, `Sleep(500)` | [code RFP `CRFP_USB_MyIF.Close`] |
| `GetConfigInfo_RE` | `HRESULT GetConfigInfo_RE(char out[256])` | resolved but never called by the exe | [code exe:0x402c90; no thunk for slot +0x0c] |

### Endpoints, transfers, control requests

* `RComms` picks a device class by `idProduct`: 0x8236, 0x000A..0x000C and 0x823F get subclasses
  that issue vendor control requests (bmRequestType 0x40); **every other PID, including 0x0025,
  gets the base class, which issues none** [code RComms:0x100076a0; base vtable 0x1001d3c0;
  vendor requests only in 0x10001000, 0x10001080, 0x100013d0, 0x10001760, which are reachable
  only through vtables 0x1001dd3c, 0x1001dd90, 0x1001dce8].
* On open the base class asks the driver for the device descriptor (IOCTL 0x80002000), the
  configuration descriptor (IOCTL 0x80002004, up to 0x400 bytes) and string descriptors (IOCTL
  0x80002014, language 0x0409) [code RComms:0x10009ea0, 0x10009ee0, 0x10009e50]. On the bus
  these are standard GET_DESCRIPTOR requests **[inferred]**; what else `HmseUsb.sys` does
  (SET_CONFIGURATION, interface selection) was not examined.
* It then walks the endpoint descriptors that follow the first interface descriptor, requires
  at least two, and pairs the n-th IN endpoint with the n-th OUT endpoint into "port" n. It
  looks only at the direction bit of `bEndpointAddress` and at `wMaxPacketSize`; it never looks
  at the transfer type or the endpoint number [code RComms:0x10002a30, 0x10002b00].
  `RFP` uses the first complete port [code RFP `GetAvailablePort`].
  **So the endpoints are: first IN endpoint and first OUT endpoint of interface 0.**
* Reading: a background thread keeps a 0x1000-byte read pending on the IN pipe (IOCTL
  0x80002018 + 4 × pipe index) and appends what arrives to a 1 MiB ring buffer
  [code RComms:0x10009120, 0x10001cf0, 0x10008700]. The exe consumes that buffer one byte at a
  time. The device's replies are therefore a plain byte stream; packet boundaries carry no
  meaning.
* Writing: a second thread sends queued bytes on the OUT pipe (IOCTL 0x80002090 + 4 × pipe
  index) in chunks of **at most 0x400 bytes** [code RComms:0x100093d0, 0x10001d50]. A 1030-byte
  data packet therefore goes out as a 1024-byte transfer followed by a 6-byte transfer. Whether
  the driver appends a zero-length packet after the 1024-byte transfer is unknown.
* Timeouts (receive only, per byte read, set with `SetTimeout_RE`):
  2000 ms after open [code exe:0x405168]; 80000 ms just before sending command `50`
  [code exe:0x403dc0]; back to 2000 ms just before sending the write command `13`
  [code exe:0x403f1e]. It stays 2000 ms for all data packets and for the `4D` reply.

Interface class, endpoint numbers, transfer types and packet sizes are not in any of the
binaries. For orientation only: the RX64M hardware manual describes the USB boot interface in
section 63.10.2 "Boot Mode (USB Interface)" [doc Renesas R01UH0377, RX64M Group User's Manual:
Hardware; I did not obtain the text]. Take the real values from `lsusb -v` on a radio.

## 2. The boot-mode conversation

### Framing

All multi-byte fields are big-endian.

    command packet (host → MCU):   01  LNH LNL  CMD  data...  SUM  03
    data packet    (either way):   81  LNH LNL  CMD  data...  SUM  03 | 17
    status packet  (MCU → host):   81  00  01   RES  SUM  03          (RES = CMD: accepted)
    error packet   (MCU → host):   81  00  02   RES  ERR  SUM  03     (RES = CMD | 0x80)

* `LN` = number of bytes in CMD + data. `SUM` = two's complement of the 8-bit sum of
  LNH, LNL, CMD and data [code exe:0x403c50 and the other builders; receive check exe:0x403850
  state 4].
* Last byte is 03 (ETX), or 17 (ETB) on a data packet that is followed by more data packets
  [code exe:0x403f50, `(-(more) & 0x14) + 3`].

How the exe receives [code exe:0x403850]: it reads one byte.
If it is 01 or 81 it reads LNH, LNL, then LN bytes, then SUM (verified; mismatch = failure
0xA2), then one more byte which is stored but **not** checked. If the first byte is C1 it is
returned as a one-byte message. Any other first byte is returned as a one-byte message with
value 00. A message longer than 0x100 bytes is a failure.

Handlers look only at byte 3 (RES) and, where noted, at the length field. They do not check the
first byte (01 vs 81) or the last.

### Sequence for a full update

`H:` is host to radio, `D:` radio to host. Bytes in hex. The D lines are what the handlers
accept; the exact reply bytes are computed from the framing rules, not observed.

| # | direction and bytes | handler / notes | source |
|---|---|---|---|
| 0 | open USB, receive timeout 2000 ms, decrypt image into RAM, start worker thread | failure: error 0xA0 | [code exe:0x4050b0, 0x4084d0] |
| 1 | H: `55` | sent immediately, with no preceding `00` bytes on USB (the serial path sends `00` first; the USB path skips that state) | [code exe:0x404d30, 0x4058e0, 0x404210] |
| 2 | D: `C1` | anything else: error 0xA3 | [code exe:0x406870] |
| 3 | H: `01 00 01 38 C7 03` (device type) | | [code exe:0x403c00] |
| 4 | D: `81 00 01 38 C7 03` → H: sends the same 6 bytes back | taken when RES = 38 and LN = 1. State unchanged | [code exe:0x4068d0] |
| 5 | D: `81 00 19 38` + 24 data bytes + SUM `03` | taken when RES = 38 and LN ≠ 1. Saves four big-endian u32 from packet offsets 0x0C, 0x10, 0x14, 0x18. The first 8 data bytes (device type code) are ignored: **the updater does not check what chip it is talking to** | [code exe:0x4068d0] |
| 6 | H: `01 00 02 36 01 C7 03` (endian) | data byte = trailer field `endian` (= 1) | [code exe:0x403c50, 0x406980] |
| 7 | D: `81 00 01 36 C9 03` | only RES = 36 is checked | [code exe:0x406a40] |
| 8 | H: `01 00 09 32` A[4] B[4] SUM `03` (frequency) | A = the u32 saved from offset 0x0C of step 5, B = the u32 from offset 0x14, sent back unchanged | [code exe:0x403cc0, 0x406aaa] |
| 9 | D: `81 00 01 32 CD 03` → H: sends the same 6 bytes back | RES = 32 and LN = 1 | [code exe:0x406af0] |
| 10 | D: `81 LNH LNL 32` data SUM `03` | RES = 32 and LN ≠ 1. Data ignored | [code exe:0x406af0] |
| 11 | H: `01 00 01 00 FF 03` (sync) | | [code exe:0x403d70] |
| 12 | D: `81 00 01 00 FF 03` | RES = 00 | [code exe:0x406bc0] |
| 13 | receive timeout := 80000 ms. H: `01 00 02 50 00 AE 03` | data byte is the constant 0 | [code exe:0x403dc0, 0x406bc0] |
| 14 | D: `81 00 01 50 AF 03` | RES = 50. State name "RX64M wait erase" | [code exe:0x406c70] |
| 15 | receive timeout := 2000 ms. H: `01 00 09 13 FF C0 00 00 FF FF FF FF 29 03` (write) | start = low 32 bits of trailer `start` (FFC00000), end = low 32 bits of trailer `end` (FFFFFFFF) | [code exe:0x403e50, 0x406ce5] |
| 16 | D: `81 00 01 13 EC 03` | RES = 13 | [code exe:0x406d40] |
| 17 | H: `81 04 01 13` + 1024 image bytes + SUM + `17` (last packet: `03`) | 1030 bytes. Offset starts at 0 and rises by 0x400 | [code exe:0x403f50, 0x403bb0] |
| 18 | D: `81 00 01 13 EC 03` | repeat 17 and 18 until offset = image size: 4096 packets | [code exe:0x406d40] |
| 19 | H: `01 00 02 4D 00 B1 03` | sent on the status reply to the last data packet. Data byte is the constant 0 | [code exe:0x4040a0, 0x406db3] |
| 20 | D: `81 00 01 4D B2 03` → H: sends the same 6 bytes back | RES = 4D and LN = 1 | [code exe:0x406e10] |
| 21 | D: `81 00 05 4D` S[4] SUM `03` | RES = 4D and LN ≠ 1. S (big-endian u32 at packet offset 4) must equal the sum of all image bytes mod 2^32. For v1.10 that is `17 4A 96 42`. Mismatch: error 0xAF | [code exe:0x406e10, 0x403730] |
| 22 | close USB, "Firmware Update is complete." | no further bytes are sent: no reset, no exit command | [code exe:0x404da3, 0x408370] |

Steps 4, 9 and 20 (the MCU first sends a status packet and the host returns it verbatim before
the data packet arrives) match an independent open-source programmer for these chips, which
does the same for `38` and `32` and names the 24 bytes of step 5 as TYP[8], OSA[4], OSI[4],
CPA[4], CPI[4] [doc hirakuni45/RX on GitHub, `rxprog/protocol_base.hpp` and
`rx64m_protocol.hpp`; a third-party implementation, not Renesas documentation]. With those
names, step 8 sends OSA and CPA, which that source treats as the maximum input-clock and
maximum system-clock frequencies; it sends 16 MHz and 120 MHz itself. The handlers accept the
data packet directly too, so a flasher should handle both orders.

After every message it handled the worker sleeps 10 ms, then reads the next one
[code exe:0x404d94].

### Errors, retries, delays

* **There are no retries on the USB path.** Any failure ends the worker, closes USB and shows
  "Power is not turned on or cable is disconnected. Please check it. (H'xx,H'yy)" where xx is
  the handler's return value and yy the stored error code [code exe:0x404dd3, 0x4083d0].
* Error packet (RES = CMD | 0x80, that is B8, B6, B2, 80, D0, 93, CD): yy = packet byte 4, xx =
  RES [code exe: each handler, e.g. 0x406cc2].
* Host-side codes for yy [code exe]: A0 could not open or start (0x4084d0); A1 `WriteData_RE`
  failed; A2 read failed, timed out or bad SUM (0x404dcb); A3 unexpected RES (or not C1 at step
  2); AF sum mismatch at step 21.
* The third-party source above lists MCU error codes C1 packet error, C2 checksum error, C3
  flow error, D0 address error, DA protection error, DB ID mismatch, DC serial programming
  disabled, E0 not blank, E1 erase error, E2 program error, E3 verify error
  [doc hirakuni45/RX `protocol_base.hpp`]. The updater does not interpret them.
* Delays: 500 ms inside `Open_RE` and `Close_RE` [code RFP]; 10 ms after each handled message.

### What the updater does and does not do

| question | answer | source |
|---|---|---|
| device code / name selected | none. There is no device-select command in this protocol, and the type code in the `38` reply is ignored | [code exe:0x4068d0] |
| endianness | sends `36 01`. In the third-party source 0 = big, 1 = little | [code exe:0x406980]; [doc hirakuni45/RX] |
| clock / frequency | echoes two values from the MCU's own `38` reply; nothing hard-coded, nothing from the trailer | [code exe:0x406a40] |
| bit rate (`34`) | never sent on the USB path | [code exe: no builder for 34 in the RX64M states] |
| ID-code protection | not handled at all. No `2C` (authentication mode), no `30` (ID check). If the MCU demanded an ID the update would fail with an error packet | [code exe: RX64M states 0x406870..0x406e10 send only 38, 36, 32, 00, 50, 13, 4D] |
| erase | one command, `50 00`. No address or block list is sent, so what gets erased is decided by the MCU. "The whole code flash" is **[inferred]** from the state name, the 80 s timeout and the fact that a full-range write follows without any other erase | [code exe:0x403dc0] |
| areas written | only FFC00000..FFFFFFFF, the 4 MiB code flash. No data flash | [code exe:0x406ce5] |
| option-setting memory (ID code, OFS0/1, MDE, lock bits) | no command touching it is sent (`28`, `48`, `1C`, `51` in the third-party source). In the v1.10 image FFFFFF80..FFFFFFCF holds ordinary vectors (D5 17 FA FF repeated), not option data, which fits a chip that keeps its option settings outside the code flash. Whether `50 00` clears any of it is unknown | [code exe]; image bytes at offset 0x3FFF80; [doc hirakuni45/RX] |
| blank check | none | [code exe] |
| verify | only the `4D` sum compare. No read-back | [code exe:0x406e10] |
| all-0xFF pages | written like any other. The exe has an "is this block all FF, skip it" helper (0x403a10) but only the H8 state handlers (0x405d20, 0x405de0) call it | [code exe] |
| page size and order | 1024 bytes, ascending from FFC00000, one write command for the whole range | [code exe:0x406d0c, 0x403f50] |

## 3. The resource trailer

`RES_UPDATE_INFO` is 0x400078 bytes [code exe resource directory; exe:0x407850 copies 0x10001E
dwords]. The exe uses it as one struct [code exe:0x407440 default constructor]:

| resource offset | `*_trailer.bin` offset | type | v1.10 value | use | source |
|---|---|---|---|---|---|
| 0x000000 | n/a | u32 | 0x67E60F0B | time_t; formatted `%Y%m%d%H%M%S` (UTC) it is the DES key string | [code exe:0x404fc0] |
| 0x000004 | n/a | 0x400000 bytes | | DES ciphertext of the image | [code exe:0x40503c] |
| 0x400004 | 0x04 | u32 | 0x00400000 | image size: progress bar, end of write loop, length for the sum | [code exe:0x403730, 0x403bb0] |
| 0x400008 | 0x08 | u64 | 0x00000000FFC00000 | write start address (low 32 bits sent) | [code exe:0x406ce5] |
| 0x400010 | 0x10 | u64 | 0x00000000FFFFFFFF | write end address (low 32 bits sent) | [code exe:0x406ce5] |
| 0x400018 | 0x18 | u32 | 1 | transport: 0 = COM port, 1 = USB via `RFP_USB_VB.dll` | [code exe:0x4050d6, 0x403b17] |
| 0x40001C | 0x1C | char[25] | "FT5DR/E(SUB)" | shown in the UI | [code exe:0x408087] |
| 0x400035 | 0x35 | char[11] | "English" | shown in the UI | [code exe:0x40809a] |
| 0x400040 | 0x40 | char[11] | "1.10" | shown in the UI | [code exe:0x4080ad] |
| 0x40004C | 0x4C | u32 | 0 | 1 = use the Japanese texts and font | [code exe:0x402e1a, 0x408381] |
| 0x400050 | 0x50 | u16 | 7 | target type. 7 selects the RX64M state machine; 0 selects a generic one and every other value the one whose states are named "H8S/2370" (5 and 6 are tested for inside it) | [code exe:0x40597e, 0x4035d8] |
| 0x400052 | 0x52 | u16 | 0 | parameters for the other target types; unused for 7 | [code exe:0x404292, 0x4045fd] |
| 0x400054 | 0x54 | u32 | 0 | same | [code exe:0x404616] |
| 0x400058 | 0x58 | 16 bytes | 0 | ID code sent with command `60`, by the H8 state machine only | [code exe:0x4046d0, called from 0x405c30] |
| 0x400068 | 0x68 | u32 | 0x20B | byte length of resource `RES_START_DLG` (instructions text) | [code exe:0x407901] |
| 0x40006C | 0x6C | u32 | 0x1AC | byte length of resource `RES_END_DLG` | [code exe:0x40797c] |
| 0x400070 | 0x70 | u32 | 1 | data byte of the endian command `36` | [code exe:0x406980] |
| 0x400074 | 0x74 | u32 | 0 | not referenced | [code exe: no access] |

Two corrections to what the repository currently says:

* The "u32 0x0BDB85C3" at the start of `FT5D_SUB_v1.10_trailer.bin` is **not a trailer field**.
  It is the last four bytes of the ciphertext (resource offsets 0x400000..0x400003). The
  trailer proper starts at 0x400004 with the size and is 0x74 bytes long.
* `FT5D_SUB_v1.10_body.enc` starts with `0B 0F E6 67`, the timestamp, so it is resource bytes
  0..0x3FFFFF: it includes the 4-byte header and lacks the last 4 ciphertext bytes. The
  decrypted `FT5D_SUB_v1.10.bin` is not affected if it was produced from the whole resource
  (`tools/ft5d_decrypt.py` slices `res[4:4+len]`); its last 8 bytes are a plausible vector pair
  ending in the reset vector FFC00000.

Checks on the image before writing: **none**. The exe decrypts 0x400000 bytes (the length is a
constant in this build, not the trailer field) and only tests that the decrypt routine returned
0 [code exe:0x404fc0, 0x4092e0]. There is no checksum, signature or model check of the image,
and none against the radio. The only integrity check is the MCU's sum at step 21, after
everything has been written.

## 4. Outside the boot protocol

* The updater does not talk to running radio firmware. With transport = 1 the only I/O is the
  conversation above; the COM-port code in the exe is not reached [code exe:0x404c84, 0x4050d6].
* It sends nothing after the sum reply, so it does not trigger the "All Reset" that Yaesu's
  manual says happens at the next power-on [code exe:0x404da3]. What does trigger it is
  radio-side and not visible here. The image contains no USB descriptors and uses no USB
  registers [searched `FT5D_SUB_v1.10.bin` for device descriptors and for 5B 04 25 00;
  `sub/README.md`], so the device the PC sees in the SUB position is not implemented by the SUB
  application firmware; that it is the MCU's built-in USB boot firmware is **[inferred]**.
* The manual's procedure around it: power off, battery and DC removed, switch to SUB (lower)
  position, USB cable to the DATA jack, then DC in. About 90 s for SUB
  [doc Yaesu update manual pp. 17-21].

## 5. Open questions

1. **Endpoint addresses, transfer types, max packet size, interface class.** Not in the
   binaries. Needs `lsusb -v` with the switch in the SUB position. The same capture would
   confirm the PID.
2. **What `50 00` and `4D 00` really are.** Not found in the third-party command list for this
   protocol, and I found no Renesas document that lists the RX64M boot commands. "Erase the
   code flash" and "32-bit byte sum of the code flash" are inferences. Unknown: what the data
   byte 00 selects, whether `50` also touches data flash or option-setting memory, how long it
   really takes.
3. **What the MCU does when ID protection is set** or serial programming is disabled. The
   updater has no path for it.
4. **The second packet of the `32` exchange** (step 10): the updater ignores its content.
5. **Whether the status-then-echo steps (4, 9, 20) actually occur** on this chip. The code
   accepts both orders; the third-party implementation says they occur for `38` and `32`.
6. **`HmseUsb.sys` behaviour** at device start (configuration selection, zero-length packets
   after full-size transfers). The driver binary is inside `HMSEUSBDRIVER.exe`'s InstallShield
   cabinet and was not unpacked.
7. **Which state the MCU is left in** and what causes the All Reset on next boot.
8. **The chip identity** is not confirmed by this work. The protocol family fits RX64M/RX71M
   and the updater's strings say "RX64M", but the updater never looks at the type code the MCU
   returns.
