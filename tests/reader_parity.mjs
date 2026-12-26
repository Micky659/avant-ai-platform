/* Runs the reader page's own code on the cases that tests/test_reader_parity.py sends in. */
import { readFileSync } from "node:fs";
import { canonical, computeSeal, drawOrder, sha256 } from "../web/reader/src/seal.js";
import { mostBad, nextStep, resultSentence } from "../web/reader/src/limits.js";
import { cut, spans, squash, useRules } from "../web/reader/src/split.js";
import { readReport } from "../web/reader/src/report.js";

const job = JSON.parse(readFileSync(0, "utf8"));
useRules(job.rules);
console.log(JSON.stringify({
  sha: job.sha.map((x) => sha256(Uint8Array.from(Buffer.from(x, "base64")))),
  canonical: canonical(job.record),
  seal: computeSeal(job.record),
  order: drawOrder("abc", "42", job.ids),
  limits: job.limits.map(([t, d, m]) => [mostBad(t, d, m), resultSentence(t, d, m)]),
  steps: job.steps.map((s) => nextStep(s)),
  spans: job.texts.map((t) => spans(squash(t))),
  cut: job.texts.map((t) => cut(squash(t))),
  files: job.files.map((f) => readReport(f, new Uint8Array(readFileSync(f)))),
}));
