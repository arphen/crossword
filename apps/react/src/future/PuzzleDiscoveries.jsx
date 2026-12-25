import React from 'react';

const VISIBLE_LIMIT = 8;

function usableDiscoveries(provenance) {
  if (!Array.isArray(provenance?.discoveries)) return [];
  return provenance.discoveries
    .filter((item) =>
      ['answer', 'domain', 'fact'].every(
        (field) => typeof item?.[field] === 'string' && item[field],
      ),
    )
    .slice(0, VISIBLE_LIMIT);
}

/** After the solve: what the theme was, and a few things worth keeping. */
export default function PuzzleDiscoveries({ provenance }) {
  const discoveries = usableDiscoveries(provenance);
  const themeNote =
    typeof provenance?.themeNote === 'string' ? provenance.themeNote : '';
  if (discoveries.length === 0 && !themeNote) return null;
  return (
    <section className="future-discoveries" aria-label="What you met">
      <span className="future-eyebrow">What you met</span>
      <h2>
        {themeNote ? 'The theme, and a few things to keep' : 'A few things to keep'}
      </h2>
      {themeNote && <p className="future-discoveries-theme">{themeNote}</p>}
      <dl>
        {discoveries.map((item) => (
          <div key={item.answer}>
            <dt>
              {item.answer}
              <span>{item.domain}</span>
            </dt>
            <dd>{item.fact}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
