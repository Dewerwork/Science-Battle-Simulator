// Synthesizes the stinger sound (rising sweep, missile whistle, explosion, lock-in chord) to out/audio.wav.
const fs = require('fs');
const path = require('path');

const SR = 48000, DUR = 5.0, N = Math.round(SR * DUR);
const T_CLASH = 2.5, T_LOCK = 3.05;
const L = new Float64Array(N), R = new Float64Array(N);

let seed = 99;
const rnd = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; };
const noise = () => rnd() * 2 - 1;
const TAU = Math.PI * 2;

// state variable band-pass for the sweep
function svf() { let lo = 0, bp = 0; return (x, fc, q) => { const f = 2 * Math.sin(Math.PI * Math.min(fc, SR / 6) / SR); lo += f * bp; const hi = x - lo - q * bp; bp += f * hi; return bp; }; }
const bpL = svf(), bpR = svf();
let lpL = 0, lpR = 0, sweepPhase = 0, subPhase = 0, whPhase = 0, rumL = 0, rumR = 0;

for (let i = 0; i < N; i++) {
  const t = i / SR;
  let l = 0, r = 0;

  // rising sweep into the clash
  if (t < T_CLASH + 0.02) {
    const u = Math.min(1, t / T_CLASH);
    const fc = 250 * Math.pow(28, u);
    const a = Math.pow(u, 2.4) * 0.55;
    l += bpL(noise(), fc, 0.35) * a; r += bpR(noise(), fc, 0.35) * a;
    sweepPhase += TAU * (70 * Math.pow(13, u)) / SR;
    const s = Math.sin(sweepPhase) * Math.pow(u, 3) * 0.22;
    l += s; r += s;
    // power-on hum
    const hum = Math.sin(TAU * 55 * t) * 0.12 * Math.min(1, t / 0.1) * (1 - u * 0.5);
    l += hum; r += hum;
  }

  // incoming missile: falling whistle that gets louder
  if (t >= 1.75 && t < T_CLASH) {
    const u = (t - 1.75) / (T_CLASH - 1.75);
    whPhase += TAU * (2600 * Math.pow(0.24, u) * (1 + 0.012 * Math.sin(TAU * 9 * t))) / SR;
    const a = (0.04 + 0.2 * u * u) * Math.min(1, u / 0.05);
    l += Math.sin(whPhase) * a * (0.4 + 0.6 * u) + noise() * a * 0.25;
    r += Math.sin(whPhase) * a * (1.0 - 0.4 * u) + noise() * a * 0.25;
  }

  // impact
  const tc = t - T_CLASH;
  if (tc >= 0) {
    subPhase += TAU * (38 + 80 * Math.exp(-tc * 14)) / SR;
    const sub = Math.sin(subPhase) * 1.0 * Math.exp(-tc * 2.3);
    const nl = noise(), nr = noise();
    lpL += 0.18 * (nl - lpL); lpR += 0.18 * (nr - lpR);
    rumL += 0.02 * (nl - rumL); rumR += 0.02 * (nr - rumR);
    l += sub + nl * 0.55 * Math.exp(-tc * 18) + lpL * 0.8 * Math.exp(-tc * 4.5) + rumL * 3.0 * Math.exp(-tc * 1.8);
    r += sub + nr * 0.55 * Math.exp(-tc * 18) + lpR * 0.8 * Math.exp(-tc * 4.5) + rumR * 3.0 * Math.exp(-tc * 1.8);
  }

  // lock-in chord when the name resolves
  const tl = t - T_LOCK;
  if (tl >= 0) {
    const env = Math.min(1, tl / 0.02) * Math.exp(-tl * 2.4);
    for (const [f, a] of [[146.83, 0.14], [293.66, 0.13], [440, 0.1], [587.33, 0.09], [880, 0.05], [1760, 0.025]]) {
      l += Math.sin(TAU * f * 0.998 * tl) * a * env;
      r += Math.sin(TAU * f * 1.002 * tl) * a * env;
    }
  }
  L[i] = l; R[i] = r;
}

// short events: data blips while units materialise, zaps for the tracers
function blip(t0, f0, f1, dur, amp, pan) {
  const s = Math.round(t0 * SR), n = Math.round(dur * SR); let ph = 0;
  for (let i = 0; i < n && s + i < N; i++) {
    const u = i / n; ph += TAU * (f0 + (f1 - f0) * u) / SR;
    const v = Math.sin(ph) * amp * Math.sin(Math.PI * u);
    L[s + i] += v * (1 - pan); R[s + i] += v * pan;
  }
}
for (let k = 0; k < 12; k++) blip(0.18 + k * 0.045 + rnd() * 0.02, 1800 + rnd() * 1800, 1800 + rnd() * 1800, 0.022, 0.07, rnd());
for (let k = 0; k < 24; k++) blip(0.65 + rnd() * 1.75, 2800 + rnd() * 800, 500, 0.07, 0.06, rnd());
blip(T_LOCK - 0.03, 900, 3200, 0.05, 0.08, 0.5);

// master: soft clip, fades, 16 bit stereo wav
const buf = Buffer.alloc(44 + N * 4);
buf.write('RIFF', 0); buf.writeUInt32LE(36 + N * 4, 4); buf.write('WAVEfmt ', 8);
buf.writeUInt32LE(16, 16); buf.writeUInt16LE(1, 20); buf.writeUInt16LE(2, 22);
buf.writeUInt32LE(SR, 24); buf.writeUInt32LE(SR * 4, 28); buf.writeUInt16LE(4, 32); buf.writeUInt16LE(16, 34);
buf.write('data', 36); buf.writeUInt32LE(N * 4, 40);
for (let i = 0; i < N; i++) {
  const t = i / SR;
  const fade = Math.min(1, t / 0.005) * Math.min(1, (DUR - t) / 0.6);
  buf.writeInt16LE(Math.round(Math.tanh(L[i] * 1.1) * fade * 0.89 * 32767), 44 + i * 4);
  buf.writeInt16LE(Math.round(Math.tanh(R[i] * 1.1) * fade * 0.89 * 32767), 46 + i * 4);
}
fs.mkdirSync(path.join(__dirname, 'out'), { recursive: true });
fs.writeFileSync(path.join(__dirname, 'out', 'audio.wav'), buf);
console.log('wrote out/audio.wav');
