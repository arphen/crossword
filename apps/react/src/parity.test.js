// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createOptions as desktopOptions } from './behavior/desktop';
import { createOptions as mobileOptions } from './behavior/mobile';
import { createController } from './controller';


// Deliberately consistent intersections: CAT / CAD / DOG share C and D.
const entries = () => [
  { clue_number: 1, clue_text: 'Feline', direction: 'across', start_x: 0, start_y: 0, characters: [...'CAT'].map(letters => ({ letters })) },
  { clue_number: 1, clue_text: 'Rogue', direction: 'down', start_x: 0, start_y: 0, characters: [...'CAD'].map(letters => ({ letters })) },
  { clue_number: 3, clue_text: 'Canine', direction: 'across', start_x: 0, start_y: 2, characters: [...'DOG'].map(letters => ({ letters })) }
];
const metadata = { date: '260829', title: 'Synthetic fixture', authors: ['Test'], width: 3, height: 3 };
let controllers;


beforeEach(() => {
  controllers = [];
  vi.useFakeTimers();
  // Node's localStorage shadows jsdom here; preserve Storage's string coercion.
  const storage = new Map();
  vi.stubGlobal('localStorage', {
    getItem: key => storage.get(String(key)) ?? null,
    setItem: (key, value) => storage.set(String(key), String(value)),
    removeItem: key => storage.delete(String(key)),
    clear: () => storage.clear()
  });
  vi.stubGlobal('alert', vi.fn());
  vi.stubGlobal('confirm', vi.fn(() => true));
});
afterEach(() => {
  controllers.forEach(controller => controller.dispose());
  vi.clearAllTimers();
  vi.useRealTimers();
  localStorage.clear();
  document.body.replaceChildren();
  document.body.removeAttribute('data-active-direction');
  document.documentElement.style.removeProperty('color-scheme');
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function fresh(options = desktopOptions) {
  const socket = { on: vi.fn(), emit: vi.fn(), connect: vi.fn(), disconnect: vi.fn(), removeAllListeners: vi.fn() };
  const axios = { get: vi.fn(), post: vi.fn().mockResolvedValue({ data: {} }) };
  const controller = createController(options, { socket, axios, room: 'TEST', role: 'across' });
  controllers.push(controller);
  const { app } = controller;
  if (options === desktopOptions) {
    // Method tests do not start the created hook's unrelated network/cache load.
    app.currentPuzzleMetadata = { ...metadata };
    app.crossword = entries();
    app.init();
    app.grid.forEach((row, r) => row.forEach((value, c) => {
      if (value === null) return;
      const cell = document.createElement('div');
      cell.className = 'grid-cell';
      const input = document.createElement('input');
      input.dataset.coordinate = `${r},${c}`;
      cell.append(input);
      document.body.append(cell);
      app.setRef(`input-${r}-${c}`, input);
    }));
  }
  return { app, controller, socket, axios };
}
function key(key, target = document.body) {
  return { key, target, preventDefault: vi.fn(), stopPropagation: vi.fn() };
}
function input(app, r, c) { return app.$refs[`input-${r}-${c}`][0]; }
function fill(app, r, c, value) { app.grid[r][c] = value; input(app, r, c).value = value; }

describe('desktop reference contracts (controller method tests)', () => {
  it('builds seven mapped cells and preserves black squares and shared word membership', () => {
    const { app } = fresh();
    expect(app.grid).toEqual([['', '', ''], ['', null, null], ['', '', '']]);
    expect(app.cellMap.size).toBe(7);
    expect(app.getCellClasses(1, 1)).toBe('black-cell');
    expect(app.getCellClasses(0, 0)).toBe('');
    expect(app.getCell(0, 0).words).toHaveLength(2);
    expect(app.find_solution(2, 0)).toBe('D');
  });

  it('focuses synchronously and preserves stale clue highlighting on mini-cell click', () => {
    const { app } = fresh();
    const refsDescriptor = Object.getOwnPropertyDescriptor(app, '$refs');
    expect(refsDescriptor).toMatchObject({ configurable: false, writable: false });
    expect(app.$refs).toBe(refsDescriptor.value); // Proxy must return exact fixed property value
    app.handle_clue_click({}, app.crossword[1]);
    // The live grid node takes focus in the handler, not on a later tick.
    expect(document.activeElement).toBe(input(app, 0, 0));
    expect([app.direction, app.activeClueNumber, app.activeDirection]).toEqual(['down', 1, 'down']);
    const event = key('');
    app.handle_cell_click(event, app.crossword[0], 2);
    expect(event.stopPropagation).toHaveBeenCalledOnce();
    expect(document.activeElement).toBe(input(app, 0, 2));
    expect([app.direction, app.activeClueNumber, app.activeDirection]).toEqual(['across', 1, 'down']);
    expect(document.body.dataset.activeDirection).toBe('down');
  });

  it('moves within words, stays on a completed word, skips black squares, and changes arrow direction', () => {
    const { app, controller } = fresh();
    input(app, 0, 0).focus();
    app.move(0, 0, 'forward');
    controller.flush();
    expect(document.activeElement).toBe(input(app, 0, 1));
    input(app, 0, 2).focus();
    app.move(0, 2, 'forward');
    controller.flush();
    expect(document.activeElement).toBe(input(app, 0, 2)); // incomplete: no next-word jump
    [...'CAT'].forEach((letter, c) => fill(app, 0, c, letter));
    app.move(0, 2, 'forward');
    controller.flush();
    // A finished word used to teleport the reader to the next clue of the same
    // direction, halfway across the grid. The last letter now leaves the cursor on
    // the word you just wrote; moving on is Tab's and the clue list's job.
    expect(document.activeElement).toBe(input(app, 0, 2));
    input(app, 0, 1).focus();
    const arrow = key('ArrowDown');
    app.handle_crossword_cell_keydown(arrow, 0, 1);
    controller.flush();
    expect(app.direction).toBe('down');
    expect(document.activeElement).toBe(input(app, 0, 1)); // first arrow only changes direction
    app.handle_crossword_cell_keydown(arrow, 0, 1);
    controller.flush();
    expect(document.activeElement).toBe(input(app, 2, 1)); // skipped (1,1)
    expect(arrow.preventDefault).not.toHaveBeenCalled(); // legacy arrow quirk
  });

  it('replaces letters and advances; backspace clears current then focuses previous without erasing it', () => {
    const { app, controller } = fresh();
    fill(app, 0, 0, 'Z');
    const letter = key('a');
    app.handle_crossword_cell_keydown(letter, 0, 0);
    controller.flush();
    expect(app.grid[0][0]).toBe('A');
    expect(letter.preventDefault).toHaveBeenCalledOnce();
    expect(document.activeElement).toBe(input(app, 0, 1));
    fill(app, 0, 1, 'X');
    const backspace = key('Backspace');
    app.handle_crossword_cell_keydown(backspace, 0, 1);
    controller.flush();
    expect(app.grid[0].slice(0, 2)).toEqual(['A', '']);
    expect(document.activeElement).toBe(input(app, 0, 0));
    expect(backspace.preventDefault).toHaveBeenCalledOnce();
  });

  it('penalizes once per erroneous check, not per letter; clearChecks preserves completed words', () => {
    const { app } = fresh();
    [...'CAT'].forEach((letter, c) => fill(app, 0, c, letter));
    fill(app, 1, 0, 'X');
    fill(app, 2, 2, 'X');
    app.check_all();
    expect([app.checksUsed, app.score, app.isChecking]).toEqual([1, 90, true]);
    expect([...app.completedWords]).toEqual(['across-1']);
    expect(input(app, 0, 0).classList.contains('green')).toBe(true);
    expect(input(app, 1, 0).classList.contains('red')).toBe(true);
    app.check_all();
    expect([app.checksUsed, app.score, app.isChecking]).toEqual([1, 90, false]);
    expect([...app.completedWords]).toEqual(['across-1']);
    expect(document.querySelectorAll('.red, .green')).toHaveLength(0);
    app.check_all();
    expect([app.checksUsed, app.score]).toEqual([2, 80]);
    expect([...app.completedWords]).toEqual(['across-1']);
  });

  it('banks the bonus on a clean check, and a wrong letter breaks the run without costing points', () => {
    const { app } = fresh();
    [...'CAT'].forEach((letter, c) => fill(app, 0, c, letter));
    [...'DOG'].forEach((letter, c) => fill(app, 2, c, letter));
    fill(app, 1, 0, 'A');
    expect(app.currentBet()).toMatchObject({ words: 3, multiplier: 1.2, bonus: 42 });
    app.check_all();
    // CAT, CAD and DOG land in reading order: 1-Across, 1-Down, 3-Across.
    expect(app.lastCheck.gained).toEqual(['across-1', 'down-1', 'across-3']);
    expect(app.lastCheck.beats.map(beat => [beat.kind, beat.combo])).toEqual([['word', 1], ['word', 2], ['word', 3], ['bank', undefined]]);
    expect([app.combo, app.bestCombo, app.points, app.bestBonus]).toEqual([3, 3, 252, 42]);
    expect(app.currentBet().words).toBe(0);
    app.check_all();
    fill(app, 2, 2, 'X');
    app.check_all();
    expect(app.lastCheck.gained).toEqual([]);
    expect(app.lastCheck.wrongCells).toEqual(['2,2']);
    expect(app.lastCheck.beats).toEqual([{ kind: 'break', reason: 'mistake', lost: 3, wrong: 1, lostBonus: 0, total: 252 }]);
    expect([app.combo, app.bestCombo, app.points]).toEqual([0, 3, 252]);
  });

  it('counts filled words into the bet whether or not they are right, and loses it to one wrong letter', () => {
    const { app } = fresh();
    [...'CAT'].forEach((letter, c) => fill(app, 0, c, letter));
    [...'DOT'].forEach((letter, c) => fill(app, 2, c, letter));
    fill(app, 1, 0, 'A');
    expect(app.currentBet()).toMatchObject({ words: 3, bonus: 42 });
    app.check_all();
    expect(app.lastCheck.beats.at(-1)).toMatchObject({ kind: 'break', lostBonus: 42 });
    expect(app.points).toBe(140);
    app.clearChecks();
    expect(app.currentBet()).toMatchObject({ words: 1, bonus: 0 });
  });

  it('keeps words helped by a reveal out of the bet and unpaid', () => {
    const { app } = fresh();
    app.handle_crossword_cell_contextmenu({ preventDefault() {} }, 0, 0); // C, shared by CAT and CAD
    fill(app, 0, 1, 'A');
    fill(app, 0, 2, 'T');
    expect(app.currentBet().words).toBe(0);
    app.check_all();
    expect([...app.completedWords]).toEqual(['across-1']);
    expect(app.points).toBe(0);
  });

  it('shares the bet with a room, and hands a phone\'s check to the view', () => {
    const { app, controller, socket, axios } = fresh();
    app.shareBet();
    expect(socket.emit).not.toHaveBeenCalled();
    app.multiplayerRoomId = 'ROOM';
    [...'CAT'].forEach((letter, c) => fill(app, 0, c, letter));
    app.check_all();
    app.shareBet();
    expect(socket.emit).toHaveBeenCalledWith('room_bet', {
      room: 'ROOM',
      bet: { points: 70, words: 0, multiplier: 1, bonus: 0, check: { id: 1, clean: true, bonus: 0 } },
    });
    axios.get.mockResolvedValue({ data: {} });
    controller.start();
    socket.on.mock.calls.find(([name]) => name === 'check_requested')[1]();
    expect(app.roomChecks).toBe(1);
    // The first share can beat the join to the server, so joining shares again.
    socket.emit.mockClear();
    socket.on.mock.calls.find(([name]) => name === 'player_joined')[1]({ role: 'host' });
    expect(socket.emit.mock.calls.map(([name]) => name)).toEqual(['room_bet']);
  });

  it('hands the verdicts to the view instead of painting them when asked to', () => {
    const { app } = fresh();
    [...'CAT'].forEach((letter, c) => fill(app, 0, c, letter));
    fill(app, 1, 0, 'X');
    app.check_all({ deferVerdicts: true });
    expect(document.querySelectorAll('.red, .green')).toHaveLength(0);
    expect(new Map(app.lastCheck.verdicts).get('0,0')).toBe('green');
    expect(new Map(app.lastCheck.verdicts).get('1,0')).toBe('red');
    expect(new Map(app.lastCheck.verdicts).get('2,1')).toBe('blank');
    expect([...app.completedWords]).toEqual(['across-1']);
  });

  it('ends the combo on a reveal without taking its points', () => {
    const { app } = fresh();
    [...'CAT'].forEach((letter, c) => fill(app, 0, c, letter));
    app.check_all();
    app.check_all();
    expect(app.combo).toBe(1);
    app.handle_crossword_cell_contextmenu({ preventDefault() {} }, 2, 1);
    expect([app.combo, app.points]).toEqual([0, 70]);
  });

  it('zeroes the score and the points when the whole puzzle is revealed, for good', () => {
    const { app } = fresh();
    [...'CAT'].forEach((letter, c) => fill(app, 0, c, letter));
    app.check_all();
    app.check_all();
    expect(app.points).toBeGreaterThan(0);
    window.confirm = () => true;
    app.revealAll();
    expect([app.score, app.points, app.combo, app.revealedAll]).toEqual([0, 0, 0, true]);
    app.check_all();
    expect([app.score, app.points]).toEqual([0, 0]);
    // Nothing was solved, so the check has nothing to celebrate.
    expect(app.lastCheck.gained).toEqual([]);
    expect(app.lastCheck.beats).toEqual([]);
    expect(app.showFireworks).toBeFalsy();
  });

  it('checks the canonical fill behind a displayed multi-character token', () => {
    const { app } = fresh();
    app.crossword[0].characters[0] = { letters: 'SS' };
    app.crossword[1].characters[0] = { letters: 'SS' };
    app.init();
    app.grid[0][0] = 'SS';
    input(app, 0, 0).value = 'ß';

    app.check_all();

    expect(input(app, 0, 0).classList.contains('green')).toBe(true);
    expect(input(app, 0, 0).classList.contains('red')).toBe(false);
  });

  it('reveals only empty nonblack cells; rebus input opens, focuses, normalizes and saves', () => {
    const { app, controller } = fresh();
    const event = key(' ', input(app, 0, 0));
    app.handle_crossword_cell_contextmenu(event, 0, 0);
    expect(app.grid[0][0]).toBe('C');
    expect([app.revealsUsed, app.score]).toEqual([1, 80]);
    app.handle_crossword_cell_contextmenu(event, 0, 0);
    app.handle_crossword_cell_contextmenu(event, 1, 1);
    expect(app.grid[1][1]).toBe(null);
    expect(app.revealsUsed).toBe(1);
    app.handle_crossword_cell_keydown(event, 0, 0);
    expect(app.showRebusMenu).toBe(false);
    app.getCell(0, 0).is_rebus = true;
    const editor = document.createElement('input');
    editor.className = 'rebus-context-menu-input';
    document.body.append(editor);
    app.handle_crossword_cell_keydown(event, 0, 0);
    controller.flush();
    expect(document.activeElement).toBe(editor);
    expect(app.rebusMenuCell).toEqual({ row: 0, col: 0 });
    app.rebusInputValue = ' cat ';
    app.handleRebusMenuKeydown(key('Enter'));
    expect(app.grid[0][0]).toBe('CAT');
    expect(app.showRebusMenu).toBe(false);
    expect([app.revealsUsed, app.score]).toEqual([1, 80]);
  });

  it('round-trips string-valued Storage and posts the supplied completion day, not the puzzle weekday', async () => {
    const { app, axios } = fresh();
    app.timer = 42;
    app.points = 640;
    await app.markPuzzleSolved('monday', metadata.date);
    const solved = JSON.parse(localStorage.getItem('solved_monday'));
    expect(solved).toEqual([{
      id: metadata.date, title: metadata.title, authors: metadata.authors,
      dayOfWeekSolved: 'monday', dateSolved: new Date().toISOString()
    }]);
    expect(app.solvedPuzzlesCount.monday).toBe(1);
    expect(app.getCurrentDay()).toBe('saturday');
    expect(axios.post).toHaveBeenCalledWith(`${window.location.origin}/api/completed_puzzles`, {
      puzzle_date: metadata.date, title: metadata.title, authors: metadata.authors,
      weekday: 'monday', time_taken: 42, points: 640
    });
    await app.markPuzzleSolved('monday', metadata.date);
    expect(JSON.parse(localStorage.getItem('solved_monday'))).toHaveLength(1);
    expect(axios.post).toHaveBeenCalledTimes(2); // only local persistence deduplicates
  });

  it('cancelled loading leaves selection, progress and checks untouched', () => {
    const { app, axios } = fresh();
    app.grid[0][0] = 'A';
    app.isChecking = true;
    app.completedWords.add('across-1');
    confirm.mockReturnValue(false);
    expect(app.attemptLoadDay('TUESDAY')).toBe(false);
    expect(confirm).toHaveBeenCalledOnce();
    expect(app.selectedWeekday).toBe('monday');
    expect(app.grid[0][0]).toBe('A');
    expect(app.isChecking).toBe(true);
    expect([...app.completedWords]).toEqual(['across-1']);
    expect(axios.get).not.toHaveBeenCalled();
  });

  it('disposes active timers and subscriptions even without calling start', () => {
    const { app, controller, socket } = fresh();
    const listener = vi.fn();
    controller.subscribe(listener);
    vi.advanceTimersByTime(2000);
    expect(app.timer).toBe(2);
    expect(listener).toHaveBeenCalled();
    controller.dispose();
    listener.mockClear();
    const revision = controller.snapshot();
    vi.advanceTimersByTime(2000);
    expect(app.timer).toBe(2);
    expect(controller.snapshot()).toBe(revision);
    expect(listener).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
    expect(socket.removeAllListeners).toHaveBeenCalledOnce();
    expect(socket.disconnect).toHaveBeenCalledOnce();
    controllers = controllers.filter(item => item !== controller);
  });
});

describe('socket connection', () => {
  it('stays closed on the desktop until a multiplayer session starts', async () => {
    const { app, controller, socket, axios } = fresh();
    axios.get.mockResolvedValue({ data: { qr_image: 'qr' } });
    axios.post.mockResolvedValue({ data: { room_id: 'ABCD' } });
    controller.start();
    expect(socket.connect).not.toHaveBeenCalled();
    app.currentPuzzleMetadata = { ...metadata };
    await app.startMultiplayerSession();
    expect(socket.connect).toHaveBeenCalledOnce();
    expect(socket.emit).toHaveBeenCalledWith('join', { room: 'ABCD', role: 'host' });
  });

  it('connects immediately on the mobile controller', () => {
    const { controller, socket } = fresh(mobileOptions);
    controller.start();
    expect(socket.connect).toHaveBeenCalledOnce();
  });
});

describe('mobile reference contracts (controller method tests)', () => {
  it('check-then-clear marks only fully correct own entries and emits actual coordinate clears', () => {
    const { app, socket, controller } = fresh(mobileOptions);
    controller.start();
    expect(socket.emit).toHaveBeenCalledWith('join', { room: 'TEST', role: 'across' });
    socket.emit.mockClear();
    app.crossword = entries();
    Object.assign(app.grid, { '0,0': 'C', '0,1': 'X', '1,0': 'Z', '2,0': 'D', '2,1': 'O', '2,2': 'G' });
    app.toggleCheck();
    expect(app.checkButtonLabel).toBe('Clear Errors');
    // The check settles the room's bet; no letter changes yet.
    expect(socket.emit.mock.calls).toEqual([['request_check', { room: 'TEST' }]]);
    socket.emit.mockClear();
    app.toggleCheck();
    expect(app.checkButtonLabel).toBe('Check');
    expect(app.solvedKeys).toEqual(['3-across']);
    expect(app.sortedEntries.map(entry => entry.clue_number)).toEqual([1, 3]);
    expect(app.grid['0,1']).toBe('');
    expect(app.grid['1,0']).toBe('Z'); // partner's down-only cell is not cleared
    expect(socket.emit.mock.calls).toEqual([['update_cell', { room: 'TEST', row: 0, col: 1, value: '' }]]);
  });

  it('focuses hidden input, uses last character, and empty backspace deletes the preceding cell', () => {
    const { app, socket, controller } = fresh(mobileOptions);
    app.crossword = entries();
    const hidden = document.createElement('input');
    document.body.append(hidden);
    app.setRef('hiddenInput', hidden);
    app.selectEntry(app.crossword[0]);
    controller.flush();
    expect(document.activeElement).toBe(hidden);
    const event = { target: { value: 'cq' } };
    app.handleInput(event);
    expect(event.target.value).toBe('');
    expect([app.grid['0,0'], app.activeCharIndex]).toEqual(['Q', 1]);
    app.handleKeydown(key('Backspace'));
    expect([app.grid['0,0'], app.activeCharIndex]).toEqual(['', 0]);
    expect(socket.emit.mock.calls).toEqual([
      ['update_cell', { room: 'TEST', row: 0, col: 0, value: 'Q' }],
      ['update_cell', { room: 'TEST', row: 0, col: 0, value: '' }]
    ]);
  });

  it('collects a whole rebus in one square before moving on, and deletes it letter by letter', () => {
    const { app, socket } = fresh(mobileOptions);
    app.crossword = entries();
    app.crossword[0].characters[0] = { letters: 'RAIN' };
    app.selectEntry(app.crossword[0]);
    const type = letters => [...letters].forEach(value => app.handleInput({ target: { value } }));
    type('rai');
    expect([app.grid['0,0'], app.activeCharIndex]).toEqual(['RAI', 0]);
    type('n');
    expect([app.grid['0,0'], app.activeCharIndex]).toEqual(['RAIN', 1]);
    expect(app.isCellCorrect(app.crossword[0], 0)).toBe(true);
    expect(socket.emit).toHaveBeenLastCalledWith('update_cell', { room: 'TEST', row: 0, col: 0, value: 'RAIN' });
    app.handleKeydown(key('Backspace'));
    expect([app.grid['0,0'], app.activeCharIndex]).toEqual(['RAI', 0]);
    expect(socket.emit).toHaveBeenLastCalledWith('update_cell', { room: 'TEST', row: 0, col: 0, value: 'RAI' });
    type('nx');
    expect([app.grid['0,0'], app.grid['0,1']]).toEqual(['RAIN', 'X']);
    // Typing on a full rebus starts it over.
    app.focusInput(app.crossword[0], 0);
    type('s');
    expect([app.grid['0,0'], app.activeCharIndex]).toEqual(['S', 0]);
  });

  it('follows the room bet and says how a check went, but not one from before it joined', () => {
    const { app, socket, controller } = fresh(mobileOptions);
    controller.start();
    const on = name => socket.on.mock.calls.find(([event]) => event === name)[1];
    const bet = { points: 70, words: 0, multiplier: 1, bonus: 0, check: { id: 1, clean: false, bonus: 90 } };
    on('game_state')({ grid: {}, puzzle_date: null, bet });
    expect([app.bet.points, app.betResult]).toEqual([70, null]);
    on('room_bet')({ ...bet, points: 500, check: { id: 2, clean: true, bonus: 200 } });
    expect(app.betResult).toEqual({ clean: true, bonus: 200 });
    vi.advanceTimersByTime(5000);
    expect(app.betResult).toBeNull();
  });

  it('judges only the letters a check saw, so new ones need another check', () => {
    const { app } = fresh(mobileOptions);
    app.crossword = entries();
    app.grid = { '0,0': 'X', '0,1': 'A' };
    app.toggleCheck();
    const cat = app.crossword[0];
    expect([0, 1, 2].map(index => app.wasChecked(cat, index))).toEqual([true, true, false]);
    app.grid['0,0'] = 'C';
    app.grid['0,2'] = 'Z';
    expect([0, 1, 2].map(index => app.wasChecked(cat, index))).toEqual([false, true, false]);
    // Clearing errors must not judge them either: Z stays, and nothing is marked solved.
    app.toggleCheck();
    expect(app.grid['0,2']).toBe('Z');
    app.grid['0,2'] = 'T';
    app.toggleCheck();
    app.toggleCheck();
    expect(app.solvedKeys).toEqual(['1-across']);
  });
});
