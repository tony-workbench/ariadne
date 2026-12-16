/* Ariadne online tour: steps through the screens recorded from a real run, no server.
   Used only by the built site (demo/build_pages.py). The big button on each screen, the
   Next link and the right arrow key all go to the next recorded screen. */
(function () {
  'use strict';
  var STEPS = [
    {fixture: 'start'}, {fixture: 'saved'}, {fixture: 'thinking'}, {fixture: 'route_failed'},
    {fixture: 'verified'}, {fixture: 'removed'}, {fixture: 'rendered'},
    {fixture: 'reopened', offline: true}
  ];
  var params = new URLSearchParams(location.search);
  var now = params.get('fixture') || 'start';
  var i = -1;
  STEPS.forEach(function (s, n) { if (s.fixture === now) { i = n; } });
  if (i < 0) { location.search = '?fixture=start'; return; }

  function go(n) {
    if (n < 0) { return; }
    if (n >= STEPS.length) { location.href = 'replay.html'; return; }
    var s = STEPS[n];
    location.search = '?fixture=' + s.fixture + (s.offline ? '&offline=1' : '');
  }

  var bar = document.createElement('nav');
  bar.className = 'tour';
  bar.setAttribute('data-testid', 'tour');
  bar.innerHTML =
    '<button class="tour-link" type="button" data-tour="back"' + (i === 0 ? ' disabled' : '') + '>Back</button>' +
    '<span class="tour-text">Recorded run, step ' + (i + 1) + ' of ' + STEPS.length + '</span>' +
    '<button class="tour-link" type="button" data-tour="next">' +
    (i === STEPS.length - 1 ? 'See the numbers' : 'Next') + '</button>';
  document.body.insertBefore(bar, document.body.firstChild);

  var style = document.createElement('style');
  style.textContent =
    '.tour{display:flex;justify-content:center;gap:20px;align-items:center;background:#1b211d;color:#fff;' +
    'padding:8px 18px;font:500 24px/1.2 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif}' +
    '.tour-link{font:inherit;color:#9fe0b8;background:none;border:0;cursor:pointer;padding:4px 8px}' +
    '.tour-link[disabled]{color:#6c736d;cursor:default}' +
    '.stage{height:calc(100vh - 52px)}' +
    '@media (max-width:900px){.tour{justify-content:space-between;font-size:16px;padding:4px 10px;position:sticky;top:0;z-index:4}' +
    '.tour-link{padding:10px 8px}}';
  document.head.appendChild(style);

  bar.addEventListener('click', function (ev) {
    var t = ev.target.closest('[data-tour]');
    if (!t || t.disabled) { return; }
    go(t.getAttribute('data-tour') === 'back' ? i - 1 : i + 1);
  });
  // the stage's own buttons step forward instead of calling a server
  document.addEventListener('click', function (ev) {
    var el = ev.target.closest('[data-action]');
    if (!el) { return; }
    ev.stopPropagation();
    ev.preventDefault();
    go(i + 1);
  }, true);
  document.addEventListener('keydown', function (ev) {
    if (ev.target.closest && ev.target.closest('input, textarea, select')) { return; }
    if (ev.key === 'ArrowRight') { go(i + 1); }
    if (ev.key === 'ArrowLeft') { go(i - 1); }
  });
})();
