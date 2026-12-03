// For tests: an object with the WebUSB device interface whose two bulk endpoints are a TCP
// connection to the simulator's boot program.  It lets transport-usb.js (the code the browser
// page uses) run under Node without a radio.  IN data is handed out in 64-byte packets, as a
// full-speed bulk endpoint would.
import net from "node:net";

export function fakeDevice(host, port) {
  let sock = null, buf = Buffer.alloc(0), waiter = null, closed = null;
  const wake = () => { if (waiter) { const w = waiter; waiter = null; w(); } };
  const alt = { alternateSetting: 0, interfaceClass: 0xff, endpoints: [
    { endpointNumber: 1, direction: "out", type: "bulk", packetSize: 64 }, { endpointNumber: 2, direction: "in", type: "bulk", packetSize: 64 }] };
  return {
    vendorId: 0x045b, productId: 0x0025, productName: "simulated boot device",
    configuration: { interfaces: [{ interfaceNumber: 0, alternates: [alt] }] },
    open: () => new Promise((res, rej) => {
      sock = net.connect(port, host, res);
      sock.on("data", (d) => { buf = Buffer.concat([buf, d]); wake(); });
      sock.on("close", () => { closed = new Error("device disconnected"); wake(); });
      sock.on("error", (e) => { closed = e; wake(); rej(e); });
    }),
    selectConfiguration: async () => {}, claimInterface: async () => {}, releaseInterface: async () => {}, selectAlternateInterface: async () => {},
    transferOut: (ep, bytes) => new Promise((res, rej) => closed ? rej(closed) : sock.write(Buffer.from(bytes), (e) => e ? rej(e) : res({ status: "ok", bytesWritten: bytes.length }))),
    async transferIn(ep, length) {
      while (!buf.length) { if (closed) throw closed; await new Promise((res) => { waiter = res; }); }
      const n = Math.min(64, length, buf.length), d = new Uint8Array(buf.subarray(0, n));
      buf = buf.subarray(n);
      return { status: "ok", data: new DataView(d.buffer, d.byteOffset, d.byteLength) };
    },
    close: async () => { if (sock) sock.destroy(); },
  };
}
