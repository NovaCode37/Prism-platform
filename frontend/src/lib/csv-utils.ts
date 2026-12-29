/** Encode one value as a CSV field.
 *
 * A field needs quoting when it holds a comma, a double quote or a line
 * break, and its own double quotes are doubled inside the quotes. Everything
 * else is written as it is, so a plain value stays readable.
 */
export function csvField(value: unknown): string {
  const text = value === null || value === undefined ? '' : String(value);
  if (!/[",\r\n]/.test(text)) return text;
  return `"${text.replace(/"/g, '""')}"`;
}

/** One CSV record: every cell encoded, then joined with commas. */
export function csvRow(cells: unknown[]): string {
  return cells.map(csvField).join(',');
}

/** A CSV document: one record per row, joined with newlines. */
export function toCsv(rows: unknown[][]): string {
  return rows.map(csvRow).join('\n');
}
