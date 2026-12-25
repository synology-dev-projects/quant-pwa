/**
 * frontend/tests/run_all.js
 * Auto-discovering runner for ALL frontend DOM, component, and layout test suites.
 * Supports optional `--files a.js,b.js` for targeted Tier 1 pre-commit runs.
 * Runs all suites to completion before exiting so CI reports every failure in one pass.
 */
import { spawnSync } from 'child_process';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const TEST_FILE_PATTERN = /^(test_.*|audit_layout)\.js$/;

function discoverSuites() {
  return fs
    .readdirSync(__dirname)
    .filter((name) => name !== 'run_all.js' && TEST_FILE_PATTERN.test(name))
    .sort();
}

function parseSelectedSuites(argv) {
  const filesIdx = argv.indexOf('--files');
  if (filesIdx !== -1 && argv[filesIdx + 1]) {
    return argv[filesIdx + 1]
      .split(',')
      .map((s) => path.basename(s.trim()))
      .filter((s) => s && s !== 'run_all.js' && fs.existsSync(path.resolve(__dirname, s)));
  }
  return discoverSuites();
}

const testSuites = parseSelectedSuites(process.argv.slice(2));

if (testSuites.length === 0) {
  console.log('No matching frontend DOM test suites to run.');
  process.exit(0);
}

console.log('==================================================================');
console.log(`  RUNNING ${testSuites.length} FRONTEND DOM & LAYOUT TEST SUITES`);
console.log('==================================================================\n');

const startTime = Date.now();
let passedCount = 0;
const failedSuites = [];

for (const suite of testSuites) {
  const suitePath = path.resolve(__dirname, suite);
  const suiteStart = Date.now();
  console.log(`▶ [${passedCount + failedSuites.length + 1}/${testSuites.length}] Executing: ${suite}...`);

  const res = spawnSync(process.execPath, [suitePath], {
    stdio: 'inherit',
    cwd: path.resolve(__dirname, '..'),
  });

  const elapsed = ((Date.now() - suiteStart) / 1000).toFixed(2);

  if (res.status !== 0) {
    console.error(`\n❌ FAILED: ${suite} (exit code ${res.status}) in ${elapsed}s\n`);
    failedSuites.push(suite);
    continue;
  }

  console.log(`✓ PASSED: ${suite} (${elapsed}s)\n`);
  passedCount++;
}

const totalDuration = ((Date.now() - startTime) / 1000).toFixed(2);
console.log('==================================================================');
if (failedSuites.length > 0) {
  console.error(`  ${passedCount}/${testSuites.length} PASSED, ${failedSuites.length} FAILED IN ${totalDuration}s:`);
  for (const f of failedSuites) {
    console.error(`    - ${f}`);
  }
  console.log('==================================================================');
  process.exit(1);
}
console.log(`  ALL ${passedCount}/${testSuites.length} TEST SUITES PASSED CLEANLY IN ${totalDuration}s!`);
console.log('==================================================================');
