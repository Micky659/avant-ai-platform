/* What a clean draw proves. Exact whole-number arithmetic, same as avant/record/limits.py. */

function comb(n, k) {
  if (k < 0 || k > n) return 0n;
  k = Math.min(k, n - k);
  let c = 1n;
  for (let i = 1; i <= k; i++) c = (c * BigInt(n - k + i)) / BigInt(i);
  return c;
}

export function mostBad(total, drawn, missed) {
  if (drawn === 0) return total;
  const ways = comb(total, drawn);
  let best = missed;
  for (let bad = missed; bad <= total - (drawn - missed); bad++) {
    let few = 0n;
    for (let x = 0; x <= Math.min(missed, bad); x++) few += comb(bad, x) * comb(total - bad, drawn - x);
    if (few * 20n > ways) best = bad; else break;
  }
  return best;
}

export function resultSentence(total, drawn, missed) {
  if (drawn === total) return `All ${total} claims drawn, ${drawn - missed} backed.`;
  if (drawn < 10) return `${drawn} of ${total} claims drawn. Too few to say anything about the rest.`;
  const limit = mostBad(total, drawn, missed);
  const seen = `${drawn} of ${total} claims drawn, ` + (missed ? `${drawn - missed} backed, ${missed} not.` : "all backed.");
  if (limit === 0 && missed === 0) return `${seen} No others are likely to be unbacked (95% confidence).`;
  return `${seen} Up to ${limit} of the ${total} could ${missed ? "" : "still "}be unbacked (95% confidence).`;
}

export function nextStep(draws, summaryContradicted = false) {
  if (summaryContradicted) return "return";
  const missed = draws.reduce((s, d) => s + d[1], 0);
  if (missed === 0) return "accept";
  if (missed === 1) return draws.length === 1 ? "draw_more" : "accept";
  return "return";
}

export const NEXT_STEP_TEXT = {
  accept: "Accept.",
  draw_more: "Draw 10 more. Return the report on any further miss.",
  return: "Return the report with the list of misses. The author explains or corrects them.",
};
