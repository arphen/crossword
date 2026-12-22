import React, { useEffect, useRef } from 'react';
import { burst, finaleShow, fullness, rocket, seeded } from './fireworks';
import { createInk } from './fireworkInk';

// The fireworks of a check: each solved word fires from its notch, the edge
// the word is entered through, in the notch's own colour (read from the
// word's chip, which wears the same lane hue), and its chip in the ladder
// answers with a smaller burst. A short rocket runs into the word and bursts
// over it; the hotter the combo, the bigger the burst, with crackle at the top
// tiers and a ring when the run reaches a new tier. A mistake throws red shards
// off the wrong squares instead. At the finish the last notch sends up a whole
// show in the colours of the number ramp. What flies is worked out in
// fireworks.js and drawn by fireworkInk.js; this keeps the clock. One canvas,
// drawn only while something is in the air.

/** The most in the air at once, on a machine that is keeping up. */
const MAX_SPARKS = 1000;
const MAX_SCALE = 1.5;
const reducedMotion = () =>
  typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches === true;
const pixelScale = () => Math.min(MAX_SCALE, window.devicePixelRatio || 1);

/** The number ramp's colour at `ramp` (0 to 1), as the confetti wears it, but
 *  deep enough to show on paper. */
function rampColor(element, ramp, light) {
  const style = getComputedStyle(element);
  const start = Number.parseFloat(style.getPropertyValue('--ramp-start-hue')) || 46;
  const end = Number.parseFloat(style.getPropertyValue('--ramp-end-hue')) || 332;
  return `oklch(${light ? '0.6 0.16' : '0.8 0.11'} ${Math.round(start + ramp * (end - start))})`;
}

export default function Volley({ bus }) {
  const canvas = useRef(/** @type {HTMLCanvasElement | null} */ (null));

  useEffect(() => {
    const element = canvas.current;
    if (!bus || !element) return undefined;
    /** @type {import('./fireworks').Spark[]} */
    let sparks = [];
    /** @type {import('./fireworks').Ring[]} */
    let rings = [];
    /** Shells of the finish still waiting to go up.
     * @type {Array<{ at: number, fire: () => void }>} */
    let waiting = [];
    let frame = 0;
    let last = 0;
    // Seconds of show played. It only moves while frames are drawn, so a
    // stalled page slows the fireworks instead of skipping them.
    let clock = 0;
    // The usual gap between frames, and how much of the show it allows.
    let pace = 1 / 60;
    let quality = 1;
    let scale = 1;
    let light = false;
    let seed = 1;
    // The pen is made when the first firework goes up, not on mount, so a
    // board that never checks never asks for a context.
    /** @type {ReturnType<typeof createInk> | null} */
    let ink = null;

    const fit = () => {
      scale = pixelScale();
      element.width = Math.round(window.innerWidth * scale);
      element.height = Math.round(window.innerHeight * scale);
    };

    const draw = (time) => {
      const gap = last ? (time - last) / 1000 : 1 / 60;
      last = time;
      clock += Math.min(0.05, gap);
      // Frames that keep coming late thin the shells still to be fired.
      pace += (Math.min(0.1, gap) - pace) * 0.08;
      if (pace > 0.024) quality = Math.max(0.4, quality - 0.02);
      else if (pace < 0.019) quality = Math.min(1, quality + 0.005);

      if (waiting.length) {
        const due = waiting.filter((shell) => shell.at <= clock);
        waiting = waiting.filter((shell) => shell.at > clock);
        due.forEach((shell) => shell.fire());
      }
      ink.begin(scale, light);
      let kept = 0;
      for (const spark of sparks) {
        const age = clock - spark.born;
        if (age >= spark.life) continue;
        if (age >= 0) ink.spark(spark, age);
        sparks[kept] = spark;
        kept += 1;
      }
      sparks.length = kept;
      rings = rings.filter((ring) => clock - ring.born < ring.life);
      for (const ring of rings) {
        if (clock >= ring.born) ink.ring(ring, clock - ring.born);
      }
      if (sparks.length || rings.length || waiting.length) {
        frame = requestAnimationFrame(draw);
      } else {
        frame = 0;
        last = 0;
        element.removeAttribute('data-live');
      }
    };

    const wake = () => {
      if (!ink) {
        const context = element.getContext?.('2d');
        if (context) ink = createInk(context);
      }
      if (!ink) {
        sparks = [];
        rings = [];
        waiting = [];
        return;
      }
      if (frame) return;
      element.setAttribute('data-live', '');
      frame = requestAnimationFrame(draw);
    };

    const nextRandom = () => seeded((seed += 7919));
    const share = () => quality * fullness(sparks.length, MAX_SPARKS);
    const explode = (shell) => {
      const thrown = burst({ ...shell, scale: (shell.scale ?? 1) * share() }, nextRandom());
      sparks.push(...thrown.sparks);
      rings.push(...thrown.rings);
    };

    const fireWord = (event) => {
      const level = event.beat?.tier ?? 0;
      const color = event.color || (event.direction === 'across' ? '#f0a35c' : '#6fb6f2');
      const core = light ? color : '#fff6e8';
      const across = event.direction === 'across';
      // The rocket runs along the word from its notch and climbs a little
      // off it, then bursts over the word.
      const run = Math.max(28, Math.min(event.span * 0.55, 150));
      const rise = 26 + level * 7;
      const time = 0.2 + level * 0.012;
      const from = event.origin;
      const to = across ? { x: from.x + run, y: from.y - rise } : { x: from.x - rise, y: from.y + run };
      const random = nextRandom();
      sparks.push(...rocket({
        from, to, born: clock, time, size: 2.4 + level * 0.25, color, core, embers: Math.round((4 + level) * share()),
      }, random));
      explode({ at: to, born: clock + time, color, core, level, tierUp: Boolean(event.beat?.tierUp), scale: event.length > 9 ? 1.2 : 1 });
      // The clue's own notch in the ladder answers with a smaller burst.
      if (event.chip) explode({ at: event.chip, born: clock, color, core, level, scale: 0.42, spread: 0.6 });
      // A spit of sparks at the notch itself as it fires.
      const spit = Math.round((6 + level * 2) * share());
      for (let i = 0; i < spit; i += 1) {
        const angle = (across ? Math.PI : -Math.PI / 2) + (random() - 0.5) * 1.6;
        const speed = 60 + random() * 90;
        sparks.push({
          kind: 'spark', born: clock, life: 0.25 + random() * 0.25, x: from.x, y: from.y,
          vx: Math.cos(angle) * speed, vy: Math.sin(angle) * speed,
          drag: 4, gravity: 64, size: 1.3, color, alpha: 0.9, tail: 0.05,
        });
      }
    };

    const shatter = (event) => {
      const random = nextRandom();
      const red = light ? '#c9343f' : '#ff5b62';
      const pale = light ? '#e58a86' : '#ffd5d0';
      for (const cell of event.cells || []) {
        const born = clock + (cell.delay || 0) / 1000;
        const { x, y, size } = cell;
        rings.push({ born, life: 0.42, x, y, radius: size * 0.9, width: 2.4, color: red, alpha: 0.85 });
        sparks.push({ kind: 'glow', born, life: 0.4, x, y, vx: 0, vy: 0, drag: 0, gravity: 0, size: size * 1.5, color: red, alpha: 0.45 });
        const pieces = Math.round(14 * share());
        for (let i = 0; i < pieces; i += 1) {
          const angle = random() * Math.PI * 2;
          const speed = 70 + random() * 130;
          const ember = i % 3 === 2;
          sparks.push({
            kind: ember ? 'spark' : 'shard', born, life: 0.6 + random() * 0.45,
            x: x + (random() - 0.5) * size * 0.6, y: y + (random() - 0.5) * size * 0.6,
            vx: Math.cos(angle) * speed, vy: Math.sin(angle) * speed - 40,
            drag: 1.6, gravity: 288, size: ember ? 1.4 : 2.6 + random() * 3.4, color: i % 4 ? red : pale,
            alpha: 0.95, tail: 0.06, spin: random() * 6, turn: (random() - 0.5) * 18,
          });
        }
      }
    };

    const fireFinale = (event) => {
      const width = window.innerWidth;
      const height = window.innerHeight;
      const from = event.origin || { x: width / 2, y: height };
      for (const shell of finaleShow({ width, height, grade: event.grade, seed: event.seed })) {
        const color = rampColor(element, shell.ramp, light);
        const core = light ? color : '#fff6e8';
        waiting.push({ at: clock + shell.at, fire: () => {
          sparks.push(...rocket({
            from, to: shell.to, born: clock, time: shell.time, drag: 2.4, size: 3.4, color, core, embers: Math.round(16 * share()),
          }, nextRandom()));
          explode({ at: shell.to, born: clock + shell.time, color, core, level: shell.level, scale: 1.5, spread: shell.spread });
        } });
      }
    };

    const unsubscribe = bus.subscribe((event) => {
      // Dismissing the finish calls off the shells that have not gone up.
      if (event.type === 'finale-end') {
        waiting = [];
        return;
      }
      if (reducedMotion()) return;
      light = document.documentElement.style.getPropertyValue('color-scheme') === 'light';
      if (event.type === 'start') {
        if (element.width !== Math.round(window.innerWidth * pixelScale())) fit();
      } else if (event.type === 'word' && event.origin) {
        fireWord(event);
        wake();
      } else if (event.type === 'break') {
        shatter(event);
        wake();
      } else if (event.type === 'finale') {
        fireFinale(event);
        wake();
      }
    });
    fit();
    window.addEventListener('resize', fit);
    return () => {
      unsubscribe();
      window.removeEventListener('resize', fit);
      cancelAnimationFrame(frame);
    };
  }, [bus]);

  return <canvas ref={canvas} className="volley" aria-hidden="true" />;
}
