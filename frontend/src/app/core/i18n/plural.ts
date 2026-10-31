/**
 * The one ICU construct the interface needs: plurals.
 *
 *   "{count, plural, =0 {No offer} one {# offer} other {# offers}}"
 *
 * Transloco's default transpiler only fills {{ params }}; the full
 * messageformat plugin would add a parser for every ICU feature and two more
 * packages for this one need. The syntax is ICU's, so a translator reads it
 * as usual, and the categories come from Intl.PluralRules: French says
 * "1,5 an" and "0 offre" (one), English "1.5 years" and "0 offers" (other).
 *
 * `#` becomes the number written for the language (1 000 in French).
 */
const OPEN = /\{\s*(\w+)\s*,\s*plural\s*,/g;

export function formatPlurals(text: string, params: Record<string, unknown> | undefined, lang: string): string {
  if (!text.includes('plural')) return text;
  let out = '';
  let from = 0;
  OPEN.lastIndex = 0;
  for (let m = OPEN.exec(text); m; m = OPEN.exec(text)) {
    const end = closingBrace(text, m.index);
    if (end < 0) break;
    const value = Number(params?.[m[1]]);
    out += text.slice(from, m.index);
    out += Number.isFinite(value) ? choose(text.slice(m.index + m[0].length, end), value, lang) : text.slice(m.index, end + 1);
    from = end + 1;
    OPEN.lastIndex = from;
  }
  return out + text.slice(from);
}

/** The branch for `value`: an exact =n first, then the language's category, then other. */
function choose(body: string, value: number, lang: string): string {
  const branches = new Map<string, string>();
  const re = /\s*(=\d+|zero|one|two|few|many|other)\s*\{/g;
  for (let m = re.exec(body); m; m = re.exec(body)) {
    const start = m.index + m[0].length - 1;
    const end = closingBrace(body, start);
    if (end < 0) break;
    branches.set(m[1], body.slice(start + 1, end));
    re.lastIndex = end + 1;
  }
  const category = new Intl.PluralRules(lang).select(value);
  const branch = branches.get(`=${value}`) ?? branches.get(category) ?? branches.get('other') ?? '';
  return branch.replace(/#/g, new Intl.NumberFormat(lang, { maximumFractionDigits: 1 }).format(value));
}

/** Index of the brace that closes the one at `open`, or -1. */
function closingBrace(text: string, open: number): number {
  let depth = 0;
  for (let i = open; i < text.length; i++) {
    if (text[i] === '{') depth++;
    else if (text[i] === '}' && --depth === 0) return i;
  }
  return -1;
}
