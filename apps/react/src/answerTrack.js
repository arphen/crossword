// The answer track beside a clue spells its word one letter per box. A rebus
// square holds several letters, and the track reads them straight through
// instead of packing them into one box: JOHNDEERE(GREEN) is fourteen boxes
// under its Across clue, and the Down word through the same square spells
// GREEN in its own boxes too. The board keeps the square whole; only the track
// unfolds it. Every box still names its square, so a click, a check or the
// glass layer reaches the same square from any of its letters.

/**
 * The boxes one square takes in the track, as the letters the solution has
 * there. A token cell (the future route's language/rebus manifest) counts its
 * display units, so an Ä stays one box while a HEART rebus takes five.
 * @param {{ letters?: string } | null | undefined} character
 * @param {{ displayUnits?: unknown[] } | null} [token]
 * @returns {string[]}
 */
export function squareUnits(character, token = null) {
  const display = token?.displayUnits;
  if (Array.isArray(display) && display.length > 0) return display.map(String);
  const letters = Array.from(String(character?.letters ?? ''));
  return letters.length > 0 ? letters : [''];
}

/**
 * The solver's fill for one square, spread over its `count` boxes. A short
 * fill leaves the trailing boxes open; a fill longer than the square keeps its
 * overflow in the last box rather than dropping letters the solver typed. A
 * token cell holding its canonical fill shows its display units (AE reads Ä).
 * @param {unknown} value
 * @param {number} count
 * @param {{ fillToken?: string, displayUnits?: unknown[] } | null} [token]
 * @returns {string[]}
 */
export function spreadFill(value, count, token = null) {
  const text = value === null || value === undefined ? '' : String(value);
  const display =
    token && token.fillToken === text && Array.isArray(token.displayUnits)
      ? token.displayUnits.map(String)
      : null;
  const units = display ?? Array.from(text);
  const size = Math.max(1, Math.floor(count) || 1);
  const boxes = Array.from({ length: size }, (_, index) => units[index] ?? '');
  if (units.length > size) boxes[size - 1] = units.slice(size - 1).join('');
  return boxes;
}
