#!/usr/bin/env node
// FT5DR firmware flasher, command line.  See flasher/README.md.
//
//   ft5d-flash.mjs probe --main|--sub              ask the boot program about itself; writes nothing
//   ft5d-flash.mjs write --main|--sub IMAGE.bin    erase and write that CPU's program flash
//                                                  (--main / --sub: where the radio's program switch is)
//
//   --sim HOST:PORT   talk to the simulator's stand-in boot program instead of a USB device
//   --yes             do not ask before erasing
//   --force           write an image that fails the "is this MAIN firmware" check (size must still fit)
//   --extended        (probe) also send inquiries Yaesu's updater never sends
import fs from "node:fs";
import readline from "node:readline/promises";
import { probeMain, flashMain, checkMainImage, BootError } from "./h8boot.js";
import { probeSub, flashSub, checkSubImage } from "./rxboot.js";

const args = process.argv.slice(2);
const flag = (name) => { const i = args.indexOf(name); if (i < 0) return false; args.splice(i, 1); return true; };
const value = (name) => { const i = args.indexOf(name); if (i < 0) return null; return args.splice(i, 2)[1]; };
const simUsb = value("--sim-usb");
const sim = value("--sim"), yes = flag("--yes"), force = flag("--force"), extended = flag("--extended");
const main = flag("--main"), sub = flag("--sub"), verbose = flag("--verbose") || flag("-v");
const [verb, file] = args;

function usage(code) {
  console.error(fs.readFileSync(new URL(import.meta.url), "utf8").split("\n").slice(1, 12).map((l) => l.replace(/^\/\/ ?/, "")).join("\n"));
  process.exit(code);
}
if (!["probe", "write"].includes(verb) || (verb === "write" && !file)) usage(2);
if (main === sub) { console.error("say which CPU the program switch selects: --main or --sub"); process.exit(2); }
const cpu = main ? "MAIN" : "SUB", size = main ? 0x100000 : 0x400000;
const probe = main ? probeMain : probeSub, flash = main ? flashMain : flashSub, checkImage = main ? checkMainImage : checkSubImage;

async function open() {
  if (sim) {
    const { connectTcp } = await import("./transport-tcp.mjs");
    const [host, port] = sim.split(":");
    const io = await connectTcp(host, +port);
    io.description = `simulator at ${sim}`;
    return io;
  }
  if (simUsb) {                                  // tests: the browser's USB code path against the simulator
    const [{ fakeDevice }, { openUsb }] = await Promise.all([import("./fake-webusb.mjs"), import("./transport-usb.js")]);
    const [host, port] = simUsb.split(":");
    return openUsb(fakeDevice(host, +port));
  }
  let usb;
  try { usb = await import("usb"); }
  catch (e) { console.error("USB access needs the `usb` package:  npm install usb   (in the flasher directory)"); process.exit(1); }
  const { openUsb, BOOT_FILTERS } = await import("./transport-usb.js");
  const webusb = new usb.WebUSB({ allowAllDevices: true });
  const devices = (await webusb.getDevices()).filter((d) => BOOT_FILTERS.some((f) => d.vendorId === f.vendorId && d.productId === f.productId));
  if (devices.length !== 1) {
    console.error(devices.length ? "more than one Renesas boot device is connected; unplug the others"
      : `no Renesas boot device (045b:0025) found.  Radio off, power removed, program switch to ${cpu}, then USB and power.`);
    process.exit(1);
  }
  return openUsb(devices[0]);
}

const log = (text) => { if (verbose) console.log("  " + text); };
let io;
try {
  if (verb === "probe") {
    io = await open();
    console.log(`connected: ${io.description}`);
    const { info } = await probe(io, { log, extended });
    console.log(JSON.stringify(info, null, 2));
    console.log("nothing was erased or written");
  } else {
    const image = new Uint8Array(fs.readFileSync(file));
    const problems = checkImage(image);
    if (problems.length) {
      console.error(`${file} does not look like FT5DR ${cpu} firmware:\n  ` + problems.join("\n  "));
      if (!force || image.length !== size) process.exit(1);
      console.error("--force: going on anyway");
    }
    io = await open();
    console.log(`connected: ${io.description}`);
    if (!yes) {
      const rl = readline.createInterface({ input: process.stdin, output: process.stdout });
      const a = await rl.question(`This ERASES the radio's ${cpu} firmware and writes ${file}.\nIf it fails part-way the radio will not start until a write succeeds. Type "erase" to go on: `);
      rl.close();
      if (a.trim() !== "erase") { console.log("nothing was erased or written"); process.exit(1); }
    }
    let last = "";
    const r = await flash(io, image, { log, force, progress: (done, total, what) => {
      const line = what === "erasing" ? "erasing ..." : `writing ${Math.round(100 * done / total)} %`;
      if (line !== last) { last = line; process.stdout.write(process.stdout.isTTY ? `\r${line}   ` : line + "\n"); }
    } });
    console.log(`\ndone: ${r.pagesWritten} pages written, sum check ok (0x${r.sum.toString(16)}). ${main ? `Device ${r.deviceCode} "${r.product}".` : `Device type ${r.deviceType}.`}`);
    console.log("Remove power and USB, program switch back to the middle, then switch on.");
  }
} catch (e) {
  console.error("\n" + (e instanceof BootError ? "FAILED: " : "ERROR: ") + e.message);
  process.exitCode = 1;
} finally {
  if (io) await io.close();
}
