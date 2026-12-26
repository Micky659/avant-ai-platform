/* Hashes, the seal and the random draw. Same results as avant/record/seal.py (tests/test_reader_parity.py).
   SHA-256 is written out here because some browsers refuse crypto.subtle in a page opened from disk. */

const K = [];
const H0 = [];
(() => {
  const frac = (x) => ((x - Math.floor(x)) * 4294967296) | 0;
  for (let n = 2; K.length < 64; n++) {
    let prime = true;
    for (let d = 2; d * d <= n; d++) if (n % d === 0) { prime = false; break; }
    if (!prime) continue;
    if (H0.length < 8) H0.push(frac(Math.sqrt(n)));
    K.push(frac(Math.cbrt(n)));
  }
})();

export function sha256(input) {
  const data = typeof input === "string" ? new TextEncoder().encode(input) : new Uint8Array(input);
  const h = H0.slice();
  const w = new Int32Array(64);
  const full = data.length + 9;
  const total = Math.ceil(full / 64) * 64;
  const tail = new Uint8Array(total - Math.floor(data.length / 64) * 64);
  const whole = data.length - (data.length % 64);
  tail.set(data.subarray(whole));
  tail[data.length - whole] = 0x80;
  const view = new DataView(tail.buffer);
  view.setUint32(tail.length - 8, Math.floor(data.length / 536870912));
  view.setUint32(tail.length - 4, (data.length << 3) >>> 0);
  const block = (src, at) => {
    for (let i = 0; i < 16; i++, at += 4) w[i] = (src[at] << 24) | (src[at + 1] << 16) | (src[at + 2] << 8) | src[at + 3];
    for (let i = 16; i < 64; i++) {
      const a = w[i - 15], b = w[i - 2];
      const s0 = ((a >>> 7) | (a << 25)) ^ ((a >>> 18) | (a << 14)) ^ (a >>> 3);
      const s1 = ((b >>> 17) | (b << 15)) ^ ((b >>> 19) | (b << 13)) ^ (b >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) | 0;
    }
    let [a, b, c, d, e, f, g, x] = h;
    for (let i = 0; i < 64; i++) {
      const s1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
      const t1 = (x + s1 + ((e & f) ^ (~e & g)) + K[i] + w[i]) | 0;
      const s0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
      const t2 = (s0 + ((a & b) ^ (a & c) ^ (b & c))) | 0;
      x = g; g = f; f = e; e = (d + t1) | 0; d = c; c = b; b = a; a = (t1 + t2) | 0;
    }
    [a, b, c, d, e, f, g, x].forEach((v, i) => { h[i] = (h[i] + v) | 0; });
  };
  for (let at = 0; at < whole; at += 64) block(data, at);
  for (let at = 0; at < tail.length; at += 64) block(tail, at);
  return h.map((v) => (v >>> 0).toString(16).padStart(8, "0")).join("");
}

export const FORMAT = "claim-record/0.1";
const UNSEALED = ["seal", "samples"];

/* Keys in a record are plain ASCII, so the default sort equals Python's. */
export function canonical(v, path = "record") {
  if (v === null || typeof v === "boolean" || typeof v === "string") return JSON.stringify(v);
  if (typeof v === "number") {
    if (!Number.isSafeInteger(v)) throw new Error(`${path}: decimal numbers are not allowed in a record.`);
    return String(v);
  }
  if (Array.isArray(v)) return "[" + v.map((x, i) => canonical(x, `${path}[${i}]`)).join(",") + "]";
  if (typeof v === "object") {
    return "{" + Object.keys(v).sort().map((k) => JSON.stringify(k) + ":" + canonical(v[k], `${path}.${k}`)).join(",") + "}";
  }
  throw new Error(`${path}: ${typeof v} cannot be stored.`);
}

export function computeSeal(record) {
  const body = {};
  for (const k of Object.keys(record)) if (!UNSEALED.includes(k)) body[k] = record[k];
  return sha256(canonical(body));
}

export function drawOrder(seal, readerRandom, ids) {
  const seed = sha256(`${seal}|${readerRandom}`);
  return ids.map((id) => [sha256(`${seed}|${id}`), id])
    .sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : a[1] < b[1] ? -1 : 1)).map((x) => x[1]);
}

export function randomNumber() {
  const b = new Uint8Array(16);
  crypto.getRandomValues(b);
  return Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
}
