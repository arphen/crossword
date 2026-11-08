import { expect, it } from 'vitest';
import { isPuzzleId, puzzleLinkUrl, readPuzzleLink } from './puzzleLink';

it('reads the puzzle a URL names', () => {
  expect(readPuzzleLink('http://host:5001/?puzzle=231026')).toBe('231026');
  expect(readPuzzleLink('http://host:5001/?gpu=1&puzzle=150511#x')).toBe('150511');
});

it('ignores a URL that names no puzzle or a malformed one', () => {
  expect(readPuzzleLink('http://host:5001/')).toBeNull();
  expect(readPuzzleLink('http://host:5001/?puzzle=23102')).toBeNull();
  expect(readPuzzleLink('http://host:5001/?puzzle=../etc')).toBeNull();
  expect(readPuzzleLink('not a url')).toBeNull();
});

it('writes the puzzle into a URL and keeps everything else', () => {
  expect(puzzleLinkUrl('http://host:5001/', '231026')).toBe('http://host:5001/?puzzle=231026');
  expect(puzzleLinkUrl('http://host:5001/?gpu=1&puzzle=111111#board', '231026')).toBe(
    'http://host:5001/?gpu=1&puzzle=231026#board',
  );
});

it('accepts only YYMMDD puzzle ids', () => {
  expect(isPuzzleId('231026')).toBe(true);
  expect(isPuzzleId('date-1')).toBe(false);
  expect(isPuzzleId(231026)).toBe(false);
  expect(isPuzzleId(null)).toBe(false);
});
