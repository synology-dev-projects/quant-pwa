import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const flowViewPath = path.resolve(__dirname, '../src/tabs/flow_view.js');
const flowSrc = fs.readFileSync(flowViewPath, 'utf8');

assert.ok(flowSrc.includes('data-mode="tape"'), 'FlowView must include Daily Tape & OI mode button');
assert.ok(flowSrc.includes('/api/flow/daily-tape'), 'FlowView must fetch /api/flow/daily-tape');
assert.ok(flowSrc.includes('flowBodyNetPremium'), 'FlowView must render Top Net Premium table');
assert.ok(flowSrc.includes('tapeCallsBought'), 'FlowView must render Calls Bought table');
assert.ok(flowSrc.includes('tapePutsSold'), 'FlowView must render Puts Sold table');
assert.ok(flowSrc.includes('tapePutsBought'), 'FlowView must render Puts Bought table');
assert.ok(flowSrc.includes('tapeCallsSold'), 'FlowView must render Calls Sold table');
assert.ok(flowSrc.includes('tapeOiIncrease'), 'FlowView must render Large OI Increase table');
assert.ok(flowSrc.includes('tapeOiDecrease'), 'FlowView must render Large OI Decrease table');

console.log('✅ test_flow_daily_tape.js passed!');
