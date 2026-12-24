/* Draws the one step the server is at. Names from disk are only ever set as text. */
(function () {
  'use strict';
  const main = document.getElementById('main'), KEPT = 'ariadne-token';
  let token = sessionStorage.getItem(KEPT), drawn = '', at = 0, chosen = null, shown = null, list_of = '', asked = 0, timer = 0;
  let left = false, held = null;      // the window is not in front; and where the person was in the list then

  function size(n) {
    if (n >= 1e9) { return (n / 1e9).toFixed(1) + ' GB'; }
    if (n >= 9.95e6) { return Math.round(n / 1e6) + ' MB'; }
    return n >= 1e5 ? (n / 1e6).toFixed(1) + ' MB' : n > 0 ? 'under 0.1 MB' : '0 MB';
  }
  /** What is needed is rounded up. */
  function room(n) { return n >= 1e9 ? size(n) : n >= 9.95e6 ? Math.ceil(n / 1e6) + ' MB' : (Math.max(1, Math.ceil(n / 1e5)) / 10).toFixed(1) + ' MB'; }
  /** A name may hold codes that turn the letters after them around, so that a program looks like a photo. They are spelled out. */
  function plain(text) {
    return String(text).replace(/[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069]/g, (c) => '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0'));
  }
  function many(n, one, more) { return n.toLocaleString('en') + ' ' + (n === 1 ? one : more || one + 's'); }
  function el(tag, text, cls) {
    const e = document.createElement(tag);
    if (text !== undefined) { e.textContent = plain(text); }
    if (cls) { e.className = cls; }
    return e;
  }
  function button(text, step, quiet, number, choice) {
    const b = el('button', text, quiet ? 'quiet' : '');
    b.addEventListener('click', () => { b.disabled = true; send(step, number, choice === undefined ? chosen : choice, b); });
    return b;
  }
  function row(...buttons) { const d = el('div', undefined, 'row'); d.append(...buttons.filter(Boolean)); return d; }
  function list(items) { const u = el('ul'); u.append(...items); return u; }

  const WORK = {reading: 'Read every file', packing: 'Pack the backup', testing: 'Unpack it again as a test', comparing: 'Compare it with the original'};
  const WAIT = {listing: 'Looking through ', looking: 'Checking ', planning: 'Counting the room needed for ',
    fitting: 'Counting the room needed for ', rechecking: 'Checking ', retesting: 'Unpacking as a test: ', bringing: 'Bringing back ', finding: 'Looking for your backups'};
  const LEFT = ' A hidden unfinished copy may be left on that disk. Ariadne clears it the next time.', KEEP = 'Keep this backup: it may be the only copy.', KINDS = {};
  [['photos', 'photo', '.jpg .jpeg .png .heic .heif .webp .gif .tif .tiff .raw .dng .nef .nrw .cr2 .cr3 .crw .arw .sr2 .srf .orf .rw2 .raf .pef .srw .x3f .3fr .iiq .rwl'], ['videos', 'video', '.mov .mp4 .m4v .avi .mkv'], ['music and sound', 'sound file', '.mp3 .m4a .wav .aif .aiff .flac'],
    ['documents', 'document', '.txt .pdf .doc .docx .pages .rtf .md']].forEach(([many, one, ends]) => ends.split(' ').forEach((e) => { KINDS[e] = [many, one]; }));
  const NOTHING = 'almost nothing', NAMES = {'back-up': 'Try again', 'look-again': 'Back it up again', put: 'Put it elsewhere', 'test-on': 'Test on another disk', back: 'Back', choose: 'Choose a folder',
    'test-again': 'Choose a backup', 'bring-back': 'Choose another backup'};

  const draw = {
    start() {
      return [el('h1', 'Which folder takes up room?'), el('p', 'Ariadne only reads it. It never deletes or changes your files. Nothing leaves this Mac.', 'lead'),
              row(button('Choose a folder', 'choose'), button('Your backups', 'backups', true))];
    },
    list(v) {
      const others = row(button('Choose another folder', 'choose', true), button('Your backups', 'backups', true));
      const missing = v.kept.length ? [el('h2', 'Backups of folders that are not here now'), list(v.kept.map(kept))] : [];
      if (v.whole.empty) {
        return [el('h1', v.name + ' is empty'), ...missing, missing.length ? others : row(button('Choose another folder', 'choose'))];
      }
      const rows = v.rows.map((r, n) => pick(r, r.name, n));
      rows.push(pick(v.rows.some((r) => (r.partly || []).length) ? {...v.whole, partly: []} : v.whole, 'All of ' + v.name, v.rows.length));
      const proven = v.rows.some((r) => r.again), proving = v.rows.some((r) => r.proving);
      return [el('h1', 'What is in ' + v.name),
              el('p', proven ? 'What can come back is on top, then the largest first. For those, only you can say.'
                : (proving ? 'What is being checked is on top, then the largest first.' : 'The largest first.') + ' Only you can say what can go.', 'lead'), list(rows),
              v.left_out ? el('p', many(v.left_out, 'more folder') + ', each smaller, ' + (v.left_out === 1 ? 'is' : 'are') + ' not listed.', 'note') : '', ...loose(v), ...below(v),
              ...missing, others];
    },
    ready(v) {
      return [el('h1', 'Where should the backup go?'),
              el('p', v.name + (v.versions || partly(v).length ? ' can be kept as it is here: ' : ' can be kept whole: ') + many(v.files, 'file') + ', ' + size(v.bytes) + '.', 'lead'), ...partly(v), newest(v),
              el('p', 'To free space, choose a second disk. A USB stick will do.'), outside(v), row(button('Choose a place', 'put'), button('Back', 'back', true))];
    },
    refused(v) {
      const items = v.refused.map((r) => {
        const li = el('li', r.message), names = r.where.filter((w) => w !== '.'), more = r.count - r.where.length;
        if (names.length && names.length < r.where.length) { names.unshift(v.name); }
        names.forEach((w) => li.append(el('p', w, 'note')));
        if (names.length && more) { li.append(el('p', 'and ' + many(more, 'more', 'more'), 'note')); }
        return li;
      });
      return [el('h1', 'Keep ' + v.name + ' for now'), el('p', 'Ariadne could not bring ' + (v.count === 1 ? 'this' : 'these') + ' back exactly, so it makes no backup.', 'lead'), list(items), row(button('Back', 'back'))];
    },
    plan(v) {
      const make = v.enough && button('Make and test the backup', 'back-up', v.same_disk);
      if (v.file_limit) {
        return [el('h1', 'This disk cannot hold the backup'), el('p', v.file_limit, 'lead'), ...goes(v.choice), row(button('Put it elsewhere', 'put'), button('Back', 'back', true))];
      }
      const put = button(v.same_disk ? 'Put it on another disk' : 'Put it elsewhere', 'put', v.enough && !v.same_disk);
      const test = v.can.includes('test-on'), short = v.rooms.filter((r) => r.free < r.need);
      const only = test && short.every((r) => !r.for.includes('backup') || (!v.test_fits && r.for.length > 1 && r.free >= v.backup_needs));
      const buttons = only ? [button('Test on another disk', 'test-on'), button('Put it elsewhere', 'put', true)]
        : (v.same_disk ? [put, make] : [make, put]).concat(test && button('Test on another disk', 'test-on', true));
      return [el('h1', v.enough ? before(v) : 'Not enough room'), ...short.map(lacks), only ? el('p', 'The test unpacks the backup once, for a moment. Choose another disk for it, and Ariadne tries at once whether that one works.') : '',
              (v.enough || v.same_disk) && !(v.partly || []).some((p) => p.hold) ? el('p', elsewhere(v), 'lead') : '', v.same_disk && v.test_fits ? el('p', stick(v)) : '',
              ...v.rooms.filter((r) => r.free >= r.need).map((r) => needs(r, v.rooms.length > 1)), ...partly(v), newest(v), ...goes(v.choice),
              v.older ? el('p', 'Your older backup stays.', 'note') : '', row(...buttons, button('Back', 'back', true))];
    },
    proven(v) {
      const can = (step) => v.can.includes(step), back = (quiet) => button('Back to the folders', 'back', quiet);
      if (!v.from_disk) {
        return [el('h1', 'One more test is needed'), el('p', 'So far Ariadne could read the backup only from this Mac\u2019s memory, not from its disk. Do not delete anything yet.', 'lead bad'), ...unplug(v.same_disk),
          row(button('Test the backup again', 'test-again'), can('show-backup') && button('Show the backup in Finder', 'show-backup', true), back(true)), el('p', v.backup, 'note')];
      }
      const hold = (v.partly || []).some((p) => p.hold);
      return [el('h1', hold ? 'The backup holds what is on this Mac' : 'The backup works'),
              el('p', v.again ? 'Checked with the original at ' + v.at_time + ': nothing has changed.'
                : 'Ariadne unpacked it at ' + v.at_time + ' and compared every file. The original is still here.', 'lead good'),
              ...partly(v), outside(v), earlier(v), grows(v.grows), newest(v, 'bad'),
              ...(v.same_disk ? [el('p', 'It is on the same disk. Copy it to another one before you delete anything, then test the copy.', 'bad'),
                row(can('show-backup') && button('Show the backup in Finder', 'show-backup'), button('Test the copy', 'test-again', can('show-backup')), back(true))]
                : hold ? [el('p', 'Do not delete the original before that is settled. Then back it up again.', 'bad'), row(back(false), can('show-backup') && button('Show the backup', 'show-backup', true))]
                : [el('p', 'Now you can move the original to the Trash. ' + trash(v)), el('p', 'Then this backup is the only copy. Of photos you cannot replace, keep a second one.'),
                  row(can('show-original') && button('Show the original in Finder', 'show-original'), can('show-backup') && button('Show the backup', 'show-backup', true), back(can('show-original')))]),
              el('p', v.backup + ' (' + size(v.backup_bytes) + ')', 'note'), details(v)];
    },
    /** The result page, some time later. */
    aged(v) {
      const away = v.state === 'away' || v.state === 'other', lost = away && [v.name + ': ' + fate(v.kept[0].original), kept_at(v.kept[0])];
      const said = {changed: ['Changed since the backup', 'Back up ' + v.name + ' again before you delete anything.'],
        gone: ['The backup is not there any more', 'Back up ' + v.name + ' again before you delete anything.'],
        moved: ['The backup was moved, so it was not compared', 'Do not delete anything yet. '],
        trash: ['The backup is in the Trash', 'Put it back before you delete anything. '],
        damaged: ['The backup has changed', 'It is no longer the file that was tested. Back up ' + v.name + ' again before you delete anything.'],
        open: ['Something may still be writing', 'A program may have ' + v.name + ' or its backup open. Close that program, then click Back. Ariadne then compares them again.'],
        unread: ['The backup cannot be read', 'Is its disk still connected? Do not delete anything before it can be.'],
        offline: ['The backup cannot be read', 'Its disk \u201c' + v.disk + '\u201d is not connected.'],
        away: lost, other: lost}[v.state];
      const lead = el('p', said[1], away ? 'lead' : 'lead bad');
      if (v.moved) { lead.append(leads('Show its backups', v.moved)); }
      return [el('h1', said[0]), lead, away ? keep(v.kept[0]) : older(v.older, v.choice.folder), el('p', (v.was ? WAS : '') + v.backup, 'note'),
              row(away && v.kept[0].there && bring(v.kept[0], 0, false), v.can.includes('look-again') && button('Back it up again', 'look-again'), button('Back', 'back', v.can.length > 1))];
    },
    tested(v) {
      if (!v.from_disk) {
        return [el('h1', 'One more test is needed'), el('p', 'Ariadne could read this backup only from this Mac\u2019s memory, not from its disk.', 'lead bad'), ...unplug(false),
          row(button('Test the backup again', 'test-again'), button('Back', 'back', true)), el('p', v.backup, 'note')];
      }
      const changed = v.state === 'changed', away = v.state === 'away' || v.state === 'other', known = v.where.state, compare = (text, quiet) => button(text, 'compare', quiet);
      return [el('h1', 'This backup works'), el('p', 'It holds ' + v.name + when(v.made) + '. Ariadne unpacked it at ' + v.at_time + ' and compared every file with the list inside it.', 'lead good'),
              el('p', changed ? (known ? 'But the original has changed since.' : 'But this folder differs from it. ' + KEEP) : away ? 'The original: ' + (known ? fate(v.where) : 'not found at its place') + '. ' + KEEP
                : 'Do you still have the original? Compare the two.', changed ? 'bad' : ''),
              outside(v), earlier(v), v.original ? el('p', v.original, 'note') : '',
              row(...(changed ? [button('Back it up again', 'look-again'), compare('Compare with another folder', true), button('Back', 'back', true)]
                : away ? [button('Back', 'back'), compare('Compare with a folder', true)] : [compare('Compare with the original'), button('Back', 'back', true)])),
              el('p', v.backup + ' (' + size(v.backup_bytes) + ')', 'note')];
    },
    /** Before a folder is brought back: where it goes, and whether there is room. */
    room(v) {
      const k = v.kept[0], place = v.goes_to.slice(0, v.goes_to.lastIndexOf('/')) || '/', name = v.goes_to.slice(v.goes_to.lastIndexOf('/') + 1);
      return [el('h1', v.enough ? 'There is room for ' + v.name : 'Not enough room'),
              el('p', 'It needs up to ' + room(v.need) + ' on ' + (v.disk === 'this Mac' ? v.disk : '\u201c' + v.disk + '\u201d') + ', and ' + size(v.free) + ' is free there.', v.enough ? 'lead' : 'lead bad'),
              el('p', 'It goes into ' + place + (v.another ? ', named ' + name + ', because ' + v.name + ' is taken' : '') + '.'),
              k && k.touched ? el('p', TOUCHED, 'bad') : '', el('p', 'From ' + v.backup, 'note'),
              row(v.enough && button(k && k.original.state === 'here' ? COPY : BACK, 'bring-now'), button('Put it elsewhere', 'bring-to', v.enough), button('Back', v.choice.from, true))];
    },
    brought(v) {
      return [el('h1', v.name + ' is back'), el('p', 'It is' + when(v.made) + '. ' + (v.files === 1 ? 'Its file was' : 'All ' + many(v.files, 'file') + ' were') + ' compared with the list in the backup at ' + v.at_time + '.', 'lead good'),
              v.from_disk ? '' : el('p', 'Ariadne could not read it back from the disk itself. Keep the backup.', 'bad'),
              el('p', v.folder), outside(v), earlier(v), v.downloaded ? el('p', 'This backup came from the internet, so macOS asks before it opens a program from it.', 'note') : '',
              row(v.can.includes('show-it') && button('Show it in Finder', 'show-it'), button('Back', 'back', v.can.includes('show-it')))];
    },
    /** Every backup that this Mac knows of, and the list itself: where it is and how to be rid of it. */
    backups(v) {
      if (v.folder) {
        return [el('h1', 'Backups of ' + v.name), v.kept.length ? list(v.kept.map(kept)) : el('p', 'None is on the list any more.', 'lead'),
                row(button('Back', 'back', true), button('Your backups', 'backups', true))];
      }
      return [el('h1', v.kept.length ? 'Your backups' : 'No backups on the list'),
              v.kept.length ? el('p', 'Ariadne tests each one again when it brings it back.', 'lead') : '', v.kept.length ? list(v.kept.map(kept)) : '',
              v.left_out ? el('p', 'And ' + many(v.left_out, 'older one') + '.', 'note') : '',
              row(button('Back', 'back', !!v.kept.length), button('Bring back another', 'bring-back', true), button('Test a backup again', 'test-again', true)),
              el('p', 'Ariadne keeps this list on your Mac, in ' + v.file + '. It holds names, places, dates and fingerprints, not your files.', 'note apart'),
              v.can.includes('clear') ? clearing() : ''];
    },
    stopped(v) {
      const others = v.can.filter((step) => step !== 'older').map((step, n) => button(NAMES[step], step, n > 0 || !!v.moved)), old = v.about === 'retesting' || v.about === 'bringing', damaged = /_mismatch$|^archive_bad$|^backup_damaged$/.test(v.code);
      const left = v.failed_test ? 'Ariadne removed that backup. Your folder is as it was.' : old && damaged ? 'Do not rely on it. If you still have the folder, back it up again.' + (v.left ? LEFT : '')
        : v.code === 'disk_gone' ? (v.left ? LEFT.trim() : '') : v.code === 'backup_gone' || v.code === 'backup_moved' || v.code === 'backup_unread' ? '' : v.about === 'retesting' ? 'Ariadne only read the backup.' : v.about === 'bringing' ? (v.left ? LEFT.trim() : 'Nothing was left behind.') + ' Ariadne only read the backup.' : 'Your folder is as it was.';
      return [el('h1', v.failed_test ? 'The backup failed its test' : old && damaged ? 'This backup is damaged' : v.code === 'disk_gone' ? 'A disk was disconnected' : 'Stopped'), el('p', v.message, 'lead'),
              v.where && v.where !== '.' ? el('p', v.where, 'note') : '', v.moved ? '' : el('p', left), ...goes(v.choice),
              row(v.moved && button('Show its backups', 'older', false, 0, v.moved), ...others)];
    }
  };
  const BACK = 'Bring it back', COPY = 'Bring back a copy', TOUCHED = 'The backup file has changed since it was tested.', WAS = 'It was at ';
  /** Only that they are there: nothing is known of whether they fit the folder as it is now. */
  function older(n, folder) {
    if (!n) { return ''; }
    const p = el('p', (n === 1 ? 'Another tested backup is' : many(n, 'other tested backup') + ' are') + ' here. ');
    p.append(leads(n === 1 ? 'Show it' : 'Show them', folder));
    return p;
  }
  /** To the backups of one folder. */
  function leads(text, folder) {
    const b = button(text, 'older', true, 0, folder);
    b.className = 'text';
    b.setAttribute('aria-label', plain(text + ': ' + folder));
    return b;
  }
  /** Asked once, in the same place. */
  function clearing() {
    const place = el('div'), first = el('button', 'Clear the list', 'quiet');
    first.addEventListener('click', () => {
      const keep_it = el('button', 'Keep the list', 'quiet');
      keep_it.addEventListener('click', () => { place.replaceChildren(row(first)); first.focus(); });
      place.replaceChildren(el('p', 'Clear the list? The backups stay, but Ariadne no longer knows where they are.'), row(button('Yes, clear it', 'clear', true), keep_it));
      keep_it.focus();
    });
    place.append(row(first));
    return place;
  }
  /** What became of something that is not at its place. */
  function fate(at) {
    return {here: 'a folder is at its place, not compared with this backup', other: 'something else is there now', trash: 'in the Trash',
      missing: 'not found on ' + (at.disk ? 'the disk \u201c' + at.disk + '\u201d' : 'this Mac\u2019s disk'), absent: 'not found at its place',
      moved: at.path ? 'found at ' + at.path : 'on its disk, but macOS does not say where', unread: 'cannot be looked at now',
      offline: 'its disk \u201c' + at.disk + '\u201d is not connected', around: 'not found, and neither is ' + at.missing}[at.state];
  }
  /** " as it was on December 22 at 08:35" */
  function when(made) {
    if (!made) { return ''; }
    const d = new Date(made * 1000), about = {day: 'numeric', month: 'long'};
    if (d.getFullYear() !== new Date().getFullYear()) { about.year = 'numeric'; }
    return ' as it was on ' + d.toLocaleDateString('en', about) + ' at ' + d.toLocaleTimeString('en', {hour: '2-digit', minute: '2-digit', hourCycle: 'h23'});
  }
  function kept_at(k, shown) {
    if (!k.there) { return 'The backup: ' + fate(k.now) + '.'; }
    return 'Backup on ' + k.disk + (k.now.state === 'here' ? '' : ', ' + (shown && k.now.state === 'moved' ? 'found at another place' : fate(k.now))) + ',' + when(k.made) + '.';
  }
  /** Next to a backup whose folder was not found. */
  function keep(k) { return k.there && !/^(here|moved)$/.test(k.original.state) ? el('p', KEEP) : ''; }
  function bring(k, n, quiet) {
    const b = button(k.original.state === 'here' ? COPY : BACK, 'bring-this', quiet, n, k.id);
    b.setAttribute('aria-label', plain(b.textContent + ': ' + k.name + when(k.made)));
    return b;
  }
  function kept(k, n) {
    const li = el('li', undefined, 'pick kept');
    const last = k.last.state;
    li.append(el('b', k.name + (!last ? ': ' + fate(k.original) : last === 'since' ? ': a folder is at its place, changed since it was checked at ' + k.last.at : '')),
      last && last !== 'since' ? backed({backup: k.last}) : '', el('p', kept_at(k, true), k.there ? '' : 'bad'), older(k.older, k.folder), k.touched ? el('p', TOUCHED, 'bad') : '', keep(k), el('p', k.there ? k.now.path : (/^(offline|unread)$/.test(k.now.state) ? '' : WAS) + k.backup, 'note'));
    if (k.there) { li.append(bring(k, n, k.original.state === 'here')); }
    return li;
  }
  /** Said before any work: what this place is good for. */
  function before(v) {
    if (!v.same_disk) { return 'There is room for the backup'; }
    const much = frees(v.frees_about, v.frees_more);
    return 'A backup on this disk frees ' + (much === NOTHING ? '' : 'about ') + much;
  }
  function elsewhere(v) {
    const much = frees(v.frees_elsewhere, v.elsewhere_more);
    return v.same_disk && much === NOTHING ? 'On another disk it survives when this one breaks.' : v.same_disk ? 'On another disk it frees ' + much + ', and one broken disk cannot take both.' : 'Deleting the original then frees ' + much + '.';
  }
  function stick(v) {
    return 'No second disk? A USB stick with ' + room(v.backup_needs) + ' free is enough.';
  }
  function asks(r) { return 'he ' + r.for.join(' and the ') + (r.for.length > 1 ? ' need' : ' needs') + ' up to ' + room(r.need); }
  function lacks(r) {
    return el('p', room(r.need - r.free) + ' is missing on ' + (r.disk === 'this Mac' ? r.disk : '\u201c' + r.disk + '\u201d') + '. T' + asks(r) + ', and ' + size(r.free) + ' is free there.', 'bad');
  }
  function needs(r, several) {
    const what = 'T' + asks(r);
    return el('p', what + (several ? ' on ' + r.disk + '. ' + size(r.free) + ' is free there.' : '. You have ' + size(r.free) + ' free.'));
  }
  function details(v) {
    const d = el('details'), back = (needs) => v.back.filter((b) => b.needs === needs).map((b) => b.what.replace(/^(?!Finder)./, (c) => c.toLowerCase())).join(', ');
    const some = back('ditto'), own = back('Ariadne');
    d.append(...[el('summary', 'Details'), list(v.back.map((b) => { const li = el('li', b.what, 'count'); li.append(el('b', b.count.toLocaleString('en'))); return li; })),
      el('p', 'To open the backup without Ariadne, double-click it.', 'note'), some ? el('p', 'Some zip programs leave out: ' + some + '.', 'note') : '',
      own ? el('p', 'Only Ariadne brings back: ' + own + '.', 'note') : '',
      v.frees_more >= 1e6 ? el('p', 'Duplicates in this folder share ' + size(v.frees_more) + '. If a duplicate elsewhere uses that too, it is not freed.', 'note') : '',
      v.versions ? el('p', 'To keep an older version: open the document, choose File > Revert To > Browse All Versions, hold Option and click Restore a Copy. Then back up again.', 'note') : '',
      el('p', 'When it is back, its \u201cDate Added\u201d is that day, also for everything in it.', 'note')].filter(Boolean));
    return d;
  }
  function goes(choice) {
    if (!choice || !choice.to) { return []; }
    return [el('p', 'Backup in: ' + choice.to, 'note'), choice.test_on ? el('p', 'Test copy in: ' + choice.test_on, 'note') : ''];
  }
  /** Only named: Ariadne backs up folders. */
  function loose(v) {
    return v.loose.length ? [el('h2', 'Large files beside the folders'), list(v.loose.map((f) => el('li', f.name + ', ' + size(f.bytes))))] : [];
  }
  /** Folders further down that can come back, each reason once. */
  function below(v) {
    if (!v.deeper.length) { return []; }
    const from = v.rows.length + 1, why = new Map();
    v.deeper.forEach((d, n) => {
      const li = el('li', undefined, 'pick'), b = button('Back up\u2026', 'look', true, from + n, d.folder);
      b.setAttribute('aria-label', plain('Back up ' + d.path));
      li.append(...[el('b', d.path + ', ' + size(d.bytes)), except(d), backed(d), d.backup && older(d.backup.older, d.folder), b].filter(Boolean));
      why.set(d.again, (why.get(d.again) || []).concat(li));
    });
    const parts = [el('h2', 'Further down, these can come back')];
    why.forEach((items, reason) => parts.push(el('p', reason, 'good'), list(items)));
    if (v.deeper_left_out) { parts.push(el('p', 'And ' + many(v.deeper_left_out, 'smaller one') + '.', 'note')); }
    return parts;
  }
  function day(iso) { return new Date(iso + 'T12:00').toLocaleDateString('en', {day: 'numeric', month: 'long', year: 'numeric'}); }
  /** Only what was compared a moment ago is called backed up. */
  function backed(r) {
    if (!r.backup) { return ''; }
    const b = r.backup;
    if (b.state === 'moved' || b.state === 'trash') {
      const p = el('p', b.state === 'trash' ? 'Its backup is in the Trash. Put it back before you delete anything. ' : 'Its backup was moved, so it was not compared. ', 'bad');
      p.append(leads('Show its backups', r.folder));
      return p;
    }
    return b.state === 'checking' ? el('p', 'Checking its backup', 'note') : b.state === 'same' ? (!b.from_disk ? el('p', 'The last test could not read its backup from the disk. Test the backup again before you delete anything.', 'bad') : b.same_disk ? el('p', 'Backed up only on this same disk, checked at ' + b.at + '. Copy the backup to another disk before you delete anything.', 'bad')
      : el('p', '\u2713 Backed up, checked at ' + b.at, 'good'))
      : el('p', {changed: 'Changed since the backup', other: 'Something else is there now, not what was backed up. ' + KEEP, gone: 'Its backup is not there any more', damaged: 'Its backup has changed',
        open: 'A program may still be writing in it. Do not delete it yet. Close that program, then come back to this window.',
        offline: 'Its backup is on \u201c' + b.disk + '\u201d, which is not connected'}[b.state] || 'Its backup cannot be read now', 'bad');
  }
  /** How much deleting frees, in the same words everywhere. */
  function frees(sure, more) {
    if (!(sure + (more || 0) >= 1e6)) { return NOTHING; }
    if (!(more >= 1e6)) { return size(sure); }
    const least = size(sure), most = size(sure + more);
    return (least.slice(-2) === most.slice(-2) ? least.replace(/ .B$/, '') : least) + ' to ' + most;
  }
  function trash(v) {
    const much = frees(v.frees_at_least, v.frees_more);
    if (much === NOTHING) { return 'That frees ' + much + '.'; }
    return 'Once you empty the Trash, ' + (v.frees_more >= 1e6 ? '' : 'at least ') + much + ' is free.' + (v.snapshots ? ' Your Mac may take a day to show it.' : '');
  }
  /** Memory forgets a disk that was taken out. */
  function unplug(built_in) {
    return [el('p', (built_in ? 'Restart your Mac' : 'Eject the disk, connect it again') + ', then test the backup again. If you see this once more, use another disk.')];
  }
  function commas(parts) { return parts.length < 2 ? parts.join('') : parts.slice(0, -1).join(', ') + ' and ' + parts[parts.length - 1]; }
  /** A library that may hold only a part: the rest is on a server or in another folder. */
  function partly(v, short) { return (v.partly || []).map((p) => el('p', p.text + (!short && p.how || ''), p.fine ? 'note' : 'bad')); }
  /** What File, Revert To shows for a document stays with macOS. */
  function newest(v, cls) {
    return !v.versions ? '' : el('p', v.versions < 0 ? 'Of each document, the backup keeps only the newest version.'
      : many(v.versions, 'document') + (v.versions === 1 ? ' has' : ' have') + ' older versions. The backup keeps only the newest.', cls);
  }
  /** Beside "Can come back". */
  function except(r) {
    return !r.versions ? '' : el('p', r.versions < 0 ? 'Older versions of documents do not come back.' : r.versions === 1 ? 'The older versions of 1 document do not come back.'
      : 'The older versions of ' + many(r.versions, 'document') + ' do not come back.', 'bad');
  }
  /** Files with empty stretches, or compressed by the disk, come back at their full size. */
  function grows(g) {
    if (!g || !g.bytes) { return ''; }
    const why = commas([g.empty && many(g.empty, 'file') + ' with empty stretches', g.compressed && many(g.compressed, 'file') + ' that macOS keeps compressed', g.shared && many(g.shared, 'duplicate') + ' that share data'].filter(Boolean));
    return el('p', 'Brought back, it takes ' + size(g.bytes) + ' more than now, because of ' + why + '.', 'note');
  }
  function earlier(v) { return v.sealed === false ? el('p', 'Made by an earlier version of Ariadne, so it was compared file by file.', 'note') : ''; }
  function outside(v) {
    if (!v.links_outside) { return ''; }
    const lead = v.links_outside === 1 ? 'it leads' : 'they lead';
    return el('p', many(v.links_outside, 'link leads', 'links lead') + ' out of this folder. What ' + lead + ' to is not in the backup.', 'note');
  }
  function known(r) {
    if (r.empty) { return 'Empty'; }
    const single = r.files === 1 && !r.more, most = [...new Set(r.types.map((t) => (KINDS[t] || [t + ' files', t + ' file'])[single ? 1 : 0]))].join(', ');
    const rest = [[r.links, 'link'], [r.special, 'special file'], [r.files ? 0 : r.folders, 'folder']].filter(([n]) => n).map(([n, one]) => many(n, one));
    return [(r.more ? 'More than ' : '') + (r.files || r.more ? many(r.files, 'file') : 'No files'), most && (single ? 'a ' : 'mostly ') + most,
      r.newest && (single ? 'from ' : 'newest ') + day(r.newest), ...rest].filter(Boolean).join(', ') + '.' + (r.cloud ? ' Part of it is only with a cloud service.' : '');
  }
  function pick(r, name, number) {
    const li = el('li', undefined, 'pick'), bare = !r.files && !r.more && !r.cloud;
    li.append(el('b', bare ? name : name + ', ' + (r.more ? 'more than ' : '') + size(r.bytes)));
    if (r.backup) { li.append(backed(r), older(r.backup.older, r.folder)); }
    if (r.proving) { li.append(el('p', 'Checking whether it can come back', 'note')); }
    if (r.again) { li.append(el('p', 'Can come back. ' + r.again, 'good'), except(r)); }
    li.append(...partly(r, true));
    li.append(el('p', known(r), 'note'));
    // the size of the files is not what they take when they share data, have empty stretches or are compressed
    if (r.bytes >= 1e6 && !r.more && !r.cloud && (r.frees_more >= 1e6 || r.frees_at_least + r.frees_more < .9 * r.bytes)) {
      li.append(el('p', 'Deleting it frees ' + frees(r.frees_at_least, r.frees_more) + '.', 'note'));
    }
    if (r.why) { li.append(el('p', r.why, 'note')); }
    if (!r.empty) { const b = button('Back up\u2026', 'look', true, number, r.folder); b.setAttribute('aria-label', plain('Back up ' + name)); li.append(b); }
    return li;
  }
  function busy(v) {
    if (v.stopping) { return [el('h1', 'Stopping'), el('p', 'Ariadne clears what was not finished.', 'lead')]; }
    if (v.step === 'choosing' || v.step === 'placing') { return [el('h1', 'Choose in the window that just opened'), row(button('Cancel', 'stop', true))]; }
    const stop = row(button('Stop', 'stop', true)), far = el('p', undefined, 'lead far');
    if (!WORK[v.step]) { return [el('h1', WAIT[v.step] + (v.name || (v.step === 'finding' ? '' : 'the folder'))), far, stop]; }
    const steps = Object.keys(WORK), now = steps.indexOf(v.step);
    return [el('h1', 'Making and testing a backup of ' + v.name), list(steps.map((w, n) => {
      const li = el('li', (n < now ? '\u2713 ' : '') + WORK[w], n > now ? 'later' : '');
      if (n === now) { li.className = 'now'; li.setAttribute('aria-current', 'step'); li.append(far); }
      return li;
    })), stop];
  }
  /** Changes with every look, so it is written into its place and nothing else moves. */
  function progress(d) {
    const far = main.querySelector('.far');
    if (!far) { return; }
    let text = '\u00a0';
    if (d.of >= 1e6) { text = Math.floor(100 * d.share) + '%'; }
    else if (d.bytes >= 1e6) { text = size(d.bytes) + ' read'; }
    else if (d.files) { text = many(d.files, 'item') + ' so far'; }
    if (d.waits) { text = (text.trim() && text + '. ') + 'Still waiting for macOS to say ' + d.waits + '.'; }
    if (far.textContent !== text) { far.textContent = text; }
  }
  function named(b) { return b.getAttribute('aria-label') || b.textContent; }
  function at_button() { const on = document.activeElement; return on && on.tagName === 'BUTTON' ? named(on) : ''; }
  /** While another window is in front, a folder can change unseen. Then nothing here says that it is safe, or what to do next. */
  function cover() {
    if (held) { return; }
    held = {down: scrollY, name: at_button()};
    const shape = el('div', undefined, 'shape');        // the page keeps its form, without a word that may be out of date
    shape.setAttribute('aria-hidden', 'true');
    Array.from(main.children).slice(1).forEach((c) => {
      const bar = el('i');
      bar.style.height = c.offsetHeight + 'px';
      shape.append(bar);
    });
    const b = el('button', 'Click here to check again');
    b.addEventListener('click', () => { left = false; again(true); });
    main.replaceChildren(el('h1', shown.name || 'Your backups'), el('p', 'This may have changed while you were in another window.', 'lead'), row(b), shape);
    document.title = 'Ariadne';
    drawn = ' ';
  }
  function leave() {
    left = true;
    if (shown && !shown.busy && shown.step !== 'start') { cover(); }
  }
  function page(stays, ...parts) {
    const h = parts[0], first = !drawn, down = held ? held.down : scrollY, name = held ? held.name : at_button();
    held = null;
    main.replaceChildren(...parts.filter(Boolean));
    document.title = 'Ariadne: ' + h.textContent;
    h.tabIndex = -1;
    if (stays) {        // the same list with something new in it: nothing moves
      const same = name && Array.from(main.querySelectorAll('button')).find((b) => named(b) === name);
      (same || h).focus({preventScroll: true});
      scrollTo(0, down);
    } else if (!first) { h.focus({preventScroll: true}); scrollTo(0, 0); }     // a keyboard or a screen reader goes on from here
  }
  function show(v) {
    chosen = v.choice || null;
    shown = v;
    at = v.at;
    if (left && !v.busy && v.step !== 'start') { cover(); return; }
    const now = JSON.stringify(Object.assign({}, v, {done: 0}));
    if (now !== drawn) {
      const parts = v.busy ? busy(v) : draw[v.step](v);
      if (v.note) { parts.splice(1, 0, el('p', v.note, 'said')); }
      const here = v.step === 'list' ? 'list ' + v.top : '';
      page(here && here === list_of, ...parts);
      drawn = now;
      list_of = here;
    }
    if (v.done) { progress(v.done); }
  }
  function gone(title, what) {
    list_of = '';
    shown = null;
    page(false, el('h1', title), el('p', what, 'lead'));
    drawn = title;
  }
  function closed() { gone('Ariadne is closed', 'Open it again to go on.'); }
  function shut() { gone('This address was used already', 'Go to the window that Ariadne runs in and press Return. It opens a new one.'); }

  function ask(path, body) {
    const about = {cache: 'no-store', headers: {'X-Ariadne-Token': token || ''}};
    if (body) { about.method = 'POST'; about.headers['Content-Type'] = 'application/json'; about.body = JSON.stringify(body); }
    return fetch(path, about);
  }
  async function look() {
    try {
      const reply = await ask('/api/state');
      if (reply.status === 403) { shut(); return; }
      const v = await reply.json();
      show(v);
      clearTimeout(timer);
      if (v.busy || v.checking) { timer = setTimeout(look, 400); }
    } catch (e) { closed(); }
  }
  /** With each click goes what the page shows, so that the server can refuse when it stands otherwise. */
  async function send(step, number, choice, b) {
    try {
      const reply = await ask('/api/' + step, {at, number, choice}), told = reply.ok ? '' : (await reply.json()).message;
      if (step === 'stop') { return; }
      if (step.startsWith('show-') && step !== 'show-original' && reply.ok) { b.disabled = false; look(); return; }     // drawn anew only when it says something else
      drawn = drawn && ' ';
      await look();
      if (told && reply.status === 409) {
        const p = el('p', told, 'said');
        p.setAttribute('role', 'alert');
        main.firstChild.after(p);
      }
    } catch (e) { closed(); }
  }
  /** The window is in front again. What it says may have changed meanwhile, so the server compares it once more. */
  async function again(first) {
    if (first !== true && (document.visibilityState !== 'visible' || !held && Date.now() - asked < 300)) { return; }
    left = false;
    asked = Date.now();
    try { await ask('/api/again', {}); } catch (e) { closed(); return; }
    look();
  }
  async function open() {
    const secret = location.hash.slice(1);
    if (secret) {
      history.replaceState(null, '', '/');
      try {
        const reply = await ask('/api/open', {secret});
        if (reply.ok) { token = (await reply.json()).token; sessionStorage.setItem(KEPT, token); }
      } catch (e) { closed(); return; }
    }
    again(true);
  }
  addEventListener('focus', again);
  addEventListener('blur', leave);
  document.addEventListener('visibilitychange', () => { if (document.visibilityState !== 'visible') { leave(); } else if (document.hasFocus()) { again(); } });
  addEventListener('hashchange', open);
  open();
})();
