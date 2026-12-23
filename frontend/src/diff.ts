export type DiffKind = "same" | "del" | "ins";

export type DiffSegment = {
  kind: DiffKind;
  text: string;
};

export type DiffResult = {
  exactMatch: boolean;
  segments: DiffSegment[];
};

const JP_TRAILING_PUNCT = new Set(["。", "．", ".", "！", "!", "？", "?"]);
const EN_EDGE_PUNCT = /^[.,!?;:"']+|[.,!?;:"']+$/g;

function isWhitespace(char: string): boolean {
  return /\s/u.test(char);
}

/** Significant Japanese code points: no whitespace; strip trailing sentence punctuation. */
export function significantJapaneseChars(input: string): string[] {
  const chars = Array.from(input);
  while (chars.length > 0) {
    const last = chars[chars.length - 1]!;
    if (isWhitespace(last) || JP_TRAILING_PUNCT.has(last)) {
      chars.pop();
      continue;
    }
    break;
  }
  return chars.filter((char) => !isWhitespace(char));
}

/** Lowercase and strip leading/trailing punctuation; keep mid-word apostrophes (don't, I'm). */
export function normalizeEnglishWord(word: string): string {
  return word.toLowerCase().replace(EN_EDGE_PUNCT, "");
}

function mergeSegments(segments: DiffSegment[]): DiffSegment[] {
  const merged: DiffSegment[] = [];
  for (const segment of segments) {
    if (!segment.text) continue;
    const prev = merged[merged.length - 1];
    if (prev && prev.kind === segment.kind) {
      prev.text += segment.text;
    } else {
      merged.push({ kind: segment.kind, text: segment.text });
    }
  }
  return merged;
}

function lcsTable(aLen: number, bLen: number, equal: (i: number, j: number) => boolean): number[][] {
  const table: number[][] = Array.from({ length: aLen + 1 }, () => Array(bLen + 1).fill(0));
  for (let i = aLen - 1; i >= 0; i -= 1) {
    for (let j = bLen - 1; j >= 0; j -= 1) {
      table[i]![j] = equal(i, j)
        ? table[i + 1]![j + 1]! + 1
        : Math.max(table[i + 1]![j]!, table[i]![j + 1]!);
    }
  }
  return table;
}

/**
 * Character-level LCS diff for Japanese answers.
 * Whitespace and trailing sentence punctuation are ignored for equality / exactMatch.
 */
export function diffJapanese(attempt: string, reference: string): DiffResult {
  const a = significantJapaneseChars(attempt);
  const b = significantJapaneseChars(reference);
  const exactMatch = a.length === b.length && a.every((char, i) => char === b[i]);

  if (a.length === 0 && b.length === 0) {
    return { exactMatch: true, segments: [] };
  }

  const table = lcsTable(a.length, b.length, (i, j) => a[i] === b[j]);
  const raw: DiffSegment[] = [];
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      raw.push({ kind: "same", text: b[j]! });
      i += 1;
      j += 1;
    } else if (table[i + 1]![j]! >= table[i]![j + 1]!) {
      raw.push({ kind: "del", text: a[i]! });
      i += 1;
    } else {
      raw.push({ kind: "ins", text: b[j]! });
      j += 1;
    }
  }
  while (i < a.length) {
    raw.push({ kind: "del", text: a[i]! });
    i += 1;
  }
  while (j < b.length) {
    raw.push({ kind: "ins", text: b[j]! });
    j += 1;
  }

  return { exactMatch, segments: mergeSegments(raw) };
}

/**
 * Word-level LCS diff for English answers.
 * Equality ignores case and leading/trailing punctuation; "same" uses reference wording.
 */
export function diffEnglish(attempt: string, reference: string): DiffResult {
  const aWords = attempt.trim() ? attempt.trim().split(/\s+/u) : [];
  const bWords = reference.trim() ? reference.trim().split(/\s+/u) : [];
  const aNorm = aWords.map(normalizeEnglishWord);
  const bNorm = bWords.map(normalizeEnglishWord);
  const exactMatch =
    aNorm.length === bNorm.length && aNorm.every((word, i) => word === bNorm[i]);

  if (aWords.length === 0 && bWords.length === 0) {
    return { exactMatch: true, segments: [] };
  }

  const table = lcsTable(aWords.length, bWords.length, (i, j) => aNorm[i] === bNorm[j]);
  const raw: DiffSegment[] = [];
  let i = 0;
  let j = 0;
  while (i < aWords.length && j < bWords.length) {
    if (aNorm[i] === bNorm[j]) {
      raw.push({ kind: "same", text: bWords[j]! });
      i += 1;
      j += 1;
    } else if (table[i + 1]![j]! >= table[i]![j + 1]!) {
      raw.push({ kind: "del", text: aWords[i]! });
      i += 1;
    } else {
      raw.push({ kind: "ins", text: bWords[j]! });
      j += 1;
    }
  }
  while (i < aWords.length) {
    raw.push({ kind: "del", text: aWords[i]! });
    i += 1;
  }
  while (j < bWords.length) {
    raw.push({ kind: "ins", text: bWords[j]! });
    j += 1;
  }

  // Merge adjacent same-kind words with a single space between them.
  const merged: DiffSegment[] = [];
  for (const segment of raw) {
    if (!segment.text) continue;
    const prev = merged[merged.length - 1];
    if (prev && prev.kind === segment.kind) {
      prev.text += ` ${segment.text}`;
    } else {
      merged.push({ kind: segment.kind, text: segment.text });
    }
  }

  return { exactMatch, segments: merged };
}
