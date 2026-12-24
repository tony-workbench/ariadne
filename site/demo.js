/* The page around core.js: one sample folder, one button to remove it and bring it back, and one
   to break the backup. Nothing leaves the page. */
(function () {
  'use strict';
  const C = window.AriadneCore, $ = (id) => document.getElementById(id);
  const LONGEST = 60, BOTH = 'oth deleted, one came back', still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  let disk = null, broken = false, running = true, used = '';
  let next = '', skip = null;     // a click during the example ends it, and is done right after it
  function wait(ms) { return next ? Promise.resolve() : new Promise((done) => { skip = done; setTimeout(done, ms); }); }
  function state(name, said) { $('pair').dataset.state = name; $('said').textContent = said; }

  /** A long note is written smaller; when it would get too small to read, both cards grow. */
  function settle() {
    const all = Array.from(document.querySelectorAll('.words'));
    all.forEach((p) => { p.style.fontSize = ''; p.parentNode.style.removeProperty('--rule'); });
    const top = getComputedStyle(all[0]), ratio = parseFloat(top.lineHeight) / parseFloat(top.fontSize);
    const least = parseFloat(getComputedStyle(all[0].parentNode).minHeight);
    let size = parseFloat(top.fontSize);
    function write(px) {
      all.forEach((p) => { p.style.fontSize = px + 'px'; p.parentNode.style.setProperty('--rule', Math.round(px * ratio) + 'px'); });
    }
    while (size > 16 && all[0].offsetHeight + 10 > least) { write(size -= 1); }
    all.forEach((p) => {
      const mark = document.createElement('i');     // its foot stands on the line the letters stand on
      mark.style.cssText = 'display:inline-block;width:0;height:0';
      p.insertBefore(mark, p.firstChild);
      const foot = mark.getBoundingClientRect().bottom - p.parentNode.getBoundingClientRect().top;
      p.removeChild(mark);
      p.parentNode.style.setProperty('--shift', ((foot + 4) % Math.round(size * ratio)) + 'px');
    });
  }

  function letters(text) {        // as a person counts them: one emoji is one
    return window.Intl && Intl.Segmenter ? Array.from(new Intl.Segmenter().segment(text)).length : Array.from(text).length;
  }
  function advice(words, asked) {
    const over = letters(words) - LONGEST;
    if (over > 0) { return 'At most ' + LONGEST + ' characters. Take out ' + over + '.'; }
    return !words && asked ? 'Write a note first.' : '';
  }
  /** True when there is a note that can be used. Otherwise says what to do; nothing is cut off. */
  function usable(asked) {
    const say = advice($('words').value.trim(), asked);
    if ($('hint').textContent !== say) { $('hint').textContent = say; }
    if (say && asked) { $('words').focus(); }
    return !say;
  }

  async function run(show, first) {
    const typed = $('words').value.trim(), words = advice(typed, true) ? used : typed;     // Break works with the last good note
    const from = document.activeElement;
    used = words;
    running = true;
    $('go').disabled = $('harm').disabled = !first;
    document.querySelectorAll('.words').forEach((p) => { p.textContent = words; });
    settle();
    state('there', first ? 'Example: the same note, twice' : broken ? 'Testing the broken backup' : 'Packing it and testing the backup');
    if (show) { await wait(still ? 0 : first ? 900 : 500); }
    let facts = null;
    try {
      disk = disk || await C.openDisk();
      $('where').textContent = 'The sample folder on this page ' + (disk.kind === 'files'
        ? 'is made of real files in this browser\u2019s private storage.' : 'is kept in this page\u2019s memory, as this browser offers no storage for files.');
      facts = await C.round(disk, words, broken, async () => {
        if (show && !(first && still)) { state('gone', (first ? 'Example: b' : 'B') + 'ackup tested, note deleted'); await wait(1900); }
      });
    } catch (e) { /* told below */ }
    if (!facts || (!facts.ok && facts.gone)) {
      broken = false;
      state('refused', 'This browser cannot try it out');
    } else if (facts.ok) {
      $('note').textContent = facts.note;     // read back from the unpacked folder
      state('back', (first ? 'Example: b' : 'B') + BOTH);
    } else {
      $('note').textContent = facts.note;     // read from the folder that was kept
      state('refused', 'Backup broken, so nothing was deleted');
    }
    settle();
    offer(!!facts);
    const then = next;
    next = '';
    if (then && facts) { $(then).click(); return; }
    if (from === $('go') || from === $('harm')) {       // a button that is off lets go of the keyboard
      (from.disabled ? [$('go'), $('harm')].find((b) => !b.disabled) : from).focus();
    }
  }
  /** Packs the folder again and tests the new backup. The page says it is fine only when it is. */
  async function mend() {
    const from = document.activeElement;
    running = true;
    $('go').disabled = $('harm').disabled = true;
    state('mending', 'Packing it again and testing the backup');
    let facts = null;
    try { [facts] = await Promise.all([C.repair(disk), wait(still ? 0 : 500)]); } catch (e) { /* told below */ }
    broken = !(facts && facts.ok);
    if (broken) { state('refused', 'Still broken, so nothing was deleted'); } else { state('kept', 'Repaired and tested. Nothing deleted yet'); }
    offer(true);
    if (from === $('harm')) { from.focus(); }
  }
  function hurry(button) {
    if (next) { return; }
    next = button;
    if (skip) { skip(); }
  }
  function offer(works) {
    running = false;
    $('harm').disabled = !works;
    $('go').disabled = broken;
    $('go').textContent = broken ? 'Delete refused' : 'Delete this sample note and bring it back';
    document.body.classList.toggle('broken', broken);
    $('harm').firstChild.textContent = broken ? 'Repair the backup' : 'Break the backup';
    $('harm').lastChild.textContent = broken ? 'and delete is offered again' : 'and see the delete refused';
  }
  $('form').addEventListener('submit', (e) => {
    e.preventDefault();
    if (!usable(true) || broken) { return; }
    if (running) { hurry('go'); } else { run(true); }
  });
  $('harm').addEventListener('click', () => {
    if (running) { hurry('harm'); return; }
    if (broken) { mend(); } else {
      broken = true;
      run(false);
    }
  });
  $('words').addEventListener('input', () => usable(false));
  /** Ariadne runs on a Mac only: on anything else the link goes there, by whatever way there is. */
  if (!/Macintosh/.test(navigator.userAgent) || navigator.maxTouchPoints > 1) {
    $('mac').hidden = $('steps').hidden = true;
    $('phone').hidden = false;
    document.querySelector('.get').href = '#phone';
  }
  $('send').addEventListener('click', async () => {
    const url = document.querySelector('link[rel=canonical]').href;
    try {
      if (navigator.share) { await navigator.share({title: 'Ariadne', url}); return; }
      await navigator.clipboard.writeText(url);
      $('sent').textContent = 'Link copied. Open it on your Mac.';
    } catch (e) {
      if (e.name !== 'AbortError') { $('sent').textContent = 'On your Mac, open ' + url; }
    }
  });
  addEventListener('resize', settle);
  settle();
  // measure once the handwriting is there; if it cannot be loaded, go on with the next font
  document.fonts.load('700 44px Caveat').then(settle, settle).then(() => run(true, true));
})();
