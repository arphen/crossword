// @vitest-environment jsdom
import React, { act, useLayoutEffect, useSyncExternalStore } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createOptions as desktopOptions } from './behavior/desktop';
import { createController } from './controller';
import CrosswordView, {
  displayedPuzzleWeekday,
  renderClueSurface,
} from './CrosswordView';

const boxes = (answer) => [...answer].map((letters) => ({ letters }));
const sampleEntries = () => [
  {
    clue_number: 1,
    clue_text: 'Feline pet',
    direction: 'across',
    start_x: 0,
    start_y: 0,
    characters: boxes('CAT'),
  },
  {
    clue_number: 1,
    clue_text: 'Vehicle',
    direction: 'down',
    start_x: 0,
    start_y: 0,
    characters: boxes('CAR'),
  },
  {
    clue_number: 2,
    clue_text: 'Beverage',
    direction: 'down',
    start_x: 2,
    start_y: 0,
    characters: boxes('TEA'),
  },
];

let hosts = [];
let roots = [];
let controllers = [];

beforeEach(() => {
  hosts = [];
  roots = [];
  controllers = [];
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
  for (const root of roots.splice(0).reverse()) {
    await act(async () => {
      root.unmount();
    });
  }
  controllers.splice(0).forEach((controller) => controller.dispose());
  for (const host of hosts.splice(0).reverse()) host.remove();
  document.body.replaceChildren();
  vi.unstubAllGlobals();
});

async function mountCrossword() {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  const socket = {
    on: vi.fn(),
    emit: vi.fn(),
    connect: vi.fn(),
    disconnect: vi.fn(),
    removeAllListeners: vi.fn(),
  };
  const axios = {
    get: vi.fn(async () => ({ data: { entries: [] } })),
    post: vi.fn(async () => ({ data: {} })),
  };
  const controller = createController(desktopOptions, {
    socket,
    axios,
    room: 'TEST',
    role: 'across',
  });
  controllers.push(controller);
  const { app } = controller;
  app.currentPuzzleMetadata = {
    date: '260829',
    title: 'Synthetic fixture',
    authors: ['Test Author'],
    width: 3,
    height: 3,
  };
  app.crossword = sampleEntries();
  const log = vi.spyOn(console, 'log').mockImplementation(() => {});
  await act(async () => {
    app.init();
  });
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
  await act(async () => {
    root.render(<View />);
  });
  return { host, app, controller };
}

it('uses the personal recipe label when the future route supplies one', () => {
  const app = { getCurrentDayName: vi.fn(() => 'Monday') };
  expect(displayedPuzzleWeekday(app, 'Wednesday')).toBe('Wednesday');
  expect(app.getCurrentDayName).not.toHaveBeenCalled();
});

it('keeps the daily solver weekday derived from its puzzle date', () => {
  const app = { getCurrentDayName: vi.fn(() => 'Monday') };
  expect(displayedPuzzleWeekday(app)).toBe('Monday');
  expect(app.getCurrentDayName).toHaveBeenCalledOnce();
});

it('annotates clue grammar signals without rewriting the source surface', () => {
  const parts = renderClueSurface(
    'Say "hello"? [sound] ___, briefly (pl.) past tense',
    true,
  );
  const signals = parts.filter((part) => React.isValidElement(part));

  expect(signals.map((part) => part.props['data-clue-signal'])).toEqual([
    'quote',
    'question',
    'bracket',
    'blank',
    'abbreviation',
    'plural',
    'tense',
  ]);
  expect(signals[0].props.children).toBe('"hello"');
  expect(signals[0].props.tabIndex).toBe(0);
  expect(signals[0].props['aria-label']).toContain('Quotation');
  expect(signals[0].props.title).toContain('Quotation');
});

it('does not read two possessives as a quotation', () => {
  expect(renderClueSurface("Bach's and Bernini's style", true)).toEqual([
    "Bach's and Bernini's style",
  ]);
});

it('annotates straight and curly single-quote clue surfaces', () => {
  const parts = renderClueSurface(
    "'___ the knot' (Spoken equivalent) · ‘A sugary ___’",
    true,
  );
  const signals = parts.filter((part) => React.isValidElement(part));

  expect(signals.map((part) => part.props['data-clue-signal'])).toEqual([
    'quote',
    'quote',
  ]);
  expect(signals[0].props.children).toBe("'___ the knot'");
  expect(signals[1].props.children).toBe('‘A sugary ___’');
});

it('annotates the shared ellipsis fill markers as blanks', () => {
  const parts = renderClueSurface('Once upon a … · Ready, set, ...', true);
  const signals = parts.filter((part) => React.isValidElement(part));

  expect(signals.map((part) => part.props['data-clue-signal'])).toEqual([
    'blank',
    'blank',
  ]);
  expect(signals.map((part) => part.props.children)).toEqual(['…', '...']);
});

it('leaves daily clue text untouched when annotation is disabled', () => {
  const text = 'Capital of Ghana?';
  expect(renderClueSurface(text)).toBe(text);
});

it('renders a single empty message in Solved Puzzles modal when none are solved', async () => {
  const { host, app } = await mountCrossword();
  await act(async () => {
    app.openSolvedModal();
  });

  const dialog = host.querySelector('.modal-content[role="dialog"]');
  expect(dialog).not.toBeNull();
  expect(dialog.getAttribute('aria-modal')).toBe('true');
  expect(dialog.getAttribute('aria-labelledby')).toBe('solved-modal-title');
  expect(host.querySelector('#solved-modal-title')?.textContent).toBe(
    'Solved Puzzles',
  );

  const paragraphs = host.querySelectorAll('.modal-body p');
  expect(paragraphs).toHaveLength(1);
  expect(paragraphs[0].className).toBe('modal-empty');
  expect(paragraphs[0].textContent).toBe(
    "You haven't solved any puzzles yet!",
  );
  expect(host.querySelectorAll('.solved-day-section')).toHaveLength(0);

  // When a single weekday has solved entries, only that weekday section renders.
  await act(async () => {
    app.solvedPuzzlesList = {
      ...app.solvedPuzzlesList,
      monday: [
        {
          id: '260824',
          title: 'Monday Starter',
          authors: ['Ada'],
          score: 100,
          timeTaken: 95,
          dateSolved: '2026-08-24T12:00:00Z',
        },
      ],
    };
  });
  expect(host.querySelectorAll('.modal-empty')).toHaveLength(0);
  expect(host.querySelectorAll('.solved-day-section')).toHaveLength(1);
  expect(host.querySelector('.solved-day-section h3')?.textContent).toBe(
    'Monday (1)',
  );
  // Finished before points were kept: its old number is named as such.
  expect(host.querySelector('.puzzle-stats .stat').textContent).toBe('Old score: 100');
});

it('dismisses open modals and the rebus menu on Escape', async () => {
  const { host, app } = await mountCrossword();

  await act(async () => {
    app.showSolvedModal = true;
  });
  expect(host.querySelector('#solved-modal-title')).not.toBeNull();
  await act(async () => {
    window.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape' }));
  });
  expect(app.showSolvedModal).toBe(false);
  expect(host.querySelector('#solved-modal-title')).toBeNull();

  await act(async () => {
    app.showCacheModal = true;
  });
  expect(host.querySelector('#cache-modal-title')).not.toBeNull();
  await act(async () => {
    window.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape' }));
  });
  expect(app.showCacheModal).toBe(false);
  expect(host.querySelector('#cache-modal-title')).toBeNull();

  await act(async () => {
    app.showMultiplayerModal = true;
  });
  expect(host.querySelector('#multiplayer-modal-title')).not.toBeNull();
  await act(async () => {
    window.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape' }));
  });
  expect(app.showMultiplayerModal).toBe(false);
  expect(host.querySelector('#multiplayer-modal-title')).toBeNull();

  await act(async () => {
    app.showRebusMenu = true;
    app.rebusMenuCell = { row: 0, col: 0 };
  });
  expect(host.querySelector('.rebus-context-menu')).not.toBeNull();
  await act(async () => {
    window.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape' }));
  });
  expect(app.showRebusMenu).toBe(false);
  expect(host.querySelector('.rebus-context-menu')).toBeNull();
});

it('reflects aria-pressed and toggles label Check <-> Clear on #check-all', async () => {
  const { host } = await mountCrossword();
  const checkButton = host.querySelector('#check-all');
  expect(checkButton).not.toBeNull();
  expect(checkButton.getAttribute('aria-pressed')).toBe('false');
  expect(checkButton.getAttribute('title')).toBe('Check all');
  expect(checkButton.querySelector('span')?.textContent).toBe('Check');

  await act(async () => {
    checkButton.click();
  });
  expect(checkButton.getAttribute('aria-pressed')).toBe('true');
  expect(checkButton.getAttribute('title')).toBe('Clear check marks');
  expect(checkButton.querySelector('span')?.textContent).toBe('Clear');

  await act(async () => {
    checkButton.click();
  });
  expect(checkButton.getAttribute('aria-pressed')).toBe('false');
  expect(checkButton.getAttribute('title')).toBe('Check all');
  expect(checkButton.querySelector('span')?.textContent).toBe('Check');
});

it('renders app.notice in a dismissible quiet-glass toast', async () => {
  const { host, app } = await mountCrossword();
  expect(host.querySelector('.notice-toast')).toBeNull();

  await act(async () => {
    app.notice = { text: 'Offline cache refreshed.', tone: 'warning' };
  });

  const toast = host.querySelector('.notice-toast');
  expect(toast).not.toBeNull();
  expect(toast.getAttribute('data-tone')).toBe('warning');
  expect(toast.getAttribute('role')).toBe('status');
  expect(toast.textContent).toContain('Offline cache refreshed.');

  await act(async () => {
    toast.querySelector('.notice-toast-close').click();
  });
  expect(app.notice).toBeNull();
  expect(host.querySelector('.notice-toast')).toBeNull();
});

it('preserves grid rendering across timer ticks and immediately reflects typed letters', async () => {
  const { host, app } = await mountCrossword();
  const cellInput = host.querySelector('input[data-row="0"][data-cell="0"]');
  expect(cellInput).not.toBeNull();
  expect(cellInput.value).toBe('');

  await act(async () => {
    app.timer = 65;
  });
  expect(host.querySelector('.stat-time .stat-value')?.textContent).toBe(
    '1:05',
  );
  // Same live input DOM node remains mounted across timer ticks.
  expect(host.querySelector('input[data-row="0"][data-cell="0"]')).toBe(
    cellInput,
  );

  // Typing immediately updates both the grid input and the corresponding clue box.
  await act(async () => {
    app.grid[0][0] = 'C';
    app.$forceUpdate();
  });
  expect(
    host.querySelector('input[data-row="0"][data-cell="0"]')?.value,
  ).toBe('C');
  expect(
    host.querySelector('#across .state[data-cell="0,0"]')?.textContent,
  ).toBe('C');
});

it('auto-scrolls the active clue list when the active clue is outside its viewport', async () => {
  const { host, app } = await mountCrossword();
  const acrossList = host.querySelector('#across');
  const row = acrossList.querySelector('li[data-entry="across-1"]');
  expect(row).not.toBeNull();

  Object.defineProperty(acrossList, 'clientHeight', {
    value: 400,
    configurable: true,
  });
  Object.defineProperty(row, 'offsetTop', { value: 600, configurable: true });
  Object.defineProperty(row, 'offsetHeight', { value: 100, configurable: true });
  const scrollTo = vi.fn(({ top }) => {
    acrossList.scrollTop = top;
  });
  acrossList.scrollTo = scrollTo;

  await act(async () => {
    app.activeClueNumber = 1;
    app.activeDirection = 'across';
  });

  expect(scrollTo).toHaveBeenCalledOnce();
  expect(acrossList.scrollTop).toBeGreaterThan(0);
});
