// Pure helpers for the video-cutter UI. No DOM, no Wails — importable by node --test.

const msToHMS = (ms) => {
  const h = Math.floor(ms / 3.6e6);
  const m = Math.floor((ms % 3.6e6) / 6e4);
  const s = Math.floor((ms % 6e4) / 1000);
  return [h, m, s].map((v) => String(v).padStart(2, '0')).join(':');
};

export function formatTimecode(seconds, decimals = 3) {
  const secs = Number(seconds);
  if (!Number.isFinite(secs) || secs < 0) return '00:00:00.000';
  const totalMs = Math.round(secs * 1000);
  const frac = String(totalMs % 1000).padStart(3, '0');
  return `${msToHMS(totalMs)}${decimals > 0 ? '.' + frac : ''}`;
}

const round3 = (n) => Math.round(n * 1000) / 1000;

export function parseTimecode(input) {
  const raw = String(input ?? '').trim();
  if (!raw) throw new Error('empty timestamp');
  const parts = raw.split(':');
  if (parts.length > 3) throw new Error(`bad timestamp: ${raw}`);
  const nums = [];
  for (const p of parts) {
    if (!/^\d*\.?\d*$/.test(p) || p === '.') throw new Error(`bad timestamp: ${raw}`);
    const n = p === '' ? 0 : Number(p);
    if (!Number.isFinite(n)) throw new Error(`bad timestamp: ${raw}`);
    nums.push(n);
  }
  while (nums.length < 3) nums.unshift(0);
  const [h, m, s] = nums;
  const total = h * 3600 + m * 60 + s;
  if (!Number.isFinite(total) || total < 0) throw new Error(`bad timestamp: ${raw}`);
  return round3(total);
}

// ---- marker clamping -------------------------------------------------------

export function clampMs(valueMs, durationMs) {
  const dur = Math.max(0, Math.round(Number(durationMs) || 0));
  const v = Math.round(Number(valueMs) || 0);
  return Math.min(dur, Math.max(0, v));
}

// `which` is 'in' or 'out' — the marker the user is moving. The other marker is
// pushed just enough to keep in < out, and never past either end of the clip.
export function crossClampMs(which, movedMs, otherMs, durationMs, gapMs = 1) {
  const dur = Math.max(0, Math.round(Number(durationMs) || 0));
  const moved = clampMs(movedMs, dur);
  const other = clampMs(otherMs, dur);
  const gap = Math.max(1, Math.round(Number(gapMs) || 1));
  let nextOther = other;
  if (which === 'in') {
    if (moved >= other) nextOther = Math.min(dur, moved + gap);
  } else {
    if (moved <= other) nextOther = Math.max(0, moved - gap);
  }
  return { moved, other: clampMs(nextOther, dur), duration: dur };
}

// Percent -> seconds is what the timeline drag handler needs.
export function percentToSeconds(percent, duration) {
  const p = Number(percent);
  const d = Number(duration);
  if (!Number.isFinite(p) || !Number.isFinite(d) || d <= 0) return 0;
  return round3(Math.min(1, Math.max(0, p / 100)) * d);
}

export function secondsToPercent(seconds, duration) {
  const s = Number(seconds);
  const d = Number(duration);
  if (!Number.isFinite(s) || !Number.isFinite(d) || d <= 0) return 0;
  return Math.min(100, Math.max(0, (s / d) * 100));
}

export function presetEnd(startSeconds, presetSeconds, durationSeconds) {
  const d = Number(durationSeconds) || 0;
  const end = (Number(startSeconds) || 0) + (Number(presetSeconds) || 0);
  return Math.min(d, Math.max(0, round3(end)));
}
