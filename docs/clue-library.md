# The clue library

"Make a new personal crossword" builds its puzzle from a ready-made library
in `src/crossword/data/clue_bank/`. It needs no language model and no network.
Choosing a named local model in the app still uses the older route, where
Ollama proposes the theme and writes the clues.

## Why it exists

The model-written route could fill a grid but could not be trusted to be right,
fair and funny seventy-eight times in a row. The library turns the problem
round: the grid may only use answers that already have good clues. That also
keeps out the obscure fill and the American politicians.

## What is in it

- `clues.txt` holds about 7,350 answers, one per line:
  `ANSWER|domain|easy clue|harder clue|fact`. The fact is optional and appears
  after the solve. The domain letters are listed in `clue_bank.py`.
- `themes.txt` holds the themed sets. A heading line,
  `@id|Title|difficulty 1-4|note`, is followed by the long answers in the same
  five-part format. The note explains the theme after the solve.
- `grids.json` holds grids that are known to fill: solved `themed` boards for
  each theme, plus `templates` and solved `boards` for days without a theme.

The clues and facts are original and were written with Claude, then checked
again by Claude. They have not had a second, human fact-check. If you find a wrong
one, correct the line and the next puzzle uses it.

## How a puzzle is made

1. Monday to Thursday and Sunday pick a theme that suits the day and whose
   answers have not come up recently. Friday and Saturday have no theme.
2. `xfill` fills a shape that is known to work, with library answers only. This
   usually takes under a second and gives a new board each time. If it finds
   nothing, or the `xfill` binary is missing, a stored board is used.
3. The day decides how many answers get the harder clue: none on Monday, all
   of them on Saturday. A clue that would print another answer in the grid is
   swapped for the other one, and a board where neither works is thrown away.
4. Up to six facts, from different fields where possible, are kept for the
   "What you met" card.

Every board is 15×15, Sunday included.

Set `CROSSWORD_CLUE_LIBRARY=0` to send every request to the model route.

## Adding to it

Add a line to `clues.txt` and run `uv run pytest tests/test_clue_bank.py`. The
tests catch a clue that contains its own answer, a duplicate, a malformed line
and a grid that no longer matches the library. New themes also need at least
one solved board in `grids.json`. Published crossword clues must not be copied
into these files.
