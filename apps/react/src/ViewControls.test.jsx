// @vitest-environment jsdom
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import ViewControls from './ViewControls.jsx';
import { VIEW_DEFAULTS } from './viewSettings.js';

let hosts = [];
let roots = [];

beforeEach(() => {
  hosts = [];
  roots = [];
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
});

afterEach(async () => {
  for (const root of roots.splice(0).reverse()) {
    await act(async () => {
      root.unmount();
    });
  }
  for (const host of hosts.splice(0).reverse()) {
    host.remove();
  }
  document.body.replaceChildren();
  vi.unstubAllGlobals();
});

async function mountControls({
  settings = VIEW_DEFAULTS,
  onChange = vi.fn(),
  onReset = vi.fn(),
} = {}) {
  const host = document.createElement('div');
  document.body.append(host);
  hosts.push(host);
  const root = createRoot(host);
  roots.push(root);
  await act(async () => {
    root.render(
      <ViewControls
        settings={settings}
        onChange={onChange}
        onReset={onReset}
      />,
    );
  });
  return {
    host,
    root,
    onChange,
    onReset,
    details: () => host.querySelector('[data-testid="view-cluster"]'),
    summary: () => host.querySelector('.view-cluster-summary'),
  };
}

async function openCluster(summary) {
  await act(async () => {
    summary.click();
    // jsdom queues the native toggle event on a macrotask after flipping details.open.
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

it('opens on summary click, stays open on inside click, and closes on outside pointerdown', async () => {
  const outside = document.createElement('button');
  outside.type = 'button';
  outside.textContent = 'Outside';
  document.body.append(outside);

  const { host, details, summary } = await mountControls();
  expect(details().open).toBe(false);

  await openCluster(summary());
  expect(details().open).toBe(true);

  const panel = host.querySelector('.view-cluster-panel');
  await act(async () => {
    panel.dispatchEvent(new window.MouseEvent('pointerdown', { bubbles: true }));
    panel.click();
  });
  expect(details().open).toBe(true);

  await act(async () => {
    outside.dispatchEvent(
      new window.MouseEvent('pointerdown', { bubbles: true }),
    );
  });
  expect(details().open).toBe(false);
});

it('closes on Escape and restores focus to the summary control', async () => {
  const { host, details, summary } = await mountControls();
  await openCluster(summary());
  expect(details().open).toBe(true);

  const firstChoice = host.querySelector('.view-choice');
  firstChoice.focus();
  expect(document.activeElement).toBe(firstChoice);

  await act(async () => {
    document.dispatchEvent(
      new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }),
    );
  });
  expect(details().open).toBe(false);
  expect(document.activeElement).toBe(summary());
});

it('calls onChange with updated setting and onReset on clicking Reset to defaults', async () => {
  const { host, onChange, onReset, summary } = await mountControls();
  await openCluster(summary());

  const dimButton = [...host.querySelectorAll('.view-choice')].find(
    (button) => button.textContent === 'Dim',
  );
  expect(dimButton).toBeDefined();
  await act(async () => {
    dimButton.click();
  });
  expect(onChange).toHaveBeenCalledWith({ ...VIEW_DEFAULTS, luma: 'dim' });

  const resetButton = host.querySelector('.view-reset');
  expect(resetButton.textContent).toBe('Reset to defaults');
  await act(async () => {
    resetButton.click();
  });
  expect(onReset).toHaveBeenCalledOnce();
});

it('renders clean user-facing tier titles while preserving data-tier attributes', async () => {
  const { host } = await mountControls();
  const tiers = [...host.querySelectorAll('.view-tier')].map((fieldset) => ({
    key: fieldset.dataset.tier,
    title: fieldset.querySelector('.view-tier-title')?.textContent,
    hint: fieldset.querySelector('.view-tier-hint')?.textContent,
  }));

  expect(tiers).toEqual([
    { key: 'mini', title: 'Display', hint: 'Comfort' },
    { key: 'micro', title: 'Clues & colors', hint: 'Reading aids' },
    { key: 'nano', title: 'Grid cues', hint: 'Board details' },
  ]);
});

it('removes document listeners cleanly on unmount while open', async () => {
  const addSpy = vi.spyOn(document, 'addEventListener');
  const removeSpy = vi.spyOn(document, 'removeEventListener');

  const { root, summary } = await mountControls();
  await openCluster(summary());

  const pointerAdds = addSpy.mock.calls.filter(([type]) => type === 'pointerdown');
  const keyAdds = addSpy.mock.calls.filter(([type]) => type === 'keydown');
  expect(pointerAdds).toHaveLength(1);
  expect(keyAdds).toHaveLength(1);

  await act(async () => {
    root.unmount();
  });

  const pointerRemoves = removeSpy.mock.calls.filter(
    ([type]) => type === 'pointerdown',
  );
  const keyRemoves = removeSpy.mock.calls.filter(([type]) => type === 'keydown');
  expect(pointerRemoves).toHaveLength(1);
  expect(keyRemoves).toHaveLength(1);

  addSpy.mockRestore();
  removeSpy.mockRestore();
});
