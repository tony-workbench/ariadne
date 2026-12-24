/* The real work of the demo, with no server and no library: a sample folder in the browser's
   private file area, an ordinary zip made and opened here, and a check of every file.
   Works in a page (window.AriadneCore) and in Node for the tests. */
(function (root) {
  'use strict';
  const NOTE = 'note.txt';
  const enc = new TextEncoder(), dec = new TextDecoder('utf-8', {fatal: true});

  // ------------------------------------------------------------ the sample folder
  /** The same made-up files every time: text that shrinks well, photo-like data that does not. */
  function sample(words) {
    let seed = 20261222;
    function next() {   // mulberry32
      seed = (seed + 0x6D2B79F5) | 0;
      let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return (t ^ (t >>> 14)) >>> 0;
    }
    function pick(list) { return list[next() % list.length]; }
    function two(n) { return (n < 10 ? '0' : '') + n; }
    const said = ['the', 'a', 'of', 'garden', 'recipe', 'winter', 'train', 'letter', 'we', 'left', 'early', 'and',
                'found', 'old', 'paper', 'kitchen', 'blue', 'river', 'before', 'nobody', 'asked', 'again', 'slowly',
                'summer', 'bread', 'window', 'they', 'kept', 'every', 'photo', 'in', 'boxes', 'under', 'stairs'];
    let files = {}, m, i, rows;
    files[NOTE] = enc.encode(words + '\n');
    for (m = 1; m <= 3; m++) {      // drafts: ordinary prose
      rows = [];
      for (i = 0; i < 60000; i++) { rows.push(pick(said), next() % 11 ? ' ' : '.\n'); }
      files['drafts/chapter ' + m + '.txt'] = enc.encode(rows.join(''));
    }
    for (m = 1; m <= 6; m++) {      // logs an app left behind
      rows = [];
      for (i = 0; i < 9000; i++) {
        rows.push('2026-' + two(m) + '-' + two(1 + next() % 28) + ' ' + two(next() % 24) + ':' + two(next() % 60) + ':' +
                  two(next() % 60) + ' ' + pick(['info', 'info', 'info', 'warn']) + ' sync item=' +
                  (next() % 1048576).toString(16) + ' size=' + next() % 90000 + ' ms=' + next() % 400);
      }
      files['logs/app-' + two(m) + '.log'] = enc.encode(rows.join('\n'));
    }
    for (m = 1; m <= 5; m++) {      // photos are packed already, so a backup cannot shrink them
      const px = new Uint8Array(420000), view = new DataView(px.buffer);
      for (i = 0; i + 4 <= px.length; i += 4) { view.setUint32(i, next()); }
      files['photos/IMG_00' + two(m) + '.jpg'] = px;
    }
    return files;
  }
  function size(files) { return Object.keys(files).reduce(function (n, k) { return n + files[k].length; }, 0); }

  // ------------------------------------------------------------ zip
  const TABLE = (function () {
    const t = new Uint32Array(256);
    for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) { c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1; } t[n] = c; }
    return t;
  })();
  function crc(bytes) {
    let c = 0xFFFFFFFF;
    for (let i = 0; i < bytes.length; i++) { c = TABLE[(c ^ bytes[i]) & 255] ^ (c >>> 8); }
    return (c ^ 0xFFFFFFFF) >>> 0;
  }
  async function through(bytes, stream) {
    return new Uint8Array(await new Response(new Blob([bytes]).stream().pipeThrough(stream)).arrayBuffer());
  }
  function numbers(list) {    // [[bytes, value], ...], small end first
    const out = [];
    list.forEach(function (x) { for (let i = 0; i < x[0]; i++) { out.push(Math.floor(x[1] / Math.pow(256, i)) & 255); } });
    return out;
  }
  function join(parts) {
    let out = new Uint8Array(parts.reduce(function (n, p) { return n + p.length; }, 0)), at = 0;
    parts.forEach(function (p) { out.set(p, at); at += p.length; });
    return out;
  }
  async function pack(files) {
    let parts = [], index = [], at = 0, names = Object.keys(files).sort();
    for (let k = 0; k < names.length; k++) {
      const name = enc.encode('Old laptop/' + names[k]), data = files[names[k]];
      const small = await through(data, new CompressionStream('deflate-raw'));
      // needs 2.0, UTF-8 name, deflate, 1 January 2026
      const about = [[2, 20], [2, 0x800], [2, 8], [2, 0], [2, 0x5C21], [4, crc(data)], [4, small.length], [4, data.length],
                   [2, name.length], [2, 0]];
      const head = numbers([[4, 0x04034B50]].concat(about));
      parts.push(head, name, small);
      index.push(numbers([[4, 0x02014B50], [2, 0x314]].concat(about, [[2, 0], [2, 0], [2, 0], [4, 0x81A40000], [4, at]])), name);
      at += head.length + name.length + small.length;
    }
    const list = join(index);
    parts.push(list, numbers([[4, 0x06054B50], [2, 0], [2, 0], [2, names.length], [2, names.length], [4, list.length], [4, at], [2, 0]]));
    return join(parts);
  }
  /** Opens the zip from its own index. Throws when anything in it does not add up. */
  async function unpack(zip) {
    const v = new DataView(zip.buffer, zip.byteOffset, zip.length), end = zip.length - 22, out = {};
    function must(ok) { if (!ok) { throw new Error('damaged'); } }
    must(end >= 0 && v.getUint32(end, true) === 0x06054B50);
    let count = v.getUint16(end + 10, true), p = v.getUint32(end + 16, true);
    for (let k = 0; k < count; k++) {
      must(v.getUint32(p, true) === 0x02014B50);
      const small = v.getUint32(p + 20, true), full = v.getUint32(p + 24, true), len = v.getUint16(p + 28, true);
      const name = dec.decode(zip.subarray(p + 46, p + 46 + len)), at = v.getUint32(p + 42, true) + 30 + len;
      must(name.indexOf('Old laptop/') === 0 && at + small <= end);
      const data = await through(zip.subarray(at, at + small), new DecompressionStream('deflate-raw'));
      must(data.length === full && crc(data) === v.getUint32(p + 16, true));
      out[name.slice(11)] = data;
      p += 46 + len;
    }
    return out;
  }

  // ------------------------------------------------------------ check
  async function marks(files) {
    const out = {}, names = Object.keys(files).sort();
    for (let k = 0; k < names.length; k++) {
      const d = new Uint8Array(await crypto.subtle.digest('SHA-256', files[names[k]]));
      out[names[k]] = Array.from(d, function (b) { return (b < 16 ? '0' : '') + b.toString(16); }).join('');
    }
    return out;
  }
  function same(a, b) { return JSON.stringify(a) === JSON.stringify(b); }

  // ------------------------------------------------------------ where the files live
  /** Folders in the browser's private file area, which no other site or program sees. */
  function privateDisk(top) {
    async function dir(path, make) {
      let d = top;
      for (const part of path) { d = await d.getDirectoryHandle(part, {create: make}); }
      return d;
    }
    async function read(d, prefix, out) {
      for await (const entry of d.values()) {
        if (entry.kind === 'directory') { await read(entry, prefix + entry.name + '/', out); }
        else { out[prefix + entry.name] = new Uint8Array(await (await entry.getFile()).arrayBuffer()); }
      }
      return out;
    }
    return {
      kind: 'files',
      write: async function (folder, files) {
        for (const name of Object.keys(files)) {
          const path = [folder].concat(name.split('/')), last = path.pop();
          const w = await (await (await dir(path, true)).getFileHandle(last, {create: true})).createWritable();
          await w.write(files[name]);
          await w.close();
        }
      },
      read: async function (folder) { return read(await dir([folder], false), '', {}); },
      remove: async function (folder) {
        try { await top.removeEntry(folder, {recursive: true}); } catch (e) { if (e.name !== 'NotFoundError') { throw e; } }
      },
      has: async function (folder) { try { await dir([folder], false); return true; } catch (e) { return false; } }
    };
  }
  /** The same four actions in memory, for browsers without a private file area. */
  function memoryDisk() {
    const folders = {};
    return {
      kind: 'memory',
      write: async function (folder, files) {
        folders[folder] = folders[folder] || {};
        Object.keys(files).forEach(function (n) { folders[folder][n] = files[n].slice(); });
      },
      read: async function (folder) { if (!folders[folder]) { throw new Error('no folder'); } return Object.assign({}, folders[folder]); },
      remove: async function (folder) { delete folders[folder]; },
      has: async function (folder) { return !!folders[folder]; }
    };
  }
  async function openDisk() {
    try {
      const top = await navigator.storage.getDirectory();
      const id = 'ariadne-' + Array.from(crypto.getRandomValues(new Uint8Array(6)), function (b) { return b.toString(16); }).join('');
      // each open page holds a lock on its own folder; what a closed page left behind goes
      await new Promise(function (ready) { navigator.locks.request(id, function () { ready(); return new Promise(function () {}); }); });
      const held = (await navigator.locks.query()).held.map(function (l) { return l.name; });
      for await (const old of top.keys()) {
        if (old.indexOf('ariadne-') === 0 && held.indexOf(old) < 0) { await top.removeEntry(old, {recursive: true}); }
      }
      const disk = privateDisk(await top.getDirectoryHandle(id, {create: true}));
      await disk.write('try', {'a/b.txt': enc.encode('ok')});
      await disk.remove('try');
      return disk;
    } catch (e) { return memoryDisk(); }
  }

  /** Packs the folder that is there, over any backup from before, and tests what was written in a second folder. */
  async function back_up(disk, harm) {
    await disk.remove('trial');
    await disk.remove('backup');
    const original = await disk.read('folder'), want = await marks(original), before = size(original);
    const zip = await pack(original);
    if (harm) {                 // really broken: 64 bytes in the middle are turned over
      for (let i = 0, mid = zip.length >> 1; i < 64; i++) { zip[mid + i] ^= 255; }
    }
    await disk.write('backup', {'Old laptop.zip': zip});
    const facts = {files: Object.keys(want).length, before: before, backup: zip.length, freed: before - zip.length};
    let good = false;
    try {
      await disk.write('trial', await unpack((await disk.read('backup'))['Old laptop.zip']));
      good = same(await marks(await disk.read('trial')), want);
    } catch (e) { good = false; }
    await disk.remove('trial');
    return {facts: facts, want: want, good: good};
  }
  /** A new backup in place of the broken one, tested the same way. Nothing is removed. */
  async function repair(disk) {
    const done = await back_up(disk, false);
    return Object.assign(done.facts, {ok: done.good, kept: await disk.has('folder')});
  }
  /** Back up, test, and only then remove. told(step, facts) follows along. */
  async function round(disk, words, harm, told) {
    await disk.remove('folder');
    await disk.write('folder', sample(words));
    const done = await back_up(disk, harm), facts = done.facts, want = done.want;
    if (!done.good) {
      facts.kept = await disk.has('folder');
      facts.note = dec.decode((await disk.read('folder'))[NOTE]).trim();
      return Object.assign(facts, {ok: false});
    }
    await disk.remove('folder');
    facts.gone = !(await disk.has('folder'));
    if (told) { await told('gone', facts); }
    await disk.write('folder', await unpack((await disk.read('backup'))['Old laptop.zip']));
    const back = await disk.read('folder');
    facts.note = dec.decode(back[NOTE]).trim();
    return Object.assign(facts, {ok: same(await marks(back), want)});
  }

  const api = {sample: sample, size: size, pack: pack, unpack: unpack, marks: marks, same: same,
             memoryDisk: memoryDisk, openDisk: openDisk, round: round, repair: repair};
  if (typeof module !== 'undefined' && module.exports) { module.exports = api; } else { root.AriadneCore = api; }
})(this);
