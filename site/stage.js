/* Ariadne stage: polls /api/state and draws one frame. No external scripts. */
(function () {
  'use strict';
  var params = new URLSearchParams(location.search);
  var FIXTURE = params.get('fixture');
  var $ = function (id) { return document.getElementById(id); };
  var lastSig = null;
  var facts = null;
  var shopFrame = null;
  var shopFrameUrl = null;
  var shopOrigin = null;
  var shopLoaded = false;   // the shop runs on its own loopback port; messages go only there
  var busy = false;
  var F = window.AriadneFrames;
  F.setFixture(!!FIXTURE);
  var esc = F.esc, mib = F.mib, frameView = F.frameView;

  function post(path, body) {
    if (FIXTURE) { return Promise.resolve({}); }
    busy = true;
    return fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify(body || {})})
      .then(function (r) { return r.json(); })
      .finally(function () { busy = false; poll(); });
  }

  // ---------------------------------------------------------------- network badge
  function drawNet() { if (facts) { drawNetFor(facts); } }
  window.addEventListener('online', drawNet);
  window.addEventListener('offline', drawNet);

  function mountShop(f, editor) {
    var slot = $('shop-slot');
    if (!slot) { return; }
    if (!shopFrame || shopFrameUrl !== f.shop_url) {
      shopFrame = document.createElement('iframe');
      shopFrame.className = 'shop-frame';
      shopFrame.title = 'Shop';
      shopFrame.src = f.shop_url + '?v=' + f.shop_port;   // new server, new address: no old cache
      shopFrameUrl = f.shop_url;
      shopOrigin = new URL(f.shop_url, location.href).origin;
      shopLoaded = false;
      shopFrame.addEventListener('load', function () { shopLoaded = true; tellShop(editor); });
    }
    slot.appendChild(shopFrame);
    if (shopLoaded) { tellShop(editor); }   // before load the frame is about:blank and would drop it
  }
  function tellShop(editor) {
    if (!shopFrame || !shopFrame.contentWindow) { return; }
    shopFrame.contentWindow.postMessage({type: editor ? 'show-editor' : 'hide-editor'}, shopOrigin);
    shopFrame.contentWindow.postMessage({type: 'reload'}, shopOrigin);
  }

  // ---------------------------------------------------------------- draw
  function drawQuota(f) {
    var qv = F.quotaView(f);
    var ghost = $('ghost');
    ghost.hidden = !qv.ghost;
    ghost.textContent = qv.ghostText;
    $('bar').innerHTML = F.quotaHtml(qv);
    $('quota-text').textContent = qv.text;
    // step a label down while the browser shows it cut
    var els = $('bar').children;
    for (var i = 0; i < els.length; i++) {
      var opts = qv.segs[i].options, k = opts.indexOf(qv.segs[i].label);
      while (k >= 0 && k < opts.length - 1 && els[i].scrollWidth > els[i].clientWidth + 1) {
        k += 1; els[i].textContent = opts[k];
      }
    }
  }

  function drawNetFor(f) {
    var off = !navigator.onLine;
    var el = $('net');
    var rs = f.restore || {};
    // After an offline restore the badge says so even if Wi-Fi was left on; on stage the
    // presenter turns Wi-Fi off at 36 s and the browser itself reports Offline.
    var offlineRestore = f.frame === 'reopened' && rs.remote_connects === 0;
    el.textContent = off ? 'Offline' : (offlineRestore ? 'Offline restore' : 'Online');
    el.className = 'net' + (off || offlineRestore ? ' offline' : '');
  }

  function drawReceipt(f) {
    var r = f.receipt;
    $('receipt-link').hidden = !r;
    if (!r) { return; }
    var rows = [
      ['Project', 'P1 shop-app (' + (r.item_id || '') + ')'],
      ['Source', 'Local folder, synthetic data'],
      ['Run', r.run_id],
      ['State', r.state],
      ['Files', r.file_count],
      ['Checked', r.checked_files != null ? r.checked_files + ' of ' + r.file_count : 'Not verified'],
      ['Verified at', r.verified_at || 'Not verified'],
      ['Differences from GitHub', f.remote_sign !== f.local_sign && f.local_sign ? 'sign.json' : (r.state ? 'see events' : '')],
      ['Archive', r.archive_location],
      ['Reopen check', r.launch_check ? (r.launch_check.ok && r.launch_check.sign_matches ? 'Shop opened, sign matched' : 'Failed') : 'Not verified'],
      ['Space change', r.net_mib != null ? '-' + mib(r.before_mib) + ' project, +' + mib(r.retained_mib) + ' kept = ' + mib(r.net_mib) + ' MiB net' : 'Not verified'],
      ['Approval', r.consent_id || 'Not used'],
      ['Restore location', r.restore_location_id || 'Not restored'],
      ['Failure', r.failure_reason || 'None'],
      ['Agent', f.backend_label]
    ];
    $('receipt-fields').innerHTML = rows.map(function (x) {
      return '<dt>' + esc(x[0]) + '</dt><dd>' + esc(x[1]) + '</dd>';
    }).join('');
  }

  function draw(f) {
    facts = f;
    drawNetFor(f);
    $('agent-label').textContent = 'Agent: ' + f.backend_label;
    $('stage').setAttribute('data-frame', f.frame);
    var v = frameView(f);
    var sig = JSON.stringify([f.frame, v.title, v.helpers, v.actions, f.shop_url, f.local_sign, f.remote_sign,
                              (f.render || {}).preview, f.project.exists]);
    if (sig !== lastSig) {
      lastSig = sig;
      $('title').textContent = v.title;
      $('center').innerHTML = v.center;
      $('helpers').innerHTML = v.helpers.slice(0, 2).map(function (h) { return '<p>' + h + '</p>'; }).join('');
      $('actions').innerHTML = v.actions;
      if (!FIXTURE) { mountShop(f, v.editor); }
    } else if (!FIXTURE) {
      tellShop(v.editor);
    }
    drawQuota(f);
    drawReceipt(f);
    if (params.get('measure') === '1') { setTimeout(measure, 300); }
  }

  // ---------------------------------------------------------------- measure (real-browser check)
  // ?measure=1 writes what the browser actually drew into <pre id="measure">, so a headless
  // browser run (--dump-dom) can check the page 3 rules: sizes, one main action, nothing cut off.
  function px(el) { return el ? parseFloat(getComputedStyle(el).fontSize) : null; }
  function visible(el) {
    var r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden' && !el.closest('[hidden]');
  }
  function measure() {
    var stage = $('stage');
    var minText = 999, smallest = '';
    var all = stage.querySelectorAll('*');
    var outside = [], cut = [], texts = [], overlaps = [], broken = [];
    for (var i = 0; i < all.length; i++) {
      var el = all[i];
      if (!visible(el)) { continue; }
      var own = Array.prototype.some.call(el.childNodes, function (n) { return n.nodeType === 3 && n.textContent.trim(); });
      if (own) {
        var s = px(el);
        if (s < minText) { minText = s; smallest = el.className || el.tagName; }
      }
      var r = el.getBoundingClientRect();
      if (r.right > window.innerWidth + 1 || r.bottom > window.innerHeight + 1 || r.left < -1 || r.top < -1) {
        outside.push((el.id || el.className || el.tagName) + '');
      }
      if (own && (el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 2) &&
          getComputedStyle(el).overflow !== 'visible') {
        cut.push((el.id || el.className || el.tagName) + ': ' + el.textContent.trim().slice(0, 30));
      }
      if (own) { texts.push(el); }
    }
    // text boxes that overlap each other (not one inside the other)
    for (var a = 0; a < texts.length; a++) {
      for (var b = a + 1; b < texts.length; b++) {
        var A = texts[a], B = texts[b];
        if (A.contains(B) || B.contains(A)) { continue; }
        var ra = A.getBoundingClientRect(), rb = B.getBoundingClientRect();
        var w = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left);
        var h = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
        if (w > 2 && h > 2) { overlaps.push((A.className || A.tagName) + ' / ' + (B.className || B.tagName)); }
      }
    }
    var imgs = stage.querySelectorAll('img');
    for (var m = 0; m < imgs.length; m++) {
      if (visible(imgs[m]) && !(imgs[m].complete && imgs[m].naturalWidth > 0)) { broken.push(imgs[m].getAttribute('src')); }
    }
    var words = stage.querySelectorAll('.signcard .word, .bigword, .mock-sign');
    var wordPx = 0;
    for (var j = 0; j < words.length; j++) { if (visible(words[j])) { wordPx = Math.max(wordPx, px(words[j])); } }
    var live = !!document.querySelector('#shop-slot iframe');
    // the live shop is another page (another port), so it reports its own sign size
    if (live && window.__shopSignPx) { wordPx = Math.max(wordPx, window.__shopSignPx); }
    var prim = Array.prototype.filter.call(stage.querySelectorAll('.primary'), visible).length;
    var title = $('title');
    var out = {
      frame: stage.getAttribute('data-frame'), viewport: [window.innerWidth, window.innerHeight],
      title_px: px(title), title_cut: title.scrollWidth > title.clientWidth + 1,
      code_word_px: wordPx || null, min_text_px: minText === 999 ? null : minText, smallest: smallest,
      primary_buttons: prim, helper_lines: $('helpers').querySelectorAll('p').length,
      outside_viewport: outside, cut_text: cut, overlaps: overlaps, broken_images: broken,
      net_badge: $('net').textContent, ghost_shown: !$('ghost').hidden && visible($('ghost')),
      shop_live: live, shop_sign_px: window.__shopSignPx || null,
      shop_frame_px: live ? document.querySelector('#shop-slot iframe').clientHeight : null,
      shop_content_px: live ? (window.__shopContentPx || null) : null,
      ghost_expected: !!(window.AriadneFrames && facts && window.AriadneFrames.quotaView(facts).ghost)
    };
    var pre = $('measure');
    if (!pre) { pre = document.createElement('pre'); pre.id = 'measure'; pre.hidden = true; document.body.appendChild(pre); }
    pre.textContent = JSON.stringify(out);
  }

  // ---------------------------------------------------------------- actions
  document.addEventListener('click', function (ev) {
    var el = ev.target.closest('[data-action]');
    if (!el) { return; }
    var a = el.getAttribute('data-action');
    if (a === 'make-room') { post('/api/make-room'); }
    else if (a === 'approve') { post('/api/approve'); }
    else if (a === 'check-again') { post('/api/check-again'); }
    else if (a === 'restore') { window.__editing = false; post('/api/restore'); }
    else if (a === 'restore-suggested') {
      var e = ((facts.restore || {}).error || {});
      post('/api/restore', {target: e.suggested});
    }
    else if (a === 'put-back') { post('/api/put-back'); }
    else if (a === 'reset') { window.__editing = false; post('/api/reset'); }
    else if (a === 'rules') { post('/api/backend', {backend: 'rules'}).then(function () { return post('/api/make-room'); }); }
    else if (a === 'edit' || a === 'keep-editing') {
      window.__editing = true;
      if (shopFrame && shopFrame.contentWindow) { shopFrame.contentWindow.postMessage({type: 'focus-editor'}, shopOrigin); }
    }
  });
  $('receipt-link').addEventListener('click', function () { $('drawer').hidden = false; });
  $('tools-link').addEventListener('click', function () { $('drawer').hidden = false; });
  $('drawer-close').addEventListener('click', function () { $('drawer').hidden = true; });
  $('goal-set').addEventListener('click', function () {
    post('/api/goal', {need_mib: Number($('goal-input').value || 0)});
  });
  $('short-btn').addEventListener('click', function () {
    var on = !(facts && facts.skip_render);
    post('/api/version', {version: on ? '30s' : '60s'});
    $('short-btn').textContent = on ? '60-second version: render again' : '30-second version: skip the render';
  });
  $('fault-btn').addEventListener('click', function () { post('/api/fault', {name: 'truncate_archive'}); });
  $('reset-btn').addEventListener('click', function () { window.__editing = false; post('/api/reset'); });
  window.addEventListener('message', function (ev) {
    if (!shopOrigin || ev.origin !== shopOrigin) { return; }
    if (ev.data && ev.data.type === 'sign-size' && typeof ev.data.px === 'number') {
      window.__shopSignPx = ev.data.px;
      if (typeof ev.data.content_px === 'number') { window.__shopContentPx = ev.data.content_px; }
    }
    if (ev.data && ev.data.type === 'sign-saved') { if (facts && facts.frame !== 'reopened') { window.__editing = false; } poll(); }
  });

  // ---------------------------------------------------------------- loop
  function poll() {
    if (FIXTURE) { return; }
    fetch('/api/state', {cache: 'no-store'}).then(function (r) { return r.json(); }).then(draw)
      .catch(function () { $('title').textContent = 'The stage server is not running.'; });
  }
  if (FIXTURE) {
    fetch('/site/fixtures/' + encodeURIComponent(FIXTURE) + '.json', {cache: 'no-store'})
      .then(function (r) { return r.json(); })
      .then(function (f) {
        draw(f);
        if (params.get('offline') === '1') { $('net').textContent = 'Offline'; $('net').className = 'net offline'; }
        if (params.get('drawer') === '1') { $('drawer').hidden = false; }
      });
  } else {
    poll();
    setInterval(function () { if (!busy) { poll(); } }, 400);
  }
})();
