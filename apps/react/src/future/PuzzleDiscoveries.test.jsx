// @vitest-environment jsdom
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, expect, it } from 'vitest';
import PuzzleDiscoveries from './PuzzleDiscoveries';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let host;
let root;

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

async function show(provenance) {
  host = document.createElement('div');
  document.body.append(host);
  root = createRoot(host);
  await act(async () => root.render(<PuzzleDiscoveries provenance={provenance} />));
}

it('explains the theme and lists each thing worth keeping', async () => {
  await show({
    themeNote: 'Three painters hide in the long answers.',
    discoveries: [
      { answer: 'ANAGRAM', domain: 'Words and languages', fact: 'Galileo used one.' },
      { answer: 'BROKEN', domain: 'Art' },
    ],
  });
  expect(host.textContent).toContain('Three painters hide in the long answers.');
  expect(host.textContent).toContain('ANAGRAM');
  expect(host.textContent).toContain('Galileo used one.');
  expect(host.textContent).not.toContain('BROKEN');
});

it('stays away when a puzzle carries nothing to learn', async () => {
  await show({ source: 'reviewed-sample' });
  expect(host.innerHTML).toBe('');
});
