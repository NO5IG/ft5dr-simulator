// A byte pipe over the boot device's two bulk endpoints, on the WebUSB API: the browser's
// navigator.usb, or the same interface from the `usb` package under Node.
//
// The Renesas "USB Direct" boot device is 045B:0025 with one bulk OUT and one bulk IN endpoint
// (docs/flasher/protocol-main.md, section 1).  The endpoints are found from the descriptors, not
// assumed.

export const BOOT_FILTERS = [{ vendorId: 0x045b, productId: 0x0025 }];

export async function openUsb(device) {
  await device.open();
  if (device.configuration === null || device.configuration === undefined) await device.selectConfiguration(1);
  let found = null;
  for (const iface of device.configuration.interfaces)
    for (const alt of iface.alternates) {
      const out = alt.endpoints.find((e) => e.direction === "out" && e.type === "bulk");
      const inn = alt.endpoints.find((e) => e.direction === "in" && e.type === "bulk");
      if (out && inn && !found) found = { iface: iface.interfaceNumber, alt: alt.alternateSetting, out, inn, cls: alt.interfaceClass };
    }
  if (!found) throw new Error("the device has no pair of bulk endpoints: this is not the boot device");
  await device.claimInterface(found.iface);
  if (found.alt) await device.selectAlternateInterface(found.iface, found.alt);

  const chunks = [];
  let have = 0, pending = null, failed = null;
  const pump = () => {                           // one transferIn outstanding at a time
    if (pending || failed) return;
    pending = device.transferIn(found.inn.endpointNumber, Math.max(64, found.inn.packetSize)).then((r) => {
      pending = null;
      if (r.data && r.data.byteLength) { chunks.push(new Uint8Array(r.data.buffer, r.data.byteOffset, r.data.byteLength)); have += r.data.byteLength; }
    }, (e) => { pending = null; failed = e; });
  };
  return {
    description: `${device.productName || "USB device"} ${device.vendorId.toString(16).padStart(4, "0")}:${device.productId.toString(16).padStart(4, "0")}, ` +
      `interface ${found.iface} class 0x${found.cls.toString(16)}, OUT ep ${found.out.endpointNumber} (${found.out.packetSize}), IN ep ${found.inn.endpointNumber} (${found.inn.packetSize})`,
    async write(bytes) {
      const r = await device.transferOut(found.out.endpointNumber, bytes);
      if (r.status !== "ok") throw new Error(`USB write failed: ${r.status}`);
    },
    async read(n, timeoutMs) {
      const end = Date.now() + timeoutMs;
      while (have < n) {
        if (failed) throw new Error(`USB read failed: ${failed.message || failed}`);
        const left = end - Date.now();
        if (left <= 0) throw new Error(`no answer from the radio within ${timeoutMs} ms`);
        pump();
        await Promise.race([pending, new Promise((res) => setTimeout(res, left))]);
      }
      const out = new Uint8Array(n);
      let got = 0;
      while (got < n) {
        const c = chunks[0], take = Math.min(c.length, n - got);
        out.set(c.subarray(0, take), got); got += take;
        if (take === c.length) chunks.shift(); else chunks[0] = c.subarray(take);
      }
      have -= n;
      return out;
    },
    async close() { try { await device.releaseInterface(found.iface); } catch (e) { /* gone */ } try { await device.close(); } catch (e) { /* gone */ } },
  };
}
