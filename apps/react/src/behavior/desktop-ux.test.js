// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createController } from '../controller';
import { createOptions } from './desktop';

// 3x3 board with unsorted entries so Tab ordering must sort by direction + clue_number:
//   Row 0: C A T   (1-Across: CAT)
//   Row 1: A # O   (1-Down: CAD, 2-Down: TON)
//   Row 2: D O G   (3-Across: DOG)
// Cell (1, 0) belongs ONLY to 1-Down; (0, 0) and (2, 0) and (0, 2) and (2, 2) are intersections.
const sampleEntries = () => [
  {
    clue_number: 3,
    clue_text: 'Canine',
    direction: 'across',
    start_x: 0,
    start_y: 2,
    characters: [...'DOG'].map((letters) => ({ letters })),
  },
  {
    clue_number: 2,
    clue_text: 'Heavy weight',
    direction: 'down',
    start_x: 2,
    start_y: 0,
    characters: [...'TOG'].map((letters) => ({ letters })),
  },
  {
    clue_number: 1,
    clue_text: 'Feline',
    direction: 'across',
    start_x: 0,
    start_y: 0,
    characters: [...'CAT'].map((letters) => ({ letters })),
  },
  {
    clue_number: 1,
    clue_text: 'Rogue',
    direction: 'down',
    start_x: 0,
    start_y: 0,
    characters: [...'CAD'].map((letters) => ({ letters })),
  },
];

const metadata = {
  date: '260829',
  title: 'UX fixture',
  authors: ['Test'],
  width: 3,
  height: 3,
};

let controllers;

beforeEach(() => {
  controllers = [];
  vi.useFakeTimers();
  const storage = new Map();
  vi.stubGlobal('localStorage', {
    getItem: (key) => storage.get(String(key)) ?? null,
    setItem: (key, value) => storage.set(String(key), String(value)),
    removeItem: (key) => storage.delete(String(key)),
    clear: () => storage.clear(),
  });
  vi.stubGlobal('alert', vi.fn());
  vi.stubGlobal('confirm', vi.fn(() => true));
  vi.spyOn(console, 'log').mockImplementation(() => {});
});

afterEach(() => {
  controllers.forEach((controller) => controller.dispose());
  vi.clearAllTimers();
  vi.useRealTimers();
  localStorage.clear();
  document.body.replaceChildren();
  document.body.removeAttribute('data-active-direction');
  document.documentElement.style.removeProperty('color-scheme');
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function mountBoard({ axiosOverrides = {} } = {}) {
  const socket = {
    on: vi.fn(),
    emit: vi.fn(),
    connect: vi.fn(),
    disconnect: vi.fn(),
    removeAllListeners: vi.fn(),
  };
  const axios = {
    get: vi.fn(),
    post: vi.fn().mockResolvedValue({ data: {} }),
    ...axiosOverrides,
  };
  const controller = createController(createOptions, {
    socket,
    axios,
    room: 'TEST',
    role: 'across',
  });
  controllers.push(controller);
  const { app } = controller;
  app.currentPuzzleMetadata = { ...metadata };
  app.crossword = sampleEntries();
  app.init();
  app.grid.forEach((row, r) =>
    row.forEach((value, c) => {
      if (value === null) return;
      const cell = document.createElement('div');
      cell.className = 'grid-cell';
      const input = document.createElement('input');
      input.dataset.coordinate = `${r},${c}`;
      cell.append(input);
      document.body.append(cell);
      app.setRef(`input-${r}-${c}`, input);
    }),
  );
  return { app, controller, socket, axios };
}

function keyEvent(key, { shiftKey = false, target = document.body } = {}) {
  return {
    key,
    shiftKey,
    target,
    preventDefault: vi.fn(),
    stopPropagation: vi.fn(),
  };
}

function inputAt(app, row, col) {
  return app.$refs[`input-${row}-${col}`][0];
}

describe('click-to-toggle Across <-> Down', () => {
  it('toggles direction when clicking the currently selected intersection cell again', () => {
    const { app } = mountBoard();
    expect(app.selectedCell).toBeNull();
    expect(app.direction).toBe('across');

    app.handle_grid_cell_click(0, 0);
    expect(app.direction).toBe('across');
    expect(app.activeDirection).toBe('across');
    expect(app.activeClueNumber).toBe(1);
    expect(app.selectedCell).toEqual({ row: 0, col: 0 });

    app.handle_grid_cell_click(0, 0);
    expect(app.direction).toBe('down');
    expect(app.activeDirection).toBe('down');
    expect(app.activeClueNumber).toBe(1);
    expect(app.selectedCell).toEqual({ row: 0, col: 0 });

    app.handle_grid_cell_click(0, 0);
    expect(app.direction).toBe('across');
    expect(app.activeDirection).toBe('across');
  });

  it('does not toggle direction when clicking a different cell, including after typing advances the cursor', () => {
    const { app } = mountBoard();

    // Mirrors the E2E flow: click clue -> type 'x' (advances to 0,1) -> click (0,0)
    app.handle_clue_click({}, app.getEntryByClueNumber(1, 'across'));
    expect(app.selectedCell).toEqual({ row: 0, col: 0 });

    app.handle_crossword_cell_keydown(keyEvent('x'), 0, 0);
    expect(app.selectedCell).toEqual({ row: 0, col: 1 });

    app.handle_grid_cell_click(0, 0);
    expect(app.direction).toBe('across');
    expect(app.activeDirection).toBe('across');
    expect(app.selectedCell).toEqual({ row: 0, col: 0 });
  });

  it('falls back to the opposite direction on single-direction cells and stays there on repeat click', () => {
    const { app } = mountBoard();
    app.direction = 'across';

    // (1, 0) only belongs to 1-Down
    app.handle_grid_cell_click(1, 0);
    expect(app.direction).toBe('down');
    expect(app.activeClueNumber).toBe(1);
    expect(app.activeDirection).toBe('down');
    expect(app.selectedCell).toEqual({ row: 1, col: 0 });

    // Repeating click on (1, 0) cannot switch to Across because none exists there
    app.handle_grid_cell_click(1, 0);
    expect(app.direction).toBe('down');
    expect(app.activeDirection).toBe('down');
  });

  it('resets selectedCell on init and tracks handle_cell_click', () => {
    const { app } = mountBoard();
    const across1 = app.getEntryByClueNumber(1, 'across');
    app.handle_cell_click(keyEvent(''), across1, 2);
    expect(app.selectedCell).toEqual({ row: 0, col: 2 });

    app.init();
    expect(app.selectedCell).toBeNull();
  });
});

describe('Space toggles Across <-> Down on non-rebus cells', () => {
  it('toggles direction on non-rebus cells and prevents default input', () => {
    const { app } = mountBoard();
    const event = keyEvent(' ', { target: inputAt(app, 0, 0) });

    app.handle_crossword_cell_keydown(event, 0, 0);
    expect(event.preventDefault).toHaveBeenCalledTimes(1);
    expect(app.showRebusMenu).toBe(false);
    expect(app.direction).toBe('down');
    expect(app.activeDirection).toBe('down');
    expect(app.activeClueNumber).toBe(1);
    expect(app.selectedCell).toEqual({ row: 0, col: 0 });

    app.handle_crossword_cell_keydown(event, 0, 0);
    expect(app.direction).toBe('across');
    expect(app.activeDirection).toBe('across');
  });

  it('keeps the only valid direction when pressing Space on a non-intersection cell', () => {
    const { app } = mountBoard();
    app.handle_grid_cell_click(1, 0); // 1-Down only
    const event = keyEvent(' ', { target: inputAt(app, 1, 0) });

    app.handle_crossword_cell_keydown(event, 1, 0);
    expect(event.preventDefault).toHaveBeenCalledTimes(1);
    expect(app.direction).toBe('down');
    expect(app.activeDirection).toBe('down');
  });

  it('still opens the rebus menu when Space is pressed on a rebus cell', () => {
    const { app, controller } = mountBoard();
    app.getCell(0, 0).is_rebus = true;
    const editor = document.createElement('input');
    editor.className = 'rebus-context-menu-input';
    document.body.append(editor);

    const event = keyEvent(' ', { target: inputAt(app, 0, 0) });
    app.handle_crossword_cell_keydown(event, 0, 0);
    controller.flush();

    expect(event.preventDefault).toHaveBeenCalledTimes(1);
    expect(app.showRebusMenu).toBe(true);
    expect(app.direction).toBe('across');
    expect(document.activeElement).toBe(editor);
  });
});

describe('Tab and Shift+Tab clue navigation', () => {
  it('steps through sorted Across then Down clues and wraps around in both directions', () => {
    const { app } = mountBoard();
    app.handle_grid_cell_click(0, 0); // 1-Across
    expect([app.activeDirection, app.activeClueNumber]).toEqual(['across', 1]);

    // Order is: 1-Across -> 3-Across -> 1-Down -> 2-Down -> 1-Across
    const tab = keyEvent('Tab');
    app.handle_crossword_cell_keydown(tab, 0, 0);
    expect(tab.preventDefault).toHaveBeenCalledTimes(1);
    expect([app.direction, app.activeDirection, app.activeClueNumber]).toEqual([
      'across',
      'across',
      3,
    ]);
    expect(app.selectedCell).toEqual({ row: 2, col: 0 });
    expect(document.activeElement).toBe(inputAt(app, 2, 0));

    app.handle_crossword_cell_keydown(keyEvent('Tab'), 2, 0);
    expect([app.activeDirection, app.activeClueNumber]).toEqual(['down', 1]);
    expect(app.selectedCell).toEqual({ row: 0, col: 0 });

    app.handle_crossword_cell_keydown(keyEvent('Tab'), 0, 0);
    expect([app.activeDirection, app.activeClueNumber]).toEqual(['down', 2]);
    expect(app.selectedCell).toEqual({ row: 0, col: 2 });

    // Wrap from last Down back to first Across
    app.handle_crossword_cell_keydown(keyEvent('Tab'), 0, 2);
    expect([app.activeDirection, app.activeClueNumber]).toEqual(['across', 1]);

    // Shift+Tab wraps backward from first Across to last Down
    const shiftTab = keyEvent('Tab', { shiftKey: true });
    app.handle_crossword_cell_keydown(shiftTab, 0, 0);
    expect(shiftTab.preventDefault).toHaveBeenCalledTimes(1);
    expect([app.activeDirection, app.activeClueNumber]).toEqual(['down', 2]);
    expect(document.activeElement).toBe(inputAt(app, 0, 2));
  });

  it('prefers unsolved clues and falls back to immediate neighbor when all clues are solved', () => {
    const { app } = mountBoard();
    app.handle_grid_cell_click(0, 0); // 1-Across
    app.completedWords.add('across-3');

    // Skips solved 3-Across and lands on 1-Down
    app.stepClue(1);
    expect([app.activeDirection, app.activeClueNumber]).toEqual(['down', 1]);

    // Mark every clue completed: Tab still steps to the immediate next entry (2-Down)
    app.completedWords.add('across-1');
    app.completedWords.add('down-1');
    app.completedWords.add('down-2');

    app.stepClue(1);
    expect([app.activeDirection, app.activeClueNumber]).toEqual(['down', 2]);

    app.stepClue(-1);
    expect([app.activeDirection, app.activeClueNumber]).toEqual(['down', 1]);
  });

  it('skips leading filled squares in the target clue and falls back to start cell when all filled', () => {
    const { app } = mountBoard();
    app.handle_grid_cell_click(0, 0); // 1-Across
    // Pre-fill first two squares of 3-Across (row 2: D, O, '')
    app.grid[2][0] = 'D';
    app.grid[2][1] = 'O';

    app.stepClue(1);
    expect([app.activeDirection, app.activeClueNumber]).toEqual(['across', 3]);
    expect(app.selectedCell).toEqual({ row: 2, col: 2 });
    expect(document.activeElement).toBe(inputAt(app, 2, 2));

    // Fill every square of 1-Down -> should focus its start cell (0, 0)
    app.grid[0][0] = 'C';
    app.grid[1][0] = 'A';
    app.grid[2][0] = 'D';

    app.stepClue(1);
    expect([app.activeDirection, app.activeClueNumber]).toEqual(['down', 1]);
    expect(app.selectedCell).toEqual({ row: 0, col: 0 });
    expect(document.activeElement).toBe(inputAt(app, 0, 0));
  });
});

describe('Saturday and Sunday weekday support', () => {
  it('includes Saturday and Sunday in weekdayOptions while keeping Mon-Fri cache stock intact', () => {
    const { app } = mountBoard();
    expect(app.weekdayOptions).toEqual([
      { value: 'monday', label: 'Monday' },
      { value: 'tuesday', label: 'Tuesday' },
      { value: 'wednesday', label: 'Wednesday' },
      { value: 'thursday', label: 'Thursday' },
      { value: 'friday', label: 'Friday' },
      { value: 'saturday', label: 'Saturday' },
      { value: 'sunday', label: 'Sunday' },
    ]);
    expect(Object.keys(app.cachedCrosswordsCount)).toEqual([
      'monday',
      'tuesday',
      'wednesday',
      'thursday',
      'friday',
    ]);
  });

  it('loads Saturday and Sunday puzzles online cleanly without corrupting cache tracking', async () => {
    const saturdayPuzzle = {
      metadata: { date: '260829', title: 'Sat', authors: ['A'], width: 3, height: 3 },
      entries: sampleEntries(),
    };
    const sundayPuzzle = {
      metadata: { date: '260830', title: 'Sun', authors: ['B'], width: 3, height: 3 },
      entries: sampleEntries(),
    };
    // Prevent background Mon-Fri refill from firing extra GETs during the test
    localStorage.setItem('lastCachingTime', String(Date.now()));
    const { app, axios } = mountBoard({
      axiosOverrides: {
        get: vi.fn(async (url) => {
          if (url.endsWith('/random_crossword/saturday')) return { data: saturdayPuzzle };
          if (url.endsWith('/random_crossword/sunday')) return { data: sundayPuzzle };
          return { data: { completed: false } };
        }),
      },
    });

    await app.loadCrossword('saturday');
    expect(axios.get).toHaveBeenCalledWith(`${window.location.origin}/random_crossword/saturday`);
    expect(app.currentPuzzleMetadata.title).toBe('Sat');
    expect(app.selectedWeekday).toBe('saturday');
    expect(app.lastLoadedWeekday).toBe('saturday');
    expect('saturday' in app.activeCaching).toBe(false);

    await app.loadCrossword('sunday');
    expect(axios.get).toHaveBeenCalledWith(`${window.location.origin}/random_crossword/sunday`);
    expect(app.currentPuzzleMetadata.title).toBe('Sun');
    expect(app.selectedWeekday).toBe('sunday');
    expect(app.lastLoadedWeekday).toBe('sunday');

    // fillCache on weekend day is a safe no-op
    await app.fillCache('saturday', 5);
    expect('saturday' in app.activeCaching).toBe(false);
  });

  it('shows a non-blocking warning notice when loading Saturday offline with no cache', async () => {
    const { app } = mountBoard();
    app.isOffline = true;

    await app.loadCrossword('saturday');

    expect(alert).not.toHaveBeenCalled();
    expect(app.notice).toEqual({
      text: 'No cached saturday crosswords available. Please connect to the internet to download new puzzles.',
      tone: 'warning',
    });
  });
});

describe('in-app notices replacing alert()', () => {
  it('shows notices with tone, auto-dismisses after 4500ms, and supports manual dismissal', () => {
    const { app } = mountBoard();

    app.showNotice('First message');
    expect(app.notice).toEqual({ text: 'First message', tone: 'info' });

    vi.advanceTimersByTime(3000);
    app.showNotice('Second message', 'warning');
    expect(app.notice).toEqual({ text: 'Second message', tone: 'warning' });

    // Original timer was replaced, so 2000ms later the second notice is still visible
    vi.advanceTimersByTime(2000);
    expect(app.notice).toEqual({ text: 'Second message', tone: 'warning' });

    vi.advanceTimersByTime(2500);
    expect(app.notice).toBeNull();

    app.showNotice('Dismiss me', 'error');
    app.dismissNotice();
    expect(app.notice).toBeNull();
    expect(app.noticeTimer).toBeNull();
  });

  it('uses notices instead of alert() across error and status paths', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const { app } = mountBoard({
      axiosOverrides: {
        get: vi.fn().mockRejectedValue(new Error('network down')),
        post: vi.fn().mockRejectedValue(new Error('network down')),
      },
    });

    app.isCachingInProgress = true;
    await app.manuallyStartCaching();
    expect(app.notice).toEqual({ text: 'Caching is already in progress!', tone: 'info' });

    await app.populateSolvedPuzzlesList();
    expect(app.notice).toEqual({
      text: 'Unable to load completed puzzles. Please make sure the server is running.',
      tone: 'error',
    });

    await app.startMultiplayerSession();
    expect(app.notice).toEqual({
      text: 'Failed to start multiplayer session.',
      tone: 'error',
    });

    await app.createHotspot();
    expect(app.notice).toEqual({
      text: 'Failed to open system settings.',
      tone: 'error',
    });

    app.currentPuzzleMetadata = null;
    expect(await app.markCurrentPuzzleAsComplete()).toBe(false);
    expect(app.notice).toEqual({
      text: 'No puzzle loaded to mark as complete.',
      tone: 'warning',
    });

    expect(alert).not.toHaveBeenCalled();
  });
});

describe('beforeUnmount cleanup and celebration lifecycle', () => {
  it('removes online/offline/click listeners and clears pending timers in beforeUnmount', () => {
    const removeWindowListener = vi.spyOn(window, 'removeEventListener');
    const removeDocumentListener = vi.spyOn(document, 'removeEventListener');
    const clearTimeoutSpy = vi.fn(clearTimeout);
    const clearIntervalSpy = vi.fn(clearInterval);

    const options = createOptions({
      axios: { get: vi.fn(), post: vi.fn() },
      socket: { on: vi.fn(), emit: vi.fn() },
      setTimeout,
      clearTimeout: clearTimeoutSpy,
      setInterval,
      clearInterval: clearIntervalSpy,
      requestAnimationFrame,
      cancelAnimationFrame,
    });

    const app = {
      ...options.data(),
    };
    for (const [name, fn] of Object.entries(options.methods)) {
      app[name] = fn.bind(app);
    }

    app.startTimer();
    app.showNotice('Temporary notice');
    app.celebrateCompletion();
    expect(app.showFireworks).toBe(true);
    expect(app.noticeTimer).not.toBeNull();
    expect(app.fireworksTimeout).not.toBeNull();

    options.beforeUnmount.call(app);

    expect(removeWindowListener).toHaveBeenCalledWith('online', app.handleOnlineStatus);
    expect(removeWindowListener).toHaveBeenCalledWith('offline', app.handleOnlineStatus);
    expect(removeDocumentListener).toHaveBeenCalledWith('click', app.handleDocumentClick);
    expect(app.timerInterval).toBeNull();
    expect(app.noticeTimer).toBeNull();
    expect(app.fireworksTimeout).toBeNull();
    expect(clearTimeoutSpy).toHaveBeenCalledTimes(2);
    expect(clearIntervalSpy).toHaveBeenCalledTimes(1);
  });

  it('prunes legacy #fireworks-canvas fields and methods while keeping celebration auto-hide working', () => {
    const { app } = mountBoard();
    expect('fireworks' in app).toBe(false);
    expect('fireworksAnimationId' in app).toBe(false);
    expect(app.launchFireworksSequence).toBeUndefined();
    expect(app.launchFirework).toBeUndefined();
    expect(app.animateFireworks).toBeUndefined();
    expect(app.createExplosion).toBeUndefined();
    expect(app.hexToRgb).toBeUndefined();

    app.celebrateCompletion();
    expect(app.showFireworks).toBe(true);
    vi.advanceTimersByTime(9000);
    expect(app.showFireworks).toBe(false);
    expect(app.fireworksTimeout).toBeNull();
  });
});
