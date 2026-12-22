// @vitest-environment jsdom
import React, { act, useLayoutEffect, useSyncExternalStore } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createOptions as desktopOptions } from './behavior/desktop';
import { createController } from './controller';
import CrosswordView from './CrosswordView';
import { VIEW_SETTINGS_KEY } from './viewSettings';

const boxes = (answer) => [...answer].map((letters) => ({ letters }));
// An eleven-letter Across sharing its opening square with a five-letter Down, and
// a three-word answer along the bottom row: enough board to show balanced runs,
// word gaps, and black squares that open a slot.
const entries = () => [
  { clue_number: 1, clue_text: 'Letters that came before (11)', direction: 'across', start_x: 0, start_y: 0, characters: boxes('NEVERSOONER') },
  { clue_number: 1, clue_text: 'Not yet', direction: 'down', start_x: 0, start_y: 0, characters: boxes('NEVER') },
  { clue_number: 2, clue_text: 'Like a promise (3,2,4)', direction: 'across', start_x: 0, start_y: 4, characters: boxes('RUE ON TIME') },
];

let hosts = [];
let roots = [];
let controllers = [];

beforeEach(() => {
  hosts = [];
  roots = [];
  controllers = [];
  // Node's localStorage shadows jsdom here; preserve Storage's string coercion.
  const stored = new Map();
  vi.stubGlobal('localStorage', {
    getItem: (key) => (stored.has(String(key)) ? stored.get(String(key)) : null),
    setItem: (key, value) => stored.set(String(key), String(value)),
    removeItem: (key) => stored.delete(String(key)),
    clear: () => stored.clear(),
  });
  vi.stubGlobal('alert', vi.fn());
  vi.stubGlobal('confirm', vi.fn(() => true));
});

afterEach(async () => {
  // Unmount before the controller lets go: a dispose that mutates state while
  // the view still listens lands as a render React never saw asked for.
  for (const root of roots.splice(0).reverse()) await act(async () => { root.unmount(); });
  controllers.splice(0).forEach((controller) => controller.dispose());
  for (const host of hosts.splice(0).reverse()) host.remove();
  document.body.replaceChildren();
  vi.unstubAllGlobals();
});

async function mountBoard(customEntries, notepad) {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  const socket = { on: vi.fn(), emit: vi.fn(), connect: vi.fn(), disconnect: vi.fn(), removeAllListeners: vi.fn() };
  const axios = { get: vi.fn(async () => ({ data: { entries: [] } })), post: vi.fn(async () => ({ data: {} })) };
  const controller = createController(desktopOptions, { socket, axios, room: 'TEST', role: 'across' });
  controllers.push(controller);
  const { app } = controller;
  // The fixture stands in for the daily load: the board is drawn from the entries.
  app.currentPuzzleMetadata = { date: '260829', title: 'Synthetic fixture', authors: ['Test'], width: 11, height: 5, ...(notepad ? { notepad } : {}) };
  app.crossword = customEntries || entries();
  // The behaviour narrates its grid build; the test reads the board, not the log.
  const log = vi.spyOn(console, 'log').mockImplementation(() => {});
  await act(async () => { app.init(); });
  log.mockRestore();
  const host = document.createElement('div');
  document.body.append(host);
  hosts.push(host);
  function View() {
    useSyncExternalStore(controller.subscribe, controller.snapshot);
    useLayoutEffect(() => controller.flush());
    return <CrosswordView app={app} />;
  }
  const root = createRoot(host);
  roots.push(root);
  await act(async () => { root.render(<View />); });
  return host;
}

const board = (host) => host.querySelector('#app.react-desktop-app');
const tracks = (host) => [...host.querySelectorAll('#across .state-container')];
const runsIn = (track) => [...track.querySelectorAll(':scope > .state-run')].map((run) => ({
  letters: run.querySelectorAll('.state').length,
  wordEnd: run.classList.contains('word-end'),
}));

async function choose(host, row, choice) {
  const rows = [...host.querySelectorAll('.view-row')];
  const labelled = rows.find((candidate) => candidate.querySelector('.view-row-label')?.textContent === row);
  if (!labelled) throw new Error(`No view row named "${row}". Rows: ${rows.map((one) => one.querySelector('.view-row-label')?.textContent).join(', ')}`);
  const buttons = [...labelled.querySelectorAll('.view-choice')];
  const button = buttons.find((candidate) => candidate.textContent === choice);
  if (!button) throw new Error(`Row "${row}" has no choice "${choice}". Choices: ${buttons.map((one) => one.textContent).join(', ')}`);
  await act(async () => { button.dispatchEvent(new window.MouseEvent('click', { bubbles: true })); });
}

it('gives the constructor note its own masthead row, outside the title column', async () => {
  const note = 'When this puzzle is completed, the circled letters spell a name.';
  const host = await mountBoard(undefined, note);
  const notepad = host.querySelector('.puzzle-notepad');
  expect(notepad.textContent).toBe(note);
  // A direct child of the masthead is what the notepad grid row (and the
  // matching extra space above the board) keys on.
  expect(notepad.parentElement.id).toBe('menu-top');
  expect(host.querySelector('.info-bar .puzzle-notepad')).toBeNull();
});

it('leaves the masthead without a note row when the puzzle carries none', async () => {
  const host = await mountBoard();
  expect(host.querySelector('.puzzle-notepad')).toBeNull();
});

it('puts the reader view settings on the board for CSS to read', async () => {
  const host = await mountBoard();
  expect(board(host).dataset).toMatchObject({
    luma: 'standard',
    scale: 'normal',
    rail: 'on',
    ramp: 'on',
    vibrance: 'vivid',
    grouping: 'auto',
    cues: 'on',
    glyph: 'regular',
  });
  // A choice with no word to press is the same as a choice that is not there.
  const choices = [...host.querySelectorAll('.view-choice')];
  expect(choices.length).toBe(20);
  expect(choices.every((button) => button.textContent.trim().length > 0)).toBe(true);
  expect(host.querySelectorAll('.view-choice[aria-pressed="true"]').length).toBe(8);
});

it('breaks a letter track into balanced runs and at word gaps', async () => {
  const host = await mountBoard();
  const [eleven, words] = tracks(host);
  expect(runsIn(eleven)).toEqual([
    { letters: 4, wordEnd: false },
    { letters: 4, wordEnd: false },
    { letters: 3, wordEnd: false },
  ]);
  expect(runsIn(words)).toEqual([
    { letters: 4, wordEnd: true },
    { letters: 3, wordEnd: true },
    { letters: 4, wordEnd: false },
  ]);
});

it('names where words begin and which black squares open a slot', async () => {
  const host = await mountBoard();
  expect(host.querySelector(".grid-cell[data-start~='across']")).not.toBeNull();
  expect(host.querySelector(".grid-cell[data-start~='down']")).not.toBeNull();
  const black = [...host.querySelectorAll('.grid-cell.black-cell')].find((cell) => cell.getAttribute('style'));
  expect(black.getAttribute('style')).toMatch(/--open-[nesw]/);
});

it('tints every clue number with its own place on the ramp', async () => {
  const host = await mountBoard();
  const numbers = [...host.querySelectorAll('.clue-number')];
  expect(numbers.length).toBeGreaterThan(1);
  expect(numbers.every((number) => /--clue-ramp/.test(number.getAttribute('style') || ''))).toBe(true);
  expect(new Set(numbers.map((number) => number.getAttribute('style'))).size).toBeGreaterThan(1);
});

it('shares one rank between the ladder row, its chip, and the numbered square', async () => {
  const host = await mountBoard();
  const rampOf = (element) => /--clue-ramp:\s*([^;\s]+)/.exec(element.getAttribute('style') || '')?.[1];
  const rows = [...host.querySelectorAll('#across li, #down li')];
  expect(rows.length).toBeGreaterThan(1);
  for (const row of rows) {
    expect(rampOf(row)).toBeDefined();
    expect(rampOf(row.querySelector('.clue-number'))).toBe(rampOf(row));
  }
  const indices = [...host.querySelectorAll('.clue-index')];
  expect(indices.length).toBeGreaterThan(0);
  for (const index of indices) {
    const cellRamp = rampOf(index.closest('.grid-cell'));
    expect(cellRamp).toBeDefined();
    const chips = [...host.querySelectorAll('.clue-number')].filter((chip) => chip.textContent === index.textContent);
    expect(chips.length).toBeGreaterThan(0);
    for (const chip of chips) expect(rampOf(chip)).toBe(cellRamp);
  }
});

it("lights the selection in the active clue's rank, not the square's own", async () => {
  const host = await mountBoard();
  const { app } = controllers[controllers.length - 1];
  const down = app.crossword.find((entry) => entry.direction === 'down');
  await act(async () => { app.handle_clue_click({}, down); });
  const activeRamp = /--clue-ramp:\s*([^;\s]+)/.exec(
    host.querySelector('#down li.highlighted-clue .clue-number').getAttribute('style') || '',
  )?.[1];
  expect(activeRamp).toBeDefined();
  const selected = [...host.querySelectorAll('.grid-cell[data-entry-index]')];
  expect(selected.length).toBe(down.characters.length);
  for (const cell of selected) {
    expect(/--clue-ramp:\s*([^;\s]+)/.exec(cell.getAttribute('style') || '')?.[1]).toBe(activeRamp);
  }
  // The closing square wears its own number but burns with the active word.
  const borrowed = selected.find((cell) => cell.querySelector('.clue-index')?.textContent === '2');
  expect(borrowed).toBeDefined();
  const rankOf = (element) => /--clue-ramp:\s*([^;\s]+)/.exec(element.getAttribute('style') || '')?.[1];
  for (const row of host.querySelectorAll('li.highlighted-clue')) {
    const boxes = [...row.querySelectorAll('.state[data-entry-index]')];
    expect(boxes.length).toBeGreaterThan(0);
    for (const box of boxes) expect(rankOf(box)).toBe(activeRamp);
  }
  // Crossing boxes burn in the active word too, matching the grid square for
  // square — one selection, one hue, on both surfaces.
  const affected = [...host.querySelectorAll('li.affected-clue')];
  expect(affected.length).toBeGreaterThan(0);
  for (const row of affected) {
    const boxes = [...row.querySelectorAll('.state[data-entry-index]')];
    expect(boxes.length).toBeGreaterThan(0);
    for (const box of boxes) expect(rankOf(box)).toBe(activeRamp);
  }
});

it('publishes the highlighted word rank for the background layers', async () => {
  const host = await mountBoard();
  const { app } = controllers[controllers.length - 1];
  const down = app.crossword.find((entry) => entry.direction === 'down');
  await act(async () => { app.handle_clue_click({}, down); });
  expect(board(host).getAttribute('style') || '').toMatch(/--active-clue-ramp:\s*0(?![\d.])/);
  await choose(host, 'Number colours', 'Off');
  expect(board(host).getAttribute('style') || '').not.toMatch(/--active-clue-ramp/);
});

it('paints each gate tick in the hue of the word it opens', async () => {
  const host = await mountBoard([
    { clue_number: 1, clue_text: 'Across opener (3)', direction: 'across', start_x: 1, start_y: 0, characters: boxes('ABC') },
    { clue_number: 2, clue_text: 'Down opener (2)', direction: 'down', start_x: 0, start_y: 1, characters: boxes('DE') },
  ]);
  const rankOf = (element, name) => new RegExp(`${name}:\\s*([^;\\s]+)`).exec(element.getAttribute('style') || '')?.[1];
  const chipRank = (number) => rankOf(
    [...host.querySelectorAll('.clue-number')].find((chip) => chip.textContent === String(number)),
    '--clue-ramp',
  );
  // The corner block opens an Across word to its east and a Down word below it.
  const gates = [...host.querySelectorAll('.grid-cell.black-cell')].filter(
    (cell) => /--gate-(across|down)/.test(cell.getAttribute('style') || ''),
  );
  expect(gates.length).toBeGreaterThan(0);
  const east = gates.find((cell) => /--gate-across/.test(cell.getAttribute('style') || ''));
  const south = gates.find((cell) => /--gate-down/.test(cell.getAttribute('style') || ''));
  expect(east).toBeDefined();
  expect(south).toBeDefined();
  expect(rankOf(east, '--gate-across')).toBe(chipRank(1));
  expect(rankOf(south, '--gate-down')).toBe(chipRank(2));
});

it('publishes each answer\u2019s fading light on its squares', async () => {
  const host = await mountBoard();
  const white = [...host.querySelectorAll('.grid-cell:not(.black-cell)')];
  // The far end of the eleven-wide top answer still names its rank and reach.
  const far = white.find((cell) => {
    const style = cell.getAttribute('style') || '';
    return (
      /--spot-adist:\s*10(?![\d.])/.test(style) &&
      /--spot-arank:\s*0(?![\d.])/.test(style)
    );
  });
  expect(far).toBeDefined();
  // The foot of the five-high Down answer names its own rank and reach.
  const tail = white.find((cell) => {
    const style = cell.getAttribute('style') || '';
    return (
      /--spot-ddist:\s*4(?![\d.])/.test(style) &&
      /--spot-drank:\s*0(?![\d.])/.test(style)
    );
  });
  expect(tail).toBeDefined();
  for (const cell of host.querySelectorAll('.grid-cell.black-cell')) {
    expect(cell.getAttribute('style') || '').not.toMatch(/--spot-(a|d)(rank|dist)/);
  }
});

it('follows the direction being solved, so CSS can light one lane at a time', async () => {
  const host = await mountBoard();
  const { app } = controllers[controllers.length - 1];
  const across = app.crossword.find((entry) => entry.direction === 'across');
  const down = app.crossword.find((entry) => entry.direction === 'down');
  await act(async () => { app.handle_clue_click({}, down); });
  expect(board(host).dataset.direction).toBe('down');
  await act(async () => { app.handle_clue_click({}, across); });
  expect(board(host).dataset.direction).toBe('across');
});

it('settles a solved word’s own squares, not the ones an open word still crosses', async () => {
  const host = await mountBoard();
  const { app } = controllers[controllers.length - 1];
  // Solve only the Down word: NEVER, down the first column.
  await act(async () => {
    [...'NEVER'].forEach((letter, row) => { app.grid[row][0] = letter; });
    app.check_all();
  });
  const square = (row, column) => host.querySelectorAll('.grid-row')[row].querySelectorAll('.grid-cell')[column];
  // The middle of the column belongs to that word alone: finished with.
  expect(square(2, 0).getAttribute('data-solved')).toBe('down');
  expect(square(2, 0).hasAttribute('data-solved-all')).toBe(true);
  // The top and the foot are also the starts of open Across words, so their
  // letters are still clues there and keep most of their contrast.
  for (const row of [0, 4]) {
    expect(square(row, 0).getAttribute('data-solved')).toBe('down');
    expect(square(row, 0).hasAttribute('data-solved-all')).toBe(false);
  }
  // Squares of unsolved words carry neither mark.
  expect(square(0, 5).hasAttribute('data-solved')).toBe(false);
  expect(square(0, 5).hasAttribute('data-solved-all')).toBe(false);
});

it('hands the appearance back to CSS when a view choice changes', async () => {
  const host = await mountBoard();
  await choose(host, 'Letter track', 'Solid');
  expect(board(host).dataset.grouping).toBe('none');
  expect(runsIn(tracks(host)[0])).toEqual([{ letters: 11, wordEnd: false }]);
  expect(JSON.parse(localStorage.getItem(VIEW_SETTINGS_KEY))).toMatchObject({ grouping: 'none' });

  await choose(host, 'Square notches', 'Off');
  expect(board(host).dataset.cues).toBe('off');
  expect(host.querySelector('.grid-cell[data-start]')).toBeNull();
  expect([...host.querySelectorAll('.grid-cell.black-cell')].some((cell) => /--open-/.test(cell.getAttribute('style') || ''))).toBe(false);

  await choose(host, 'Number colours', 'Off');
  expect(board(host).dataset.ramp).toBe('off');
  expect(host.querySelector('.clue-number').getAttribute('style') || '').not.toMatch(/--clue-ramp/);
  expect(JSON.parse(localStorage.getItem(VIEW_SETTINGS_KEY))).toMatchObject({ cues: false, grouping: 'none', ramp: false });
});

it('resizes the board without losing the settings it started with', async () => {
  const host = await mountBoard();
  await choose(host, 'Board size', 'L');
  expect(board(host).dataset).toMatchObject({ scale: 'full', grouping: 'auto', cues: 'on' });
  expect(JSON.parse(localStorage.getItem(VIEW_SETTINGS_KEY))).toMatchObject({ scale: 'full' });
});

it('marks a shaded square on the board and in the clue letters it belongs to', async () => {
  const shaded = entries();
  // The third square of NEVERSOONER (the second E) is shaded; it is only an
  // Across square, so it appears in exactly one clue's letter track.
  shaded[0].characters[2] = { letters: 'V', is_shaded: true };
  const host = await mountBoard(shaded);
  const square = (row, column) => host.querySelectorAll('.grid-row')[row].querySelectorAll('.grid-cell')[column];
  expect(square(0, 2).classList.contains('shaded')).toBe(true);
  expect(square(0, 1).classList.contains('shaded')).toBe(false);
  const across = host.querySelector('#across .state-container');
  expect([...across.querySelectorAll('.state')].map((box) => box.classList.contains('shaded')).indexOf(true)).toBe(2);
  expect(across.querySelectorAll('.state.shaded')).toHaveLength(1);
  // The Down word does not pass through it.
  expect(host.querySelectorAll('#down .state.shaded')).toHaveLength(0);
});

// B(RAIN)S across the top, (RAIN)BOW down from its middle square: one rebus
// square shared by both words.
const rebusEntries = () => [
  { clue_number: 1, clue_text: 'Smarts', direction: 'across', start_x: 0, start_y: 0, characters: [{ letters: 'B' }, { letters: 'RAIN' }, { letters: 'S' }] },
  { clue_number: 2, clue_text: 'Arc after a shower', direction: 'down', start_x: 1, start_y: 0, characters: [{ letters: 'RAIN' }, ...boxes('BOW')] },
];
const letterTrack = (host, lane) => [...host.querySelectorAll(`#${lane} .state`)].map((box) => box.textContent);

it('unfolds a rebus square into its letters in both words’ tracks', async () => {
  const host = await mountBoard(rebusEntries());
  const { app } = controllers[controllers.length - 1];
  // The board keeps one square; each track reads the word at its full length.
  expect(host.querySelectorAll('#across .state')).toHaveLength(6);
  expect(host.querySelectorAll('#down .state')).toHaveLength(7);
  expect(host.querySelectorAll('#across .state[data-cell="0,1"]')).toHaveLength(4);
  expect(host.querySelectorAll('#down .state[data-cell="0,1"]')).toHaveLength(4);

  await act(async () => { app.grid[0][1] = 'RA'; });
  expect(letterTrack(host, 'across')).toEqual([' ', 'R', 'A', ' ', ' ', ' ']);
  expect(letterTrack(host, 'down')).toEqual(['R', 'A', ' ', ' ', ' ', ' ', ' ']);

  await act(async () => {
    app.grid[0][0] = 'B';
    app.grid[0][1] = 'RAIN';
    app.grid[0][2] = 'S';
  });
  expect(letterTrack(host, 'across').join('')).toBe('BRAINS');
  expect(letterTrack(host, 'down').join('')).toBe('RAIN   ');
  expect(host.querySelectorAll('.state.rebus-state')).toHaveLength(0);
});

it('groups an unfolded rebus as letters and sends any of its boxes to its square', async () => {
  const host = await mountBoard(rebusEntries());
  const [rainbow] = [...host.querySelectorAll('#down .state-container')];
  expect(runsIn(rainbow)).toEqual([
    { letters: 4, wordEnd: false },
    { letters: 3, wordEnd: false },
  ]);
  const { app } = controllers[controllers.length - 1];
  // The third letter of RAIN, under the Down clue, is still the shared square.
  await act(async () => { rainbow.querySelectorAll('.state')[2].click(); });
  expect(app.direction).toBe('down');
  expect(document.activeElement).toBe(app.$refs['input-0-1'][0]);
});

it('keeps an overlong rebus fill visible in its last box', async () => {
  const host = await mountBoard(rebusEntries());
  const { app } = controllers[controllers.length - 1];
  await act(async () => { app.grid[0][1] = 'RAINY'; });
  expect(letterTrack(host, 'across')).toEqual([' ', 'R', 'A', 'I', 'NY', ' ']);
  expect(host.querySelectorAll('#across .state.rebus-state')).toHaveLength(1);
});

const rebusSquare = (app) => app.$refs['input-0-1'][0];
const rebusEditor = (host) => host.querySelector('.rebus-context-menu-input');
const press = (target, key) => act(async () => {
  target.dispatchEvent(new window.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
});
const rightClick = (target) => act(async () => {
  target.dispatchEvent(new window.MouseEvent('contextmenu', { bubbles: true, cancelable: true }));
});
const enterText = (field, value) => act(async () => {
  Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set.call(field, value);
  field.dispatchEvent(new window.Event('input', { bubbles: true }));
});

it('reveals a rebus square from its editor, at the price of any other reveal', async () => {
  const host = await mountBoard(rebusEntries());
  const { app } = controllers[controllers.length - 1];
  await rightClick(rebusSquare(app));
  // Opening the editor alone costs nothing.
  expect([app.grid[0][1], app.revealsUsed, app.score]).toEqual(['', 0, 100]);
  await act(async () => { host.querySelector('.rebus-context-menu-button.reveal').click(); });
  expect([app.grid[0][1], app.revealsUsed, app.score]).toEqual(['RAIN', 1, 80]);
  expect(rebusEditor(host)).toBeNull();
  expect(document.activeElement).toBe(rebusSquare(app));
});

it('starts the rebus editor from the typed letter and moves on once it is saved', async () => {
  const host = await mountBoard(rebusEntries());
  const { app } = controllers[controllers.length - 1];
  await act(async () => { rebusSquare(app).focus(); });
  await press(rebusSquare(app), 'r');
  expect(rebusEditor(host).value).toBe('R');
  await enterText(rebusEditor(host), 'Ra in');
  await press(rebusEditor(host), 'Enter');
  expect(app.grid[0][1]).toBe('RAIN');
  expect(document.activeElement).toBe(app.$refs['input-0-2'][0]);
});

it('lets the rebus editor be emptied, and leaves the square alone on Escape', async () => {
  const host = await mountBoard(rebusEntries());
  const { app } = controllers[controllers.length - 1];
  await act(async () => { app.grid[0][1] = 'RAIN'; });
  await rightClick(rebusSquare(app));
  expect(rebusEditor(host).value).toBe('RAIN');
  await enterText(rebusEditor(host), '');
  expect(rebusEditor(host).value).toBe('');
  await press(rebusEditor(host), 'Escape');
  expect(app.grid[0][1]).toBe('RAIN');
  expect(document.activeElement).toBe(rebusSquare(app));
  await rightClick(rebusSquare(app));
  await enterText(rebusEditor(host), '');
  await press(rebusEditor(host), 'Enter');
  expect(app.grid[0][1]).toBe('');
});

it('keeps a clue on the ladder when another clue with the same wording is solved', async () => {
  // Cross-references often repeat word for word; solving one must not take the
  // other with it.
  const twins = entries();
  twins[1].clue_text = twins[0].clue_text;
  const host = await mountBoard(twins);
  const { app } = controllers[controllers.length - 1];
  await act(async () => {
    [...'NEVERSOONER'].forEach((letter, column) => { app.grid[0][column] = letter; });
    app.check_all();
  });
  expect(app.completedWords.size).toBe(1);
  // Let the celebration release the solved row.
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 3600)); });
  expect(host.querySelectorAll('#across > li')).toHaveLength(1);
  expect([...host.querySelectorAll('#down > li .clue-text')].map((text) => text.textContent)).toEqual([twins[0].clue_text]);
});

it('draws a puzzle padded with a black column without the black bar', async () => {
  // The feed reports a square grid; this one carries a blank column on its
  // left, as cached puzzles from before the server trimmed it still do.
  const padded = entries().map((entry) => ({ ...entry, start_x: entry.start_x + 1 }));
  const host = await mountBoard(padded);
  const { app } = controllers[controllers.length - 1];
  expect(app.grid[0]).toHaveLength(11);
  expect(app.currentPuzzleMetadata.width).toBe(11);
  const columns = app.grid[0].length;
  for (let column = 0; column < columns; column += 1) {
    expect([column, app.grid.every((row) => row[column] === null)]).toEqual([column, false]);
  }
  expect(host.querySelectorAll('.grid-row')[0].querySelectorAll('.grid-cell')).toHaveLength(11);
});

it('plays a check back word by word, then lands the solved state at once', async () => {
  const host = await mountBoard();
  const { app } = controllers[controllers.length - 1];
  // 1-Across right, and one wrong letter at the start of the bottom row.
  await act(async () => {
    [...'NEVERSOONER'].forEach((letter, column) => { app.grid[0][column] = letter; });
    app.grid[4][1] = 'X';
    app.$forceUpdate();
  });
  await act(async () => { host.querySelector('#check-all').click(); });
  expect(app.lastCheck.beats.map((beat) => beat.kind)).toEqual(['word', 'break']);
  // The click's own frame paints nothing and restyles nothing: the board is
  // still drawn as it stood, with the solved row held on the ladder.
  expect(host.querySelectorAll('.grid-cell input:is(.green, .red)')).toHaveLength(0);
  expect(host.querySelector('.grid-cell[data-solved]')).toBeNull();
  expect(host.querySelector('#across li[data-entry="across-1"]')).not.toBeNull();
  // Then the sequence plays out and lands.
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 2600)); });
  expect(host.querySelectorAll('.grid-row')[0].querySelector('input').classList.contains('green')).toBe(true);
  expect(host.querySelectorAll('.grid-row')[4].querySelectorAll('input')[1].classList.contains('red')).toBe(true);
  expect(host.querySelector('#across li[data-entry="across-1"]')).toBeNull();
  expect(host.querySelector('.grid-cell[data-solved]')).not.toBeNull();
  expect(host.querySelector('.combo-meter .combo-points').textContent).toBe(String(app.points));
  expect(app.combo).toBe(0);
});

it('leaves the glass layer off unless asked, and never breaks the board when it is', async () => {
  const plain = await mountBoard();
  expect(plain.querySelector('.glass-canvas')).toBeNull();
  expect(board(plain).dataset.glass).toBeUndefined();

  // Asked for through the stored override: whatever this environment can
  // draw with (WebGPU, WebGL2 or nothing), the board the DOM draws stays whole.
  localStorage.setItem('crossword.gpu', '1');
  const host = await mountBoard();
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 300)); });
  const backend = board(host).dataset.glass;
  expect([undefined, 'webgpu', 'webgl2']).toContain(backend);
  expect(host.querySelectorAll('.grid-cell input').length).toBe(plain.querySelectorAll('.grid-cell input').length);
  // A layer that could not start leaves nothing behind.
  if (!backend) expect(host.querySelector('.glass-canvas')).toBeNull();
});
