// node frontend/dist/timecode.test.mjs   (also works under `node --test`)
import assert from 'node:assert/strict';
import {
  formatTimecode,
  parseTimecode,
  clampMs,
  crossClampMs,
  percentToSeconds,
  secondsToPercent,
  presetEnd,
} from './timecode.js';

let passed = 0;
const check = (name, fn) => {
  try {
    fn();
    passed++;
    console.log(`ok   ${name}`);
  } catch (err) {
    console.error(`FAIL ${name}\n     ${err.message}`);
    process.exitCode = 1;
  }
};

// ---- formatTimecode --------------------------------------------------------
check('format: zero', () => assert.equal(formatTimecode(0), '00:00:00.000'));
check('format: rounds to ms', () => assert.equal(formatTimecode(1.2345), '00:00:01.235'));
check('format: sub-second', () => assert.equal(formatTimecode(0.5), '00:00:00.500'));
check('format: minutes', () => assert.equal(formatTimecode(61.25), '00:01:01.250'));
check('format: hours', () => assert.equal(formatTimecode(3661.001), '01:01:01.001'));
check('format: long duration', () => assert.equal(formatTimecode(86399.999), '23:59:59.999'));
check('format: whole seconds padded', () => assert.equal(formatTimecode(90), '00:01:30.000'));
check('format: rejects NaN', () => assert.equal(formatTimecode(NaN), '00:00:00.000'));
check('format: rejects negative', () => assert.equal(formatTimecode(-4), '00:00:00.000'));
check('format: no decimals flag', () => assert.equal(formatTimecode(65.9, 0), '00:01:05'));

// ---- parseTimecode ---------------------------------------------------------
check('parse: hh:mm:ss.mmm', () => assert.equal(parseTimecode('00:00:01.250'), 1.25));
check('parse: hours', () => assert.equal(parseTimecode('01:01:01.001'), 3661.001));
check('parse: mm:ss', () => assert.equal(parseTimecode('01:30'), 90));
check('parse: bare seconds', () => assert.equal(parseTimecode('42'), 42));
check('parse: bare fraction', () => assert.equal(parseTimecode('0.25'), 0.25));
check('parse: leading dot fraction', () => assert.equal(parseTimecode('.5'), 0.5));
check('parse: tolerates whitespace', () => assert.equal(parseTimecode('  00:00:02.000  '), 2));
check('parse: empty part treated as zero', () => assert.equal(parseTimecode('::5'), 5));
check('parse: rounds to ms', () => assert.equal(parseTimecode('00:00:01.23456'), 1.235));
check('parse: rejects four parts', () => assert.throws(() => parseTimecode('1:2:3:4')));
check('parse: rejects empty', () => assert.throws(() => parseTimecode('')));
check('parse: rejects non-numeric', () => assert.throws(() => parseTimecode('abc')));
check('parse: rejects lone dot', () => assert.throws(() => parseTimecode('.')));
check('parse: rejects trailing colon text', () => assert.throws(() => parseTimecode('1:2:x')));

// ---- round-trip ------------------------------------------------------------
check('roundtrip: format then parse is identity', () => {
  for (const s of [0, 0.001, 0.5, 1.234, 59.999, 60, 3599.5, 3661.001, 86399.999]) {
    assert.equal(parseTimecode(formatTimecode(s)), s, `failed at ${s}`);
  }
});
check('roundtrip: parse then format is identity', () => {
  for (const t of ['00:00:00.000', '00:00:00.001', '00:01:30.500', '01:01:01.001', '23:59:59.999']) {
    assert.equal(formatTimecode(parseTimecode(t)), t, `failed at ${t}`);
  }
});

// ---- clampMs ---------------------------------------------------------------
check('clamp: within range', () => assert.equal(clampMs(500, 1000), 500));
check('clamp: above duration', () => assert.equal(clampMs(5000, 1000), 1000));
check('clamp: negative', () => assert.equal(clampMs(-50, 1000), 0));
check('clamp: zero duration', () => assert.equal(clampMs(500, 0), 0));
check('clamp: undefined input', () => assert.equal(clampMs(undefined, 1000), 0));
check('clamp: rounds fractional ms', () => assert.equal(clampMs(499.6, 1000), 500));

// ---- crossClampMs ----------------------------------------------------------
// `which` = the marker being moved. Moving one never silently discards the
// other's position unless they would cross or an end of the clip is reached.
check('cross: dragging in forward, no contact keeps out', () => {
  assert.deepEqual(crossClampMs('in', 2000, 5000, 10000), { moved: 2000, other: 5000, duration: 10000 });
});
check('cross: dragging in onto out pushes out to in+1', () => {
  assert.deepEqual(crossClampMs('in', 5000, 5000, 10000), { moved: 5000, other: 5001, duration: 10000 });
});
check('cross: dragging in past out pushes out to in+1', () => {
  assert.deepEqual(crossClampMs('in', 6000, 5000, 10000), { moved: 6000, other: 6001, duration: 10000 });
});
check('cross: dragging in to the very end reverses the pair', () => {
  assert.deepEqual(crossClampMs('in', 10000, 5000, 10000), { moved: 10000, other: 10000, duration: 10000 });
});
check('cross: dragging out backward, no contact keeps in', () => {
  assert.deepEqual(crossClampMs('out', 8000, 5000, 10000), { moved: 8000, other: 5000, duration: 10000 });
});
check('cross: dragging out onto in pushes in to out-1', () => {
  assert.deepEqual(crossClampMs('out', 5000, 5000, 10000), { moved: 5000, other: 4999, duration: 10000 });
});
check('cross: dragging out past in pushes in to out-1', () => {
  assert.deepEqual(crossClampMs('out', 4000, 5000, 10000), { moved: 4000, other: 3999, duration: 10000 });
});
check('cross: dragging out to zero collapses at start', () => {
  assert.deepEqual(crossClampMs('out', 0, 5000, 10000), { moved: 0, other: 0, duration: 10000 });
});
check('cross: dragged marker clamps to duration', () => {
  assert.deepEqual(crossClampMs('out', 20000, 5000, 10000), { moved: 10000, other: 5000, duration: 10000 });
});
check('cross: dragged marker clamps below zero', () => {
  assert.deepEqual(crossClampMs('in', -500, 5000, 10000), { moved: 0, other: 5000, duration: 10000 });
});
check('cross: both markers already past duration pin to end', () => {
  assert.deepEqual(crossClampMs('in', 20000, 20000, 10000), { moved: 10000, other: 10000, duration: 10000 });
});
check('cross: zero duration collapses safely', () => {
  assert.deepEqual(crossClampMs('in', 500, 0, 0), { moved: 0, other: 0, duration: 0 });
});
check('cross: invariant in never equals out mid-range', () => {
  for (let duration = 10; duration <= 200; duration += 7) {
    for (const which of ['in', 'out']) {
      for (let a = 0; a <= duration; a += 3) {
        for (let b = 0; b <= duration; b += 3) {
          const r = crossClampMs(which, a, b, duration);
          if (r.moved === r.other && r.duration > 0) {
            const atEdge =
              (r.moved === 0 && r.other === 0) || (r.moved === r.duration && r.other === r.duration);
            assert.ok(atEdge, `collapsed mid-range: which=${which} in=${a} out=${b} dur=${duration}`);
          }
          assert.ok(r.moved >= 0 && r.moved <= duration, 'moved out of range');
          assert.ok(r.other >= 0 && r.other <= duration, 'other out of range');
        }
      }
    }
  }
});

// ---- percent <-> seconds ---------------------------------------------------
check('percent: mid', () => assert.equal(percentToSeconds(50, 100), 50));
check('percent: clamps over 100', () => assert.equal(percentToSeconds(150, 100), 100));
check('percent: clamps under 0', () => assert.equal(percentToSeconds(-10, 100), 0));
check('percent: zero duration', () => assert.equal(percentToSeconds(50, 0), 0));
check('percent: roundtrip', () => {
  for (const d of [1, 10, 123.456, 3600]) {
    for (const p of [0, 12.5, 50, 99.9, 100]) {
      const back = secondsToPercent(percentToSeconds(p, d), d);
      assert.ok(Math.abs(back - p) < 0.01, `drift ${p} at ${d} gave ${back}`);
    }
  }
});

// ---- presets ---------------------------------------------------------------
check('preset: 10s from zero', () => assert.equal(presetEnd(0, 10, 60), 10));
check('preset: clamped to duration', () => assert.equal(presetEnd(55, 10, 60), 60));
check('preset: 60s preset on 30s clip', () => assert.equal(presetEnd(0, 60, 30), 30));
check('preset: start past duration', () => assert.equal(presetEnd(70, 10, 60), 60));
check('preset: zero duration', () => assert.equal(presetEnd(0, 10, 0), 0));
check('preset: 20s from 5s start', () => assert.equal(presetEnd(5, 20, 60), 25));

console.log(`\n${passed} passed${process.exitCode ? ', some FAILED' : ', 0 failed'}`);
