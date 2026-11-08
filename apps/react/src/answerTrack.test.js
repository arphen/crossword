import { describe, expect, it } from 'vitest';
import { spreadFill, squareUnits } from './answerTrack';

describe('squareUnits', () => {
  it('gives an ordinary square one box and a rebus square one per letter', () => {
    expect(squareUnits({ letters: 'A' })).toEqual(['A']);
    expect(squareUnits({ letters: 'GREEN' })).toEqual(['G', 'R', 'E', 'E', 'N']);
  });

  it('counts a token cell by its display units, not its fill', () => {
    const umlaut = { displayToken: 'Ä', displayUnits: ['Ä'], fillToken: 'AE' };
    const heart = { displayToken: 'HEART', displayUnits: ['H', 'E', 'A', 'R', 'T'], fillToken: 'HEART' };
    expect(squareUnits({ letters: 'AE' }, umlaut)).toEqual(['Ä']);
    expect(squareUnits({ letters: 'HEART' }, heart)).toEqual(['H', 'E', 'A', 'R', 'T']);
  });

  it('keeps a box for a square with no letters', () => {
    expect(squareUnits({ letters: '' })).toEqual(['']);
    expect(squareUnits(null)).toEqual(['']);
  });
});

describe('spreadFill', () => {
  it('spreads a rebus fill over its boxes, leaving the rest open', () => {
    expect(spreadFill('GREEN', 5)).toEqual(['G', 'R', 'E', 'E', 'N']);
    expect(spreadFill('GR', 5)).toEqual(['G', 'R', '', '', '']);
    expect(spreadFill('', 3)).toEqual(['', '', '']);
    expect(spreadFill(null, 2)).toEqual(['', '']);
  });

  it('keeps an overlong fill visible in the last box', () => {
    expect(spreadFill('GREENS', 5)).toEqual(['G', 'R', 'E', 'E', 'NS']);
    expect(spreadFill('AB', 1)).toEqual(['AB']);
  });

  it('shows a token cell holding its canonical fill as its display units', () => {
    const umlaut = { displayUnits: ['Ä'], fillToken: 'AE' };
    expect(spreadFill('AE', 1, umlaut)).toEqual(['Ä']);
    expect(spreadFill('A', 1, umlaut)).toEqual(['A']);
  });
});
