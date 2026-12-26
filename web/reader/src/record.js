/* Compares the author's claim list with the list this page built from the report itself. */

import { FORMAT, computeSeal, sha256 } from "./seal.js";

const flat = (t) => t.replace(/\s+/g, " ").trim();
export const isKey = (c) => c.is_fact && (c.in || []).some((x) => ["summary", "recommendation", "number"].includes(x));

export function inspect(record, reportBytes, rows) {
  if (!record || record.schema !== FORMAT || !Array.isArray(record.claims)) throw new Error("This is not a claim record.");
  const fileHash = sha256(reportBytes);
  const out = {
    sealOk: !!record.seal && computeSeal(record) === record.seal,
    fileOk: fileHash === (record.report || {}).sha256,
    fileHash,
    ownList: !!rows,
    missing: [], extra: [],
  };
  if (rows) {
    const have = new Map();
    for (const c of record.claims) have.set(flat(c.text), (have.get(flat(c.text)) || 0) + 1);
    for (const r of rows) {
      const k = flat(r.text), n = have.get(k) || 0;
      if (n) have.set(k, n - 1); else out.missing.push(r);
    }
    for (const [text, n] of have) if (n > 0) out.extra.push(text);
  }
  return out;
}
