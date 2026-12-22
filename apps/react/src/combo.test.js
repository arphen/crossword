import { describe, expect, it } from 'vitest';
import { BET_CAP, betOn, breakCombo, comboHeat, comboTier, forfeitCombo, newComboState, scoreCheck, wordValue } from './combo';

const words = (...lengths) => lengths.map((length, index) => ({ key: `across-${index + 1}`, length }));
const many = (count, from = 0) => Array.from({ length: count }, (_, index) => ({ key: `down-${from + index}`, length: 5 }));
const total = (...checks) => checks.reduce((state, check) => scoreCheck(state, check).state, newComboState()).points;

describe('the run', () => {
  it('steps up through its tiers', () => {
    expect([0, 1, 2, 3, 4, 5, 7, 8, 11, 12, 17, 18, 40].map(comboTier)).toEqual([0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5]);
  });

  it('heats from nothing to full at the top tier', () => {
    expect(comboHeat(0)).toBe(0);
    expect(comboHeat(18)).toBe(1);
    expect(comboHeat(40)).toBe(1);
    expect(comboHeat(4)).toBeGreaterThan(0.4);
  });

  it('carries across clean checks and tells the fireworks when it climbs a tier', () => {
    const first = scoreCheck(newComboState(), { gained: words(4, 4) });
    const second = scoreCheck(first.state, { gained: [{ key: 'down-9', length: 4 }] });
    expect(second.beats[0]).toMatchObject({ combo: 3, tier: 1, tierUp: true });
  });
});

describe('the bet', () => {
  it('has no bonus on nothing or on a single word', () => {
    expect(betOn([])).toEqual({ words: 0, multiplier: 1, bonus: 0, tier: 0 });
    expect(betOn(words(5))).toMatchObject({ words: 1, multiplier: 1, bonus: 0 });
  });

  it('raises every word in it by a tenth for each word added', () => {
    expect(betOn(words(3, 3, 3))).toMatchObject({ words: 3, multiplier: 1.2, bonus: 42 });
    expect(betOn(many(11))).toMatchObject({ multiplier: 2, bonus: 11 * wordValue(5) });
  });

  it('stops growing its multiplier at the cap', () => {
    expect(betOn(many(41)).multiplier).toBe(BET_CAP);
    expect(betOn(many(76)).multiplier).toBe(BET_CAP);
  });
});

describe('scoring a check', () => {
  it('pays each new word its basic value, then banks the bonus', () => {
    const { state, beats } = scoreCheck(newComboState(), { gained: words(3, 3, 3) });
    expect(beats.map((beat) => [beat.kind, beat.points])).toEqual([['word', 70], ['word', 70], ['word', 70], ['bank', 42]]);
    expect(beats.at(-1)).toMatchObject({ words: 3, multiplier: 1.2, total: 252 });
    expect(state).toMatchObject({ points: 252, combo: 3, best: 3, bestBonus: 42 });
  });

  it('loses the whole bonus to one wrong letter, but keeps the solved words', () => {
    const staked = words(5, 5, 5, 5);
    const { state, beats } = scoreCheck(newComboState(), { gained: staked.slice(0, 3), staked, wrong: 1 });
    expect(beats.map((beat) => beat.kind)).toEqual(['word', 'word', 'word', 'break']);
    expect(beats.at(-1)).toMatchObject({ lost: 3, wrong: 1, lostBonus: betOn(staked).bonus });
    expect(state).toMatchObject({ points: 3 * wordValue(5), combo: 0, best: 3, bestBonus: 0 });
  });

  it('never takes points away, however often the same mistake is checked', () => {
    const start = scoreCheck(newComboState(), { gained: words(5, 5) }).state;
    const again = scoreCheck(start, { gained: [], wrong: 3 });
    expect(again.state.points).toBe(start.points);
    expect(scoreCheck(again.state, { gained: [], wrong: 3 }).state.points).toBe(start.points);
  });

  it('makes waiting worth more than checking early, and a slip cost what was at risk', () => {
    const early = total(...many(40).map((word) => ({ gained: [word] })));
    const paced = total(...[0, 10, 20, 30].map((from) => ({ gained: many(10, from) })));
    const late = total({ gained: many(40) });
    const slipped = total({ gained: many(39), staked: many(40), wrong: 1 }, { gained: many(1, 39) });
    expect(early).toBeLessThan(paced);
    expect(paced).toBeLessThan(late);
    expect(slipped).toBe(early);
  });

  it('pays a word only the first time it is solved', () => {
    const first = scoreCheck(newComboState(), { gained: words(3) });
    const again = scoreCheck(first.state, { gained: words(3) });
    expect(again.beats).toEqual([expect.objectContaining({ kind: 'word', repeat: true, points: 0, combo: 1 })]);
    expect(again.state.points).toBe(first.state.points);
  });

  it('does not mutate the state it was given', () => {
    const start = newComboState();
    scoreCheck(start, { gained: words(3), wrong: 1 });
    expect(start).toEqual(newComboState());
  });
});

describe('help', () => {
  it('ends the run on a reveal, keeps the points and pays nothing for the words it helped', () => {
    const run = scoreCheck(newComboState(), { gained: words(3, 3, 3) }).state;
    const after = breakCombo(run, ['down-9']);
    expect(after).toMatchObject({ combo: 0, points: run.points, best: 3 });
    const check = scoreCheck(after, { gained: [{ key: 'down-9', length: 5 }] });
    expect(check.state.points).toBe(run.points);
  });

  it('sets the points to zero for good when the whole puzzle is revealed', () => {
    const run = scoreCheck(newComboState(), { gained: words(3, 3, 3) }).state;
    const state = forfeitCombo(run, ['across-1', 'down-9']);
    expect(state).toMatchObject({ points: 0, combo: 0, best: 3 });
    expect(scoreCheck(state, { gained: [{ key: 'down-9', length: 5 }] }).state.points).toBe(0);
  });
});
