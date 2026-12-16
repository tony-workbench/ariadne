// Build the stage page for each recorded frame as static HTML (no browser needed), for the
// cloud layout check in tests/layout_check.py. It uses the same frames.js the stage uses.
// Usage: node tests/render_static.js <mode: fixture|live> <frame> ...  -> JSON {frame: html}
// A <frame> that contains a slash is read as a path to a facts file (tests/fake_chrome.py).
'use strict';
const fs = require('fs');
const path = require('path');
const REPO = path.resolve(__dirname, '..');
const F = require(path.join(REPO, 'site', 'frames.js'));
const page = fs.readFileSync(path.join(REPO, 'site', 'stage.html'), 'utf8');
const mode = process.argv[2];
const out = {};
for (const name of process.argv.slice(3)) {
  const file = name.indexOf('/') >= 0 ? name : path.join(REPO, 'site', 'fixtures', name + '.json');
  const f = JSON.parse(fs.readFileSync(file, 'utf8'));
  F.setFixture(mode !== 'live');
  if (mode === 'live') { f.shop_url = 'http://127.0.0.1:1/'; }
  const v = F.frameView(f);
  const qv = F.quotaView(f);
  let center = v.center;
  // The live shop is an iframe inside #shop-slot, which fills .center exactly (position:
  // absolute; inset: 0), so the iframe takes .center's height. WeasyPrint does not resolve
  // that percentage through the slot, so the stand-in box sits straight in .center, which
  // gives it the same height. demo/screens.py checks the real iframe's height in Chrome.
  center = center.replace('<div id="shop-slot" data-testid="shop"></div>',
                          '<div class="shop-frame" data-testid="shop"></div>');
  const off = f.frame === 'reopened' && (f.restore || {}).remote_connects === 0;
  let html = page
    .replace(/<script[^>]*><\/script>/g, '')
    .replace('<span class="agent" id="agent-label" data-testid="agent-label"></span>',
             '<span class="agent" id="agent-label">Agent: ' + F.esc(f.backend_label) + '</span>')
    .replace('<span class="net" id="net" data-testid="net">Online</span>',
             '<span class="net' + (off ? ' offline' : '') + '" id="net">' + (off ? 'Offline restore' : 'Online') + '</span>')
    .replace('>Loading...</h1>', '>' + F.esc(v.title) + '</h1>')
    .replace('<div class="center" id="center"></div>', '<div class="center" id="center">' + center + '</div>')
    .replace('<div class="helpers" id="helpers" data-testid="helpers"></div>',
             '<div class="helpers" id="helpers">' + v.helpers.slice(0, 2).map(h => '<p>' + h + '</p>').join('') + '</div>')
    .replace('<div class="actions" id="actions"></div>', '<div class="actions" id="actions">' + v.actions + '</div>')
    .replace('<span class="quota-text" id="quota-text"></span>', '<span class="quota-text" id="quota-text">' + F.esc(qv.text) + '</span>')
    .replace('<div class="bar" id="bar"></div>', '<div class="bar" id="bar">' + F.quotaHtml(qv) + '</div>')
    .replace('<div class="ghost" id="ghost" hidden></div>',
             '<div class="ghost" id="ghost"' + (qv.ghost ? '' : ' hidden') + '>' + F.esc(qv.ghostText) + '</div>');
  // WeasyPrint draws <button> as a form control with its own width; a browser shrinks it
  // to its text. An inline-block span with the same classes lays out like the browser.
  html = html.replace(/<button /g, '<span role="button" ').replace(/<\/button>/g, '</span>');
  if (f.receipt) { html = html.replace('id="receipt-link" type="button" hidden', 'id="receipt-link" type="button"'); }
  // same rule as stage.css `button`, placed before it so .primary/.link/.secondary still win
  html = html.replace('<link rel="stylesheet"', '<style>[role=button] { display: inline-block; text-align: center; ' +
                      'font: 700 28px -apple-system, "SF Pro Text", "Segoe UI", Helvetica, Arial, sans-serif; }</style><link rel="stylesheet"');
  out[name] = html;
}
process.stdout.write(JSON.stringify(out));
