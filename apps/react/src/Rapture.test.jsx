// @vitest-environment jsdom
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { Finale } from './Rapture';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const app = { score: 95, checksUsed: 1, revealsUsed: 0, timer: 60, formatTime: String, points: 10, bestCombo: 3 };
const origin = { x: 40, y: 60 };
let host;
let root;
let bus;

beforeEach(() => {
  host = document.body.appendChild(document.createElement('div'));
  root = createRoot(host);
  bus = { emit: vi.fn() };
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
});
const render = (overrides = {}) => act(() => root.render(<Finale app={{ ...app, ...overrides }} bus={bus} origin={origin} />));

it('starts the show once from the last notch, however often the board renders', () => {
  render();
  render({ timer: 61 });
  expect(bus.emit.mock.calls).toEqual([[{ type: 'finale', origin, grade: 'flawless' }]]);
});

it('calls the show off when the card is dismissed', () => {
  render();
  act(() => host.querySelector('.finale-card').click());
  expect(host.querySelector('.finale')).toBeNull();
  expect(bus.emit).toHaveBeenLastCalledWith({ type: 'finale-end' });
  expect(bus.emit).toHaveBeenCalledTimes(2);
});
