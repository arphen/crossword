import React, { useEffect, useRef, useState } from 'react';
import { BET_CAP } from './combo';
import { cssVars } from './cssVars';

// The bet and the points in the masthead. At rest it shows the bonus riding on
// the finished words nobody has checked yet, growing as they are filled in,
// beside the points already won. While a check plays back it follows the
// sequence beat by beat (the bus from useRapture): the points climb with each
// word as it pops, then the bonus is banked on top, or cracks and is lost.
// Only this component renders per beat.

const formatPoints = (value) => Math.max(0, Math.round(value)).toLocaleString('en-US');
const OUTCOME_MS = 2600;

// A few jagged lines from a point near the middle: the fracture drawn on a
// broken run. Fixed shapes, so the crack reads the same every time.
const CRACKS = [
  'M50 46 L41 38 L35 40 L24 27 L18 28 L9 17',
  'M50 46 L58 40 L66 43 L74 31 L83 30 L92 19',
  'M50 46 L47 58 L39 64 L36 76',
  'M50 46 L56 55 L64 58 L71 72 L79 75',
  'M41 38 L42 29',
  'M66 43 L70 52',
];

export default function ComboMeter({ app, bus }) {
  const [shown, setShown] = useState(/** @type {null | { points: number, bet: any }} */ (null));
  const [flash, setFlash] = useState(/** @type {null | { kind: string, n: number }} */ (null));
  const [outcome, setOutcome] = useState(/** @type {null | { kind: 'won' | 'lost', bonus: number, n: number }} */ (null));
  const [deltas, setDeltas] = useState(/** @type {Array<{ n: number, text: string, kind: string }>} */ ([]));
  const counter = useRef(0);
  const timers = useRef([]);

  useEffect(() => {
    if (!bus) return undefined;
    const later = (fn, ms) => timers.current.push(setTimeout(fn, ms));
    const pop = (text, kind) => {
      const n = (counter.current += 1);
      setDeltas((list) => [...list.slice(-3), { n, text, kind }]);
      later(() => setDeltas((list) => list.filter((delta) => delta.n !== n)), 900);
    };
    // How the bet went stays up for a moment, with or without the motion.
    const settle = (beat) => {
      const bonus = beat.kind === 'bank' ? beat.points : beat.lostBonus;
      if (!(bonus > 0)) return;
      const n = (counter.current += 1);
      setOutcome({ kind: beat.kind === 'bank' ? 'won' : 'lost', bonus, n });
      later(() => setOutcome((current) => (current?.n === n ? null : current)), OUTCOME_MS);
    };
    const unsubscribe = bus.subscribe((event) => {
      const { beat } = event;
      if (event.type === 'start') {
        setOutcome(null);
        if (event.beats?.length) setShown({ points: event.from.points, bet: event.bet });
      } else if (event.type === 'word' && beat) {
        setShown((current) => ({ points: beat.total, bet: current?.bet || null }));
        if (beat.points > 0) pop(`+${formatPoints(beat.points)}`, 'word');
        setFlash({ kind: 'word', n: (counter.current += 1) });
      } else if (event.type === 'bank' && beat) {
        setShown({ points: beat.total, bet: null });
        pop(`+${formatPoints(beat.points)}`, 'bank');
        settle(beat);
        setFlash({ kind: 'bank', n: (counter.current += 1) });
      } else if (event.type === 'break' && beat) {
        setShown({ points: beat.total, bet: null });
        settle(beat);
        const n = (counter.current += 1);
        setFlash({ kind: beat.lostBonus > 0 ? 'shatter' : 'dent', n });
        later(() => setFlash((current) => (current?.n === n ? null : current)), 1500);
      } else if (event.type === 'end') {
        setShown(null);
      } else if (event.type === 'instant') {
        setShown(null);
        setOutcome(null);
        const settled = event.beats?.find((item) => item.kind === 'bank' || item.kind === 'break');
        if (settled) settle(settled);
      }
    });
    return () => {
      unsubscribe();
      timers.current.forEach(clearTimeout);
      timers.current = [];
    };
  }, [bus]);

  const points = shown ? shown.points : app.points;
  const bet = shown ? shown.bet : app.currentBet();
  const bonus = outcome ? outcome.bonus : bet?.bonus || 0;
  const live = bonus > 0;
  const fracture = flash?.kind === 'shatter' || flash?.kind === 'dent' ? flash : null;
  const reach = bet ? (bet.multiplier - 1) / (BET_CAP - 1) : 0;
  const words = bet?.words || 0;

  return (
    <div
      className="combo-meter"
      data-tier={bet?.tier || 0}
      data-live={live ? 'true' : undefined}
      data-outcome={outcome?.kind}
      data-flash={flash && !fracture ? `${flash.kind}-${flash.n % 2}` : undefined}
      data-fracture={fracture ? `${fracture.kind}-${fracture.n % 2}` : undefined}
      style={cssVars({ '--run': Math.min(1, Math.sqrt(reach)) })}
      role="group"
      aria-label={`${formatPoints(points)} points; ${formatPoints(bonus)} bonus riding on ${words} unchecked ${words === 1 ? 'word' : 'words'}`}
    >
      <span className="stat-item combo-bet">
        <span className="stat-value">{outcome?.kind === 'lost' ? '−' : '+'}{formatPoints(bonus)}</span>
        <span className="stat-label">
          {outcome ? (outcome.kind === 'won' ? 'Bonus won' : 'Bonus lost') : live ? `Bonus ×${bet.multiplier.toFixed(1)}` : 'Bonus'}
        </span>
      </span>
      <span className="stat-item">
        <span className="stat-value combo-points">{formatPoints(points)}</span>
        <span className="stat-label">Points</span>
      </span>
      <span className="combo-heat" aria-hidden="true" />
      <span className="combo-deltas" aria-hidden="true">
        {deltas.map((delta) => (
          <b key={delta.n} data-kind={delta.kind}>{delta.text}</b>
        ))}
      </span>
      <span className="combo-said" role="status">
        {outcome ? `Bonus ${outcome.kind}: ${formatPoints(outcome.bonus)} points` : ''}
      </span>
      {fracture && (
        <svg key={fracture.n} className="combo-crack" viewBox="0 0 100 92" preserveAspectRatio="none" aria-hidden="true">
          {CRACKS.map((d, index) => (
            <path key={index} d={d} style={cssVars({ '--i': index })} />
          ))}
        </svg>
      )}
    </div>
  );
}
