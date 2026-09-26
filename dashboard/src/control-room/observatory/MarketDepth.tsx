import { useEffect, useRef } from "react";
import type { FieldPhase } from "./fieldModel";
import { fieldLayout } from "./fieldLayout";

interface Props {
  width: number;
  height: number;
  universe: number | null;
  tickers: string[];
  phase: FieldPhase;
  motion: boolean;
  pulse: number;
  focusKey: string;
  attentionPulse: number;
}

const TAU = Math.PI * 2;
const noise = (n: number) => {
  const v = Math.sin(n * 127.1 + 311.7) * 43758.5453;
  return v - Math.floor(v);
};

/** Decorative depth describes the scale of the known universe. Anonymous marks
 * are aggregate texture, not invented securities or a simulated scanning feed. */
export default function MarketDepth({
  width: w,
  height: h,
  universe,
  tickers,
  phase,
  motion,
  pulse,
  focusKey,
  attentionPulse,
}: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const pointer = useRef({ x: 0, y: 0 });
  const motionTime = useRef(0);
  const pose = useRef({
    tilt: 0.48, aperture: 1.16, spread: 0.19, thickness: 0.11, wave: 0.01,
  });
  const kick = useRef<(() => void) | null>(null);
  const receipt = useRef({
    at: 0,
    pulse: 0,
    focusAt: 0,
    targets: [] as number[][],
  });
  useEffect(() => {
    receipt.current = { ...receipt.current, at: performance.now(), pulse };
    kick.current?.();
  }, [pulse]);
  useEffect(() => {
    receipt.current = {
      ...receipt.current,
      focusAt: performance.now(),
      targets: focusKey
        ? focusKey.split(";").map((pair) => pair.split(",").map(Number))
        : [],
    };
    kick.current?.();
  }, [focusKey, attentionPulse]);
  useEffect(() => {
    const el = canvas.current;
    const host = el?.parentElement;
    if (!el || !host) return;
    const ctx = el.getContext("2d");
    if (!ctx) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    el.width = w * dpr;
    el.height = h * dpr;
    ctx.scale(dpr, dpr);
    const style = getComputedStyle(host);
    const signal = style.getPropertyValue("--signal").trim();
    const blue = style.getPropertyValue("--blue").trim();
    const light = style.getPropertyValue("--signal-strong").trim();
    const pearl = style.getPropertyValue("--ink").trim();
    const ink = style.getPropertyValue("--ink-3").trim();
    const bg = style.getPropertyValue("--bg").trim();
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
    let frame = 0,
      last = -100,
      visible = !document.hidden;
    let viewX = 0,
      viewY = 0;
    const { cx, cy, radius, compact: narrow } = fieldLayout(w, h);
    const target = {
      book: { tilt: 0.48, aperture: 1.16, thickness: 0.11, wave: 0.01 },
      discovery: { tilt: -0.92, aperture: 1.48, thickness: 0.19, wave: 0.1 },
      pm: { tilt: -0.32, aperture: 1.3, thickness: 0.25, wave: 0.055 },
      validation: { tilt: 0.12, aperture: 1.22, thickness: 0.17, wave: -0.04 },
      review: { tilt: -0.44, aperture: 1.16, thickness: 0.13, wave: 0.02 },
    }[phase];
    const stars = Array.from(
      { length: Math.min(3200, Math.max(0, universe ?? 0)) },
      (_, i) => {
        const a = noise(i + 2) * TAU;
        const r = Math.sqrt(noise(i + 200));
        return { a, r, z: noise(i + 500), size: 0.45 + noise(i + 1000) * 1.2 };
      },
    );
    const path = (
      points: [number, number][],
      color: string,
      opacity: number,
      lineWidth: number,
    ) => {
      ctx.beginPath();
      points.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
      ctx.strokeStyle = color;
      ctx.globalAlpha = opacity;
      ctx.lineWidth = lineWidth;
      ctx.stroke();
    };
    const draw = (stamp: number) => {
      const animate = motion && !reduced.matches;
      if (visible && stamp - last > 31) {
        if (animate && last > 0) motionTime.current += Math.min(64, stamp - last) / 1000;
        const t = motionTime.current;
        last = stamp;
        viewX += ((animate ? pointer.current.x : 0) - viewX) * 0.035;
        viewY += ((animate ? pointer.current.y : 0) - viewY) * 0.035;
        ctx.clearRect(0, 0, w, h);
        ctx.globalAlpha = 1;
        // The wide, offset halo holds the composition together without adding a
        // second palette. All light is derived from Control Room's violet.
        const halo = ctx.createRadialGradient(
          cx,
          cy,
          radius * 0.25,
          cx,
          cy,
          radius * 3.1,
        );
        halo.addColorStop(0, signal);
        halo.addColorStop(1, bg);
        ctx.fillStyle = halo;
        ctx.globalAlpha = 0.1;
        ctx.fillRect(0, 0, w, h);
        // Spatial latitude lines: a receding curved market plane.
        for (let j = 0; j < 14; j++) {
          const pts: [number, number][] = [];
          for (let k = 0; k <= 70; k++) {
            const x = (k / 70) * w;
            const distance = (x - cx) / w;
            pts.push([
              x,
              cy + 90 + j * 15 + Math.sin(distance * 5 + 0.3) * (25 + j * 4),
            ]);
          }
          path(pts, ink, 0.045 + j * 0.002, 0.65);
        }
        // Dense source cloud: count comes from this run or the labeled latest scan.
        const spread = phase === "book" ? 0.19 : phase === "discovery" ? 0.24 : 0.16;
        pose.current.spread += (spread - pose.current.spread) * (animate ? 0.04 : 1);
        stars.forEach((s, i) => {
          const a = s.a + t * 0.007 * (s.z > 0.5 ? 1 : -1);
          const x = w * 0.19 + Math.cos(a) * s.r * w * pose.current.spread + viewX * s.z * 10;
          const y = cy + Math.sin(a) * s.r * h * 0.34 + viewY * s.z * 9;
          const taper = Math.max(0.1, 1 - Math.abs(x - w * 0.18) / (w * 0.28));
          ctx.globalAlpha = (0.15 + s.z * 0.52) * taper;
          ctx.fillStyle = i % 6 === 0 ? light : blue;
          ctx.fillRect(x, y, s.size, s.size);
        });
        // Real watchlist names remain visible in depth. A separate DOM board
        // provides every name with accessible selection and search.
        if (!narrow) {
          ctx.font = `8px ${style.getPropertyValue("--mono")}`;
          tickers.slice(24, 140).forEach((ticker, i) => {
            const x = 18 + noise(i + 4000) * w * 0.33;
            const y = 64 + noise(i + 5100) * (h - 145);
            ctx.globalAlpha = 0.13 + noise(i + 11) * 0.16;
            ctx.fillStyle = ink;
            ctx.fillText(ticker, x, y);
          });
        }
        // Each factual chapter gives the instrument a distinct silhouette:
        // context is quiet, discovery opens, attention gathers, gates resolve.
        pose.current.thickness += (target.thickness - pose.current.thickness) * (animate ? 0.045 : 1);
        pose.current.wave += (target.wave - pose.current.wave) * (animate ? 0.045 : 1);
        // Perspective toroidal field. The rings rotate as a spatial view only;
        // counters and decisions advance solely on actual backend events.
        const spin = t * 0.075;
        pose.current.tilt +=
          (target.tilt - pose.current.tilt) * (animate ? 0.055 : 1);
        pose.current.aperture +=
          (target.aperture - pose.current.aperture) *
          (animate ? 0.055 : 1);
        const tilt = pose.current.tilt + viewY * 0.07;
        const yaw = -0.3 + viewX * 0.05;
        const ringPoint = (
          a: number,
          tube: number,
        ): [number, number, number] => {
          const localPull = receipt.current.targets.reduce(
            (sum, [tx, ty]) =>
              sum +
              Math.pow(Math.max(0, Math.cos(a - Math.atan2(ty, tx))), 14) *
                0.16,
            0,
          );
          const r =
            radius *
            (pose.current.aperture + localPull +
              pose.current.thickness * Math.cos(tube) +
              pose.current.wave * Math.cos(a * 6 + t * 0.18));
          const x = Math.cos(a) * r;
          const y = Math.sin(a) * r;
          const z = Math.sin(tube) * radius * (pose.current.thickness + 0.04);
          const yy = y * Math.cos(tilt) - z * Math.sin(tilt);
          const zz = y * Math.sin(tilt) + z * Math.cos(tilt);
          return [
            cx + x * Math.cos(yaw) + zz * Math.sin(yaw),
            cy + yy * 0.69,
            zz,
          ];
        };
        for (let j = 0; j < 22; j++) {
          const tube = (j / 22) * TAU;
          const pts: [number, number][] = [];
          for (let i = 0; i <= 100; i++) {
            const [x, y] = ringPoint((i / 100) * TAU + spin, tube);
            pts.push([x, y]);
          }
          path(pts, j < 8 ? blue : signal, 0.12 + 0.38 * (j / 22), 0.65);
        }
        for (let j = 0; j < 72; j++) {
          const pts: [number, number][] = [];
          for (let i = 0; i <= 18; i++) {
            const [x, y] = ringPoint((j / 72) * TAU + spin, (i / 18) * TAU);
            pts.push([x, y]);
          }
          path(pts, light, j % 6 === 0 ? 0.58 : 0.19, 0.65);
        }
        const sweep = (stamp - receipt.current.at) / 1600;
        if (
          receipt.current.pulse &&
          sweep >= 0 &&
          sweep < 1 &&
          animate
        ) {
          const pts: [number, number][] = [];
          for (let i = 0; i <= 30; i++) {
            const [x, y] = ringPoint(sweep * TAU - i * 0.009, 1.2);
            pts.push([x, y]);
          }
          ctx.shadowColor = signal;
          ctx.shadowBlur = 14;
          path(pts, light, Math.sin(sweep * Math.PI) * 0.9, 2);
          ctx.shadowBlur = 0;
        }
        // Fine graduations belong to the instrument, not to an invented score.
        // The bright arc is a chapter accent; it never claims percent complete.
        for (let tick = 0; tick < 96; tick++) {
          const a = tick / 96 * TAU;
          const major = tick % 8 === 0;
          const r1 = radius * 1.76;
          const r2 = r1 + (major ? 5 : 2);
          const squash = 0.82;
          path([
            [cx + Math.cos(a) * r1, cy + Math.sin(a) * r1 * squash],
            [cx + Math.cos(a) * r2, cy + Math.sin(a) * r2 * squash],
          ], major ? light : ink, major ? 0.32 : 0.14, 0.65);
        }
        // Long asymmetric orbital ellipses give the core a silhouette.
        for (let ring = 0; ring < 4; ring++) {
          const pts: [number, number][] = [];
          const angle = -0.35 + ring * 0.26;
          for (let i = 0; i <= 160; i++) {
            const a = (i / 160) * TAU;
            const x = Math.cos(a) * radius * (1.8 + ring * 0.16);
            const y = Math.sin(a) * radius * (0.36 + ring * 0.07);
            pts.push([
              cx + x * Math.cos(angle) - y * Math.sin(angle),
              cy + x * Math.sin(angle) + y * Math.cos(angle),
            ]);
          }
          path(
            pts,
            ring % 2 ? blue : signal,
            0.15 + ring * 0.055,
            ring === 3 ? 1 : 0.6,
          );
          const a = spin * (ring % 2 ? -1 : 1) + ring * 1.8;
          const x = Math.cos(a) * radius * (1.8 + ring * 0.16);
          const y = Math.sin(a) * radius * (0.36 + ring * 0.07);
          ctx.globalAlpha = 0.9;
          ctx.fillStyle = light;
          ctx.shadowColor = signal;
          ctx.shadowBlur = 12;
          ctx.beginPath();
          ctx.arc(
            cx + x * Math.cos(angle) - y * Math.sin(angle),
            cy + x * Math.sin(angle) + y * Math.cos(angle),
            2,
            0,
            TAU,
          );
          ctx.fill();
          ctx.shadowBlur = 0;
        }
        // A mention lights a localized attachment on the core. The surface
        // lobe and its wave point at the actual named object's coordinates.
        const focusAge = (stamp - receipt.current.focusAt) / 1000;
        receipt.current.targets.forEach(([tx, ty]) => {
          const angle = Math.atan2(ty, tx);
          const px = cx + Math.cos(angle) * radius * 0.92;
          const py = cy + Math.sin(angle) * radius * 0.72;
          const energy = ctx.createRadialGradient(
            px,
            py,
            0,
            px,
            py,
            radius * 0.72,
          );
          energy.addColorStop(0, light);
          energy.addColorStop(1, "transparent");
          ctx.globalAlpha = 0.26;
          ctx.fillStyle = energy;
          ctx.fillRect(px - radius, py - radius, radius * 2, radius * 2);
          for (let layer = 0; layer < 5; layer++) {
            ctx.beginPath();
            ctx.strokeStyle = layer === 0 ? light : signal;
            ctx.globalAlpha = 0.72 - layer * 0.11;
            ctx.lineWidth = layer === 0 ? 2.2 : 0.8;
            const swell =
              motion && !reduced.matches
                ? Math.sin(Math.min(focusAge, 4) * 2 - layer * 0.35) * 2
                : 0;
            ctx.ellipse(
              cx,
              cy,
              radius * (0.9 + layer * 0.075) + swell,
              radius * (0.71 + layer * 0.045),
              0,
              angle - 0.34,
              angle + 0.34,
            );
            ctx.shadowColor = signal;
            ctx.shadowBlur = layer === 0 ? 16 : 0;
            ctx.stroke();
          }
          ctx.shadowBlur = 0;
        });
        // A graduated orbital wake makes the spatial motion legible at small
        // sizes. This is decorative; it carries no progress or decision claim.
        for (let arm = 0; arm < 3; arm++) {
          const lead = t * 0.2 + arm * TAU / 3;
          for (let trail = 0; trail < 24; trail++) {
            const a = lead - trail * 0.025;
            const [x, y] = ringPoint(a, arm * 1.8);
            ctx.globalAlpha = (1 - trail / 24) * 0.75;
            ctx.fillStyle = arm === 1 ? blue : light;
            ctx.beginPath();
            ctx.arc(x, y, trail === 0 ? 2 : 0.85, 0, TAU);
            ctx.fill();
          }
        }
        // Each observed receipt sends one finite stream into the engine.
        // No stream is generated while the backend is quiet.
        const receiptAge = (stamp - receipt.current.at) / 2400;
        if (animate && receipt.current.pulse && receiptAge >= 0 && receiptAge < 1.3) {
          for (let i = 0; i < 30; i++) {
            const travel = receiptAge - noise(i + 90) * 0.3;
            if (travel < 0 || travel > 1) continue;
            const ease = travel * travel * (3 - 2 * travel);
            const originX = w * (0.08 + noise(i + 20) * 0.23);
            const originY = h * (0.22 + noise(i + 70) * 0.5);
            const x = originX + (cx - radius * 0.8 - originX) * ease;
            const y = originY + (cy - originY) * ease + Math.sin(travel * Math.PI) * 14;
            ctx.globalAlpha = Math.sin(travel * Math.PI) * 0.75;
            ctx.fillStyle = travel > 0.7 ? light : blue;
            ctx.shadowColor = blue;
            ctx.shadowBlur = 7;
            ctx.beginPath();
            ctx.arc(x, y, 1.2, 0, TAU);
            ctx.fill();
          }
          ctx.shadowBlur = 0;
        }
        // An opaque lens keeps the phase and desk identity legible.
        const lens = ctx.createRadialGradient(cx, cy, 0, cx, cy, radius * 0.9);
        lens.addColorStop(0, bg);
        lens.addColorStop(0.75, bg);
        lens.addColorStop(1, "transparent");
        ctx.globalAlpha = 1;
        ctx.fillStyle = lens;
        ctx.beginPath();
        ctx.arc(cx, cy, radius * 0.9, 0, TAU);
        ctx.fill();
        const rim = ctx.createLinearGradient(cx - radius, cy - radius, cx + radius, cy + radius);
        rim.addColorStop(0, blue);
        rim.addColorStop(0.3, "transparent");
        rim.addColorStop(0.58, signal);
        rim.addColorStop(0.8, pearl);
        rim.addColorStop(1, "transparent");
        ctx.strokeStyle = rim;
        ctx.globalAlpha = 0.9;
        ctx.lineWidth = 1.7;
        ctx.shadowColor = signal;
        ctx.shadowBlur = 15;
        ctx.beginPath();
        ctx.arc(cx, cy, radius * 0.82, 0, TAU);
        ctx.stroke();
        ctx.shadowBlur = 0;
        ctx.strokeStyle = light;
        ctx.globalAlpha = 0.12;
        ctx.lineWidth = 0.6;
        ctx.beginPath();
        ctx.arc(cx, cy, radius * 0.89, 0, TAU);
        ctx.stroke();
        // One finite ripple per evidence receipt; no fabricated heartbeat.
        const arrival = (stamp - receipt.current.at) / 1800;
        if (
          receipt.current.pulse &&
          arrival >= 0 &&
          arrival < 1 &&
          animate
        ) {
          ctx.globalAlpha = (1 - arrival) * 0.5;
          ctx.strokeStyle = light;
          ctx.beginPath();
          ctx.ellipse(
            cx,
            cy,
            radius * (1 + arrival * 1.8),
            radius * (0.7 + arrival),
            0,
            0,
            TAU,
          );
          ctx.stroke();
        }
        ctx.globalAlpha = 1;
      }
      if (visible && animate)
        frame = requestAnimationFrame(draw);
    };
    const move = (event: PointerEvent) => {
      const rect = host.getBoundingClientRect();
      pointer.current = {
        x: (event.clientX - rect.left) / w - 0.5,
        y: (event.clientY - rect.top) / h - 0.5,
      };
    };
    const visibility = () => {
      visible = !document.hidden;
      if (visible) restart();
      else cancelAnimationFrame(frame);
    };
    const restart = () => {
      last = -100;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(draw);
    };
    kick.current = restart;
    host.addEventListener("pointermove", move);
    document.addEventListener("visibilitychange", visibility);
    reduced.addEventListener("change", restart);
    frame = requestAnimationFrame(draw);
    return () => {
      kick.current = null;
      cancelAnimationFrame(frame);
      host.removeEventListener("pointermove", move);
      document.removeEventListener("visibilitychange", visibility);
      reduced.removeEventListener("change", restart);
    };
  }, [w, h, universe, tickers, phase, motion]);
  return (
    <canvas
      ref={canvas}
      className="df-depth-canvas"
      style={{ width: w, height: h }}
      aria-hidden="true"
    />
  );
}
