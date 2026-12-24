/* The part of the demo that packs, removes, unpacks and compares, without a browser.
   node tests/core_check.js FOLDER writes the backup there so that other tools can open it. */
'use strict';
const assert = require('assert'), fs = require('fs'), path = require('path');
const C = require('../site/core.js');
(async function () {
  const notes = ['my own words', '\u0915\u0916', '\u0648\u0631\u0642', '\u{1F9E1}'.repeat(30), ' <b>x</b> & "y"'];
  for (const note of notes) {
    const seen = [], done = await C.round(C.memoryDisk(), note, false, async (step, f) => { seen.push([step, f.gone]); });
    assert.deepStrictEqual([done.ok, done.note, seen], [true, note.trim(), [['gone', true]]]);
    assert.strictEqual(done.freed, done.before - done.backup);
    const bad = await C.round(C.memoryDisk(), note, true, async () => assert.fail('deleted'));
    const disk = C.memoryDisk();
    await C.round(disk, note, true, async () => assert.fail('deleted'));
    const was = await disk.read('backup'), mended = await C.repair(disk), is = await disk.read('backup');
    assert.deepStrictEqual([mended.ok, mended.kept], [true, true]);
    assert.notDeepStrictEqual(Object.values(is), Object.values(was));
    assert.deepStrictEqual([bad.ok, bad.kept, bad.note, bad.gone], [false, true, note.trim(), undefined]);
  }
  const files = C.sample('my own words'), zip = await C.pack(files), want = await C.marks(files);
  let refused = 0;
  for (let i = 0; i < 200; i++) {
    const broken = zip.slice(), at = Math.floor((i + .5) * zip.length / 200);
    broken[at] ^= 1 << (i % 8);
    let same = false;
    try { same = C.same(await C.marks(await C.unpack(broken)), want); } catch (e) { same = null; }
    if (same !== true) { refused++; } else { harmless.push(at); }
  }
  console.log(JSON.stringify({refused: refused, harmless: harmless.length}));
  if (process.argv[2]) {
    fs.writeFileSync(path.join(process.argv[2], 'sample.zip'), zip);
    fs.writeFileSync(path.join(process.argv[2], 'want.json'), JSON.stringify(want));
  }
})().catch(e => { console.error(e); process.exit(1); });
const harmless = [];
