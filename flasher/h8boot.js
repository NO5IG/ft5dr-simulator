// FT5DR MAIN CPU: firmware write through the boot mode of the H8SX/1668R-group MCU.
//
// The conversation is the one Yaesu's updater has (docs/flasher/protocol-main.md), with two
// differences: response checksums are verified, and nothing is sent blind (every inquiry reply
// is checked before the command that erases the flash).
//
// `io` is a byte pipe:  io.write(Uint8Array) -> Promise,  io.read(n, timeoutMs) -> Promise<Uint8Array>
// (exactly n bytes, or it rejects).  See transport-*.js.

export const MAIN_SIZE = 0x100000;

const ERRORS = {
  0x11: "checksum error", 0x21: "device code does not match", 0x22: "clock mode does not match",
  0x24: "bit rate not selectable", 0x25: "input frequency out of range", 0x26: "multiplication ratio error",
  0x27: "operating frequency out of range", 0x29: "block number error", 0x2A: "address error",
  0x2B: "data length error", 0x51: "erase error", 0x52: "not blank", 0x53: "programming error",
  0x54: "selection error",
};

export class BootError extends Error {}

const hex = (bytes) => Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join(" ");
const sumByte = (bytes) => (-bytes.reduce((a, b) => a + b, 0)) & 0xff;
const withSum = (bytes) => Uint8Array.from([...bytes, sumByte(bytes)]);

/** The unsigned 32-bit sum of every byte: what the boot program's sum check reports. */
export function byteSum(image) {
  let s = 0;
  for (let i = 0; i < image.length; i++) s = (s + image[i]) >>> 0;
  return s;
}

/** Refuse things that cannot be MAIN firmware.  Returns a list of problems (empty = plausible). */
export function checkMainImage(image) {
  const problems = [];
  if (image.length !== MAIN_SIZE) problems.push(`the image is ${image.length} bytes; MAIN's flash is ${MAIN_SIZE}`);
  if (image.length >= 4) {
    const reset = ((image[0] << 24) | (image[1] << 16) | (image[2] << 8) | image[3]) >>> 0;
    if (reset < 0x400 || reset >= MAIN_SIZE || reset & 1)
      problems.push(`the reset vector is 0x${reset.toString(16)}, not an address inside the image (Yaesu's is 0x20ac)`);
    else if (image[reset] === 0xff && image[reset + 1] === 0xff)
      problems.push(`the reset vector 0x${reset.toString(16)} points at erased flash`);
  }
  return problems;
}

class Conversation {
  constructor(io, log) { this.io = io; this.log = log || (() => {}); this.timeout = 2000; }

  /** Send a command and read one response: ACK (0x06), a sized response, or an error pair. */
  async command(bytes, what, { timeout = this.timeout, quiet = false } = {}) {
    await this.io.write(bytes);
    const first = (await this.io.read(1, timeout))[0];
    let reply;
    if (first === 0x06 || first === 0xe6) reply = Uint8Array.of(first);
    else if (first & 0x80 && first !== 0xe6) {
      const code = (await this.io.read(1, this.timeout))[0];
      if (!quiet) this.log(`${what}: sent ${hex(bytes.slice(0, 12))}${bytes.length > 12 ? " ..." : ""}, error ${hex([first, code])}`);
      const e = new BootError(`${what}: the boot program answered error ${hex([first, code])}` +
        (first === 0x80 ? " (command not accepted in this state)" : ERRORS[code] ? ` (${ERRORS[code]})` : ""));
      e.response = first; e.code = code;
      throw e;
    } else {
      const size = (await this.io.read(1, this.timeout))[0];
      const rest = await this.io.read(size + 1, this.timeout);
      reply = Uint8Array.from([first, size, ...rest]);
      if (reply.reduce((a, b) => a + b, 0) & 0xff)
        throw new BootError(`${what}: bad checksum in the response ${hex(reply)}`);
    }
    if (!quiet) this.log(`${what}: ${hex(bytes.slice(0, 12))}${bytes.length > 12 ? " ..." : ""}  ->  ${hex(reply)}`);
    return reply;
  }

  async expect(bytes, want, what, opts) {
    const r = await this.command(bytes, what, opts);
    if (r[0] !== want) throw new BootError(`${what}: expected ${hex([want])}, got ${hex(r)}`);
    return r;
  }
}

/**
 * Everything up to, but not including, the bit-rate selection and the command that erases the
 * flash: safe to run on a radio whose firmware you want to keep.  The commands and their order
 * are Yaesu's (start, device inquiry and selection, clock mode inquiry and selection,
 * programming unit inquiry).  With `extended`, further inquiries follow that Yaesu's updater
 * never sends; they are documented by Renesas, but untried on this radio.
 * Returns what the boot program said about itself.
 */
export async function probeMain(io, { log, extended = false } = {}) {
  const c = new Conversation(io, log);
  await c.expect(Uint8Array.of(0x55), 0xe6, "start");
  const dev = await c.expect(Uint8Array.of(0x20), 0x30, "supported device inquiry");
  const devices = [];
  for (let p = 3, n = dev[2]; n > 0 && p < dev.length - 1; n--) {
    const len = dev[p];
    devices.push({ code: dev.slice(p + 1, p + 5), name: String.fromCharCode(...dev.slice(p + 5, p + 1 + len)) });
    p += 1 + len;
  }
  if (!devices.length) throw new BootError("the boot program lists no device");
  const info = { devices: devices.map((d) => ({ code: hex(d.code), name: d.name })), deviceCode: hex(devices[0].code), product: devices[0].name };
  await c.expect(withSum([0x10, 4, ...devices[0].code]), 0x06, "device selection");
  const modes = await c.expect(Uint8Array.of(0x21), 0x31, "clock mode inquiry");
  // 31 size count mode...: as a real radio answers (31 03 02 00 01); a reply without the count is read as before
  info.clockModes = Array.from(modes[2] === modes[1] - 1 ? modes.slice(3, 2 + modes[1]) : modes.slice(2, 2 + modes[1]));
  if (!info.clockModes.includes(1))
    throw new BootError(`the boot program does not offer clock mode 1 (it offers ${info.clockModes}); refusing to go on`);
  await c.expect(withSum([0x11, 1, 1]), 0x06, "clock mode selection");
  const unit = await c.expect(Uint8Array.of(0x27), 0x37, "programming unit inquiry");
  info.pageSize = (unit[2] << 8) | unit[3];
  if (extended)
    for (const [cmd, key, what] of [[0x22, "multipliers", "multiplication ratio inquiry"], [0x23, "frequencies", "operating frequency inquiry"],
      [0x25, "userArea", "user MAT information inquiry"], [0x26, "eraseBlocks", "erase block information inquiry"]]) {
      try { info[key] = hex((await c.expect(Uint8Array.of(cmd), cmd + 0x10, what)).slice(2, -1)); }
      catch (e) { if (!(e instanceof BootError)) throw e; info[key] = `(${e.message})`; }
    }
  return { info, conversation: c };
}

/**
 * Write `image` (Uint8Array, 1 MiB) to MAIN's program flash.  The flash is erased by the boot
 * program first; if anything fails after that point the radio has no working MAIN firmware
 * until a complete write succeeds (the boot mode itself stays available).
 *
 * options: log(text), progress(done, total, text), force (skip the image sanity check),
 *          inputMHz (16), eraseTimeout (ms, 60000).
 */
export async function flashMain(io, image, options = {}) {
  const { log, progress = () => {}, force = false, inputMHz = 16, eraseTimeout = 60000 } = options;
  const problems = checkMainImage(image);
  if (problems.length && !(force && image.length === MAIN_SIZE))
    throw new BootError("this does not look like FT5DR MAIN firmware: " + problems.join("; "));

  let erasing = false;
  try {
  const { info, conversation: c } = await probeMain(io, { log });
  const page = info.pageSize;
  if (!(page === 128 || page === 256 || page === 512 || page === 1024) || MAIN_SIZE % page)
    throw new BootError(`the boot program reports a programming unit of ${page} bytes; refusing to go on`);

  // Over USB the bit rate means nothing, but the selection is part of the sequence.
  const f = Math.round(inputMHz * 100);
  await c.expect(withSum([0x3f, 7, 0x04, 0x80, f >> 8, f & 0xff, 2, 1, 1]), 0x06, "new bit rate selection");
  await new Promise((r) => setTimeout(r, 30));
  await c.expect(Uint8Array.of(0x06), 0x06, "bit rate confirmation");

  erasing = true;
  progress(0, 1, "erasing");
  if (log) log("erasing the whole flash (the boot program does this before it answers) ...");
  await c.expect(Uint8Array.of(0x40), 0x06, "transition to programming state (erase)", { timeout: eraseTimeout });
  await c.expect(Uint8Array.of(0x43), 0x06, "user MAT programming selection");

  const pages = [];
  for (let a = 0; a < MAIN_SIZE; a += page)
    if (image.subarray(a, a + page).some((b) => b !== 0xff)) pages.push(a);
  let done = 0;
  for (const a of pages) {
    const cmd = new Uint8Array(6 + page);
    cmd[0] = 0x50; cmd[1] = a >>> 24; cmd[2] = (a >>> 16) & 0xff; cmd[3] = (a >>> 8) & 0xff; cmd[4] = a & 0xff;
    cmd.set(image.subarray(a, a + page), 5);
    cmd[5 + page] = sumByte(cmd.subarray(0, 5 + page));
    for (let attempt = 0; ; attempt++) {
      try { await c.expect(cmd, 0x06, `programming 0x${a.toString(16)}`, { quiet: true }); break; }
      catch (e) { if (!(e instanceof BootError && e.code === 0x11 && attempt < 3)) throw e; }   // checksum error: resend
    }
    if (++done % 64 === 0 || done === pages.length) progress(done, pages.length, "writing");
  }
  await c.expect(Uint8Array.of(0x50, 0xff, 0xff, 0xff, 0xff, 0xb4), 0x06, "end of programming");

  const r = await c.expect(Uint8Array.of(0x4b), 0x5b, "sum check");
  const got = ((r[2] << 24) | (r[3] << 16) | (r[4] << 8) | r[5]) >>> 0, want = byteSum(image);
  if (got !== want)
    throw new BootError(`sum check failed: the flash sums to 0x${got.toString(16)}, the image to 0x${want.toString(16)}. ` +
      "The radio's MAIN firmware is not valid; run the update again.");
  if (log) log(`sum check ok (0x${want.toString(16)}), ${pages.length} pages of ${page} bytes written`);
  return { ...info, pagesWritten: pages.length, sum: want };
  } catch (e) {
    e.message += erasing
      ? " [The MAIN flash HAS been erased: the radio needs a complete write before it will work.]"
      : " [Nothing was erased or written.]";
    throw e;
  }
}
