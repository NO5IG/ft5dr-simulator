// FT5DR SUB CPU: firmware write through the boot mode of the RX64M-class MCU.
//
// The conversation is the one Yaesu's updater has (docs/flasher/protocol-sub.md): framed packets
//   command  01 LNH LNL CMD data SUM 03          data  81 LNH LNL CMD data SUM 03|17
//   status   81 00 01 RES SUM 03                 error 81 00 02 RES|80 ERR SUM 03
// The names of commands 50 and 4D ("erase", "sum") are inferred from how the updater uses them.
//
// `io` is a byte pipe, as in h8boot.js.

import { BootError, byteSum } from "./h8boot.js";

export const SUB_SIZE = 0x400000, SUB_BASE = 0xffc00000;

const ERRORS = {
  0xc1: "packet error", 0xc2: "checksum error", 0xc3: "flow error", 0xd0: "address error", 0xda: "protection error",
  0xdb: "ID mismatch", 0xdc: "serial programming disabled", 0xe0: "not blank", 0xe1: "erase error", 0xe2: "program error", 0xe3: "verify error",
};
const hex = (bytes) => Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join(" ");
const be32 = (v) => [v >>> 24, (v >>> 16) & 0xff, (v >>> 8) & 0xff, v & 0xff];
const u32 = (b, i) => ((b[i] << 24) | (b[i + 1] << 16) | (b[i + 2] << 8) | b[i + 3]) >>> 0;

/** Refuse things that cannot be SUB firmware.  Returns a list of problems (empty = plausible). */
export function checkSubImage(image) {
  const problems = [];
  if (image.length !== SUB_SIZE) { problems.push(`the image is ${image.length} bytes; SUB's flash is ${SUB_SIZE}`); return problems; }
  const n = SUB_SIZE, reset = (image[n - 4] | (image[n - 3] << 8) | (image[n - 2] << 16) | (image[n - 1] << 24)) >>> 0;
  if (reset < SUB_BASE)
    problems.push(`the reset vector is 0x${reset.toString(16)}, not an address inside the image`);
  else if (image[reset - SUB_BASE] === 0xff && image[reset - SUB_BASE + 1] === 0xff)
    problems.push(`the reset vector 0x${reset.toString(16)} points at erased flash`);
  return problems;
}

function packet(first, cmd, data, last = 0x03) {
  const ln = 1 + data.length, p = new Uint8Array(6 + data.length);
  p[0] = first; p[1] = ln >> 8; p[2] = ln & 0xff; p[3] = cmd; p.set(data, 4);
  let s = 0;
  for (let i = 1; i < 4 + data.length; i++) s += p[i];
  p[4 + data.length] = (-s) & 0xff; p[5 + data.length] = last;
  return p;
}

class Conversation {
  constructor(io, log) { this.io = io; this.log = log || (() => {}); this.timeout = 2000; }

  async recv(what, timeout = this.timeout) {
    const first = (await this.io.read(1, timeout))[0];
    if (first !== 0x81 && first !== 0x01) throw new BootError(`${what}: expected a packet, got byte ${hex([first])}`);
    const len = await this.io.read(2, this.timeout), ln = (len[0] << 8) | len[1];
    if (ln < 1 || ln > 0x500) throw new BootError(`${what}: packet length ${ln}`);
    const rest = await this.io.read(ln + 2, this.timeout);
    let s = len[0] + len[1];
    for (let i = 0; i < ln; i++) s += rest[i];
    const raw = Uint8Array.from([first, ...len, ...rest]);
    if ((s + rest[ln]) & 0xff) throw new BootError(`${what}: bad checksum in ${hex(raw.slice(0, 16))}`);
    return { res: rest[0], data: rest.slice(1, ln), raw };
  }

  /** Send a packet; the answer must be for `cmd`.  With `wantData`, a bare status packet is
   *  sent back as it came (the updater does this) and the data packet that follows is returned. */
  async request(pkt, cmd, what, { timeout, wantData = false, quiet = false } = {}) {
    await this.io.write(pkt);
    let p = await this.recv(what, timeout);
    for (let pass = 0; ; pass++) {
      if (p.res === (cmd | 0x80)) {
        const code = p.data[0];
        const e = new BootError(`${what}: the boot program answered error ${hex([p.res, code])}` + (ERRORS[code] ? ` (${ERRORS[code]})` : ""));
        e.code = code;
        throw e;
      }
      if (p.res !== cmd) throw new BootError(`${what}: unexpected answer ${hex(p.raw.slice(0, 16))}`);
      if (!wantData || p.data.length || pass) break;
      await this.io.write(p.raw);                // status first: return it, the data follows
      p = await this.recv(what, timeout);
    }
    if (!quiet) this.log(`${what}: ${hex(pkt.slice(0, 14))}${pkt.length > 14 ? " ..." : ""}  ->  ${hex(p.raw.slice(0, 32))}`);
    return p.data;
  }
}

/** Start and device-type inquiry only: writes nothing, erases nothing. */
export async function probeSub(io, { log } = {}) {
  const c = new Conversation(io, log);
  await io.write(Uint8Array.of(0x55));
  const a = (await io.read(1, c.timeout))[0];
  if (a !== 0xc1) throw new BootError(`start: expected c1, got ${hex([a])}`);
  const t = await c.request(packet(0x01, 0x38, []), 0x38, "device type inquiry", { wantData: true });
  if (t.length !== 24) throw new BootError(`device type inquiry: ${t.length} data bytes, expected 24`);
  const info = { deviceType: hex(t.slice(0, 8)), osa: u32(t, 8), osi: u32(t, 12), cpa: u32(t, 16), cpi: u32(t, 20) };
  return { info, conversation: c };
}

/**
 * Write `image` (Uint8Array, 4 MiB) to SUB's code flash, FFC00000-FFFFFFFF.  Erased first; if
 * anything fails after that the radio has no working SUB firmware (no display) until a complete
 * write succeeds.  options as flashMain; eraseTimeout defaults to 120 s (the updater waits 80).
 */
export async function flashSub(io, image, options = {}) {
  const { log, progress = () => {}, force = false, eraseTimeout = 120000 } = options;
  const problems = checkSubImage(image);
  if (problems.length && !(force && image.length === SUB_SIZE))
    throw new BootError("this does not look like FT5DR SUB firmware: " + problems.join("; "));

  let erasing = false;
  try {
  const { info, conversation: c } = await probeSub(io, { log });
  await c.request(packet(0x01, 0x36, [1]), 0x36, "endian selection (little)");
  await c.request(packet(0x01, 0x32, [...be32(info.osa), ...be32(info.cpa)]), 0x32, "frequency setting", { wantData: true });
  await c.request(packet(0x01, 0x00, []), 0x00, "synchronisation");

  erasing = true;
  progress(0, 1, "erasing");
  if (log) log("erasing the code flash (this takes a while) ...");
  await c.request(packet(0x01, 0x50, [0]), 0x50, "erase", { timeout: eraseTimeout });
  await c.request(packet(0x01, 0x13, [...be32(SUB_BASE), ...be32(0xffffffff)]), 0x13, "write range");
  const total = SUB_SIZE / 1024;
  for (let i = 0; i < total; i++) {
    const pkt = packet(0x81, 0x13, image.subarray(i * 1024, (i + 1) * 1024), i === total - 1 ? 0x03 : 0x17);
    await c.request(pkt, 0x13, `write data 0x${(SUB_BASE + i * 1024).toString(16)}`, { quiet: true });
    if ((i + 1) % 64 === 0) progress(i + 1, total, "writing");
  }
  const s = await c.request(packet(0x01, 0x4d, [0]), 0x4d, "sum check", { wantData: true });
  if (s.length !== 4) throw new BootError(`sum check: ${s.length} data bytes, expected 4`);
  const got = u32(s, 0), want = byteSum(image);
  if (got !== want)
    throw new BootError(`sum check failed: the flash sums to 0x${got.toString(16)}, the image to 0x${want.toString(16)}. ` +
      "The radio's SUB firmware is not valid; run the update again.");
  if (log) log(`sum check ok (0x${want.toString(16)}), ${total} packets of 1024 bytes written`);
  return { ...info, pagesWritten: total, sum: want };
  } catch (e) {
    e.message += erasing
      ? " [The SUB flash HAS been erased: the radio needs a complete write before it will work.]"
      : " [Nothing was erased or written.]";
    throw e;
  }
}
