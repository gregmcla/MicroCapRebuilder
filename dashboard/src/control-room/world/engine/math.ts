// Small vector and matrix helpers for the world scene.
export type Vec3 = [number, number, number];

export const clamp = (x: number, a = 0, b = 1) => (x < a ? a : x > b ? b : x);
export const lerp = (a: number, b: number, u: number) => a + (b - a) * u;
export const sstep = (a: number, b: number, x: number) => {
  const u = clamp((x - a) / (b - a));
  return u * u * (3 - 2 * u);
};
export const ease = (v: number) => {
  const u = clamp(v);
  return u * u * u * (u * (u * 6 - 15) + 10);
};
export const easeOut = (v: number) => 1 - Math.pow(1 - clamp(v), 3);
export const damp = (c: number, g: number, k: number, dt: number) => lerp(c, g, 1 - Math.exp(-k * dt));
export const dampV = (c: Vec3, g: Vec3, k: number, dt: number) => {
  const u = 1 - Math.exp(-k * dt);
  c[0] += (g[0] - c[0]) * u;
  c[1] += (g[1] - c[1]) * u;
  c[2] += (g[2] - c[2]) * u;
  return c;
};
export const V = {
  add: (a: Vec3, b: Vec3): Vec3 => [a[0] + b[0], a[1] + b[1], a[2] + b[2]],
  sub: (a: Vec3, b: Vec3): Vec3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]],
  s: (a: Vec3, k: number): Vec3 => [a[0] * k, a[1] * k, a[2] * k],
  dot: (a: Vec3, b: Vec3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2],
  cross: (a: Vec3, b: Vec3): Vec3 => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]],
  len: (a: Vec3) => Math.hypot(a[0], a[1], a[2]),
  norm: (a: Vec3): Vec3 => {
    const l = Math.hypot(a[0], a[1], a[2]) || 1;
    return [a[0] / l, a[1] / l, a[2] / l];
  },
  mix: (a: Vec3, b: Vec3, u: number): Vec3 => [lerp(a[0], b[0], u), lerp(a[1], b[1], u), lerp(a[2], b[2], u)],
};
export const hash = (i: number) => {
  const s = Math.sin(i * 91.7 + 17.3) * 43758.5453;
  return s - Math.floor(s);
};
export const fib = (i: number, n: number): Vec3 => {
  const z = 1 - (2 * i + 1) / n;
  const s = Math.sqrt(Math.max(0, 1 - z * z));
  const ph = i * 2.399963;
  return [Math.cos(ph) * s, z, Math.sin(ph) * s];
};
export function persp(f: number, a: number, n: number, fa: number, sx: number, sy = 0) {
  const t = 1 / Math.tan(f / 2);
  return new Float32Array([t / a, 0, 0, 0, 0, t, 0, 0, -sx, -sy, (fa + n) / (n - fa), -1, 0, 0, (2 * fa * n) / (n - fa), 0]);
}
export function lookM(e: Vec3, c: Vec3, u: Vec3 = [0, 1, 0]) {
  const z = V.norm(V.sub(e, c));
  const x = V.norm(V.cross(u, z));
  const y = V.cross(z, x);
  return new Float32Array([x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -V.dot(x, e), -V.dot(y, e), -V.dot(z, e), 1]);
}
export function mulM(a: Float32Array, b: Float32Array) {
  const o = new Float32Array(16);
  for (let c = 0; c < 4; c++)
    for (let r = 0; r < 4; r++)
      o[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
  return o;
}
export const hexToLinear = (h: string): Vec3 => [1, 3, 5].map((i) => Math.pow(parseInt(h.slice(i, i + 2), 16) / 255, 2.2)) as Vec3;
