import { describe, expect, it } from 'vitest';
import { BURSTS, burst, finaleShow, fullness, rocket, seeded, travel } from './fireworks';

const shell = (over = {}) => ({ at: { x: 200, y: 150 }, born: 2, color: 'teal', core: 'white', level: 0, ...over });

describe('a spark in flight', () => {
  const thrown = { x: 10, y: 20, vx: 100, vy: -50, drag: 3, gravity: 90 };

  it('starts where it was thrown', () => {
    expect(travel(thrown, 0)).toEqual({ x: 10, y: 20 });
  });

  it('slows to its reach across and ends up falling', () => {
    expect(travel(thrown, 20).x).toBeCloseTo(10 + 100 / 3, 3);
    expect(travel(thrown, 3).y).toBeGreaterThan(travel(thrown, 2).y);
  });

  it('matches the same flight taken in small steps', () => {
    let { x, y, vx, vy } = thrown;
    const step = 1 / 20000;
    for (let i = 0; i < 20000; i += 1) {
      vx -= vx * thrown.drag * step;
      vy += (thrown.gravity - vy * thrown.drag) * step;
      x += vx * step;
      y += vy * step;
    }
    const landed = travel(thrown, 1);
    expect(landed.x).toBeCloseTo(x, 1);
    expect(landed.y).toBeCloseTo(y, 1);
  });
});

describe('a burst', () => {
  it('wears the colour it is given and the hot centre, nothing else', () => {
    const { sparks } = burst(shell({ level: 5 }), seeded(1));
    expect(new Set(sparks.map((spark) => spark.color))).toEqual(new Set(['teal', 'white']));
    const thrown = sparks.filter((spark) => spark.kind === 'spark' && spark.color === 'teal');
    expect(thrown.length).toBeGreaterThan(sparks.length / 2);
  });

  it('grows with every combo tier', () => {
    const counts = BURSTS.map((_, level) => burst(shell({ level }), seeded(1)).sparks.length);
    counts.slice(1).forEach((count, index) => expect(count).toBeGreaterThan(counts[index]));
  });

  it('crackles only at the top tiers and rings only on a new one', () => {
    const stars = (level) => burst(shell({ level }), seeded(1)).sparks.filter((spark) => spark.kind === 'star').length;
    expect(stars(3)).toBe(0);
    expect(stars(4)).toBeGreaterThan(0);
    expect(burst(shell(), seeded(1)).rings).toHaveLength(0);
    expect(burst(shell({ tierUp: true }), seeded(1)).rings).toHaveLength(1);
  });

  it('thins as the sky fills but never to nothing', () => {
    expect(fullness(0, 1000)).toBe(1);
    expect(fullness(750, 1000)).toBe(0.5);
    expect(fullness(5000, 1000)).toBe(0.25);
  });
});

describe('a rocket', () => {
  it.each([0, 2.4])('arrives on time with drag %s', (drag) => {
    const [head, ...embers] = rocket({
      from: { x: 0, y: 400 }, to: { x: 120, y: 80 }, born: 1, time: 0.6, drag, size: 3, color: 'teal', core: 'white', embers: 5,
    }, seeded(1));
    const end = travel(head, head.life);
    expect(end.x).toBeCloseTo(120, 6);
    expect(end.y).toBeCloseTo(80, 6);
    expect(embers).toHaveLength(5);
    embers.forEach((ember) => expect(ember.born).toBeGreaterThanOrEqual(1));
  });
});

describe('the show at the finish', () => {
  const stage = { width: 1440, height: 900 };

  it('sends up more for a better solve', () => {
    const shells = (grade) => finaleShow({ ...stage, grade }).length;
    expect(shells('flawless')).toBeGreaterThan(shells('strong'));
    expect(shells('strong')).toBeGreaterThan(shells('steady'));
    expect(shells('steady')).toBeGreaterThan(shells('finished'));
  });

  it.each(['flawless', 'strong', 'steady', 'finished'])('%s: opens on the page, over the whole ramp, before the card leaves', (grade) => {
    const show = finaleShow({ ...stage, grade });
    for (const { to, ramp } of show) {
      expect(to.x).toBeGreaterThan(0);
      expect(to.x).toBeLessThan(stage.width);
      expect(to.y).toBeGreaterThan(0);
      expect(to.y).toBeLessThan(stage.height / 2);
      expect(ramp).toBeGreaterThanOrEqual(0);
      expect(ramp).toBeLessThanOrEqual(1);
    }
    expect(show[0].ramp).toBe(0);
    expect(Math.max(...show.map((shot) => shot.ramp))).toBe(1);
    // The card goes at 8.3 seconds (celebration.css).
    const last = show.at(-1);
    expect(last.at + last.time + BURSTS[last.level].life).toBeLessThan(8.3);
  });
});
