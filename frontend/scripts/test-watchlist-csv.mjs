import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import ts from 'typescript';

const source = readFileSync(new URL('../src/lib/watchlist-alert-utils.ts', import.meta.url), 'utf8');
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ES2022, target: ts.ScriptTarget.ES2022 },
});
const { encodeWatchlistCsvRow } = await import(
  'data:text/javascript;base64,' + Buffer.from(outputText).toString('base64'),
);

assert.equal(
  encodeWatchlistCsvRow(['02 Jan, 08:04', 1, 0, 'Acme, Inc.', '']),
  '"02 Jan, 08:04",1,0,"Acme, Inc.",',
);
assert.equal(
  encodeWatchlistCsvRow(['02 Jan, 08:04', 2, 1, 'Acme "R&D"; North', 'first\r\nsecond']),
  '"02 Jan, 08:04",2,1,"Acme ""R&D""; North","first\r\nsecond"',
);
assert.equal(encodeWatchlistCsvRow(['time', 'added_count', 'removed_count', 'added', 'removed']),
  'time,added_count,removed_count,added,removed');
