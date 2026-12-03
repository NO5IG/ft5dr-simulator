// A byte pipe over TCP: the simulator's stand-in boot program (system/bootrom.py).  Node only.
import net from "node:net";

export function connectTcp(host, port) {
  return new Promise((resolve, reject) => {
    const sock = net.connect(port, host);
    let buf = Buffer.alloc(0), waiter = null, closed = null;
    const wake = () => { if (waiter) { const w = waiter; waiter = null; w(); } };
    sock.on("data", (d) => { buf = Buffer.concat([buf, d]); wake(); });
    sock.on("close", () => { closed = closed || new Error("the connection to the device was lost"); wake(); });
    sock.on("error", (e) => { closed = e; wake(); reject(e); });
    sock.on("connect", () => resolve({
      write: (bytes) => new Promise((res, rej) => closed ? rej(closed) : sock.write(Buffer.from(bytes), (e) => e ? rej(e) : res())),
      async read(n, timeoutMs) {
        const end = Date.now() + timeoutMs;
        while (buf.length < n) {
          if (closed) throw closed;
          const left = end - Date.now();
          if (left <= 0) throw new Error(`no answer from the device within ${timeoutMs} ms`);
          await new Promise((res) => { waiter = res; setTimeout(res, left); });
        }
        const out = new Uint8Array(buf.subarray(0, n));
        buf = buf.subarray(n);
        return out;
      },
      close: () => sock.destroy(),
    }));
  });
}
