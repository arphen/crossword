// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createController } from '../controller';
import { createOptions } from './desktop';

const DAYS = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday'];

// 231024 is a Tuesday, 231026 a Thursday.
const puzzle = (date) => ({
  metadata: { date, title: `Title ${date}`, authors: ['Author'] },
  entries: [
    { clue_number: 1, clue_text: 'Across fixture', direction: 'across', start_x: 0, start_y: 0, characters: [{ letters: 'A' }, { letters: 'B' }, { letters: 'C' }] },
    { clue_number: 1, clue_text: 'Down fixture', direction: 'down', start_x: 0, start_y: 0, characters: [{ letters: 'A' }, { letters: 'X' }, { letters: 'C' }] },
  ],
});

function linkingApp(axios, overrides = {}) {
  const { methods } = createOptions({ axios, socket: {}, setTimeout, clearTimeout, setInterval, clearInterval, requestAnimationFrame, cancelAnimationFrame });
  const app = {
    baseUrl: 'http://test',
    isOffline: false,
    puzzleLinks: true,
    cachedCrosswordsCount: Object.fromEntries(DAYS.map((day) => [day, 0])),
    completedWords: new Set(),
    currentPuzzleMetadata: null,
    selectedWeekday: 'monday',
    lastLoadedWeekday: 'monday',
    ...overrides,
  };
  for (const [name, method] of Object.entries(methods)) {
    if (!(name in app)) app[name] = method.bind(app);
  }
  return app;
}

const controllers = [];

beforeEach(() => {
  localStorage.clear();
  window.history.replaceState(null, '', '/');
  vi.stubGlobal('alert', vi.fn());
  vi.spyOn(console, 'log').mockImplementation(() => {});
});

afterEach(() => {
  controllers.splice(0).forEach((controller) => controller.dispose());
  window.history.replaceState(null, '', '/');
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it('opens a linked puzzle from the offline stock without the network', async () => {
  const axios = { get: vi.fn(), post: vi.fn() };
  const app = linkingApp(axios, { init: vi.fn() });
  localStorage.setItem('crosswords_tuesday', JSON.stringify([puzzle('231017'), puzzle('231024')]));

  expect(await app.loadLinkedCrossword('231024')).toBe(true);

  expect(axios.get).not.toHaveBeenCalled();
  expect(app.currentPuzzleMetadata.date).toBe('231024');
  expect(app.selectedWeekday).toBe('tuesday');
  expect(app.init).toHaveBeenCalledTimes(1);
});

it('fetches a linked puzzle by date, even one already solved', async () => {
  localStorage.setItem('solved_thursday', JSON.stringify([{ id: '231026' }]));
  const axios = { get: vi.fn(async () => ({ data: puzzle('231026') })), post: vi.fn() };
  const app = linkingApp(axios, { init: vi.fn() });

  expect(await app.loadLinkedCrossword('231026')).toBe(true);

  expect(axios.get).toHaveBeenCalledWith('http://test/crossword_by_date/231026');
  expect(app.currentPuzzleMetadata.date).toBe('231026');
  expect(app.selectedWeekday).toBe('thursday');
  expect(app.lastLoadedWeekday).toBe('thursday');
});

it('falls back to a fresh puzzle when the link cannot be honoured', async () => {
  vi.spyOn(console, 'error').mockImplementation(() => {});
  const axios = { get: vi.fn(async () => { throw new Error('400'); }), post: vi.fn() };
  const app = linkingApp(axios, { init: vi.fn(), loadCrossword: vi.fn(), selectedWeekday: 'friday' });

  expect(await app.loadLinkedCrossword('999999')).toBe(false);

  expect(app.loadCrossword).toHaveBeenCalledWith('friday');
  expect(app.init).not.toHaveBeenCalled();
});

it('writes the loaded puzzle into the URL, keeping the rest of it', () => {
  window.history.replaceState(null, '', '/?gpu=1#board');
  const app = linkingApp({ get: vi.fn(), post: vi.fn() }, { currentPuzzleMetadata: { date: '231026' } });

  app.syncPuzzleLink();

  expect(window.location.search).toBe('?gpu=1&puzzle=231026');
  expect(window.location.hash).toBe('#board');
  expect(app.puzzleLink()).toBe(window.location.href);
});

it('leaves the URL alone where links are off or the puzzle has no id', () => {
  const off = linkingApp({ get: vi.fn(), post: vi.fn() }, { puzzleLinks: false, currentPuzzleMetadata: { date: '231026' } });
  off.syncPuzzleLink();
  expect(off.puzzleLink()).toBeNull();
  const unnamed = linkingApp({ get: vi.fn(), post: vi.fn() }, { currentPuzzleMetadata: { date: 'date-1' } });
  unnamed.syncPuzzleLink();
  expect(unnamed.puzzleLink()).toBeNull();
  expect(window.location.search).toBe('');
});

function startSolver(axios) {
  const socket = { on: vi.fn(), emit: vi.fn(), connect: vi.fn(), disconnect: vi.fn(), removeAllListeners: vi.fn() };
  const controller = createController(createOptions, { socket, axios, room: 'TEST', role: 'across' });
  controllers.push(controller);
  controller.start();
  return controller.app;
}

it('starts on the puzzle the page URL names', async () => {
  window.history.replaceState(null, '', '/?puzzle=231026');
  const axios = { get: vi.fn(async () => ({ data: puzzle('231026') })), post: vi.fn() };

  const app = startSolver(axios);
  await vi.waitFor(() => expect(app.crossword).toHaveLength(2));

  expect(axios.get).toHaveBeenCalledWith(`${window.location.origin}/crossword_by_date/231026`);
  expect(axios.get).not.toHaveBeenCalledWith(expect.stringContaining('/random_crossword/'));
  expect(app.currentPuzzleMetadata.date).toBe('231026');
  expect(window.location.search).toBe('?puzzle=231026');
});

it('names a random puzzle in the URL once it is on the board', async () => {
  const axios = {
    get: vi.fn(async (url) => (url.includes('/random_crossword/') ? { data: puzzle('231023') } : { data: { completed: false } })),
    post: vi.fn(),
  };

  const app = startSolver(axios);
  await vi.waitFor(() => expect(app.crossword).toHaveLength(2));

  expect(window.location.search).toBe('?puzzle=231023');
});
