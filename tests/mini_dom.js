// A small DOM for the cloud dry run. tests/fake_chrome.py hands it a page as Python parsed it
// (inline <script> source kept, as a browser keeps it), runs the real site/page-measure.js on it
// and prints what that script writes into <pre id="measure">.
// It models only what page-measure.js reads: the element tree, ids, classes, attributes,
// simple selectors, textContent (every text node, script source included) and innerText
// (drawn text only: no <script>, <style> or [hidden]). There is no layout here: sizes come
// from tests/page_layout_check.py (WeasyPrint), so the fake keeps only "loaded" from this run.
'use strict';
const fs = require('fs');
const vm = require('vm');

const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const NOT_DRAWN = ['script', 'style', 'noscript', 'template', 'head', 'title', 'meta', 'link'];
const BLOCK = ['div', 'p', 'h1', 'h2', 'h3', 'li', 'ol', 'ul', 'pre', 'section', 'header', 'footer', 'body'];

class Text {
  constructor(t, parent) { this.nodeType = 3; this.data = t; this.parentNode = parent; }
  get textContent() { return this.data; }
}

class El {
  constructor(n, parent) {
    this.nodeType = 1; this.tag = n.tag; this.tagName = n.tag.toUpperCase();
    this.attrs = Object.assign({}, n.attrs || {}); this.parentNode = parent;
    this.childNodes = (n.children || []).map(c => typeof c === 'string' ? new Text(c, this) : new El(c, this));
  }
  get id() { return this.attrs.id || ''; }
  set id(v) { this.attrs.id = v; }
  get className() { return this.attrs.class || ''; }
  get hidden() { return 'hidden' in this.attrs; }
  set hidden(v) { if (v) { this.attrs.hidden = ''; } else { delete this.attrs.hidden; } }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  get children() { return this.childNodes.filter(c => c.nodeType === 1); }
  get textContent() { return this.childNodes.map(c => c.textContent).join(''); }
  set textContent(v) { this.childNodes = [new Text(String(v), this)]; }
  drawn() {
    for (let e = this; e && e.nodeType === 1; e = e.parentNode) {
      if (e.hidden || NOT_DRAWN.includes(e.tag)) { return false; }
    }
    return true;
  }
  get innerText() {
    if (!this.drawn()) { return ''; }
    const parts = this.childNodes.map(c => c.nodeType === 3 ? c.data.replace(/\s+/g, ' ') :
      (c.drawn() ? (BLOCK.includes(c.tag) ? '\n' + c.innerText + '\n' : c.innerText) : ''));
    return parts.join('').replace(/ *\n */g, '\n').replace(/\n+/g, '\n').trim();
  }
  get complete() { return true; }
  get naturalWidth() { return 1; }
  getBoundingClientRect() {
    const s = this.drawn() ? 1 : 0;
    return { left: 0, top: 0, right: s, bottom: s, width: s, height: s };
  }
  get scrollWidth() { return 0; }
  get clientWidth() { return 0; }
  get scrollHeight() { return 0; }
  get clientHeight() { return 0; }
  descendants(out) {
    for (const c of this.children) { out.push(c); c.descendants(out); }
    return out;
  }
  querySelectorAll(sel) { return this.descendants([]).filter(e => matches(e, sel)); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  closest(sel) {
    for (let e = this; e && e.nodeType === 1; e = e.parentNode) { if (matches(e, sel)) { return e; } }
    return null;
  }
  appendChild(c) { c.parentNode = this; this.childNodes.push(c); return c; }
}

// one compound selector: tag, #id, .class and [attr] / [attr="value"] parts
function one(e, part) {
  if (part === '*') { return true; }
  const re = /([#.]?[\w-]+)|\[([\w-]+)(?:="([^"]*)")?\]/g;
  let m, seen = 0;
  while ((m = re.exec(part))) {
    seen += m[0].length;
    if (m[1]) {
      const t = m[1];
      if (t[0] === '#' && e.id !== t.slice(1)) { return false; }
      if (t[0] === '.' && !e.className.split(/\s+/).includes(t.slice(1))) { return false; }
      if (/^\w/.test(t) && e.tag !== t.toLowerCase()) { return false; }
    } else if (!(m[2] in e.attrs) || (m[3] !== undefined && e.attrs[m[2]] !== m[3])) { return false; }
  }
  if (seen !== part.length) { throw new Error('mini_dom: selector not supported: ' + part); }
  return true;
}
function matches(e, sel) {
  return sel.split(',').some(alt => {
    const parts = alt.trim().split(/\s+/);
    if (!one(e, parts[parts.length - 1])) { return false; }
    let anc = e.parentNode;
    for (let i = parts.length - 2; i >= 0; i--) {
      while (anc && anc.nodeType === 1 && !one(anc, parts[i])) { anc = anc.parentNode; }
      if (!anc || anc.nodeType !== 1) { return false; }
      anc = anc.parentNode;
    }
    return true;
  });
}

const html = new El(input.tree, null);
const body = html.querySelector('body');
if (!body) { throw new Error('mini_dom: no <body>'); }
const url = new URL(input.url);
const timers = [];
const document = {
  body, documentElement: { scrollHeight: input.height },
  getElementById: id => html.querySelector('#' + id),
  querySelector: s => html.querySelector(s),
  querySelectorAll: s => html.querySelectorAll(s),
  createElement: tag => new El({ tag: tag.toLowerCase() }, null)
};
const ctx = {
  document, location: { search: url.search, href: url.href }, URLSearchParams, JSON, Math, parseFloat,
  innerWidth: input.width, innerHeight: input.height,
  getComputedStyle: el => ({ fontSize: '24px', visibility: el.drawn() ? 'visible' : 'hidden', overflow: 'visible' }),
  setTimeout: fn => { timers.push(fn); }
};
ctx.window = ctx;
vm.runInNewContext(fs.readFileSync(input.script, 'utf8'), ctx, { filename: input.script });
timers.forEach(fn => fn());
const pre = html.querySelector('#measure');
if (!pre) { throw new Error('mini_dom: page-measure.js wrote no <pre id="measure">'); }
process.stdout.write(pre.textContent + '\n');
