/* Cuts text into sentences at exactly the same characters as avant/check/split.py. Change the two together. */

let ABBR, BEFORE_NUMBER, MONTHS, LABELS;
export function useRules(rules) {
  ABBR = new Set(rules.abbreviations);
  BEFORE_NUMBER = new Set(rules.before_number);
  MONTHS = new Set(rules.months);
  LABELS = new Set(rules.labels);
}

const ENDERS = new Set(".!?\u2026");
const CLOSERS = new Set("\"')]\u201d\u2019\u00bb\u201c");
const OPENERS = new Set("\"'([\u201c\u2018\u00ab\u201e");
const CITE = /^ ?\[(?:S?[0-9]{1,3})(?: ?[,;\u2013-] ?S?[0-9]{1,3})*\]/;
export const SPACES = new Set("\t\n\x0b\x0c\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff");
export const DROPPED = new Set(["\u00ad", "\u200b"]);
const LETTER = /^\p{L}$/u;
const DECIMAL = /^\p{Nd}+$/u;

export function squash(text) {
  const out = [];
  for (const ch of text) {
    if (DROPPED.has(ch)) continue;
    if (SPACES.has(ch)) { if (out.length && out[out.length - 1] !== " ") out.push(" "); } else out.push(ch);
  }
  if (out.length && out[out.length - 1] === " ") out.pop();
  return out.join("");
}

function wordBefore(t, i) {
  let j = i;
  while (j > 0 && t[j - 1] !== " " && !OPENERS.has(t[j - 1])) j--;
  return t.slice(j, i);
}
function wordAt(t, k) {
  let j = k;
  while (j < t.length && LETTER.test(t[j])) j++;
  return t.slice(k, j).join("");
}

/* Offsets count characters, not UTF-16 units, as Python does. */
export function spans(text) {
  const t = Array.from(text);
  const n = t.length;
  const out = [];
  let start = 0, i = 0;
  while (i < n) {
    if (!ENDERS.has(t[i])) { i++; continue; }
    const first = i;
    let j = i + 1;
    while (j < n && ENDERS.has(t[j])) j++;
    while (j < n && CLOSERS.has(t[j])) j++;
    for (;;) {
      const m = CITE.exec(t.slice(j, j + 400).join(""));
      if (!m) break;
      j += m[0].length;
    }
    if (j >= n) break;
    if (t[j] !== " ") { i = j; continue; }
    const k = j + 1;
    if (k >= n) break;
    const next = t[k];
    if (t[first] === "." && j === first + 1) {
      const raw = wordBefore(t, first);
      const word = raw.join("").toLowerCase();
      const w = Array.from(word);
      const after = wordAt(t, k).toLowerCase();
      const label = first > w.length && LABELS.has(wordBefore(t, first - w.length - 1).join("").toLowerCase());
      if (ABBR.has(word) || (w.length === 1 && LETTER.test(word) && !label)
          || (BEFORE_NUMBER.has(word) && next >= "0" && next <= "9")
          || (w.length >= 3 && w[w.length - 2] === "." && LETTER.test(w[w.length - 1]))
          || (DECIMAL.test(word) && w.length <= 2 && MONTHS.has(after))) { i = j; continue; }
    }
    if (LETTER.test(next) && next === next.toLowerCase() && next !== next.toUpperCase()) { i = j; continue; }
    out.push([start, j]);
    start = i = k;
  }
  if (start < n) out.push([start, n]);
  return out;
}

export function cut(text) {
  const t = Array.from(text);
  return spans(text).map(([a, b]) => t.slice(a, b).join(""));
}
