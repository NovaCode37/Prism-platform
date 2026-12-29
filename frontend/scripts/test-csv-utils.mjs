import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import ts from 'typescript';

async function loadTsModule(path) {
  const sourceUrl = new URL(path, import.meta.url);
  const source = await readFile(sourceUrl, 'utf8');
  const output = ts.transpileModule(source, {
    compilerOptions: {
      module: ts.ModuleKind.ES2022,
      target: ts.ScriptTarget.ES2022,
    },
  }).outputText;
  return import(`data:text/javascript;charset=utf-8,${encodeURIComponent(output)}`);
}

// The smallest reader that follows RFC 4180, so a row can be read back the
// way a spreadsheet reads it.
function parseCsv(text) {
  const rows = [];
  let row = [];
  let field = '';
  let quoted = false;
  for (let i = 0; i < text.length; i += 1) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') { field += '"'; i += 1; }
      else if (c === '"') quoted = false;
      else field += c;
    } else if (c === '"') quoted = true;
    else if (c === ',') { row.push(field); field = ''; }
    else if (c === '\n') { row.push(field); rows.push(row); row = []; field = ''; }
    else if (c !== '\r') field += c;
  }
  row.push(field);
  rows.push(row);
  return rows;
}

const { csvField, csvRow, toCsv } = await loadTsModule('../src/lib/csv-utils.ts');

assert.equal(csvField('plain'), 'plain');
assert.equal(csvField(''), '');
assert.equal(csvField(null), '');
assert.equal(csvField(0), '0');
assert.equal(csvField('Acme, Inc.'), '"Acme, Inc."');
assert.equal(csvField('say "hi"'), '"say ""hi"""');
assert.equal(csvField('two\nlines'), '"two\nlines"');
assert.equal(csvRow(['a', 'b']), 'a,b');

// The reported row: the formatted time already holds a comma, and so does a
// value, which used to push the row to seven columns.
const header = ['time', 'added_count', 'removed_count', 'added', 'removed'];
const reported = toCsv([header, ['02 Jan, 08:04', 1, 0, 'Acme, Inc.', '']]);
const parsed = parseCsv(reported);
assert.equal(parsed[0].length, 5);
assert.equal(parsed[1].length, 5);
assert.deepEqual(parsed[1], ['02 Jan, 08:04', '1', '0', 'Acme, Inc.', '']);

// A quoted value, a multiline value and an empty cell survive the round trip.
const tricky = ['a "quoted" name', 'two\nlines', ''];
const roundTrip = parseCsv(toCsv([tricky]));
assert.deepEqual(roundTrip[0], tricky);

console.log('csv-utils: ok');
