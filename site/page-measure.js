// ?measure=1 on the still, replay and comparison pages writes what the browser drew into
// <pre id="measure">, so demo/screens.py can check each page at a page height of 900 px:
// nothing wider than the window, no cut-off text, no broken pictures, and how tall the page is.
(function () {
  'use strict';
  if (new URLSearchParams(location.search).get('measure') !== '1') { return; }
  function visible(el) {
    var r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden' && !el.closest('[hidden]');
  }
  function name(el) { return (el.id || el.getAttribute('data-testid') || el.className || el.tagName) + ''; }
  // Whether the page shows its data: its fields are filled and no placeholder is drawn.
  // Read drawn text (innerText). textContent also holds the source of the page's own <script>,
  // which contains 'No recording found.', so a check on it always fails (Mac run3).
  var FILLED = {
    still: function () {
      return ['w1', 'w3'].every(function (i) { var el = document.getElementById(i); return !!el && el.innerText.trim() !== '-'; });
    },
    replay: function () { return document.querySelectorAll('#nums .num').length === 12; },
    compare: function () { return document.querySelectorAll('#rows .row').length > 0; }
  };
  function loaded(page, root) {
    var text = root.innerText;
    return !!FILLED[page] && FILLED[page]() && !/Loading\.\.\.|No recording found\./.test(text);
  }
  function measure() {
    var root = document.querySelector('[data-testid="still"], [data-testid="compare"], .replay') || document.body;
    var all = root.querySelectorAll('*'), wide = [], cut = [], broken = [], minText = 999;
    for (var i = 0; i < all.length; i++) {
      var el = all[i];
      if (!visible(el)) { continue; }
      var r = el.getBoundingClientRect();
      if (r.right > window.innerWidth + 1 || r.left < -1) { wide.push(name(el)); }
      var own = Array.prototype.some.call(el.childNodes, function (n) { return n.nodeType === 3 && n.textContent.trim(); });
      if (own) {
        minText = Math.min(minText, parseFloat(getComputedStyle(el).fontSize));
        if ((el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 2) &&
            getComputedStyle(el).overflow !== 'visible') { cut.push(name(el) + ': ' + el.textContent.trim().slice(0, 30)); }
      }
    }
    var imgs = root.querySelectorAll('img');
    for (var m = 0; m < imgs.length; m++) {
      if (visible(imgs[m]) && !(imgs[m].complete && imgs[m].naturalWidth > 0)) { broken.push(imgs[m].getAttribute('src')); }
    }
    // the part a visitor must read without scrolling: the title, and on the replay page the numbers
    var key = document.getElementById('nums') || document.querySelector('h1');
    var page = root.getAttribute('data-testid') || 'replay';
    var out = {
      page: page,
      viewport: [window.innerWidth, window.innerHeight],
      page_px: Math.ceil(document.documentElement.scrollHeight),
      key_bottom_px: key ? Math.ceil(key.getBoundingClientRect().bottom) : null,
      min_text_px: minText === 999 ? null : minText,
      wider_than_window: wide, cut_text: cut, broken_images: broken,
      loaded: loaded(page, root)
    };
    var pre = document.createElement('pre');
    pre.id = 'measure'; pre.hidden = true; pre.textContent = JSON.stringify(out);
    document.body.appendChild(pre);
  }
  setTimeout(measure, 600);
})();
