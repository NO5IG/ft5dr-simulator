# FT5DR MAIN CPU firmware update: the USB conversation

What Yaesu's Windows updater `FT5D_MAIN_ver121(USA).exe` says to the radio when it rewrites the
MAIN CPU (Renesas H8SX/1668R group), reverse-engineered statically from the updater and its two
DLLs. Nothing here was observed on a wire or on a radio; nothing was executed.

Every statement carries one of three marks:

* **[code `file:address`]** read from the binary at that address (addresses are virtual addresses
  as loaded; `exe` image base 0x00400000, `RComms.dll` image base 0x10000000).
* **[doc]** from Renesas *H8SX/1668R Group, H8SX/1668M Group Hardware Manual*, REJ09B0412-0200,
  Rev. 2.00 (Sep. 24, 2008), section 25 "Flash Memory" (25.8.2 "USB Boot Mode", 25.13 "Standard
  Serial Communications Interface Specifications for Boot Mode"). **[manual]** is Yaesu's
  `FT5DR_DE_MAIN_SUB_Firmware_Ver_Up_Manual_ENG_2409-E.pdf`.
* **[inferred]** a conclusion drawn from the above, not read directly.

Binaries analysed (first 16 hex digits of SHA-256):

| Name used here | File | SHA-256 prefix |
|---|---|---|
| `exe` | `FT5D_MAIN_ver121(USA).exe` | `e5c4bdf84e117b91` |
| `RFP_USB_VB.dll` | same directory | `84269ab3dd56af80` |
| `RComms.dll` | same directory | `09631ae5bb856bbe` |
| `HMSEUSBDRIVER.exe` | same directory | `d936e1715610d150` |

## 0. Summary

* The updater speaks the standard Renesas boot-mode protocol of [doc] 25.13 to the MCU's mask-ROM
  USB boot program. It never talks to the running radio firmware.
* Sequence: `55` → `20` → `10` → `21` → `11` → `27` → `3F` → `06` → `40` (erases everything) → `43`
  → `50` per non-blank page, ascending → `50 FFFFFFFF` → `4B`, compare sum → close.
* The page size is whatever the device answers to `27`. [doc] says 128 bytes for this MCU, not 256.
* Clock parameters come from the resource trailer: 16.00 MHz, both multipliers 1, clock mode
  hard-coded to 1.
* The image is not checked in any way before writing. The only verification is the device's
  32-bit user-MAT byte sum against the sum of the image the updater just sent.
* Bytes go raw over one bulk OUT and one bulk IN endpoint. No control requests are issued by the
  application layer for this device.

## 1. USB level

### 1.1 Who does what

| Layer | Role | Evidence |
|---|---|---|
| `exe` | Decrypts the image, runs the boot-protocol state machine, one worker thread | [code exe:0x004048A0, 0x00404420] |
| `RFP_USB_VB.dll` | Thin C++/CLI wrapper exporting six functions; loads `RComms.dll` | [code RFP_USB_VB.dll, managed methods named below] |
| `RComms.dll` | Renesas (HEW/FDT) comms library; opens the kernel driver's device, buffers bulk IN/OUT | [code RComms.dll:0x10001B10 etc.] |
| `HmseUsb.sys` | Renesas kernel driver installed by `HMSEUSBDRIVER.exe`; **not analysed** | [code HMSEUSBDRIVER.exe, embedded INF] |

The exe does not import the DLL statically. It calls `LoadLibraryA("RFP_USB_VB.dll")` and
`GetProcAddress` for `Open_RE`, `GetConfigInfo_RE`, `SetTimeout_RE`, `WriteData_RE`,
`ReadData_RE`, `Close_RE` [code exe:0x00402900]. `GetConfigInfo_RE` is resolved but has no call
wrapper in the exe (wrappers exist only for the other five, 0x00402850–0x00402890) [code].

Exported functions of `RFP_USB_VB.dll` (all return 0 on success, 0x80004005 on failure)
[code RFP_USB_VB.dll, exports `Open_RE` RVA 0x1690, `Close_RE` 0x1720, `SetTimeout_RE` 0x17C0,
`WriteData_RE` 0x1850, `ReadData_RE` 0x18E0, `GetConfigInfo_RE` 0x1A10]:

| Export | Arguments | Behaviour |
|---|---|---|
| `Open_RE()` | none | `LoadLibraryW("RComms.dll")`, call its export `QueryInterface(IID_IHCommsDevice3 = {BE404848-BA0D-415F-8F82-544674729CF1})`, set config string `<INTERFACE\|USB><BUSID\|0>`, enumerate ports, take the first port whose type field is 1, open it, then `Sleep(500)` (`CRFP_USB_MyIF.Open`, `CUSB_Operation.OpenLink/Connect/GetAvailablePort/SetConfigString`) |
| `SetTimeout_RE(u32 recv_ms)` | receive timeout | Stores `recv_ms`. A send timeout of 3000 is passed along but discarded (`CRFP_USB_MyIF.SetTimeout`) |
| `WriteData_RE(u8 *buf, u32 n)` | | One `IHPort::Write(buf, n, &written)`; fails only if that call fails (`CUSB_Operation.WriteBuffer`) |
| `ReadData_RE(u8 *buf, u32 n)` | | Polls `IHPort` "bytes available" in a busy loop until `>= n` or `GetTickCount()` passes start + timeout, then reads exactly `n`. Fails on timeout with nothing buffered or on a short read (`CUSB_Operation.ReadBuffer`) |
| `Close_RE()` | none | Close port, `FreeLibrary`, `Sleep(500)` (`CRFP_USB_MyIF.Close`) |
| `GetConfigInfo_RE(char *out)` | 256-byte buffer | Returns `USB\|Busid:%s\|Product:%s`; unused by the exe |

How the exe uses them [code]:

* Open: `Open_RE()`, then `SetTimeout_RE(2000)` [exe:0x00404911–0x00404923].
* Every transmit is one `WriteData_RE(buf, len)` holding one whole command [exe:0x004037F0].
* Every receive is `ReadData_RE(buf + i, 1)`, **one byte at a time** [exe:0x004034D0, 0x00403530].
* `SetTimeout_RE(10000)` immediately before sending `40` [exe:0x00403E80];
  `SetTimeout_RE(2000)` immediately before sending `43` [exe:0x00404020].
* `Close_RE()` when the worker thread ends, success or failure [exe:0x00404420 tail].

### 1.2 Device identity

* **VID 0x045B, PID 0x0025.** The INF inside `HMSEUSBDRIVER.exe` binds `HmseUsb.sys` to
  `USB\VID_045B&PID_0025` with the name `"Generic Boot USB Direct"`, device class
  `"Renesas USB Development Tools"` (class GUID `{4E95F166-78F1-4C09-A93C-0EF5ACB45B4A}`)
  [code HMSEUSBDRIVER.exe, plain-text INF at file offsets 0x30F37E, 0x31246E, 0x3155FB, 0x3163B2;
  64-bit copy has `DriverVer=07/07/2009,1.1.9.0`]. [manual] p.13 says the radio must appear as
  "Generic Boot USB Direct" under "Renesas USB Development Tools". So the radio in MAIN program
  mode enumerates as 045B:0025 **[inferred]**: the pairing of that name with that ID is from
  the INF. No `VID_`/`PID_` string for 0025 exists in the exe or either DLL, and the code path
  the updater uses compares no PID against 0x0025 [code RComms.dll:0x100076A0, 0x10002700].
* The same INF also lists 045B:000A "FDM", 000B "CE 2148", 000C "CE 3664", 000D "USB Direct",
  823F "E8Direct", 8236 "E8a" [code]. Those are other Renesas tools, not the radio.
* `RComms.dll` does not filter on VID/PID on this path. It tries `\\.\HmseUsb0` …
  `\\.\HmseUsb31` (`CreateFileA`, format `\\.\%s%lu` with `"HmseUsb"`) and lists whatever opens
  [code RComms.dll:0x10002510, 0x10001B10]. With the config string above it shows its own
  "Select USB Device" dialog [code RComms.dll:0x100020D0], which is step 9–10 of [manual] p.20.
* `RComms.dll` picks a device subclass by PID: 0x8236, 0x823F and 0x000A–0x000C get subclasses
  that send vendor control requests (`bmRequestType 0x40`, `bRequest` 0x00, 0x0B, 0x0D). Any other
  PID, including 0x0025, keeps the base class, which sends **no** control requests
  [code RComms.dll:0x100076A0; base vtable 0x1001D3C0; control-transfer helper 0x10002BF0 is
  called only from 0x10001000, 0x10001080, 0x100013D0, 0x10001760, all subclass methods].

### 1.3 Endpoints and packets

| Item | Value | Mark |
|---|---|---|
| Speed | USB 2.0 full speed | [doc] Table 25.7 |
| EP0 | control, 8 bytes | [doc] Table 25.7 |
| Configuration | 1, interface 0, alternate setting 0 | [doc] Table 25.7 |
| Host → device | EP1, bulk OUT, 64 bytes | [doc] Table 25.7 |
| Device → host | EP2, bulk IN, 64 bytes | [doc] Table 25.7 |
| Endpoint addresses | 0x01 and 0x82 | [inferred] from "EP1 (out)", "EP2 (in)" |
| Interface class | not stated anywhere I could read | open question |

`RComms.dll` does not hard-code any of this. It reads the device descriptor (IOCTL 0x80002000,
18 bytes) and configuration descriptor (IOCTL 0x80002004, up to 0x400 bytes), walks the endpoint
descriptors, and pairs the first IN with the first OUT endpoint into one "port", recording
`bEndpointAddress` and `wMaxPacketSize` [code RComms.dll:0x10009EA0, 0x10009EE0, 0x10002A30,
0x10002B00]. A re-implementation should do the same rather than trust the table.

Data path in `RComms.dll` [code]:

* A reader thread keeps one overlapped read of **0x1000 bytes** pending on the IN pipe
  (IOCTL `0x80002018 + 4 × pipe index`) and appends whatever arrives to a 1 MiB ring buffer
  [RComms.dll:0x10009120, 0x10008FE0, 0x10001CF0, 0x10008700].
* A writer thread drains a 1 MiB ring buffer in chunks of **at most 0x400 bytes** per write
  (IOCTL `0x80002090 + 4 × pipe index`) [RComms.dll:0x100093D0, 0x10001D50].
* Bytes are passed through unchanged: no header, length prefix or padding is added on either
  side [RComms.dll, same functions].

So on the wire each boot-mode command is one bulk OUT transfer (a 6 + pagesize byte programming
command fits in one 0x400 chunk for page sizes up to 1018), and each response arrives as one or
more short bulk IN packets **[inferred]**. Whether `HmseUsb.sys` itself adds anything (for
example a zero-length packet after a transfer that is a multiple of 64 bytes) is unknown. No
command the updater sends for a 128- or 256-byte page is a multiple of 64 bytes long, so the
question does not arise for this sequence **[inferred]**.

### 1.4 Timeouts and delays

| What | Value | Mark |
|---|---|---|
| Per-byte receive timeout, default | 2000 ms | [code exe:0x0040491C] |
| Per-byte receive timeout while waiting for the answer to `40` | 10000 ms | [code exe:0x00403E9B] |
| Per-byte receive timeout from `43` onward | 2000 ms | [code exe:0x0040403B] |
| Delay after open, after close | 500 ms each | [code RFP_USB_VB.dll `CRFP_USB_MyIF.Open/Close`] |
| Delay between `06` to `3F` and the confirming `06` | 30 ms | [code exe:0x00405B40] |
| Delay between response-handling iterations | 10 ms | [code exe:0x00404420] |

No send timeout is enforced by the exe or `RFP_USB_VB.dll` [code]; what `RComms.dll` and the
driver do when a write stalls was not traced.

The 10 s limit applies to the whole-chip erase. It is the updater's value, not a documented bound
on erase time; a re-implementation may want to be more generous **[inferred]**.

## 2. The boot-mode conversation

### 2.1 Framing rules the updater applies

Transmit: each command is built in a local buffer and sent with one `WriteData_RE`
[code exe:0x004037F0].

Checksum: every multi-byte command ends with a SUM byte chosen so that all bytes including SUM add
to 0 mod 256 [code exe:0x00403940, 0x00403C20, 0x00403D50, 0x00403DA0; doc 25.13(2)].

Receive [code exe:0x00403530]: read one byte, then decide by its value how many more to read:

| First byte | Further bytes read |
|---|---|
| `00`, `06`, `16`, `26`, `E6` | none |
| `30`–`37`, `5B`, `5F` | 1 size byte `n`, then `n` bytes, then 1 SUM byte |
| `80`, `BF`, `C0`, `C3`, `D0`, `D8`, `E0`, `FF` | 1 byte (error code) |
| anything else (this includes `90`, `91`) | keep reading single bytes until a read times out |

* Each successful byte adds 1 to the returned count and each failed read subtracts 1
  [code exe:0x004034D0]. If the first byte times out the count is −1 and the update aborts with
  internal code 0xA2 [code exe:0x00404550–0x004045C3]. There is no retry of a timed-out read.
* **The SUM byte of a response is never verified** [code: no handler in 0x00405190–0x00405FF0
  sums its input].
* The handler for the current state receives (buffer, count). Handlers distinguish "one byte" from
  "two or more" with `count < 2`.

Error convention [code, every handler]: on an unexpected response the handler stores the second
received byte (if any) as the detail code, the first byte becomes the result code, and the worker
thread stops, closes the port, and posts window message 0x8002. The UI shows
`"%s (H'%02X,H'%02X)"` with those two codes [code exe:0x00407440]. Internal codes used in place of
device bytes: 0xA0 open failed [exe:0x00407608], 0xA1 `WriteData_RE` failed, 0xA2 read failed,
0xAF sum mismatch [exe:0x00405869].

### 2.2 Ordered sequence

All for trailer protocol type 6 with the USB flag set, which is what the MAIN updater carries
(section 3). State names are the strings the exe attaches to each state object; the "H8S/2370"
prefix is just the developers' label for this state family [code exe:0x00401B10–0x00402110].

| # | Host sends | Expected reply | On reply | Handler |
|---|---|---|---|---|
| 0 | (open port, `SetTimeout_RE(2000)`, decrypt image) | | | [code exe:0x004048A0, 0x004047B0] |
| 1 | `55` | `E6` | go to 2 | sent at 0x00403A00 from 0x004050B0; reply handled at 0x00405190 |
| 2 | `20` supported device inquiry | `30 size ndev nchar code[4] name… SUM` | device code := the 4 bytes at reply offset 4..7 (first device listed) | 0x00403C00; 0x004058B0 |
| 3 | `10 len code… SUM` device selection | `06` | go to 4. Reply `90 11` (SUM error): resend step 3, no limit | 0x00403C20; 0x00405220 |
| 4 | `21` clock mode inquiry | `31 …` | reply content ignored; mode := 1 because type is 6 | 0x00403D30; 0x004059B0 |
| 5 | `11 01 01 ED` clock mode selection | `06` | go to 6. Reply `91 11`: resend step 5, no limit | 0x00403D50; 0x00405300 |
| 6 | `27` programming unit inquiry | `37 02 hi lo SUM` | page size := `hi<<8 \| lo` | 0x00403D80; 0x00405A60 |
| 7 | `3F 07 04 80 06 40 02 01 01 EC` new bit rate selection | `06` | go to 8. Reply `BF 24`: resend with the next lower rate (see 2.3) | 0x00403DA0; 0x00405B40 |
| 8 | (wait 30 ms) `06` confirmation | `06` | go to 9 | 0x00403920; 0x00405CA0 |
| 9 | (`SetTimeout_RE(10000)`) `40` transition to programming/erasing state | `06` | go to 10. `26` is treated like `06`. `16` starts the ID-code path (2.5) | 0x00403E80; 0x004053E0 |
| 10 | (`SetTimeout_RE(2000)`) `43` user MAT programming selection | `06` | go to 11 | 0x00404020; 0x004054D0 |
| 11 | `50 a3 a2 a1 a0 data[pagesize] SUM` for each non-blank page | `06` after each | next page. First reply only: `D0 11` resends the current page (2.4) | 0x00403940; 0x004054D0, 0x00405590 |
| 12 | `50 FF FF FF FF B4` end of programming | `06` | go to 13. Reply `D0 11`: resend step 12 | 0x00403BB0; 0x00405710 |
| 13 | `4B` user MAT sum check | `5B 04 s3 s2 s1 s0 SUM` | compare (2.6); equal = success | 0x00404060; 0x00405800 |
| 14 | (`Close_RE`) | | UI: "Firmware Update is complete." | 0x00404420; 0x004073E0 |

Meaning of each command and response is as in [doc] 25.13(3), (5), (8); the bytes and order are
[code].

Not sent at any point [code: no sender exists in 0x00403900–0x00404080 for these]: `22`
multiplication ratio inquiry, `23` operating frequency inquiry, `24`/`25` MAT information, `26`
erase block inquiry, `4F` status inquiry, `4D`/`4C` blank check, `52` memory read, `42`/`4A` user
boot MAT commands. `48`/`58` (erase selection, block erase) and `60` exist only on the ID-code
path (2.5).

### 2.3 Field computation

**Step 3, device selection** [code exe:0x00403C20, 0x004058B0]. The 4 code bytes are copied from
the `30` reply into a zero-filled 16-byte field, and `len` is the C string length of that field,
so `len` is 4 unless the code contains a zero byte. [doc] says the code is 4 ASCII characters and
size is fixed at 4. The updater does not compare the code or the product name with anything: it
selects whatever the device lists first. **The actual device code and product name are unknown**
until someone reads them from a radio.

**Step 5, clock mode** [code exe:0x004059B0, 0x00403D50]. For protocol type 6 the mode is the
constant 1; for other types it would be the first mode byte of the `31` reply. Bytes:
`11 01 mode SUM` with `SUM = -(0x12 + mode)`, so `11 01 01 ED`. [doc] 25.13(3)(c): mode H'01 means
"MD_CLK = 1 (16 MHz input)".

**Step 7, new bit rate selection** [code exe:0x00403DA0, 0x00405A60]:

| Byte | Value | Source |
|---|---|---|
| 0 | `3F` | constant |
| 1 | `07` | constant (size) |
| 2–3 | bit rate / 100, big-endian | table at exe:0x00424688: 115200, 57600, 38400, 19200, 9600, 4800, 2400, 0. Start index for type 6 is 0, so `04 80` |
| 4–5 | input frequency, big-endian | trailer u16 at resource offset 0x100042 (stored little-endian `40 06` = 0x0640 = 1600 = 16.00 MHz) |
| 6 | `02` | constant (number of multiplication types) |
| 7 | multiplication ratio 1 | low byte of trailer u32 at 0x100044 = `01` |
| 8 | multiplication ratio 2 | for type 6 the same byte = `01` (other types: that u32 divided by 2) |
| 9 | SUM | `-(0x48 + bytes 2..8)` = `EC` |

On `BF 24` ("bit rate selection error") the handler advances to the next table entry and resends;
after the index passes 7 it gives up [code exe:0x00405B40]. Any other `BF xx` is fatal. Over USB
the bit rate has no physical meaning; the command is still sent because the boot program expects
the selection sequence **[inferred]**. The 30 ms pause and confirming `06`/`06` follow [doc]
Figure 25.26.

**Step 11, programming** [code exe:0x00403940, 0x00403710, 0x004038B0, 0x00403230]:

* Address starts at 0 for type 6 and is sent big-endian in 4 bytes. Image offset and address are
  equal throughout.
* Page size is the value from step 6, used as-is (stack buffer allows up to 2047 data bytes).
  [doc] 25.13(8)(c) calls the command "128-byte programming" and says the size is the one from
  the programming unit inquiry, so expect `37 02 00 80` from this MCU **[inferred from doc]**.
* Data is `pagesize` bytes straight from the decrypted image. `SUM = -(sum of the 5 + pagesize
  preceding bytes)`.
* Order is strictly ascending from offset 0.
* **All-0xFF pages are skipped, not sent**: before each send the updater tests the page and, if
  every byte is 0xFF, just advances address and offset by one page [code exe:0x00403710].
* Programming ends when the offset equals the trailer size field (0x100000) exactly
  [code exe:0x00403710, 0x004038B0], then step 12.
* For the v1.21 image: 4022 of 8192 pages are non-blank at 128 bytes (2011 of 4096 at 256 bytes)
  [computed from `FT5D_MAIN_v1.21.bin`].

### 2.4 Retries

Complete list [code]:

* `90 11` after step 3, `91 11` after step 5: resend the same command, unlimited
  [exe:0x0040523A, 0x0040531A]. Both replies fall in the "anything else" receive class, so each
  costs one full receive timeout before it is recognised **[inferred]** from 2.1.
* `BF 24` after step 7: next lower bit rate [exe:0x00405B40].
* `D0 11` after step 12: resend the terminator [exe:0x0040572A].
* `D0 11` after a page in step 11: resend that page, but only when the reply was delivered by the
  worker loop, i.e. for the first page after `43` or after a previous resend. Inside the handler's
  own send/receive loop (every later page) the reply is tested only for `06`; anything else is
  fatal [code exe:0x00405600–0x00405651, 0x004056BF].
* Everything else is fatal on first occurrence. There is no reconnect and no restart.

Nothing is delayed between pages beyond waiting for each `06` [code exe:0x00405600 loop].

### 2.5 The ID-code branch (probably never taken on this MCU)

If the reply to `40` is `16`, the updater sends `60 10` + 16 bytes from trailer offset 0x100048 +
SUM, expects `26`, then sends `48`, expects `06`, then block erases `58 01 nn SUM` for
nn = 0, then 22…29, then `58 01 FF A8`, each answered by `06`, then continues at step 10
[code exe:0x004053E0, 0x00403EC0, 0x00405D50, 0x00405DE0, 0x00405E70, 0x00405F60, 0x00403FF0].

`16`, `26` and `60` are not in [doc] 25.13. They look like the ID-code protection exchange of
other Renesas families, kept because the exe is a generic "firmware_updater" shared between
products **[inferred]**. The 16 ID bytes in the MAIN trailer are all zero [code, trailer].

### 2.6 Erase, blank check, verify

* **Erase**: implicit. [doc] 25.13(5): on `40` the boot program erases the user MAT and user boot
  MAT and only then answers `06`. [doc] 25.8.2: "all user MAT are automatically erased". The
  updater sends no erase command on the normal path [code].
* **Blank check**: none [code].
* **Verify**: sum check only, no read-back [code exe:0x00405800, 0x004033B0]. The updater computes
  the unsigned 32-bit sum of every byte of the decrypted image over the trailer size
  (0x100000 bytes, blank pages included) and compares it with the big-endian u32 at reply bytes
  2..5 of `5B`. Mismatch = failure 0xAF. For v1.21 the expected value is `0x0AA9E123`
  [computed], i.e. reply `5B 04 0A A9 E1 23 SUM`. This matches only because the user MAT is the
  same 1 MiB as the image and skipped pages stay 0xFF after erase **[inferred]**.

### 2.7 Incidental behaviour (not needed by a re-implementation)

* The worker thread is created and raised to `THREAD_PRIORITY_TIME_CRITICAL` (15); on the `40`
  reply the process asks for priority class 0x100 [code exe:0x00404964–0x00404974, 0x004053E0].
* The page handler calls `SetThreadPriorityBoost(GetCurrentProcess(), TRUE)` and, if that returns
  non-zero, appends `"12:true\n"` to a file `dbg.txt` in the current directory
  [code exe:0x0040559B–0x004055EB]. Leftover debug code.
* The exe also contains an older echo-style protocol (states "Wait writer size echo back" …) and a
  COM-port transport (opened at 19200 baud). They are selected by trailer type 0 and USB flag 0
  respectively and are unreachable with the MAIN trailer [code exe:0x00404420, 0x004048CC,
  0x004050B0 branch at 0x0040514E].

## 3. The resource trailer and image checks

The PE resource `HTML/RES_UPDATE_INFO` is 0x100060 bytes and is copied whole into a heap block
[code exe:0x004068D0–0x00406968]. Layout, with offsets from the start of the resource:

| Offset | Size | Value (MAIN v1.21) | Meaning and use | Mark |
|---|---|---|---|---|
| 0x000000 | 4 | `41 D2 C3 68` | `time_t`; formatted `%Y%m%d%H%M%S` (UTC) to make the DES key | [code exe:0x004047B0] |
| 0x000004 | 0x100000 | ciphertext | decrypted to the image; the length is the constant 0x100000, not the size field | [code exe:0x004047B0] |
| 0x100004 | 4 | 0x00100000 | image size: progress range, end-of-programming test, sum length | [code exe:0x004033B0, 0x00403710] |
| 0x100008 | 4 | 1 | transport: 1 = USB via `RFP_USB_VB.dll`, 0 = COM port | [code exe:0x004048C2] |
| 0x10000C | 25 | `FT5DR(MAIN)` | model, shown in the main dialog only | [code exe:0x004070A0] |
| 0x100025 | 11 | `USA` | region, shown only | [code exe:0x004070A0] |
| 0x100030 | 12 | `1.21` | version, shown only | [code exe:0x004070A0] |
| 0x10003C | 4 | 0 | UI language: 0 selects the English strings, otherwise a second string set (not decoded) and, when 1, a different font | [code exe:0x00402A60, 0x00406250] |
| 0x100040 | 2 | 6 | protocol type (0 legacy echo protocol, 5 and 6 boot-mode variants) | [code exe:0x004050B0, 0x00405A60, 0x004059B0] |
| 0x100042 | 2 | 0x0640 | input clock for `3F`, MHz × 100 = 16.00 MHz | [code exe:0x00403DA0] |
| 0x100044 | 4 | 1 | multiplication ratio for `3F` (both ratios for type 6) | [code exe:0x00403DA0] |
| 0x100048 | 16 | all zero | ID code for the `60` command (2.5) | [code exe:0x00403EC0] |
| 0x100058 | 4 | 0x20A | byte length of the `RES_START_DLG` text resource | [code exe:0x00406981] |
| 0x10005C | 4 | 0x1AC | byte length of the `RES_END_DLG` text resource | [code exe:0x004069FC] |

Notes on the fields the task asked about:

* **`ft5dr-firmware/firmware/FT5D_MAIN_v1.21_trailer.bin` starts 4 bytes too early.** It is
  resource bytes 0x100000–0x10005F, so its first u32 `0x11B0BD15` is not a field at all: it is
  the last 4 bytes of the ciphertext. The final cipher block is `FB 0A 8D CB 15 BD B0 11`, the
  same block that repeats through the encrypted all-0xFF tail of the image [code: decrypt reads
  0x100000 bytes from offset 4; verified against the resource bytes]. It is not a checksum. The
  real trailer is that file from its offset 4. (Likewise `…_body.enc` is resource bytes
  0–0xFFFFF, i.e. it includes the timestamp and lacks the last 4 cipher bytes; the decrypt tool
  itself slices correctly from offset 4.)
* **`06 00 40 06 01 00 00 00`** (file offset 0x40) = protocol type 6, input clock 16.00 MHz,
  multiplier 1. The suspicion that 0x0640 is 16.00 MHz is **confirmed**. The unit is MHz × 100,
  i.e. 10 kHz [code + doc 25.13(3)(k)].
* **`0A 02 00 00 AC 01 00 00`** (file offset 0x58) = lengths of the two instruction texts shown
  before and after the update. They match the sizes of those resources (0x20A, 0x1AC)
  [code + PE resource directory]. Not device parameters.

Checks on the image before writing: **none** [code]. Specifically:

* No checksum, CRC, signature or magic is tested on the ciphertext or the plaintext. `FindResource`
  failing is the only resource error handled [exe:0x0040693A].
* Model, region and version strings are only displayed. Nothing is read from the radio to compare
  them with; the device code from `20` is echoed back unexamined (2.3).
* The decrypt routine's return value is the only gate [exe:0x0040492A].

So Yaesu's tool would write a modified image without complaint, provided the resource is
re-encrypted with the key derived from its own timestamp and the size stays 0x100000
**[inferred]**. A re-implementation needs none of the trailer except, as constants, the three
clock values: mode 1, 16.00 MHz, ratios 1 and 1.

## 4. Radio-side activity outside the boot protocol

* The updater does not contact the running firmware. The only device I/O in USB mode is the
  sequence in section 2, all through the five `RFP_USB_VB.dll` wrappers, all inside one thread
  [code exe:0x00404420; wrappers 0x00402850–0x00402890 have no other callers that send data].
* Entering the boot program is a hardware matter: the user moves the program switch to MAIN and
  applies external power [manual] pp.12, 18–19. [doc] 25.8.2 gives the conditions for USB boot
  mode as mode pins MD3–MD0 = 0010 with PM2 = 1 (Figure 25.9); that the switch drives exactly
  these pins is **[inferred]**. [doc] also says PM3 selects self/bus power and PM4 drives the D+
  pull-up, and that the USB module needs 48 MHz.
* The updater sends nothing after the sum check: no reset, no jump, no "exit boot mode"
  [code exe:0x00405800 sets the done flag; the thread then only closes the port]. The radio stays
  in the boot program until the user removes power and returns the switch to centre.
* **All Reset is not triggered by the updater.** After success the exe only displays the
  `RES_END_DLG` text, whose steps include "6. Perform ALL RESET." [code exe:0x004073E0; resource
  text]. [manual] p.21 step 16 says "turn the power ON. All-reset will be executed", which reads
  as the firmware doing it by itself on first boot. Whether the firmware detects a fresh flash,
  or the user must hold the key combination, cannot be determined from the updater.

## 5. Open questions

Things this analysis could not establish. None is filled in with a guess above.

1. **Actual descriptors of the radio in boot mode.** VID/PID rest on the INF name match;
   endpoint numbers and sizes rest on [doc] Table 25.7; interface class/subclass/protocol and
   string descriptors are unknown. `lsusb -v` with the switch in the MAIN position settles all of
   it. ([manual] p.13 mentions Windows mislabelling the device "Renesas USB1653 USB Boot Mode
   Device" with the wrong driver; where that string comes from is unknown.)
2. **Device code and product name** returned to `20`, and how many devices are listed. The
   updater uses the first one blindly.
3. **Programming unit** returned to `27`. Expected 128 from [doc]; the updater accepts anything.
4. **Clock modes** returned to `21`. The updater ignores the reply and selects 1.
5. **Whether `3F` with ratios 1/1 at 16.00 MHz is what the boot ROM wants over USB**, or merely
   what it tolerates. It is what Yaesu sends; [doc] describes the checks only for the serial case.
6. **Real erase time** for the `40` step versus the 10 s timeout.
7. **`HmseUsb.sys` behaviour**: not unpacked from the InstallShield cabinet, not analysed. Unknown
   whether it does anything beyond SET_CONFIGURATION and plain bulk transfers.
8. **Short-packet / ZLP expectations of the boot ROM** for transfers that are an exact multiple of
   64 bytes. Not exercised by the updater's command sizes.
9. **Does the boot ROM ever answer `16` or `26` to `40`?** [doc] lists only `06` and `C0 51`.
10. **What causes All Reset after the update** (section 4).
11. **Trailer string field widths** (25/11/12) are read from the constructor's zeroing pattern
    [code exe:0x004064E0], not from any parser; only the start offsets are certain.
12. **EXP and CHN updaters** were not examined; their trailers may differ in region string only,
    or in more.
