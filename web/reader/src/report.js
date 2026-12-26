/* Reads a report in the browser and builds the list of sentences itself, so that the author cannot
   leave any out. Mirrors read_docx, read_markdown and sentence_rows in avant/check/blocks.py. */

import { DROPPED, SPACES, spans, squash } from "./split.js";

/* ---- unpacking: a small inflate, because pages opened from disk cannot load a library ---- */
const LEN = [3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67, 83, 99, 115, 131, 163, 195, 227, 258];
const LEN_X = [0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0];
const DIST = [1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769, 1025, 1537, 2049, 3073, 4097, 6145,
  8193, 12289, 16385, 24577];
const DIST_X = [0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12, 13, 13];
const ORDER = [16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15];

function tree(lengths) {
  const count = new Uint16Array(16), offs = new Uint16Array(16), symbol = new Uint16Array(lengths.length);
  for (const l of lengths) count[l]++;
  count[0] = 0;
  for (let i = 1; i < 16; i++) offs[i] = offs[i - 1] + count[i - 1];
  lengths.forEach((l, s) => { if (l) symbol[offs[l]++] = s; });
  return { count, symbol };
}
const FIXED = [
  tree(Array.from({ length: 288 }, (_, i) => (i < 144 ? 8 : i < 256 ? 9 : i < 280 ? 7 : 8))),
  tree(Array(30).fill(5)),
];

export function inflate(src, size) {
  const out = new Uint8Array(size);
  let pos = 0, bit = 0, at = 0;
  const bits = (n) => {
    let v = 0;
    for (let i = 0; i < n; i++) {
      if (at >= src.length) throw new Error("The file is damaged.");
      v |= ((src[at] >> bit) & 1) << i;
      if (++bit === 8) { bit = 0; at++; }
    }
    return v;
  };
  const decode = ({ count, symbol }) => {
    let code = 0, first = 0, index = 0;
    for (let len = 1; len < 16; len++) {
      code |= bits(1);
      const c = count[len];
      if (code - first < c) return symbol[index + (code - first)];
      index += c; first = (first + c) << 1; code <<= 1;
    }
    throw new Error("The file is damaged.");
  };
  const put = (b) => { if (pos >= size) throw new Error("The file is damaged."); out[pos++] = b; };
  let last;
  do {
    last = bits(1);
    const type = bits(2);
    if (type === 0) {
      if (bit) { bit = 0; at++; }
      const len = src[at] | (src[at + 1] << 8);
      at += 4;
      for (let i = 0; i < len; i++) put(src[at++]);
      continue;
    }
    if (type === 3) throw new Error("The file is damaged.");
    let [lit, dist] = FIXED;
    if (type === 2) {
      const nl = bits(5) + 257, nd = bits(5) + 1, nc = bits(4) + 4;
      const cl = Array(19).fill(0);
      for (let i = 0; i < nc; i++) cl[ORDER[i]] = bits(3);
      const ct = tree(cl), lens = [];
      while (lens.length < nl + nd) {
        const s = decode(ct);
        if (s < 16) lens.push(s);
        else {
          const v = s === 16 ? lens[lens.length - 1] : 0;
          let r = s === 16 ? 3 + bits(2) : s === 17 ? 3 + bits(3) : 11 + bits(7);
          while (r--) lens.push(v);
        }
      }
      lit = tree(lens.slice(0, nl)); dist = tree(lens.slice(nl, nl + nd));
    }
    for (;;) {
      const s = decode(lit);
      if (s === 256) break;
      if (s < 256) { put(s); continue; }
      const len = LEN[s - 257] + bits(LEN_X[s - 257]);
      const d = decode(dist), back = DIST[d] + bits(DIST_X[d]);
      if (back > pos) throw new Error("The file is damaged.");
      for (let i = 0; i < len; i++) put(out[pos - back]);
    }
  } while (!last);
  return out;
}

/* The files in a ZIP. Nothing is unpacked before `read` is called. */
export function entries(bytes) {
  const v = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  let end = bytes.length - 22;
  while (end >= 0 && v.getUint32(end, true) !== 0x06054b50) end--;
  if (end < 0) throw new Error("This is not a readable ZIP or Word file.");
  const n = v.getUint16(end + 10, true);
  let at = v.getUint32(end + 16, true);
  const out = [];
  for (let i = 0; i < n; i++) {
    const method = v.getUint16(at + 10, true), packed = v.getUint32(at + 20, true), size = v.getUint32(at + 24, true);
    const nl = v.getUint16(at + 28, true), xl = v.getUint16(at + 30, true), cl = v.getUint16(at + 32, true);
    const local = v.getUint32(at + 42, true);
    const name = new TextDecoder().decode(bytes.subarray(at + 46, at + 46 + nl));
    out.push({ name, read() {
      if (size > 60 * 1024 * 1024) throw new Error("The file is too large once unpacked.");
      if (method !== 0 && method !== 8) throw new Error("The file is packed in a way this page cannot read.");
      const from = local + 30 + v.getUint16(local + 26, true) + v.getUint16(local + 28, true);
      const raw = bytes.subarray(from, from + packed);
      return method === 0 ? raw.slice() : inflate(raw, size);
    } });
    at += 46 + nl + xl + cl;
  }
  return out;
}

export function unzip(bytes, wanted) {
  const out = {};
  for (const e of entries(bytes)) if (wanted.includes(e.name)) out[e.name] = new TextDecoder().decode(e.read());
  return out;
}

/* ---- a small XML reader: enough for Word files, no entities, no document types ---- */
const NAMED = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'" };
const unescape = (s) => s.replace(/&(#x[0-9a-fA-F]+|#[0-9]+|amp|lt|gt|quot|apos);/g, (_, e) =>
  e[0] !== "#" ? NAMED[e] : String.fromCodePoint(e[1] === "x" ? parseInt(e.slice(2), 16) : parseInt(e.slice(1), 10)));
const W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
const MC = "http://schemas.openxmlformats.org/markup-compatibility/2006";

export function parseXml(text) {
  if (/<!DOCTYPE|<!ENTITY/.test(text)) throw new Error("The Word file contains a document type definition and was refused.");
  const root = { tag: "", attrs: {}, kids: [], ns: {}, text: "" };
  let cur = root;
  const stack = [];
  const re = /<!--[\s\S]*?-->|<!\[CDATA\[([\s\S]*?)\]\]>|<\?[\s\S]*?\?>|<\/([^\s>]+)\s*>|<([^\s/>]+)((?:\s+[^\s=>/]+\s*=\s*(?:"[^"]*"|'[^']*'))*)\s*(\/?)>|([^<]+)/g;
  const name = (q, ns, isAttr) => {
    const i = q.indexOf(":");
    const p = i < 0 ? "" : q.slice(0, i), uri = i < 0 && isAttr ? "" : ns[p] || "";
    const l = i < 0 ? q : q.slice(i + 1);
    return uri === W ? "w:" + l : uri === MC ? "mc:" + l : uri ? uri + ":" + l : l;
  };
  let m;
  while ((m = re.exec(text))) {
    if (m[6] !== undefined) cur.text += unescape(m[6].replace(/\r\n?/g, "\n"));
    else if (m[1] !== undefined) cur.text += m[1];
    else if (m[2] !== undefined) cur = stack.pop() || root;
    else if (m[3] !== undefined) {
      const raw = [], ns = Object.create(cur.ns);
      for (const a of m[4].matchAll(/([^\s=]+)\s*=\s*(?:"([^"]*)"|'([^']*)')/g)) {
        const val = unescape(a[2] !== undefined ? a[2] : a[3]);
        if (a[1] === "xmlns") ns[""] = val; else if (a[1].startsWith("xmlns:")) ns[a[1].slice(6)] = val; else raw.push([a[1], val]);
      }
      const el = { tag: name(m[3], ns, false), attrs: {}, kids: [], ns, text: "" };
      for (const [k, val] of raw) el.attrs[name(k, ns, true)] = val;
      cur.kids.push(el);
      if (!m[5]) { stack.push(cur); cur = el; }
    }
  }
  return root.kids[0] || root;
}

const child = (el, tag) => el && el.kids.find((k) => k.tag === tag);
function* walk(el, tag) { for (const k of el.kids) { if (k.tag === tag) yield k; yield* walk(k, tag); } }
const first = (it) => !it.next().done;

const SKIP = new Set(["del", "moveFrom", "instrText", "delText", "txbxContent", "drawing", "pict", "object", "footnoteReference",
  "endnoteReference", "commentReference", "pPr", "rPr"].map((t) => "w:" + t).concat("mc:AlternateContent"));
const on = (el) => !!el && !["0", "false", "off"].includes((el.attrs["w:val"] || "1").toLowerCase());

function paragraph(p) {
  const raw = [], marks = [];
  (function go(el) {
    for (const c of el.kids) {
      if (SKIP.has(c.tag)) continue;
      if (c.tag === "w:t") raw.push(...c.text);
      else if (c.tag === "w:tab" || c.tag === "w:cr" || c.tag === "w:br") {
        if (c.tag === "w:br" && c.attrs["w:type"] === "page") marks.push([raw.length, "break"]);
        raw.push(" ");
      } else if (c.tag === "w:lastRenderedPageBreak") marks.push([raw.length, "rendered"]);
      else if (c.tag === "w:noBreakHyphen") raw.push("-");
      else go(c);
    }
  })(p);
  const text = [], where = [];
  for (const ch of raw) {
    where.push(text.length);
    if (DROPPED.has(ch)) continue;
    if (SPACES.has(ch)) { if (text.length && text[text.length - 1] !== " ") text.push(" "); } else text.push(ch);
  }
  where.push(text.length);
  if (text.length && text[text.length - 1] === " ") text.pop();
  return [text.join(""), marks.map(([at, kind]) => [where[at], kind])];
}

export function readDocx(bytes) {
  const files = unzip(bytes, ["word/document.xml", "word/styles.xml"]);
  if (!files["word/document.xml"]) throw new Error("This is not a readable .docx file.");
  const root = parseXml(files["word/document.xml"]);
  const styles = {};
  if (files["word/styles.xml"]) {
    for (const st of walk(parseXml(files["word/styles.xml"]), "w:style")) {
      const nm = ((child(st, "w:name") || { attrs: {} }).attrs["w:val"] || "").toLowerCase();
      const m = /^heading ([1-9])$/.exec(nm);
      if (m) styles[st.attrs["w:styleId"] || ""] = +m[1];
      else if (nm === "title" || nm === "subtitle") styles[st.attrs["w:styleId"] || ""] = 0;
    }
  }
  const paras = [];
  const cells = new Set();
  (function go(el) {
    for (const c of el.kids) {
      if (c.tag === "w:p") paras.push(c);
      else if (!SKIP.has(c.tag)) go(c);
    }
  })(child(root, "w:body") || { kids: [] });
  for (const tc of walk(root, "w:tc")) for (const p of walk(tc, "w:p")) cells.add(p);
  const rendered = first(walk(root, "w:lastRenderedPageBreak"));
  const breaks = [...walk(root, "w:br")].some((b) => b.attrs["w:type"] === "page") || [...walk(root, "w:pageBreakBefore")].some(on);
  const known = rendered || breaks;
  const blocks = [];
  let page = 1, section = "";
  for (const p of paras) {
    const [text, marks] = paragraph(p);
    const ppr = child(p, "w:pPr");
    if (!rendered && ppr && on(child(ppr, "w:pageBreakBefore"))) page++;
    let start = page;
    const mid = [];
    for (const [at, kind] of marks) {
      if ((kind === "rendered") === rendered) { page++; if (at === 0) start = page; else mid.push([at, page]); }
    }
    if (!text) continue;
    let level = null;
    if (ppr) {
      const st = child(ppr, "w:pStyle"), lv = child(ppr, "w:outlineLvl");
      if (st && st.attrs["w:val"] in styles) level = styles[st.attrs["w:val"]];
      else if (lv && /^\d+$/.test(lv.attrs["w:val"] || "9") && +lv.attrs["w:val"] < 9) level = +lv.attrs["w:val"] + 1;
    }
    if (level !== null && level > 0) section = text;
    blocks.push({ text, kind: level !== null ? "heading" : cells.has(p) ? "cell" : "text", page: known ? start : null,
      section, breaks: known ? mid : [] });
  }
  return { blocks, pages: known ? page : null };
}

/* ---- Markdown and plain text ---- */
export function stripInline(t) {
  t = t.replace(/!\[[^\]]*\]\([^)]*\)/g, "").replace(/\[([^\]]+)\]\([^)]*\)/g, "$1").replaceAll("`", "");
  t = t.replace(/(\*\*|__)(.+?)\1/g, "$2");
  return t.replace(/(^|[^A-Za-z0-9*_])([*_])([^*_ ](?:[^*_]*[^*_ ])?)\2(?![A-Za-z0-9])/g, "$1$3");
}

export function readMarkdown(text) {
  const blocks = [];
  let section = "", buf = [], kind = "text", fenced = false;
  const flush = () => {
    const t = squash(stripInline(buf.join(" ")));
    if (t) blocks.push({ text: t, kind, page: null, section, breaks: [] });
    buf = [];
  };
  for (const raw of text.replace(/\r\n?/g, "\n").split("\n")) {
    const line = raw.replace(/^[ \t]+|[ \t]+$/g, "");
    if (line.startsWith("```")) { flush(); fenced = !fenced; continue; }
    if (fenced) continue;
    if (!line || /^(?:-{3,}|\*{3,}|_{3,}|={3,})$/.test(line)) { flush(); kind = "text"; continue; }
    let m = /^#{1,6} +(.*?)(?: +#+)?$/.exec(line);
    if (m) {
      flush(); kind = "text";
      const head = squash(stripInline(m[1]));
      if (head) { section = head; blocks.push({ text: head, kind: "heading", page: null, section, breaks: [] }); }
      continue;
    }
    if (line.startsWith("|")) {
      flush();
      const cells = line.replace(/^\|+|\|+$/g, "").split("|").map((c) => squash(stripInline(c)));
      if (!cells.every((c) => /^:?-+:?$/.test(c) || !c)) {
        for (const c of cells) if (c) blocks.push({ text: c, kind: "cell", page: null, section, breaks: [] });
      }
      continue;
    }
    m = /^(?:[-*+]|[0-9]{1,3}[.)]) +(.*)$/.exec(line);
    if (m) { flush(); kind = "list"; buf = [m[1]]; continue; }
    buf.push(line.startsWith(">") ? line.replace(/^[> ]+/, "") : line);
  }
  flush();
  return { blocks, pages: null };
}

export function decode(bytes) {
  try { return new TextDecoder("utf-8", { fatal: true }).decode(bytes); } catch { /* not UTF-8 */ }
  if ((bytes[0] === 0xff && bytes[1] === 0xfe) || (bytes[0] === 0xfe && bytes[1] === 0xff)) {
    return new TextDecoder(bytes[0] === 0xff ? "utf-16le" : "utf-16be").decode(bytes);
  }
  return new TextDecoder("windows-1252").decode(bytes);
}

export function sentenceRows(doc) {
  const rows = [];
  let para = 0;
  for (const b of doc.blocks) {
    if (b.kind === "heading") { para = 0; continue; }
    para++;
    const t = Array.from(b.text);
    for (const [a, z] of spans(b.text)) {
      let page = b.page;
      for (const [at, p] of b.breaks) if (a >= at) page = p;
      const place = page ? `p. ${page}` : `paragraph ${para}`;
      rows.push({ id: "c" + String(rows.length + 1).padStart(3, "0"), text: t.slice(a, z).join(""), page,
        where: b.section ? `${b.section}, ${place}` : place });
    }
  }
  return rows;
}

/* Returns null for file types this page cannot split by itself (PDF). */
export function readReport(name, bytes) {
  const ext = name.toLowerCase().split(".").pop();
  if (ext === "docx") return sentenceRows(readDocx(bytes));
  if (ext === "md" || ext === "txt") return sentenceRows(readMarkdown(decode(bytes)));
  return null;
}
