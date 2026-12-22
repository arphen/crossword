// Points, the bet and the run: what a check is worth. Pure arithmetic, so the
// rules can be read and tested on their own; the behaviour
// (behavior/desktop.js) keeps the state and the view plays the beats back.
//
// Every word a check solves for the first time pays its basic value, and that
// is never taken back. On top rides the bet: each finished word that has not
// been checked yet raises the bonus on all of them. A check with no wrong
// letter banks the bonus; a single wrong letter anywhere loses it. So checking
// early is safe and waiting pays more.
//
// The run (combo) counts words solved in a row across clean checks. It earns
// nothing by itself: it sets how hot the board's light and the fireworks are.

/** Run tiers: the link each tier starts at. */
export const COMBO_TIERS = [{ from: 0 }, { from: 3 }, { from: 5 }, { from: 8 }, { from: 12 }, { from: 18 }];

/** What each unchecked word after the first adds to the bet's multiplier. */
export const BET_STEP = 0.1;
/** The multiplier the bet stops growing at (41 words). */
export const BET_CAP = 5;
/** The multiplier each colour step of the bet starts at. */
const BET_TIERS = [1, 1.2, 1.5, 2, 3, 4];

/** Which tier a combo of `links` words sits in (0 for no combo). */
export function comboTier(links) {
  let tier = 0;
  COMBO_TIERS.forEach((step, index) => {
    if (links >= step.from) tier = index;
  });
  return tier;
}

/** How hot the run is, 0 (no combo) to 1 (top tier), eased so the first links
 *  already show; the board's light and the fireworks read it. */
export function comboHeat(links) {
  const top = COMBO_TIERS.at(-1).from;
  return Math.round(Math.sqrt(Math.min(1, Math.max(0, links) / top)) * 1000) / 1000;
}

/** A word's basic value: longer answers are worth more. */
export function wordValue(length) {
  return 40 + 10 * Math.max(0, Math.round(length || 0));
}

/**
 * The bet riding on a set of finished, unchecked words ({ length }). It looks
 * only at which words are filled in, never at whether they are right, so
 * showing it gives nothing away.
 * @param {Array<{ length: number }>} words
 */
export function betOn(words = []) {
  const count = words.length;
  // Counted in tenths, so the multiplier shown is exactly the one paid.
  const multiplier = Math.min(BET_CAP * 10, 10 + Math.max(0, count - 1) * BET_STEP * 10) / 10;
  const base = words.reduce((sum, word) => sum + wordValue(word.length), 0);
  let tier = 0;
  BET_TIERS.forEach((from, index) => {
    if (multiplier >= from) tier = index;
  });
  return { words: count, multiplier, bonus: Math.round(base * (multiplier - 1)), tier };
}

export function newComboState() {
  return { points: 0, combo: 0, best: 0, bestBonus: 0, awarded: [] };
}

/**
 * Apply one check. `gained` are the words this check solved, in the order they
 * are played back ({ key, length }); `wrong` is how many wrong letters it
 * found; `staked` are the finished words that were riding on it (the newly
 * gained ones when left out). Returns the next state and the beats to play:
 * one per gained word, then the bonus being banked or the run breaking.
 * A word already paid for (solved, unsolved by an edit, solved again) or
 * helped by a reveal still gets its beat but earns nothing.
 */
export function scoreCheck(state, { gained = [], wrong = 0, staked = undefined } = {}) {
  const current = state || newComboState();
  const awarded = new Set(current.awarded);
  const bet = betOn((staked ?? gained).filter((word) => !awarded.has(word.key)));
  let { points, combo, best, bestBonus } = current;
  const beats = [];
  for (const word of gained) {
    if (awarded.has(word.key)) {
      beats.push({ kind: 'word', key: word.key, repeat: true, combo, tier: comboTier(combo), tierUp: false, points: 0, total: points });
      continue;
    }
    awarded.add(word.key);
    const before = comboTier(combo);
    combo += 1;
    best = Math.max(best, combo);
    const earned = wordValue(word.length);
    points += earned;
    beats.push({ kind: 'word', key: word.key, repeat: false, combo, tier: comboTier(combo), tierUp: comboTier(combo) > before, points: earned, total: points });
  }
  if (wrong > 0) {
    beats.push({ kind: 'break', reason: 'mistake', lost: combo, wrong, lostBonus: bet.bonus, total: points });
    combo = 0;
  } else if (bet.bonus > 0) {
    points += bet.bonus;
    bestBonus = Math.max(bestBonus, bet.bonus);
    beats.push({ kind: 'bank', words: bet.words, multiplier: bet.multiplier, points: bet.bonus, total: points });
  }
  return { state: { points, combo, best, bestBonus, awarded: [...awarded] }, beats };
}

/** A reveal ends the run without costing points. The words it helped
 *  (`keys`) count as already paid: they earn nothing and leave the bet. */
export function breakCombo(state, keys = []) {
  const current = state || newComboState();
  return { ...current, combo: 0, awarded: [...new Set([...current.awarded, ...keys])] };
}

/** Revealing the whole puzzle means it was not solved: the points go to zero
 *  and every word counts as already paid, so no later check can earn any. */
export function forfeitCombo(state, keys = []) {
  return { ...breakCombo(state, keys), points: 0, bestBonus: 0 };
}
