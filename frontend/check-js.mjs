// Checks that the JavaScript served from cozmonaute/static matches its TypeScript sources.
// Compiles frontend/ts into a temporary folder and compares each file with the committed one.
import {execFileSync} from 'node:child_process';
import {mkdtempSync, readdirSync, readFileSync, rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createRequire} from 'node:module';
const require = createRequire(import.meta.url);

const out = mkdtempSync(join(tmpdir(), 'cozmonaute-js-'));
try {
  execFileSync(process.execPath, [require.resolve('typescript/bin/tsc'), '-p', '.', '--outDir', out], {stdio: 'inherit'});
  const stale = readdirSync(out).filter(name => name.endsWith('.js'))
    .filter(name => readFileSync(join(out, name), 'utf8') !== readFileSync(join('cozmonaute/static', name), 'utf8'));
  if (stale.length) {
    console.error(`JavaScript needs rebuilding (npm run build:js): ${stale.join(', ')}`);
    process.exit(1);
  }
  console.log('Interface JavaScript matches its TypeScript sources.');
} finally {
  rmSync(out, {recursive: true, force: true});
}
