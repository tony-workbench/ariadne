// Checks every stage frame against the plan's page 3 rules, using the shared frame
// copy (site/frames.js) and facts recorded from real runs (site/fixtures/*.json).
// Rules per frame: exactly one main action at most, at most two helper lines, a short
// title, no CJK, no raw paths or digests on screen, no "undefined"/"NaN"/"null".
// Usage: node tests/ui_check.js [--json]. Exit code 1 if any frame fails.
'use strict';
const fs = require('fs');
const path = require('path');
const repo = path.resolve(__dirname, '..');
const F = require(path.join(repo, 'site', 'frames.js'));
F.setFixture(true);

const fixDir = path.join(repo, 'site', 'fixtures');
const fixtures = {};
for (const name of fs.readdirSync(fixDir).filter((n) => n.endsWith('.json'))) {
  fixtures[name.replace(/\.json$/, '')] = JSON.parse(fs.readFileSync(path.join(fixDir, name), 'utf8'));
}

// Frames that only last a moment are checked by giving a neighbouring recorded state the
// frame name the server sends at that moment (see ariadne/app.py frame_for).
const derived = {
  checking_again: 'route_failed',
  approval_expired: 'verified',
  removing: 'verified',
  removed: 'rendered',
  restoring: 'rendered',
  resetting: 'start',
};
const cases = [];
for (const [name, f] of Object.entries(fixtures)) cases.push([name, f]);
for (const [name, from] of Object.entries(derived)) {
  if (fixtures[from]) cases.push([name, Object.assign({}, fixtures[from], {frame: name})]);
}
const CJK = /[\u3000-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uff00-\uffef]/;
const strip = (h) => String(h || '').replace(/<[^>]*>/g, ' ').replace(/&[a-z#0-9]+;/g, ' ');
const results = [];
let failed = 0;
for (const [name, f] of cases) {
  const v = F.frameView(f);
  const html = [v.title, v.center, (v.helpers || []).join(' '), v.actions].join(' ');
  const text = strip(html);
  const problems = [];
  const primaries = (String(v.actions || '').match(/class="primary"/g) || []).length;
  if (primaries > 1) problems.push('more than one main action (' + primaries + ')');
  if ((v.helpers || []).length > 2) problems.push('more than two helper lines');
  const title = strip(v.title).trim();
  if (!title) problems.push('empty title');
  if (title.length > 48) problems.push('title longer than 48 characters: ' + title);
  if (CJK.test(html)) problems.push('CJK text on screen');
  if (/\bundefined\b|\bNaN\b|\bnull\b|\[object/.test(text)) problems.push('undefined/NaN/null shown');
  if (/[0-9a-f]{32,}/.test(text)) problems.push('raw digest on screen');
  if (/\/(home|tmp|Users|private)\//.test(text)) problems.push('absolute path on screen');
  if (title === f.frame && name !== 'resetting') problems.push('fell through to the default frame');
  if (problems.length) failed += 1;
  results.push({frame: name, title, primaries, helpers: (v.helpers || []).length, ok: !problems.length, problems});
}
if (process.argv.includes('--json')) {
  process.stdout.write(JSON.stringify({frames: results.length, failed, results}, null, 1) + '\n');
} else {
  for (const r of results) {
    console.log((r.ok ? 'PASS ' : 'FAIL ') + r.frame.padEnd(26) + r.title + (r.ok ? '' : '  <- ' + r.problems.join('; ')));
  }
  console.log(results.length + ' frames, ' + failed + ' failed');
}
process.exit(failed ? 1 : 0);
