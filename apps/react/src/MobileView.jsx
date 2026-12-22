import React, { useCallback, useEffect } from 'react';
import mobileCss from './mobile.css?inline';

const points = (value) => Number(value || 0).toLocaleString('en-US');

/** Mobile markup for the observable controller; room/socket lifecycle belongs to its owner. */
export default function MobileView({ app }) {
  const setHiddenInput = useCallback(
    (element) => {
      app.setRef('hiddenInput', element);
    },
    [app],
  );

  useEffect(() => {
    if (!app.showSwapRequest) return undefined;
    const handleKeyDown = (event) => {
      if (event.key === 'Escape') {
        app.showSwapRequest = false;
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [app, app.showSwapRequest]);

  return (
    <>
      <style>{mobileCss}</style>
      <div id="app" data-role={app.role}>
        <div className="mobile-header">
          <div className={`role-badge role-${app.role}`}>{app.role}</div>
          <div className="mobile-actions">
            <button
              type="button"
              className="action-btn check-btn"
              onClick={() => app.toggleCheck()}
            >
              {app.checkButtonLabel}
            </button>{' '}
            <button
              type="button"
              className="action-btn swap-btn"
              onClick={() => app.requestSwap()}
            >
              Swap
            </button>
          </div>
          {app.bet && (
            <div
              className="room-bet"
              role="status"
              data-result={
                app.betResult
                  ? app.betResult.clean
                    ? 'won'
                    : 'lost'
                  : undefined
              }
            >
              <span className="room-bonus">
                {app.betResult
                  ? `${points(app.betResult.bonus)} bonus ${app.betResult.clean ? 'won' : 'lost'}`
                  : `+${points(app.bet.bonus)} bonus on ${app.bet.words} unchecked ${app.bet.words === 1 ? 'word' : 'words'}`}
              </span>
              <span>{points(app.bet.points)} points</span>
            </div>
          )}
        </div>

        {!app.crossword.length ? (
          <div className="loading">Loading puzzle...</div>
        ) : (
          <ul className="clue-list">
            {app.sortedEntries.map((entry) => (
              <li
                key={entry.clue_number + entry.direction}
                className={[
                  'clue-item',
                  app.activeEntry === entry && 'active',
                  app.solvedKeys.includes(
                    entry.clue_number + '-' + entry.direction,
                  ) && 'solved',
                ]
                  .filter(Boolean)
                  .join(' ')}
                onClick={() => app.selectEntry(entry)}
              >
                <div className="clue-header">
                  <span className="clue-number">{entry.clue_number}</span>{' '}
                  <span className="clue-text">{entry.clue_text}</span>
                </div>

                <div className="answer-input">
                  {entry.characters.map((char, idx) => {
                    const cellValue = app.getCellValue(entry, idx);
                    const isRebus = Boolean(
                      cellValue && String(cellValue).length > 1,
                    );
                    return (
                      <div
                        key={idx}
                        className={[
                          'char-box',
                          cellValue && 'filled',
                          isRebus && 'rebus-box',
                          app.activeEntry === entry &&
                            app.activeCharIndex === idx &&
                            'active-cell',
                          app.isChecking &&
                            app.wasChecked(entry, idx) &&
                            app.isCellCorrect(entry, idx) &&
                            'correct',
                          app.isChecking &&
                            app.wasChecked(entry, idx) &&
                            !app.isCellCorrect(entry, idx) &&
                            'incorrect',
                        ]
                          .filter(Boolean)
                          .join(' ')}
                        onClick={(event) => {
                          event.stopPropagation();
                          app.focusInput(entry, idx);
                        }}
                      >
                        {cellValue}
                      </div>
                    );
                  })}
                </div>

                {/* Hidden input for typing */}
                {app.activeEntry === entry && (
                  <input
                    ref={setHiddenInput}
                    type="text"
                    aria-label="Active clue letter input"
                    autoCapitalize="characters"
                    autoComplete="off"
                    autoCorrect="off"
                    spellCheck={false}
                    style={{
                      opacity: 0,
                      position: 'absolute',
                      pointerEvents: 'none',
                    }}
                    onInput={(event) => app.handleInput(event)}
                    onKeyDown={(event) => app.handleKeydown(event)}
                  />
                )}
              </li>
            ))}
          </ul>
        )}

        {/* Swap Request Modal */}
        {app.showSwapRequest && (
          <div
            className="modal-overlay"
            onClick={() => {
              app.showSwapRequest = false;
            }}
          >
            <div
              className="modal-card"
              role="dialog"
              aria-modal="true"
              aria-labelledby="swap-modal-title"
              onClick={(event) => event.stopPropagation()}
            >
              <h3 id="swap-modal-title">Swap Requested!</h3>
              <p>Partner wants to swap roles.</p>
              <div className="modal-actions">
                <button
                  type="button"
                  className="btn-deny"
                  onClick={() => {
                    app.showSwapRequest = false;
                  }}
                >
                  No
                </button>{' '}
                <button
                  type="button"
                  className="btn-accept"
                  onClick={() => app.confirmSwap()}
                >
                  Yes
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </>
  );
}
