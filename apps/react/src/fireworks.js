// What the fireworks are made of: how a spark flies, what a burst throws out
// at each combo tier, and the order of the show at the finish. Pure
// arithmetic; fireworkInk.js draws it and Volley.jsx runs the clock.
//
// A spark's flight is worked out from its age rather than stepped, so its tail
// is simply where it was a moment ago, a dropped frame costs no accuracy, and
// everything a shell will do can be laid down when it is fired.

/** @typedef {{ x: number, y: number }} Point */
/** One thing in the air. Times are seconds on the canvas's own clock.
 * @typedef {object} Spark
 * @property {'rocket'|'spark'|'star'|'glow'|'shard'} kind
 * @property {number} born
 * @property {number} life
 * @property {number} x
 * @property {number} y
 * @property {number} vx
 * @property {number} vy
 * @property {number} drag
 * @property {number} gravity
 * @property {number} size
 * @property {string} color
 * @property {number} alpha
 * @property {number} [tail]     how many seconds of its flight a spark trails
 * @property {number} [twinkle]  phase of its flicker, 0 for none
 * @property {number} [spin]
 * @property {number} [turn]
 */
/** @typedef {{ born: number, life: number, x: number, y: number, radius: number, width: number, color: string, alpha: number }} Ring */

/** The burst at each combo tier: hotter runs throw more sparks, further, with
 *  longer tails, and the top tiers crackle and droop like a willow. */
export const BURSTS = [
  { count: 26, reach: 58, life: 0.8, tail: 0.07, gravity: 70, heart: 0, crackle: 0 },
  { count: 34, reach: 68, life: 0.92, tail: 0.09, gravity: 76, heart: 8, crackle: 0 },
  { count: 44, reach: 80, life: 1.05, tail: 0.11, gravity: 84, heart: 10, crackle: 0 },
  { count: 54, reach: 92, life: 1.15, tail: 0.13, gravity: 92, heart: 12, crackle: 0 },
  { count: 64, reach: 104, life: 1.3, tail: 0.16, gravity: 104, heart: 14, crackle: 14 },
  { count: 76, reach: 118, life: 1.55, tail: 0.21, gravity: 120, heart: 16, crackle: 22 },
];

const BURST_DRAG = 3.4;
const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));

/** A small deterministic generator, so the same shell is the same shape. */
export function seeded(seed) {
  let state = seed >>> 0 || 1;
  return () => {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return state / 4294967296;
  };
}

/** Where a spark is `age` seconds after it was thrown: drag bleeds its speed
 *  off and gravity takes over. Writes into `out`, since this runs a few times
 *  per spark per frame. */
export function travel(spark, age, out = { x: 0, y: 0 }) {
  const { drag, gravity } = spark;
  if (drag > 0) {
    const carried = (1 - Math.exp(-drag * age)) / drag;
    out.x = spark.x + spark.vx * carried;
    out.y = spark.y + spark.vy * carried + (gravity / drag) * (age - carried);
  } else {
    out.x = spark.x + spark.vx * age;
    out.y = spark.y + spark.vy * age + 0.5 * gravity * age * age;
  }
  return out;
}

/** How full a burst may be, 1 to 0.25: a crowded sky thins every shell a
 *  little instead of leaving the last ones empty. */
export function fullness(live, limit) {
  return Math.min(1, Math.max(0.25, (2 * (limit - live)) / limit));
}

/**
 * Everything one shell throws out.
 * @param {object} shell
 * @param {Point} shell.at
 * @param {number} shell.born
 * @param {string} shell.color   the word's own colour
 * @param {string} shell.core    the hot centre
 * @param {number} shell.level   combo tier, 0 to 5
 * @param {boolean} [shell.tierUp]  the run just reached this tier
 * @param {number} [shell.scale]    share of the tier's sparks
 * @param {number} [shell.spread]   share of the tier's reach
 * @param {() => number} random
 * @returns {{ sparks: Spark[], rings: Ring[] }}
 */
export function burst({ at, born, color, core, level, tierUp = false, scale = 1, spread = 1 }, random) {
  const spec = BURSTS[Math.min(BURSTS.length - 1, Math.max(0, level))];
  const reach = spec.reach * spread;
  const weight = Math.sqrt(spread);
  const { x, y } = at;
  /** @type {Spark[]} */
  const sparks = [];
  // The flash, and the light it leaves hanging for a moment.
  sparks.push({ kind: 'glow', born, life: 0.26, x, y, vx: 0, vy: 0, drag: 0, gravity: 0, size: reach * 0.75, color: core, alpha: 0.5 });
  sparks.push({ kind: 'glow', born, life: 0.85, x, y, vx: 0, vy: 0, drag: 0, gravity: 0, size: reach * 1.35, color, alpha: 0.26 });

  // Sparks leave evenly over a sphere seen from the front, which is what gives
  // a shell its full, round edge and its nearer and further sparks.
  const sphere = (count, radius, paint) => {
    const roll = random() * Math.PI * 2;
    for (let i = 0; i < count; i += 1) {
      const depth = 1 - (2 * (i + 0.5)) / count;
      const flat = Math.sqrt(1 - depth * depth);
      const angle = roll + i * GOLDEN_ANGLE;
      const speed = radius * BURST_DRAG * (0.88 + random() * 0.24);
      sparks.push({
        kind: 'spark', born, life: spec.life * (0.72 + random() * 0.42),
        x, y, vx: Math.cos(angle) * flat * speed, vy: Math.sin(angle) * flat * speed - 24,
        drag: BURST_DRAG, gravity: spec.gravity * weight,
        size: (2 + depth * 0.5 + random() * 0.7) * weight,
        color: paint(i), alpha: 0.82 + depth * 0.18, tail: spec.tail,
        twinkle: level >= 3 && i % 3 === 0 ? 0.1 + random() * 6 : 0,
      });
    }
  };
  sphere(Math.max(6, Math.round(spec.count * scale)), reach, (i) => (i % 5 === 0 ? core : color));
  sphere(Math.round(spec.heart * scale), reach * 0.38, () => core);

  // The crackle: glints that light where the sparks are falling, a beat later.
  for (let i = 0; i < Math.round(spec.crackle * scale); i += 1) {
    const angle = random() * Math.PI * 2;
    const out = reach * (0.35 + 0.65 * Math.sqrt(random()));
    sparks.push({
      kind: 'star', born: born + 0.35 + random() * spec.life * 0.6, life: 0.22 + random() * 0.25,
      x: x + Math.cos(angle) * out, y: y + Math.sin(angle) * out + 14 * weight,
      vx: 0, vy: 12, drag: 0, gravity: 40, size: (4 + random() * 4) * weight, color: i % 2 ? core : color, alpha: 1,
    });
  }
  // A ring only when the run reaches a new tier: the moment worth marking.
  const rings = tierUp
    ? [{ born, life: 0.6, x, y, radius: reach * 1.15, width: 1.6 + level * 0.3, color, alpha: 0.6 }]
    : [];
  return { sparks, rings };
}

/**
 * A rocket from one point to another in `time` seconds, shedding embers. With
 * drag it leaves fast and hangs at the top, as a tall one does.
 * @param {{ from: Point, to: Point, born: number, time: number, drag?: number, size: number, color: string, core: string, embers: number }} flight
 * @param {() => number} random
 * @returns {Spark[]}
 */
export function rocket({ from, to, born, time, drag = 0, size, color, core, embers }, random) {
  const carried = drag > 0 ? (1 - Math.exp(-drag * time)) / drag : time;
  /** @type {Spark} */
  const head = {
    kind: 'rocket', born, life: time, x: from.x, y: from.y,
    vx: (to.x - from.x) / carried, vy: (to.y - from.y) / carried,
    drag, gravity: 0, size, color: core, alpha: 1, tail: 0.075,
  };
  const sparks = [head];
  for (let i = 0; i < embers; i += 1) {
    const shed = ((i + random()) / embers) * time;
    const spot = travel(head, shed);
    sparks.push({
      kind: 'spark', born: born + shed, life: 0.25 + random() * 0.35, x: spot.x, y: spot.y,
      vx: (random() - 0.5) * 50, vy: (random() - 0.5) * 50, drag: 2, gravity: 90,
      size: size * 0.42, color, alpha: 0.8, tail: 0.05, twinkle: 0,
    });
  }
  return sparks;
}

/** Shells at the finish, by how the puzzle was solved. */
const SHOW_SHELLS = { flawless: 14, strong: 11, steady: 8, finished: 6 };
/** The last few go up together. */
const SALVO = 3;

/**
 * The show at the finish: when each shell leaves the last notch, where it
 * opens and which part of the number ramp it wears. The colours run through
 * the ramp in order, the salvo takes its two ends and its middle, and the shells open to either side of the finish card.
 * @param {{ width: number, height: number, grade: string, seed?: number }} stage
 * @returns {Array<{ at: number, time: number, to: Point, ramp: number, level: number, spread: number }>}
 */
export function finaleShow({ width, height, grade, seed = 1 }) {
  const random = seeded(seed * 7919 + 17);
  const count = SHOW_SHELLS[grade] ?? SHOW_SHELLS.finished;
  const size = Math.min(2.1, Math.max(1, Math.min(width, height) / 480));
  let at = 0;
  return Array.from({ length: count }, (_, index) => {
    const salvo = index >= count - SALVO;
    const side = index % 2 ? 1 : -1;
    const across = salvo ? 0.5 + (index - (count - 2)) * 0.32 : 0.5 + side * (0.17 + random() * 0.24);
    const up = salvo ? (index === count - 2 ? 0.14 : 0.26) : 0.14 + random() * 0.3;
    const shell = {
      at,
      time: 0.55 + random() * 0.2,
      to: { x: width * across, y: height * up },
      ramp: salvo ? (index - (count - SALVO)) / (SALVO - 1) : index / (count - SALVO - 1),
      level: salvo ? 5 : 2 + (index % 4),
      spread: size * (salvo ? 1.15 : 0.85 + random() * 0.25),
    };
    // Steady at first, a held breath, then the salvo.
    if (index === count - SALVO - 1) at += 0.75;
    else at += salvo ? 0.12 : 0.34 + random() * 0.1;
    return shell;
  });
}
