// A puzzle's address. The daily solver writes the loaded puzzle's id into the
// page URL (?puzzle=YYMMDD), so a reload, a bookmark or a shared link opens the
// same puzzle again instead of a fresh random one.

export const PUZZLE_LINK_PARAM = 'puzzle';

/** Puzzle ids are the feed's YYMMDD dates; anything else never reaches a URL. */
export function isPuzzleId(value) {
  return typeof value === 'string' && /^\d{6}$/.test(value);
}

/** The puzzle a URL names, or null when it names none or a malformed one. */
export function readPuzzleLink(href) {
  try {
    const value = new URL(href).searchParams.get(PUZZLE_LINK_PARAM);
    return isPuzzleId(value) ? value : null;
  } catch {
    return null;
  }
}

/** `href` addressing `puzzleId`, with every other part of it (?gpu=1, the hash) kept. */
export function puzzleLinkUrl(href, puzzleId) {
  const url = new URL(href);
  url.searchParams.set(PUZZLE_LINK_PARAM, puzzleId);
  return url.toString();
}
