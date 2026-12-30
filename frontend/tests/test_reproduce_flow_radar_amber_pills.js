/**
 * In-situ reproduction test for DEFECT-20261230-224837 (flow-radar-active-pill-amber)
 * Verifies active pills/buttons in Flow and Radar use canonical Bloomberg amber tokens
 * (zero legacy blue #00b0ff / purple #c084fc / glow box-shadows).
 */
import { strict as assert } from 'assert';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const flowCss = fs.readFileSync(path.resolve(__dirname, '../src/styles/flow.css'), 'utf8');
const radarCss = fs.readFileSync(path.resolve(__dirname, '../src/styles/radar.css'), 'utf8');

const flowDurationActive = flowCss.match(/\.flow-duration-btn\.active\s*\{([^}]+)\}/)?.[1] || '';
const flowModeActive = flowCss.match(/\.flow-mode-btn\.active\s*\{([^}]+)\}/)?.[1] || '';
const radarPillActive = radarCss.match(/\.radar-filter-pill\.active\s*\{([^}]+)\}/)?.[1] || '';

assert(flowDurationActive.includes('var(--bb-amber'), `.flow-duration-btn.active must use --bb-amber tokens, got: ${flowDurationActive.trim()}`);
assert(!flowDurationActive.includes('#00b0ff') && !flowDurationActive.includes('box-shadow'), `.flow-duration-btn.active must not use legacy blue/glow`);

assert(flowModeActive.includes('var(--bb-amber'), `.flow-mode-btn.active must use --bb-amber tokens, got: ${flowModeActive.trim()}`);
assert(!flowModeActive.includes('#c084fc') && !flowModeActive.includes('box-shadow'), `.flow-mode-btn.active must not use legacy purple/glow`);

assert(radarPillActive.includes('var(--bb-amber'), `.radar-filter-pill.active must use --bb-amber tokens, got: ${radarPillActive.trim()}`);
assert(!radarPillActive.includes('var(--bb-info)'), `.radar-filter-pill.active must not use --bb-info blue fill`);

console.log('GREEN: Flow and Radar active pills use canonical Bloomberg amber tokens.');
