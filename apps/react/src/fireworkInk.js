// How the fireworks are drawn. Each colour is painted once into a small strip
// of sprites (a soft glow, a tail, a hot bead, a four-point glint) and every
// spark after that is a stamped image or two: the look of blurred light with
// no blur, shadow or gradient worked out while anything is moving. Only the
// part of the canvas that was drawn on is cleared.
import { travel } from './fireworks';

/** The sprites are laid out at one size and painted at half of it: soft light
 *  loses nothing, and a new colour costs a quarter as much. */
const DENSITY = 0.5;
const CELL = 64;
const TAIL = { x: CELL, width: 128, height: 16 };
const GLINT = { x: TAIL.x + TAIL.width };
const BEAD = { x: GLINT.x + CELL };
const STRIP_WIDTH = BEAD.x + CELL;
/** How much wider the bead's halo is than the bead. */
const BEAD_HALO = 3.2;
/** Colours kept painted: every clue of a big puzzle, in both lanes. */
const MAX_STRIPS = 160;

/** One colour's sprites. The shapes are laid down as opacity and then filled
 *  with the colour, so any CSS colour a chip can wear works as it is. */
function paintStrip(color, light) {
  const strip = document.createElement('canvas');
  strip.width = STRIP_WIDTH * DENSITY;
  strip.height = CELL * DENSITY;
  const ink = strip.getContext('2d');
  if (!ink) return strip;
  ink.scale(DENSITY, DENSITY);
  const soft = (x, y, radius, stops) => {
    const gradient = ink.createRadialGradient(x, y, 0, x, y, radius);
    stops.forEach(([at, alpha]) => gradient.addColorStop(at, `rgba(255,255,255,${alpha})`));
    ink.fillStyle = gradient;
    ink.fillRect(x - radius, y - radius, radius * 2, radius * 2);
  };
  // The tail: from nothing to full width and strength where the bead sits.
  const tail = (width, alpha) => {
    const gradient = ink.createLinearGradient(TAIL.x, 0, TAIL.x + TAIL.width, 0);
    gradient.addColorStop(0, 'rgba(255,255,255,0)');
    gradient.addColorStop(0.55, `rgba(255,255,255,${alpha * 0.35})`);
    gradient.addColorStop(1, `rgba(255,255,255,${alpha})`);
    ink.fillStyle = gradient;
    ink.beginPath();
    ink.moveTo(TAIL.x, TAIL.height / 2);
    ink.lineTo(TAIL.x + TAIL.width, TAIL.height / 2 - width);
    ink.lineTo(TAIL.x + TAIL.width, TAIL.height / 2 + width);
    ink.closePath();
    ink.fill();
  };
  const glint = (radius, waist) => {
    const x = GLINT.x + CELL / 2;
    const y = CELL / 2;
    ink.beginPath();
    for (let i = 0; i < 8; i += 1) {
      const reach = i % 2 ? waist : radius;
      const angle = (i * Math.PI) / 4;
      ink.lineTo(x + Math.cos(angle) * reach, y + Math.sin(angle) * reach);
    }
    ink.closePath();
    ink.fill();
  };

  soft(CELL / 2, CELL / 2, CELL / 2, [[0, 0.9], [0.25, 0.42], [0.6, 0.1], [1, 0]]);
  tail(7, 0.5);
  tail(4, 0.9);
  soft(GLINT.x + CELL / 2, CELL / 2, CELL / 3, [[0, 0.8], [0.4, 0.2], [1, 0]]);
  ink.fillStyle = '#fff';
  glint(CELL / 2, 3);
  const bead = BEAD.x + CELL / 2;
  if (!light) soft(bead, CELL / 2, CELL / 2, [[0, 0.8], [0.35, 0.45], [0.65, 0.14], [1, 0]]);
  soft(bead, CELL / 2, CELL / 2 / BEAD_HALO + 2, [[0, 1], [0.8, 1], [1, 0]]);
  ink.globalCompositeOperation = 'source-in';
  ink.fillStyle = color;
  ink.fillRect(0, 0, STRIP_WIDTH, CELL);

  // On the dark board the light burns white where it is hottest. Paper has
  // nothing brighter than itself, so there the colour stays whole.
  if (!light) {
    ink.globalCompositeOperation = 'source-over';
    soft(bead, CELL / 2, CELL / 2 / BEAD_HALO, [[0, 0.9], [0.35, 0.45], [0.8, 0]]);
    soft(GLINT.x + CELL / 2, CELL / 2, 9, [[0, 1], [1, 0]]);
  }
  return strip;
}

/**
 * The pen for one canvas.
 * @param {CanvasRenderingContext2D} context
 */
export function createInk(context) {
  /** @type {Map<string, HTMLCanvasElement>} */
  const strips = new Map();
  const here = { x: 0, y: 0 };
  const before = { x: 0, y: 0 };
  let scale = 1;
  let light = false;
  // What this frame has drawn on, in page pixels.
  let left = Infinity;
  let top = Infinity;
  let right = -Infinity;
  let bottom = -Infinity;

  const mark = (x, y, radius) => {
    if (x - radius < left) left = x - radius;
    if (y - radius < top) top = y - radius;
    if (x + radius > right) right = x + radius;
    if (y + radius > bottom) bottom = y + radius;
  };
  const stripOf = (color) => {
    const key = light ? `light ${color}` : color;
    let strip = strips.get(key);
    if (!strip) {
      if (strips.size >= MAX_STRIPS) strips.clear();
      strip = paintStrip(color, light);
      strips.set(key, strip);
    }
    return strip;
  };
  /** Stamp a square sprite, upright, `radius` page pixels to its edge. */
  const stamp = (color, from, x, y, radius) => {
    context.setTransform(scale, 0, 0, scale, 0, 0);
    context.drawImage(stripOf(color), from * DENSITY, 0, CELL * DENSITY, CELL * DENSITY, x - radius, y - radius, radius * 2, radius * 2);
    mark(x, y, radius);
  };
  /** A spark: its tail stretched from where it was to where it is, and the
   *  bead at the head, which stays round however slowly it falls. */
  const comet = (color, size) => {
    const dx = here.x - before.x;
    const dy = here.y - before.y;
    const distance = Math.hypot(dx, dy);
    if (distance > size) {
      const along = scale / TAIL.width;
      const over = (size / TAIL.height / distance) * 1.15 * scale;
      context.setTransform(dx * along, dy * along, -dy * over, dx * over, here.x * scale, here.y * scale);
      context.drawImage(stripOf(color), TAIL.x * DENSITY, 0, TAIL.width * DENSITY, TAIL.height * DENSITY, -TAIL.width, -TAIL.height / 2, TAIL.width, TAIL.height);
      mark(before.x, before.y, size);
    }
    stamp(color, BEAD.x, here.x, here.y, (size / 2) * BEAD_HALO);
  };

  return {
    /** Wipe what the last frame drew and start another. */
    begin(nextScale, nextLight) {
      context.setTransform(1, 0, 0, 1, 0, 0);
      if (right > left) {
        const x = Math.floor(left * scale) - 2;
        const y = Math.floor(top * scale) - 2;
        context.clearRect(x, y, Math.ceil(right * scale) + 2 - x, Math.ceil(bottom * scale) + 2 - y);
      }
      left = top = Infinity;
      right = bottom = -Infinity;
      scale = nextScale;
      light = nextLight;
      // Light adds up on the dark board; on paper it would only bleach.
      context.globalCompositeOperation = light ? 'source-over' : 'lighter';
    },

    /** @param {import('./fireworks').Spark} spark @param {number} age */
    spark(spark, age) {
      const progress = age / spark.life;
      const fade = 1 - progress;
      travel(spark, age, here);
      if (spark.kind === 'glow') {
        context.globalAlpha = spark.alpha * fade * fade * (light ? 0.6 : 1);
        stamp(spark.color, 0, here.x, here.y, spark.size * (0.7 + 0.3 * progress));
      } else if (spark.kind === 'star') {
        // A glint opens and shuts.
        const open = Math.sin(progress * Math.PI);
        context.globalAlpha = spark.alpha * open;
        stamp(spark.color, GLINT.x, here.x, here.y, spark.size * (0.5 + open));
      } else if (spark.kind === 'shard') {
        const angle = (spark.spin || 0) + (spark.turn || 0) * age;
        // Tumbling: it narrows as it turns edge on, and catches the light flat.
        const face = Math.cos(angle * 1.4);
        const cos = Math.cos(angle) * spark.size * scale;
        const sin = Math.sin(angle) * spark.size * scale;
        context.globalAlpha = spark.alpha * fade * (0.55 + 0.45 * Math.abs(face));
        context.fillStyle = spark.color;
        context.setTransform(cos, sin, -sin * face, cos * face, here.x * scale, here.y * scale);
        context.beginPath();
        context.moveTo(-1, -0.4);
        context.lineTo(1, 0);
        context.lineTo(-0.3, 0.7);
        context.closePath();
        context.fill();
        mark(here.x, here.y, spark.size * 1.5);
      } else {
        const flying = spark.kind === 'rocket';
        let alpha = flying ? spark.alpha : spark.alpha * Math.min(1, fade * 2) * (0.5 + 0.5 * fade);
        if (spark.twinkle && progress > 0.35) alpha *= 0.55 + 0.45 * Math.sin(age * 38 + spark.twinkle);
        // The last of a fade cannot be seen, so it is not drawn.
        if (alpha < 0.03) return;
        context.globalAlpha = alpha;
        travel(spark, Math.max(0, age - (spark.tail || 0)), before);
        comet(spark.color, spark.size * (flying ? 1 : 0.55 + 0.45 * fade));
        if (flying) {
          context.globalAlpha = 0.5;
          stamp(spark.color, 0, here.x, here.y, spark.size * 5);
        }
      }
    },

    /** @param {import('./fireworks').Ring} ring @param {number} age */
    ring(ring, age) {
      const progress = age / ring.life;
      const radius = ring.radius * (0.2 + 0.8 * (1 - (1 - progress) ** 3));
      const width = ring.width * (1 - progress * 0.6);
      context.setTransform(scale, 0, 0, scale, 0, 0);
      context.strokeStyle = ring.color;
      context.beginPath();
      context.arc(ring.x, ring.y, radius, 0, Math.PI * 2);
      // A wide faint stroke under the line is its glow.
      context.globalAlpha = ring.alpha * (1 - progress) * 0.22;
      context.lineWidth = width * 5;
      context.stroke();
      context.globalAlpha = ring.alpha * (1 - progress);
      context.lineWidth = width;
      context.stroke();
      mark(ring.x, ring.y, radius + width * 3);
    },
  };
}
