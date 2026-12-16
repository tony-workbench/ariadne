// Prints what a viewer sees in the silent 60-second run, frame by frame, as plain text,
// from the shared frame copy (site/frames.js) and the recorded fixtures. Used for the
// simulated blind pre-test (docs/blind-test.md). Usage: node demo/blind_view.js
'use strict';
const fs = require('fs');
const path = require('path');
const repo = path.resolve(__dirname, '..');
const F = require(path.join(repo, 'site', 'frames.js'));
F.setFixture(true);
const order = ['start', 'saved', 'thinking', 'route_failed', 'verified', 'rendering', 'rendered', 'reopened'];
const strip = (h) => String(h || '').replace(/<[^>]*>/g, ' ').replace(/&rarr;/g, '->').replace(/&mdash;/g, '-')
  .replace(/&[a-z#0-9]+;/g, ' ').replace(/\s+/g, ' ').trim();
order.forEach((name, i) => {
  const f = JSON.parse(fs.readFileSync(path.join(repo, 'site', 'fixtures', name + '.json'), 'utf8'));
  const v = F.frameView(f);
  const lines = ['Screen ' + (i + 1) + ':', '  Title: ' + strip(v.title)];
  const c = strip(v.center);
  if (c) lines.push('  Middle: ' + c);
  (v.helpers || []).forEach((h) => lines.push('  Small text: ' + strip(h)));
  const a = strip(v.actions);
  if (a) lines.push('  Buttons: ' + a);
  process.stdout.write(lines.join('\n') + '\n');
});
