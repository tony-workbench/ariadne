/* Ariadne frame copy: one function that turns the server's facts into what the stage
   shows (title, centre, at most two helper lines, one main action). Shared by the stage
   and by the Node check in tests/ui_check.js. No DOM access here. */
(function (root) {
  'use strict';
  var FIXTURE = false;
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c];
    });
  }
  function mib(x) { return x == null ? '?' : Number(x).toFixed(1); }

  // ---------------------------------------------------------------- pieces
  function diffWord(word, other) {
    word = word || ''; other = other || '';
    // Consecutive changed letters share one box, so boxes never touch each other.
    var out = '', run = '';
    for (var i = 0; i <= word.length; i++) {
      var changed = i < word.length && word[i] !== other[i];
      if (changed) { run += word[i]; continue; }
      if (run) { out += '<span class="diff">' + esc(run) + '</span>'; run = ''; }
      if (i < word.length) { out += esc(word[i]); }
    }
    return out;
  }

  function shopWindow(f, opts) {
    opts = opts || {};
    if (FIXTURE || !f.shop_url) {
      if (!f.project.exists) {
        return '<div class="shop-gone" data-testid="shop-gone">' + esc(f.original_rel) + ' - not found</div>';
      }
      return '<div class="shop-mock" data-testid="shop"><div class="mock-sign" data-testid="sign">' +
        esc(f.local_sign) + '</div><div class="mock-note">' + esc(opts.note || 'Kiwi tart 6.50  ·  Lemon bar 4.25  ·  Rye loaf 7.00') +
        '</div></div>';
    }
    return '<div id="shop-slot" data-testid="shop"></div>';
  }

  function primary(label, action, testid) {
    return '<button class="primary" data-action="' + action + '" data-testid="' + (testid || 'primary') + '">' +
      esc(label) + '</button>';
  }

  // ---------------------------------------------------------------- frames
  function frameView(f) {
    var r = f.receipt || {};
    var ag = f.agent || {};
    var v = {title: '', center: '', helpers: [], actions: '', editor: false};
    switch (f.frame) {
      case 'start':
        v.title = 'I need space to render this clip.';
        v.center = shopWindow(f);
        v.helpers = ['Short by ' + mib(f.short_mib) + ' MiB. Write a word on the sign and save it.'];
        v.editor = true;
        break;
      case 'saved':
        v.title = 'Saved locally: ' + f.local_sign;
        v.center = shopWindow(f);
        v.helpers = ['The render still needs ' + mib(f.short_mib) + ' MiB more.'];
        v.actions = primary('Help me make room', 'make-room');
        break;
      case 'thinking':
        v.title = 'Checking the GitHub copy...';
        v.center = shopWindow(f);
        v.helpers = ['Original kept.'];
        break;
      case 'route_failed':
      case 'checking_again':
        v.title = 'GitHub would miss the word you just wrote.';
        v.center = '<div class="pair">' +
          '<div class="signcard"><div class="who">Local shop</div><div class="word" data-testid="local-word">' +
          diffWord(f.local_sign, f.remote_sign) + '</div><div class="cap">Just saved</div></div>' +
          '<div class="neq">&ne;</div>' +
          '<div class="signcard crossed"><div class="who">GitHub copy</div><div class="word" data-testid="remote-word">' +
          esc(f.remote_sign) + '</div><div class="cap">Missing the latest change</div></div></div>';
        v.helpers = ['<span class="mark-bad">&#10007;</span> Restore from GitHub would lose your edit. Original kept.',
                     'Trying another way: pack, unpack, check every file...'];
        break;
      case 'verified':
        v.title = 'Trial restore done.';
        v.center = '<div class="loop"><div class="box"><div class="big">shop-app</div><div class="small">' +
          mib(r.before_mib) + ' MiB, ' + esc(r.file_count) + ' files</div></div>' +
          '<div class="arrow">&#8644;</div>' +
          '<div class="box"><div class="big">Archive</div><div class="small">' + mib(r.retained_mib) +
          ' MiB, kept on this laptop</div></div></div>';
        v.helpers = ['<span class="mark-ok">&#10003;</span> Unpacked in a fresh folder: ' + esc(r.checked_files) + ' of ' +
                     esc(r.file_count) + ' files match. The shop opened with ' + esc(r.sign_at_verify) + '.',
                     'Frees ' + mib(r.net_mib) + ' MiB. The archive stays in ' + esc(r.archive_location ? r.archive_location.split('/')[0] : 'archives') + '/.'];
        v.actions = primary('Remove original folder, keep archive', 'approve', 'approve') +
          '<button class="link" data-action="edit" data-testid="edit-link">Edit the sign</button>';
        v.showEditLink = true;
        break;
      case 'stale':
        v.title = 'That receipt belonged to the previous version.';
        v.center = '<div class="pair"><div class="signcard crossed"><div class="who">Checked</div><div class="word">' +
          esc(r.sign_at_verify) + '</div></div><div class="neq">&ne;</div><div class="signcard"><div class="who">Now</div>' +
          '<div class="word" data-testid="local-word">' + diffWord(f.local_sign, r.sign_at_verify) + '</div></div></div>';
        v.helpers = ['<span class="mark-bad">&#10007;</span> The sign changed after the check. Nothing was removed.'];
        v.actions = primary('Check again', 'check-again', 'check-again');
        break;
      case 'not_enough':
        v.title = 'Not enough saved this time.';
        v.center = '<div class="loop"><div class="box"><div class="big">' + mib(r.net_mib) +
          ' MiB</div><div class="small">this route frees</div></div><div class="arrow mark-bad">&lt;</div>' +
          '<div class="box"><div class="big">' + mib((ag.goal || {}).need_mib) + ' MiB</div><div class="small">goal</div></div></div>';
        v.helpers = ['Original kept. Nothing was removed.', 'Widen the scope?'];
        v.actions = primary('Keep the project', 'reset', 'keep');
        break;
      case 'remote_matches':
        v.title = 'The GitHub copy matches.';
        v.center = shopWindow(f);
        v.helpers = ['Offline restore was not required, so the agent asks before relying on it.'];
        v.actions = primary('Keep the project', 'reset', 'keep');
        break;
      case 'agent_stopped':
        v.title = 'The agent stopped. Nothing was run.';
        v.center = '<div class="box"><div class="big mark-bad">&#10007; ' + esc(ag.code) + '</div><div class="small">' +
          esc(ag.message) + '</div></div>';
        v.helpers = ['Original kept. Rules mode runs the same checks without a model.'];
        v.actions = primary('Use Rules mode', 'rules', 'use-rules');
        break;
      case 'prove_failed':
        v.title = 'The trial restore failed.';
        v.center = '<div class="box"><div class="big mark-bad">&#10007; ' + esc(r.failure_reason || (f.error || {}).code) +
          '</div><div class="small">' + esc(r.failure_message || (f.error || {}).message || '') + '</div></div>';
        v.helpers = ['Original kept. There is no remove button.'];
        v.actions = primary('Check again', 'check-again', 'check-again');
        break;
      case 'approval_expired':
        v.title = 'The approval expired.';
        v.center = shopWindow(f);
        v.helpers = ['Nothing was removed. Check again to approve the current version.'];
        v.actions = primary('Check again', 'check-again', 'check-again');
        break;
      case 'removing':
        v.title = 'Removing the original folder...';
        v.center = '<div class="loop"><div class="box gone"><div class="big">shop-app</div></div><div class="arrow">&rarr;</div>' +
          '<div class="box"><div class="big">Archive</div></div></div>';
        break;
      case 'rendering':
        v.title = 'Rendering the clip...';
        v.center = '<div class="shop-gone" data-testid="shop-gone">' + esc(f.original_rel) + ' - not found</div>';
        v.helpers = ['Original folder removed. The archive stays.'];
        break;
      case 'removed':
      case 'rendered':
        v.title = f.frame === 'rendered' ? 'Render complete.' : 'Original folder removed.';
        v.center = (f.render && f.render.preview) ?
          '<img class="preview" data-testid="preview" alt="Rendered preview" src="' +
            (FIXTURE ? '/site/fixtures/' : '/preview/') + esc(f.render.preview.split('/').pop()) + '">' :
          '<div class="shop-gone">' + esc(f.original_rel) + ' - not found</div>';
        v.helpers = [f.frame === 'rendered' ?
                     '<span class="mark-ok">&#10003;</span> ' + esc(f.original_rel) + ' is gone. Temp frames released (' +
                     mib(f.render_need_mib) + ' MiB).' :
                     '<span class="mark-ok">&#10003;</span> ' + esc(f.original_rel) + ' is gone. The archive stays.',
                     'Net saved this run: ' + mib(r.net_mib) + ' MiB.'];
        v.actions = primary('Restore offline', 'restore', 'restore') +
          '<span class="archive-tag" data-testid="archive-tag">Local archive on this laptop</span>';
        break;
      case 'restoring':
        v.title = 'Restoring from the local archive...';
        v.center = '<div class="shop-gone">Unpacking into an empty folder and checking every file</div>';
        break;
      case 'reopened':
        var rs = f.restore || {};
        v.title = 'Your shop is back.';
        v.center = shopWindow(f);
        v.helpers = ['<span class="mark-ok">&#10003;</span> Restored from the local archive to ' + esc(f.project.rel) +
                     ': ' + esc(r.file_count) + ' of ' + esc(r.file_count) + ' files match.',
                     rs.remote_connects === 0 ? 'No network used: 0 outside connections during the restore.' :
                       'Outside connections during the restore: ' + esc(rs.remote_connects) + '.'];
        v.actions = primary('Keep editing the sign', 'keep-editing', 'keep-editing');
        v.editor = !!(typeof window !== "undefined" && window.__editing);
        break;
      case 'restore_blocked':
        var e = (f.restore || {}).error || {};
        if (e.code === 'target_exists') {
          v.title = 'A folder with that name is already there.';
          v.helpers = ['It is not overwritten. The archive and receipt are kept.'];
          v.actions = primary('Restore to ' + (e.suggested || '').split('/').pop(), 'restore-suggested', 'restore-suggested');
        } else if (e.code === 'no_space' || e.code === 'no_disk_space') {
          v.title = 'Short by ' + mib((e.short_bytes || 0) / 1048576) + ' MiB to restore.';
          v.helpers = ['The archive and receipt are kept. Free some space, then restore.'];
          v.actions = primary('Try again', 'restore', 'restore');
        } else {
          v.title = 'Restore did not finish.';
          v.helpers = [esc(e.message || ''), 'The archive and receipt are kept.'];
          v.actions = primary('Try again', 'restore', 'restore');
        }
        v.center = '<div class="box"><div class="big mark-bad">&#10007; ' + esc(e.code) + '</div></div>';
        break;
      case 'isolated':
        v.title = 'Interrupted after moving the folder aside.';
        v.center = '<div class="box"><div class="big">shop-app</div><div class="small">waiting in staging, not removed</div></div>';
        v.helpers = ['Ariadne does not continue a removal after a restart.'];
        v.actions = primary('Put it back', 'put-back', 'put-back');
        break;
      case 'put_back':
        v.title = 'Put back where it was.';
        v.center = shopWindow(f);
        v.helpers = ['Nothing was removed.'];
        v.actions = primary('Start over', 'reset', 'reset');
        break;
      case 'resetting':
        v.title = 'Starting over...';
        break;
      default:
        v.title = f.frame;
    }
    return v;
  }

  // ---------------------------------------------------------------- quota bar
  // Each segment gets the longest label that fits its width (24 px bold, about 15 px a
  // letter): name and MiB, short name and MiB, MiB only, or nothing. The stage also checks
  // the real drawn width and steps down if a label is still cut.
  var CHAR_PX = 15, PAD_PX = 16;
  var GHOST_FRAMES = ['start', 'saved', 'thinking', 'route_failed', 'verified', 'stale',
                      'not_enough', 'agent_stopped', 'prove_failed'];
  function ghostShown(f) { return f.short_mib > 0 && GHOST_FRAMES.indexOf(f.frame) >= 0; }
  function ghostText(f) {
    return 'Render cache ' + mib(f.render_need_mib) + ' MiB, short by ' + mib(f.short_mib) + ' MiB';
  }
  function segLabels(name, short, v) {
    var n = mib(v) + ' MiB';
    return [name + ' ' + n, short + ' ' + n, n, ''];
  }
  function quotaView(f, barPx) {
    var q = f.quota, total = q.quota;
    if (barPx == null) { barPx = 1354 - (ghostShown(f) ? ghostText(f).length * CHAR_PX + 50 : 0); }
    var parts = [['project', q.project, 'Project', 'Project'], ['fixed', q.fixed, 'Other files', 'Other'],
                 ['archive', q.archive, 'Archive', 'Archive'], ['preview', q.preview, 'Preview', 'Preview'],
                 ['cache', q.render_cache, 'Render cache', 'Cache'],
                 ['other', (q.receipts || 0) + (q.index || 0) + (q.staging || 0), 'Receipts', 'Rcpt']];
    var segs = parts.filter(function (p) { return p[1] > 0; }).map(function (p) {
      var w = Math.max(0, p[1] / total * 100);
      var room = w / 100 * barPx - PAD_PX;
      var options = segLabels(p[2], p[3], p[1]);
      var pick = options.filter(function (t) { return t.length * CHAR_PX <= room; })[0] || '';
      return {kind: p[0], width: w, label: pick, options: options, name: p[2] + ' ' + mib(p[1]) + ' MiB'};
    });
    return {segs: segs,
            text: 'Used ' + mib(q.used) + ' of ' + mib(total) + ' MiB, free ' + mib(q.free) + ' MiB',
            ghost: ghostShown(f), ghostText: ghostText(f)};
  }
  function quotaHtml(qv) {
    return qv.segs.map(function (s) {
      return '<div class="seg ' + s.kind + '" style="width:' + s.width + '%" title="' + esc(s.name) + '">' +
        esc(s.label) + '</div>';
    }).join('');
  }

  var api = {frameView: frameView, quotaView: quotaView, quotaHtml: quotaHtml, esc: esc, mib: mib,
             setFixture: function (v) { FIXTURE = !!v; }};
  if (typeof module !== 'undefined' && module.exports) { module.exports = api; }
  else { root.AriadneFrames = api; }
})(this);
