import assert from 'node:assert/strict';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import ts from 'typescript';

const tmp = await mkdtemp(path.join(tmpdir(), 'prism-get-scan-test-'));

try {
  for (const name of ['api', 'prism-config', 'url-utils']) {
    const sourcePath = path.resolve(`src/lib/${name}.ts`);
    const compiled = ts.transpileModule(await readFile(sourcePath, 'utf8'), {
      compilerOptions: {
        module: ts.ModuleKind.ES2022,
        target: ts.ScriptTarget.ES2022,
        isolatedModules: true,
      },
      fileName: sourcePath,
    }).outputText.replace(/from '\.\/(prism-config|url-utils)'/g, "from './$1.mjs'");
    await writeFile(path.join(tmp, `${name}.mjs`), compiled, 'utf8');
  }
  const { getScan, listScans, setWatchlistPaused } = await import(pathToFileURL(path.join(tmp, 'api.mjs')).href);

  const requested = [];
  const respond = (status, body) => {
    globalThis.fetch = async (url) => {
      requested.push(url);
      return new Response(body, { status });
    };
  };

  const scan = { scan_id: 'abc123', status: 'completed', results: { opsec_score: 72 } };
  respond(200, JSON.stringify(scan));
  assert.deepEqual(await getScan('abc123'), scan);
  assert.equal(requested.at(-1), '/api/scan/abc123');

  respond(404, JSON.stringify({ error: 'Scan not found' }));
  await assert.rejects(getScan('missing'), { message: 'HTTP 404: Scan not found' });

  respond(401, JSON.stringify({ detail: 'Invalid or missing API key. Pass X-API-Key header.' }));
  await assert.rejects(getScan('abc123'), {
    message: 'HTTP 401: Invalid or missing API key. Pass X-API-Key header.',
  });

  respond(200, '<html>proxy error</html>');
  await assert.rejects(getScan('abc123'), { message: /^Invalid JSON from server/ });

  respond(503, '<html>gateway unavailable</html>');
  await assert.rejects(listScans(), { message: 'HTTP 503' });
  respond(200, JSON.stringify([{}]));
  await assert.rejects(listScans(), { message: 'Invalid scan history from server' });
  respond(422, JSON.stringify({ detail: [{ msg: 'Missing value' }] }));
  await assert.rejects(setWatchlistPaused('abc123', true), { message: 'HTTP 422: Missing value' });

  console.log('get scan tests passed');
} finally {
  await rm(tmp, { recursive: true, force: true });
}
