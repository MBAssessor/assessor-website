// Review text is evidence for a person; it never creates declaration fields.
export function documentOcrReview(document) {
  const source = document?.extracted_fields?._source;
  const value = source?.review;
  if (!value || value.version !== 1 || value.requires_review !== true ||
      typeof value.source_sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(value.source_sha256) ||
      value.source_sha256 !== source.sha256 || value.source_sha256 !== document.sha256 ||
      typeof value.text !== 'string' || value.text.length > 200000 ||
      typeof value.complete !== 'boolean' || !Array.isArray(value.pages) ||
      value.pages.length < 1 || value.pages.length > 20) return null;
  const characters = Array.from(value.text);
  if (characters.length > 100000) return null;
  const confidence = value => value === null || (Number.isInteger(value) && value >= 0 && value <= 100);
  let previousEnd = 0;
  const pages = [];
  for (const [index, page] of value.pages.entries()) {
    if (!page || page.page !== index + 1 || !Number.isInteger(page.start) ||
        !Number.isInteger(page.end) || page.start < previousEnd || page.end < page.start ||
        (index === 0 && page.start !== 0) ||
        (index > 0 && (page.start !== previousEnd + 1 || characters[previousEnd] !== '\n')) ||
        page.end > characters.length || !['pdf_text', 'tesseract_local'].includes(page.method) ||
        !confidence(page.mean_confidence) || !confidence(page.minimum_confidence) ||
        typeof page.uncertain !== 'boolean' || typeof page.text_available !== 'boolean') return null;
    const text = characters.slice(page.start, page.end).join('');
    // Python str.strip whitespace includes U+001C..001F and U+0085, but not U+FEFF.
    const available = /[^\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]/u.test(text);
    if (page.text_available !== available || (!available && !page.uncertain) ||
        (page.method === 'pdf_text' && (page.mean_confidence !== null || page.minimum_confidence !== null || page.uncertain)) ||
        (page.method === 'tesseract_local' && !page.uncertain &&
          (page.mean_confidence === null || page.minimum_confidence === null || page.mean_confidence < 85 || page.minimum_confidence < 70))) return null;
    pages.push({ number: page.page, text,
      method: page.method, confidence: page.mean_confidence, minimumConfidence: page.minimum_confidence,
      uncertain: page.uncertain, available: page.text_available });
    previousEnd = page.end;
  }
  if (previousEnd !== characters.length ||
      value.complete !== pages.every(page => page.available)) return null;
  return { complete: value.complete, pages };
}
