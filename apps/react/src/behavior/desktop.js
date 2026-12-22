// Solver behavior for the React desktop client (frozen port; the Vue
// originals are shelved in git history).
import { entryKey } from '../entryKey';
import { moveManifestIntoFrame, trimPuzzleFrame } from '../puzzleFrame';
import { betOn, breakCombo, forfeitCombo, scoreCheck } from '../combo';
import { isPuzzleId, puzzleLinkUrl, readPuzzleLink } from '../puzzleLink';

// Random puzzles come from 2020 on - the server draws from that range - so the
// offline stock holds nothing older either. A link still opens any puzzle.
const EARLIEST_STOCK_ID = '200101';
const predatesStock = puzzleId => isPuzzleId(puzzleId) && puzzleId < EARLIEST_STOCK_ID;
//
// Writable-first focus: grid inputs persist across renders (stable keys), so
// handlers focus the live node synchronously instead of waiting for the
// selection commit — the cursor accepts input while the paint catches up.
// Far jumps (ladder to board) skip the focus scroll and meet the view on the
// next frame; adjacent moves keep the native scroll.
export function focusCell(controller, rowIndex, cellIndex, { deferScroll = false } = {}) {
    const input = controller.$refs[`input-${rowIndex}-${cellIndex}`]?.[0];
    if (!input) {
        // Grid still loading: focus after the render commits, as before.
        controller.$nextTick(() => {
            controller.$refs[`input-${rowIndex}-${cellIndex}`]?.[0]?.focus();
        });
        return false;
    }
    if (deferScroll) {
        try {
            input.focus({ preventScroll: true });
        } catch {
            input.focus();
        }
    } else {
        input.focus();
    }
    if (deferScroll) {
        const scroll = () => input.scrollIntoView?.({ block: 'nearest' });
        if (typeof requestAnimationFrame === 'undefined') scroll();
        else requestAnimationFrame(scroll);
    }
    return true;
}

export function focusEntryStart(controller, entry) {
    return focusCell(controller, entry.start_y, entry.start_x, { deferScroll: true });
}
export function createOptions({ axios, socket, ROOM_ID, INITIAL_ROLE, setTimeout, clearTimeout, setInterval, clearInterval, requestAnimationFrame, cancelAnimationFrame }) {
  return {
    // The solver only needs a socket for multiplayer; connecting at startup
    // would hold a server thread for every open tab.
    deferSocket: true,
    delimiters: ['[[', ']]'],
    data() {
        // Check initial color scheme preference
        const prefersDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
        // Set initial scheme if not already set (e.g., by server-side rendering or previous visit)
        if (!document.documentElement.style.getPropertyValue('color-scheme')) {
            document.documentElement.style.setProperty('color-scheme', prefersDark ? 'dark' : 'light');
        }

        return {
            crossword: [],
            grid: [],
            cellMap: new Map(),  // V2: Map of (x,y) -> cell object with formatting
            direction: 'across',
            isChecking: false,
            baseUrl: window.location.origin,
            completedWords: new Set(),  // Solved clues, by entryKey (`across-17`), never by wording
            activeClueNumber: null,  // Track which clue is active for highlighting
            activeDirection: null,   // Track active clue's direction
            selectedCell: null,      // Currently focused grid square ({ row, col } | null)
            notice: null,            // Quiet-glass status notice ({ text, tone } | null)
            noticeTimer: null,       // Auto-dismiss timeout handle for notice
            isOffline: false,
            cachedCrosswordsCount: {
                monday: 0,
                tuesday: 0,
                wednesday: 0,
                thursday: 0,
                friday: 0
            },
            solvedPuzzlesCount: {
                monday: 0,
                tuesday: 0,
                wednesday: 0,
                thursday: 0,
                friday: 0,
                saturday: 0,
                sunday: 0
            },
            activeCaching: {
                monday: false,
                tuesday: false,
                wednesday: false,
                thursday: false,
                friday: false
            },
            cachingErrors: {
                monday: 0,
                tuesday: 0,
                wednesday: 0,
                thursday: 0,
                friday: 0
            },
            isCachingInProgress: false,
            isDarkMode: document.documentElement.style.getPropertyValue('color-scheme') === 'dark',
            showSolvedModal: false, // For the solved puzzles modal
            showCacheModal: false, // For the cache status modal
            solvedPuzzlesList: {},   // To store { day: [id1, id2], ... }
            currentPuzzleMetadata: null, // To store metadata of the currently loaded puzzle
            currentPuzzleManifest: null, // Optional versioned puzzle document supplied by the host
            score: 100, // How clean the solve is: never shown, it sets the board's light and the finish
            points: 0, // The one number the solver sees (combo.js): words solved plus bonuses banked
            combo: 0, // Words solved in a row since the last mistake or reveal
            bestCombo: 0,
            bestBonus: 0, // The biggest bonus a clean check has banked
            comboAwarded: [], // Entry keys already paid for or helped by a reveal: they earn nothing
            lastCheck: null, // What the last check found, for the view to play back
            timer: 0, // Time in seconds
            timerInterval: null, // Timer interval reference
            showFireworks: false, // Display fireworks overlay
            fireworksTimeout: null, // Auto-hide timer for completion overlay
            selectedWeekday: 'monday',
            lastLoadedWeekday: 'monday',
            checksUsed: 0, // Track number of times check_all was used
            revealsUsed: 0, // Track number of individual cells revealed
            revealedAll: false, // The whole puzzle was revealed: no points for it any more
            showRebusMenu: false, // Show rebus context menu
            rebusInputValue: '', // Value in rebus input
            rebusMenuCell: { row: -1, col: -1 }, // Current rebus cell being edited
            rebusMenuPosition: { x: 0, y: 0 }, // Position of rebus menu
            puzzleLinks: false, // The page URL follows the loaded puzzle (daily solver only, set in created)

            // Multiplayer
            showMultiplayerModal: false,
            multiplayerRoomId: null,
            multiplayerHostKey: null, // Proves to the server that this computer opened the room
            roomChecks: 0, // Checks phones in the room have asked for; the view plays each one
            qrAcross: null,
            qrDown: null
        }
    },
    computed: {
        isHalfCompleted() {
            if (!this.crossword || this.crossword.length === 0) {
                return false;
            }
            return (this.completedWords.size / this.crossword.length) > 0.5;
        },
        weekdayOptions() {
            return [
                { value: 'monday', label: 'Monday' },
                { value: 'tuesday', label: 'Tuesday' },
                { value: 'wednesday', label: 'Wednesday' },
                { value: 'thursday', label: 'Thursday' },
                { value: 'friday', label: 'Friday' },
                { value: 'saturday', label: 'Saturday' },
                { value: 'sunday', label: 'Sunday' }
            ];
        }
    },
    watch: {
        selectedWeekday(newDay) {
            localStorage.setItem('selectedWeekday', newDay);
        },
        activeDirection(newDirection) {
            // Update body data attribute for CSS styling
            if (newDirection) {
                document.body.setAttribute('data-active-direction', newDirection);
            } else {
                document.body.removeAttribute('data-active-direction');
            }
        }
    },
    created() {
        // Load saved weekday
        this.selectedWeekday = localStorage.getItem('selectedWeekday') || 'monday';

        // Check online status
        window.addEventListener('online', this.handleOnlineStatus);
        window.addEventListener('offline', this.handleOnlineStatus);
        this.isOffline = !navigator.onLine;

        // Initialize cached counts
        this.updateCachedCounts();

        // Don't start aggressive caching on page load
        // It will only happen when:
        // 1. User comes online after being offline
        // 2. User loads a puzzle and cache is low (< 10 puzzles)

        // A link to a puzzle (?puzzle=YYMMDD) opens that puzzle; from then on
        // the URL follows whichever puzzle is on the board, so it can be
        // reloaded, bookmarked or shared. The future route has its own startup
        // and leaves the URL alone.
        this.puzzleLinks = true;
        const linked = readPuzzleLink(window.location.href);
        if (linked) this.loadLinkedCrossword(linked);
        else this.loadCrossword(this.selectedWeekday);

        // Add click listener to close rebus menu when clicking outside
        document.addEventListener('click', this.handleDocumentClick);

        // The server takes the bet only from the room's host, so share it once
        // the join has gone through; a dropped connection joins again.
        socket.on('connect', () => {
            if (this.multiplayerRoomId) socket.emit('join', { room: this.multiplayerRoomId, role: 'host', host_key: this.multiplayerHostKey });
        });
        socket.on('player_joined', (data) => {
            if (data.role === 'host') this.shareBet();
        });

        // A phone pressed Check: the bet is the room's, so it is settled here,
        // where the points are kept (the view plays the check back).
        socket.on('check_requested', () => {
            if (this.multiplayerRoomId) this.roomChecks++;
        });

        // Listen for multiplayer updates
        socket.on('cell_updated', (data) => {
            if (this.grid && this.grid[data.row] && typeof this.grid[data.row][data.col] !== 'undefined') {
                // Use the reactive setter to ensure updates propagate
                this.$set(this.grid[data.row], data.col, data.value);
                // A partner's letter ends the check on show, as typing here does.
                if (this.isChecking) this.clearChecks();
            }
        });
    },
    beforeUnmount() {
        // Clean up timers when component is destroyed
        this.stopTimer();
        if (this.noticeTimer) {
            clearTimeout(this.noticeTimer);
            this.noticeTimer = null;
        }
        if (this.fireworksTimeout) {
            clearTimeout(this.fireworksTimeout);
            this.fireworksTimeout = null;
        }
        // Remove window & document listeners
        window.removeEventListener('online', this.handleOnlineStatus);
        window.removeEventListener('offline', this.handleOnlineStatus);
        document.removeEventListener('click', this.handleDocumentClick);
    },
    methods: {
        showNotice(text, tone = 'info') {
            if (this.noticeTimer) {
                clearTimeout(this.noticeTimer);
                this.noticeTimer = null;
            }
            this.notice = { text, tone };
            this.noticeTimer = setTimeout(() => {
                this.notice = null;
                this.noticeTimer = null;
            }, 4500);
        },
        dismissNotice() {
            if (this.noticeTimer) {
                clearTimeout(this.noticeTimer);
                this.noticeTimer = null;
            }
            this.notice = null;
        },
        async checkAndStartCaching(force = false) {
            // Only cache if any day has fewer than 10 puzzles (low threshold)
            // Unless forced (manual trigger)
            const needsMore = Object.values(this.cachedCrosswordsCount).some(count => count < 10);
            if ((!needsMore && !force) || this.isCachingInProgress) return;

            // Check if caching ran recently (within last hour)
            // Skip this check if forced
            const lastCachingTime = localStorage.getItem('lastCachingTime');
            if (lastCachingTime && !force) {
                const timeSinceLastCaching = Date.now() - parseInt(lastCachingTime);
                const oneHour = 60 * 60 * 1000;
                if (timeSinceLastCaching < oneHour) {
                    console.log('Caching ran recently, skipping...');
                    return;
                }
            }

            this.isCachingInProgress = true;
            localStorage.setItem('lastCachingTime', Date.now().toString());

            try {
                await this.ensureCachesFilled();
            } finally {
                this.isCachingInProgress = false;
                // Reset all active flags to be sure
                Object.keys(this.activeCaching).forEach(day => {
                    this.activeCaching[day] = false;
                });
            }
        },
        handleOnlineStatus() {
            const wasOffline = this.isOffline;
            this.isOffline = !navigator.onLine;

            // If we just came online, check if we need more puzzles
            if (wasOffline && !this.isOffline) {
                this.checkAndStartCaching();
            }
        },
        updateCachedCounts() {
            const days = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday'];
            days.forEach(day => {
                const puzzles = JSON.parse(localStorage.getItem(`crosswords_${day}`) || '[]');
                this.cachedCrosswordsCount[day] = puzzles.length;
            });
        },
        updateSolvedCounts() {
            Object.keys(this.solvedPuzzlesCount).forEach(day => {
                const solved = JSON.parse(localStorage.getItem(`solved_${day}`) || '[]');
                this.solvedPuzzlesCount[day] = solved.length;
            });
        },
        isPuzzleSolved(day, puzzleId) {
            // puzzleId is expected to be metadata.date
            const solvedPuzzles = JSON.parse(localStorage.getItem(`solved_${day}`) || '[]');
            return solvedPuzzles.some(p => p.id === puzzleId);
        },
        async isPuzzleSolvedBackend(puzzleId) {
            // Check backend database for completion status
            try {
                const response = await axios.get(`${this.baseUrl}/api/completed_puzzles/${puzzleId}`);
                return response.data.completed === true;
            } catch (error) {
                console.error('Error checking backend for puzzle completion:', error);
                return false; // If backend unavailable, rely on localStorage
            }
        },
        async markPuzzleSolved(day, puzzleId) {
            // puzzleId is now the metadata.date from the current puzzle
            // We need this.currentPuzzleMetadata to get title and authors
            if (!this.currentPuzzleMetadata || this.currentPuzzleMetadata.date !== puzzleId) {
                console.error("Mismatch or missing metadata when marking puzzle solved.", puzzleId, this.currentPuzzleMetadata);
                return; // Safety check
            }

            const storageKey = `solved_${day}`;
            let solvedPuzzles = JSON.parse(localStorage.getItem(storageKey) || '[]');

            // Check if this puzzle ID already exists
            const existingEntry = solvedPuzzles.find(p => p.id === puzzleId);
            if (!existingEntry) {
                const solvedEntry = {
                    id: puzzleId, // Original puzzle date from NYT
                    title: this.currentPuzzleMetadata.title,
                    authors: this.currentPuzzleMetadata.authors,
                    dayOfWeekSolved: day, // The day category it was solved under (e.g., 'monday')
                    dateSolved: new Date().toISOString() // When the user solved it
                };
                solvedPuzzles.push(solvedEntry);
                localStorage.setItem(storageKey, JSON.stringify(solvedPuzzles));
                this.updateSolvedCounts(); // This might need adjustment if it just counts length
            }
            // Evict the solved puzzle from the offline stock so the retained
            // cache holds playable puzzles; the freed quota goes to fresh ones.
            this.evictCachedPuzzle(day, puzzleId);

            // Also save to backend database
            try {
                await axios.post(`${this.baseUrl}/api/completed_puzzles`, {
                    puzzle_date: puzzleId,
                    title: this.currentPuzzleMetadata.title,
                    authors: this.currentPuzzleMetadata.authors,
                    weekday: day,
                    time_taken: this.timer,
                    points: this.points
                });
                console.log('Puzzle completion saved to backend');
            } catch (error) {
                console.error('Error saving puzzle completion to backend:', error);
                // Don't fail if backend is unavailable - localStorage already has it
            }
        },
        evictCachedPuzzle(day, puzzleId) {
            if (!puzzleId) return;
            const storageKey = `crosswords_${day}`;
            const puzzles = JSON.parse(localStorage.getItem(storageKey) || '[]');
            const kept = puzzles.filter(puzzle => this.getPuzzleId(puzzle.metadata) !== puzzleId);
            if (kept.length !== puzzles.length) {
                localStorage.setItem(storageKey, JSON.stringify(kept));
                this.updateCachedCounts();
            }
        },
        getPuzzleId(puzzleMetadata) {
            // Use the unique date from metadata as the puzzle ID
            if (!puzzleMetadata || !puzzleMetadata.date) return null;
            return puzzleMetadata.date; // e.g., "231026"
        },
        isValidPuzzle(puzzleData) {
            // Validate that puzzle has required structure and data
            if (!puzzleData) {
                console.error('Puzzle data is null or undefined');
                return false;
            }

            // Check for metadata
            if (!puzzleData.metadata) {
                console.error('Puzzle is missing metadata');
                return false;
            }

            // Check for entries (the actual crossword data)
            if (!puzzleData.entries || !Array.isArray(puzzleData.entries)) {
                console.error('Puzzle is missing entries or entries is not an array');
                return false;
            }

            // Check that entries array is not empty
            if (puzzleData.entries.length === 0) {
                console.error('Puzzle has no entries (empty crossword)');
                return false;
            }

            // Validate that entries have required fields (new model)
            const hasValidEntries = puzzleData.entries.every(entry => {
                return entry.hasOwnProperty('clue_text') &&
                    entry.hasOwnProperty('clue_number') &&
                    entry.hasOwnProperty('characters') &&
                    entry.hasOwnProperty('start_x') &&
                    entry.hasOwnProperty('start_y') &&
                    entry.hasOwnProperty('direction') &&
                    Array.isArray(entry.characters) &&
                    entry.characters.length > 0 &&
                    entry.characters.every(char => char.hasOwnProperty('letters'));
            });

            if (!hasValidEntries) {
                console.error('Puzzle has invalid entries (missing required fields for new model)');
                return false;
            }

            return true;
        },
        async loadCrossword(day, attempt = 1) {
            day = day.toLowerCase();
            this.selectedWeekday = day;
            this.currentPuzzleMetadata = null; // Reset metadata on new load
            this.currentPuzzleManifest = null;

            if (this.isOffline) {
                this.loadCachedCrossword(day);
                return;
            }

            // Safety check to prevent infinite recursion
            if (attempt > 10) {
                this.showNotice(`Could not find a valid unsolved ${day} puzzle after multiple attempts. Please try again later or choose a different day.`, 'warning');
                return;
            }

            try {
                const response = await axios.get(`${this.baseUrl}/random_crossword/${day}`);
                // Response includes entries with characters array
                this.currentPuzzleMetadata = response.data.metadata;
                this.crossword = response.data.entries;

                // Validate puzzle data
                if (!this.isValidPuzzle(response.data)) {
                    console.error('Invalid puzzle received, trying another one...');
                    await this.loadCrossword(day, attempt + 1); // Try to get another one
                    return;
                }

                // Use the new metadata for puzzle ID generation
                const puzzleId = this.getPuzzleId(this.currentPuzzleMetadata);

                // Check both localStorage and backend for completion status
                if (puzzleId && (this.isPuzzleSolved(day, puzzleId) || await this.isPuzzleSolvedBackend(puzzleId))) {
                    console.log(`Already solved this puzzle (${puzzleId}), trying another one...`);
                    await this.loadCrossword(day, attempt + 1); // Try to get another one
                    return;
                }

                // Keep the optional canonical document alongside the legacy
                // entry model. Older puzzle responses remain unchanged.
                this.currentPuzzleManifest = response.data.puzzleManifest ?? null;

                // Cache the whole puzzle object (metadata + entries).
                // Best-effort: a full or unavailable store must never
                // displace the fresh puzzle just fetched.
                if (day in this.cachedCrosswordsCount) {
                    try {
                        this.cacheCrossword(day, response.data);
                    } catch (error) {
                        console.error('Error caching crossword:', error);
                    }
                }

                this.init();
                this.lastLoadedWeekday = day;
                // Top the offline stock back up while online: a drained cache
                // refills during normal play instead of waiting for the next
                // offline-to-online transition. The low-stock gate and the
                // hourly cooldown inside keep this a no-op otherwise.
                if (!this.isOffline) this.checkAndStartCaching();
            } catch (error) {
                console.error(`Error loading ${day} crossword:`, error);
                // If fetch fails, try to load from cache
                this.loadCachedCrossword(day);
            }
        },
        cacheCrossword(day, puzzleData) {
            const storageKey = `crosswords_${day}`;
            let puzzles = JSON.parse(localStorage.getItem(storageKey) || '[]');

            // Don't cache invalid puzzles. Returns whether the stock grew, so
            // refill loops can tell progress from a dry well.
            if (!this.isValidPuzzle(puzzleData)) {
                console.error('Attempting to cache invalid puzzle, skipping...');
                return false;
            }

            const puzzleId = this.getPuzzleId(puzzleData.metadata);

            // Don't cache if we've already solved it, or it predates the stock
            if (puzzleId && (this.isPuzzleSolved(day, puzzleId) || predatesStock(puzzleId))) {
                return false;
            }

            // Check if we already have this puzzle cached
            const isDuplicate = puzzles.some(p => this.getPuzzleId(p.metadata) === puzzleId);

            if (isDuplicate) {
                return false;
            }

            // Add new puzzle and keep only the latest 50
            puzzles.push(puzzleData);
            if (puzzles.length > 50) {
                puzzles = puzzles.slice(-50);
            }

            try {
                localStorage.setItem(storageKey, JSON.stringify(puzzles));
                this.updateCachedCounts();
            } catch (e) {
                console.error('Error caching crossword:', e);
                // If storage is full, remove the oldest puzzle and try again
                if (e.name === 'QuotaExceededError') {
                    puzzles.shift();
                    localStorage.setItem(storageKey, JSON.stringify(puzzles));
                    this.updateCachedCounts();
                } else {
                    throw e;
                }
            }
            return true;
        },
        loadCachedCrossword(day, attempt = 1) { // Add attempt counter for safety
            const storageKey = `crosswords_${day}`;
            let puzzles = JSON.parse(localStorage.getItem(storageKey) || '[]');

            // Stock cached before the 2020 cut-off goes in one sweep, not one
            // eviction per attempt, so a long-lived cache cannot exhaust the
            // attempt backstop below.
            const current = puzzles.filter(puzzle => !predatesStock(this.getPuzzleId(puzzle?.metadata)));
            if (current.length !== puzzles.length) {
                puzzles = current;
                localStorage.setItem(storageKey, JSON.stringify(puzzles));
                this.updateCachedCounts();
            }

            if (puzzles.length === 0) {
                this.showNotice(`No cached ${day} crosswords available. Please connect to the internet to download new puzzles.`, 'warning');
                return;
            }

            // Backstop only: every recursion below evicts at least one entry
            // (or loads terminally), so an empty stock always terminates
            // through the branch above. Bounding by the shrinking list would
            // trip while bad entries are still being cleared.
            if (attempt > 10) {
                this.showNotice(`Could not find an unsolved ${day} crossword in the cache.`, 'warning');
                return;
            }

            // Get a random puzzle index
            const randomIndex = Math.floor(Math.random() * puzzles.length);
            const selectedPuzzle = puzzles[randomIndex]; // This is the full {metadata, entries} object

            // Validate puzzle data
            if (!this.isValidPuzzle(selectedPuzzle)) {
                console.error(`Invalid puzzle in cache for ${day}. Removing and trying another.`);
                // Remove the invalid puzzle from the cached list
                puzzles.splice(randomIndex, 1);
                localStorage.setItem(storageKey, JSON.stringify(puzzles));
                this.updateCachedCounts();
                // Try loading another one from the cache
                this.loadCachedCrossword(day, attempt + 1);
                return;
            }

            // Use metadata for puzzle ID
            const puzzleId = this.getPuzzleId(selectedPuzzle.metadata);

            // Check if this puzzle is already solved
            if (puzzleId && this.isPuzzleSolved(day, puzzleId)) {
                console.log(`Cached puzzle (${puzzleId}) for ${day} is already solved. Removing and trying another.`);
                // Remove the solved puzzle from the cached list
                puzzles.splice(randomIndex, 1);
                localStorage.setItem(storageKey, JSON.stringify(puzzles));
                this.updateCachedCounts();

                // Try loading another one from the cache
                this.loadCachedCrossword(day, attempt + 1);
                return; // Stop execution for this attempt
            }

            // --- If puzzle is NOT solved, proceed as before ---
            this.currentPuzzleMetadata = selectedPuzzle.metadata; // Set metadata for the loaded puzzle
            this.currentPuzzleManifest = selectedPuzzle.puzzleManifest ?? null;
            this.crossword = selectedPuzzle.entries; // Set entries

            // The played puzzle stays cached: offline stock is retained across
            // sessions and only solved or invalid entries are evicted, so a
            // trip offline ends with the same stock it started with. Topping
            // up happens online below and after online loads.
            this.init();
            this.lastLoadedWeekday = day;

            // If we're online and cache is getting low, fill it up
            if (!this.isOffline) {
                this.updateCachedCounts();
                if (day in this.cachedCrosswordsCount && puzzles.length < 25) {
                    this.fillCache(day, 50 - puzzles.length);
                }
            }
        },
        async loadLinkedCrossword(puzzleId) {
            // A linked puzzle opens even if it was solved before: the link asked
            // for it by name. The offline stock is tried first, so a link to a
            // cached puzzle opens without a network; anything else comes from
            // the feed by date. A link that cannot be honoured falls back to a
            // fresh puzzle for the saved weekday, and the URL follows that one.
            this.currentPuzzleMetadata = null;
            this.currentPuzzleManifest = null;
            let puzzle = this.findCachedPuzzle(puzzleId);
            if (!puzzle && !this.isOffline) {
                try {
                    const response = await axios.get(`${this.baseUrl}/crossword_by_date/${puzzleId}`);
                    puzzle = response.data;
                } catch (error) {
                    console.error(`Error loading linked puzzle ${puzzleId}:`, error);
                }
            }
            if (!puzzle || !this.isValidPuzzle(puzzle)) {
                console.error(`Linked puzzle ${puzzleId} is unavailable; loading a fresh ${this.selectedWeekday} puzzle.`);
                await this.loadCrossword(this.selectedWeekday);
                return false;
            }
            this.currentPuzzleMetadata = puzzle.metadata;
            this.currentPuzzleManifest = puzzle.puzzleManifest ?? null;
            this.crossword = puzzle.entries;
            // The weekday picker follows the puzzle, so the next new puzzle is
            // the same kind; weekend puzzles have no stock of their own.
            const day = this.getCurrentDay();
            if (day in this.cachedCrosswordsCount) {
                this.selectedWeekday = day;
                try {
                    this.cacheCrossword(day, puzzle);
                } catch (error) {
                    console.error('Error caching crossword:', error);
                }
            }
            this.init();
            this.lastLoadedWeekday = this.selectedWeekday;
            return true;
        },
        findCachedPuzzle(puzzleId) {
            for (const day of Object.keys(this.cachedCrosswordsCount)) {
                const puzzles = JSON.parse(localStorage.getItem(`crosswords_${day}`) || '[]');
                const found = puzzles.find(puzzle => this.getPuzzleId(puzzle?.metadata) === puzzleId);
                if (found) return found;
            }
            return null;
        },
        puzzleLink() {
            // The address of the puzzle on the board, or null where the URL
            // does not follow the puzzle (the future route) or it has no id.
            const puzzleId = this.getPuzzleId(this.currentPuzzleMetadata);
            if (!this.puzzleLinks || !isPuzzleId(puzzleId)) return null;
            return puzzleLinkUrl(window.location.href, puzzleId);
        },
        syncPuzzleLink() {
            // replaceState, not pushState: changing puzzle is not navigation,
            // and Back must not walk through (and erase) a solve in progress.
            const link = this.puzzleLink();
            if (link && link !== window.location.href) window.history.replaceState(window.history.state, '', link);
        },
        handleWeekdayClick(day) {
            this.attemptLoadDay(day);
        },
        loadSelectedWeekday() {
            this.attemptLoadDay(this.selectedWeekday);
        },
        attemptLoadDay(day) {
            const normalizedDay = (day || '').toLowerCase();

            // Check if there's any progress in the current puzzle
            const hasProgress = this.grid.some(row =>
                row.some(cell => cell !== null && cell !== '')
            );

            if (hasProgress) {
                if (!confirm('Loading a new puzzle will erase your current progress. Are you sure you want to continue?')) {
                    return false; // User clicked Cancel, so don't load new puzzle
                }
            }

            this.isChecking = false;
            this.completedWords.clear(); // Clear completed words when loading new puzzle
            this.selectedWeekday = normalizedDay;
            this.loadCrossword(normalizedDay);
            return true;
        },
        init() {
            this.clearChecks(); // Reset visual indicators
            this.completedWords.clear(); // Clear completed words
            this.selectedCell = null; // Clear active cell selection for the new board
            this.fitPuzzleFrame(); // Cut away black padding around a rectangular grid
            this.buildCellMap();  // Build cell map from crossword entries with new Character model
            this.calculateGridSize();
            this.generateGrid();  // Now creates full grid of black squares
            this.placeWords();    // Replaces black squares with actual cells
            this.startTimer();
            this.score = 100; // Reset score for new puzzle
            this.points = 0;
            this.combo = 0;
            this.bestCombo = 0;
            this.bestBonus = 0;
            this.comboAwarded = [];
            this.lastCheck = null;
            this.checksUsed = 0; // Reset checks counter
            this.revealsUsed = 0; // Reset reveals counter
            this.revealedAll = false;
            this.syncPuzzleLink(); // The address bar names the puzzle now on the board
        },
        fitPuzzleFrame() {
            // The feed pads rectangular grids to a square with whole rows or
            // columns of black squares, on any side; the server trims them now,
            // and puzzles cached before it did are trimmed here, the same way,
            // so every client agrees on coordinates. Puzzles carrying a token
            // manifest are generated in-frame and address squares by
            // coordinate, so they are left exactly as they are.
            if (this.currentPuzzleTokenManifest) return;
            const metadata = this.currentPuzzleMetadata;
            const frame = trimPuzzleFrame({ entries: this.crossword, width: metadata?.width, height: metadata?.height });
            if (!frame.trimmed) return;
            this.crossword = frame.entries;
            if (metadata) this.currentPuzzleMetadata = { ...metadata, width: frame.width, height: frame.height };
            if (this.currentPuzzleManifest) this.currentPuzzleManifest = moveManifestIntoFrame(this.currentPuzzleManifest, frame);
        },
        buildCellMap() {
            // Build a map of (x,y) -> cell object from clean Character model
            this.cellMap.clear();

            this.crossword.forEach(entry => {
                // New model: entries have clue_number, start_x, start_y, characters array
                entry.characters.forEach((character, i) => {
                    const x = entry.direction === 'across' ? entry.start_x + i : entry.start_x;
                    const y = entry.direction === 'across' ? entry.start_y : entry.start_y + i;
                    const key = `${x},${y}`;

                    if (!this.cellMap.has(key)) {
                        // Create cell from Character model
                        // Character has: letters (string), is_circled (bool), is_shaded (bool)
                        // In the new model, rebus is detected by len(letters) > 1, not commas
                        this.cellMap.set(key, {
                            letters: character.letters,
                            is_circled: character.is_circled,
                            is_shaded: character.is_shaded,
                            is_rebus: character.letters.length > 1,  // Rebus if more than one letter
                            x, y,
                            userInput: '',
                            words: []
                        });
                    }

                    // Track which words use this cell
                    this.cellMap.get(key).words.push({
                        clue_number: entry.clue_number,
                        direction: entry.direction,
                        positionInWord: i
                    });
                });
            });
            console.log(`CellMap built with ${this.cellMap.size} cells`);
        },
        startTimer() {
            // Clear existing timer if any
            if (this.timerInterval) {
                clearInterval(this.timerInterval);
            }
            // Reset timer to 0
            this.timer = 0;
            // Start new timer
            this.timerInterval = setInterval(() => {
                this.timer++;
            }, 1000);
        },
        stopTimer() {
            if (this.timerInterval) {
                clearInterval(this.timerInterval);
                this.timerInterval = null;
            }
        },
        formatTime(seconds) {
            const mins = Math.floor(seconds / 60);
            const secs = seconds % 60;
            return `${mins}:${secs.toString().padStart(2, '0')}`;
        },
        formatDate(dateStr) {
            // Convert YYMMDD to readable format
            if (!dateStr || dateStr.length !== 6) return '';
            const year = parseInt('20' + dateStr.substring(0, 2));
            const month = parseInt(dateStr.substring(2, 4)) - 1;
            const day = parseInt(dateStr.substring(4, 6));
            const date = new Date(year, month, day);
            return date.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
        },
        getCurrentDayName() {
            // Get the day name from the puzzle metadata date
            if (!this.currentPuzzleMetadata || !this.currentPuzzleMetadata.date) {
                return '';
            }
            const dateStr = this.currentPuzzleMetadata.date;
            const year = parseInt('20' + dateStr.substring(0, 2));
            const month = parseInt(dateStr.substring(2, 4)) - 1;
            const day = parseInt(dateStr.substring(4, 6));
            const date = new Date(year, month, day);
            const days = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
            return days[date.getDay()];
        },
        getXWordInfoLink() {
            // Convert YYMMDD to M/D/YYYY format for xwordinfo.com
            if (!this.currentPuzzleMetadata || !this.currentPuzzleMetadata.date) {
                return '#';
            }
            const dateStr = this.currentPuzzleMetadata.date;
            const year = parseInt('20' + dateStr.substring(0, 2));
            const month = parseInt(dateStr.substring(2, 4));
            const day = parseInt(dateStr.substring(4, 6));
            return `https://www.xwordinfo.com/Crossword?date=${month}/${day}/${year}`;
        },
        toggle_night_mode() {
            const currentScheme = document.documentElement.style.getPropertyValue('color-scheme');
            if (currentScheme.includes('dark')) {
                document.documentElement.style.setProperty('color-scheme', 'light');
                this.isDarkMode = false;
            } else {
                document.documentElement.style.setProperty('color-scheme', 'dark');
                this.isDarkMode = true;
            }
        },
        check_all({ deferVerdicts = false } = {}) {
            if (this.isChecking) {
                this.clearChecks();
                return;
            }

            this.isChecking = true;
            this.checksUsed++; // Increment checks counter
            let allCorrect = true;
            let hasErrors = false; // Track if any incorrect letters found
            // What this check found, for the combo and for a view that plays
            // the verdicts back over a moment rather than all in one frame
            // (deferVerdicts: the classes are then the view's to apply).
            const verdicts = new Map();
            const gained = [];
            const wrongCells = new Set();
            // The words riding on this check, before it settles any of them.
            const staked = this.stakedWords();

            this.crossword.forEach(entry => {
                let isWordCorrect = true;  // Track if entire word is correct
                const key = entryKey(entry);
                const wasComplete = this.completedWords.has(key);

                for (let i = 0; i < entry.characters.length; i++) {
                    const x = entry.direction === 'across' ? entry.start_x + i : entry.start_x;
                    const y = entry.direction === 'across' ? entry.start_y : entry.start_y + i;
                    const input = this.$refs[`input-${y}-${x}`]?.[0];
                    if (!input) continue;

                    // Future token-aware cells render a display grapheme in
                    // the input (for example `ß`) while the controller keeps
                    // the canonical fill token (`SS`). Compare the grid's
                    // canonical value so check works for both ordinary and
                    // explicit rebus/language cells; the input remains the
                    // visual surface only.
                    const value = String(this.grid[y]?.[x] ?? '').toLowerCase();
                    const correct = entry.characters[i].letters.toLowerCase();
                    const verdict = value === '' ? 'blank' : value === correct ? 'green' : 'red';
                    verdicts.set(`${y},${x}`, verdict);

                    if (verdict === 'blank') {
                        if (!deferVerdicts) input.classList.remove('red', 'green');
                        isWordCorrect = false;
                        allCorrect = false;
                    } else if (verdict === 'green') {
                        if (!deferVerdicts) {
                            input.classList.add('green');
                            input.classList.remove('red');
                        }
                    } else {
                        if (!deferVerdicts) {
                            input.classList.add('red');
                            input.classList.remove('green');
                        }
                        wrongCells.add(`${y},${x}`);
                        isWordCorrect = false;
                        allCorrect = false;
                        hasErrors = true;
                    }
                }

                // If entry is completely correct, add it to completedWords
                // Keyed by lane and number: two clues can share their wording.
                if (isWordCorrect) {
                    this.completedWords.add(key);
                    if (!wasComplete) gained.push(entry);
                } else {
                    // If entry was previously marked as complete but is now incorrect, remove it
                    this.completedWords.delete(key);
                }
            });

            // A check with errors dims the board's light (score, never below
            // 0); a revealed puzzle stays dark.
            if (this.revealedAll) {
                this.score = 0;
            } else if (hasErrors) {
                this.score = Math.max(0, this.score - 10);
            }

            // The points: the words this check solved, in reading order (by
            // number, Across before Down at a shared number), then the bet,
            // banked or lost.
            gained.sort((a, b) => a.clue_number - b.clue_number || (a.direction === 'across' ? -1 : 1));
            const scored = scoreCheck(this.comboState(), {
                gained: gained.map(entry => ({ key: entryKey(entry), length: entry.characters.length })),
                wrong: wrongCells.size,
                staked,
            });
            this.applyComboState(scored.state);
            // A revealed puzzle's words were not solved: the check settles
            // them quietly, with no celebration to play.
            this.lastCheck = {
                id: (this.lastCheck?.id || 0) + 1,
                gained: this.revealedAll ? [] : gained.map(entryKey),
                beats: this.revealedAll ? [] : scored.beats,
                wrongCells: [...wrongCells],
                verdicts: deferVerdicts ? [...verdicts] : null,
                complete: allCorrect,
            };

            // If all words are correct, mark the puzzle as solved
            if (allCorrect) {
                this.stopTimer(); // Stop the timer when puzzle is complete

                // Celebrate with fireworks and sounds! (Not a revealed one.)
                if (!this.revealedAll) this.celebrateCompletion();

                const puzzleId = this.getPuzzleId(this.currentPuzzleMetadata);
                if (puzzleId) {
                    const day = this.getCurrentDay();
                    this.markPuzzleSolved(day, puzzleId);
                }
            }
        },
        comboState() {
            return { points: this.points, combo: this.combo, best: this.bestCombo, bestBonus: this.bestBonus, awarded: this.comboAwarded };
        },
        // Finished words no check has settled yet: what the bet rides on.
        // Right or wrong is not looked at, so showing it gives nothing away.
        stakedWords() {
            const awarded = new Set(this.comboAwarded);
            return this.crossword
                .filter(entry => !awarded.has(entryKey(entry)) && !this.completedWords.has(entryKey(entry)))
                .filter(entry => entry.characters.every((_, i) => entry.direction === 'across'
                    ? this.grid[entry.start_y]?.[entry.start_x + i]
                    : this.grid[entry.start_y + i]?.[entry.start_x]))
                .map(entry => ({ key: entryKey(entry), length: entry.characters.length }));
        },
        currentBet() {
            return betOn(this.stakedWords());
        },
        // Tell the phones in the room how the bet stands, and how the last
        // check went. The server keeps the latest one for a phone that joins late.
        shareBet() {
            if (!this.multiplayerRoomId) return;
            const { words, multiplier, bonus } = this.currentBet();
            const settled = this.lastCheck?.beats.find(beat => beat.kind === 'bank' || beat.kind === 'break');
            socket.emit('room_bet', {
                room: this.multiplayerRoomId,
                bet: {
                    points: this.points, words, multiplier, bonus,
                    check: this.lastCheck ? {
                        id: this.lastCheck.id,
                        clean: settled?.kind !== 'break',
                        bonus: settled?.kind === 'bank' ? settled.points : settled?.lostBonus || 0,
                    } : null,
                },
            });
        },
        applyComboState(next) {
            this.points = next.points;
            this.combo = next.combo;
            this.bestCombo = next.best;
            this.bestBonus = next.bestBonus;
            this.comboAwarded = next.awarded;
        },
        // One square was filled in for the solver: the run ends, and the words
        // through it earn nothing and leave the bet.
        noteReveal(row, col) {
            this.revealsUsed++;
            this.score = Math.max(0, this.score - 20);
            const helped = this.crossword.filter(entry => entry.direction === 'across'
                ? entry.start_y === row && col >= entry.start_x && col < entry.start_x + entry.characters.length
                : entry.start_x === col && row >= entry.start_y && row < entry.start_y + entry.characters.length);
            this.applyComboState(breakCombo(this.comboState(), helped.map(entryKey)));
        },
        getCurrentDay() {
            // Get the day of week from the puzzle metadata date
            if (!this.currentPuzzleMetadata || !this.currentPuzzleMetadata.date) {
                return 'monday';  // Fallback
            }

            // Parse date in YYMMDD format
            const dateStr = this.currentPuzzleMetadata.date;
            const year = parseInt('20' + dateStr.substring(0, 2));
            const month = parseInt(dateStr.substring(2, 4)) - 1;  // JS months are 0-indexed
            const day = parseInt(dateStr.substring(4, 6));

            const date = new Date(year, month, day);
            const dayOfWeek = date.getDay();  // 0 = Sunday, 1 = Monday, 2 = Tuesday, etc.

            const days = ['sunday', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday'];
            return days[dayOfWeek];
        },
        find_index(rowIndex, cellIndex) {
            // Find the clue number for a cell if it's the start of an entry
            for (const entry of this.crossword) {
                if (entry.start_y === rowIndex && entry.start_x === cellIndex) {
                    return entry.clue_number;
                }
            }
            return null;
        },
        // V2: Cell helper methods
        getCell(x, y) {
            return this.cellMap.get(`${x},${y}`);
        },
        getCellClasses(rowIndex, cellIndex) {
            const cell = this.getCell(cellIndex, rowIndex);
            if (!cell) return 'black-cell';

            const classes = [];
            if (cell.is_shaded) classes.push('shaded');
            if (cell.is_circled) classes.push('circled');
            if (cell.is_rebus) classes.push('rebus');

            return classes.join(' ');
        },
        isRebus(x, y) {
            const cell = this.getCell(x, y);
            return cell && cell.is_rebus;
        },
        getRebusCount(x, y) {
            const cell = this.getCell(x, y);
            if (!cell || !cell.is_rebus) return '';
            // Return the number of letters in the rebus
            return cell.letters.length;
        },
        getEntryByClueNumber(clueNumber, direction) {
            // Find an entry by its clue number and direction
            return this.crossword.find(entry =>
                entry.clue_number === clueNumber && entry.direction === direction
            );
        },
        getCellsForEntry(entry) {
            // Get all (x, y) coordinates for cells in an entry
            if (!entry) return [];

            const cells = [];
            for (let i = 0; i < entry.characters.length; i++) {
                const x = entry.direction === 'across' ? entry.start_x + i : entry.start_x;
                const y = entry.direction === 'across' ? entry.start_y : entry.start_y + i;
                cells.push({ x, y });
            }
            return cells;
        },
        getIntersectingClues(clueNumber, direction) {
            // Find all clues in the opposite direction that intersect with this clue
            const entry = this.getEntryByClueNumber(clueNumber, direction);
            if (!entry) return [];

            const entryCells = this.getCellsForEntry(entry);
            const oppositeDirection = direction === 'across' ? 'down' : 'across';
            const intersectingClues = [];

            // For each cell in the entry, find which opposite-direction clues contain it
            entryCells.forEach(({ x, y }) => {
                this.crossword.forEach(otherEntry => {
                    if (otherEntry.direction === oppositeDirection) {
                        const otherCells = this.getCellsForEntry(otherEntry);
                        const hasIntersection = otherCells.some(cell => cell.x === x && cell.y === y);

                        if (hasIntersection && !intersectingClues.some(c =>
                            c.clue_number === otherEntry.clue_number && c.direction === otherEntry.direction
                        )) {
                            intersectingClues.push(otherEntry);
                        }
                    }
                });
            });

            return intersectingClues;
        },
        isCellInActiveEntry(rowIndex, cellIndex) {
            // Check if a cell is part of the currently active entry
            if (!this.activeClueNumber || !this.activeDirection) return false;

            const entry = this.getEntryByClueNumber(this.activeClueNumber, this.activeDirection);
            if (!entry) return false;

            const cells = this.getCellsForEntry(entry);
            return cells.some(cell => cell.x === cellIndex && cell.y === rowIndex);
        },
        isClueAffected(entry) {
            // Check if a clue intersects with the currently active clue
            if (!this.activeClueNumber || !this.activeDirection) return false;
            if (entry.direction === this.activeDirection) return false;

            const intersectingClues = this.getIntersectingClues(this.activeClueNumber, this.activeDirection);
            return intersectingClues.some(c =>
                c.clue_number === entry.clue_number && c.direction === entry.direction
            );
        },
        isActiveClue(entry) {
            // Check if this is the currently active clue
            return this.activeClueNumber === entry.clue_number &&
                this.activeDirection === entry.direction;
        },
        isCellInAffectedClue(entry, cellIndex) {
            // Check if a specific cell in an affected clue intersects with the active clue
            if (!this.activeClueNumber || !this.activeDirection) return false;
            if (entry.direction === this.activeDirection) return false;

            // Get the active entry
            const activeEntry = this.getEntryByClueNumber(this.activeClueNumber, this.activeDirection);
            if (!activeEntry) return false;

            // Get the position of this cell in the affected entry
            const x = entry.direction === 'across' ? entry.start_x + cellIndex : entry.start_x;
            const y = entry.direction === 'across' ? entry.start_y : entry.start_y + cellIndex;

            // Check if this position is in the active entry
            const activeCells = this.getCellsForEntry(activeEntry);
            return activeCells.some(cell => cell.x === x && cell.y === y);
        },
        calculateGridSize() {
            // Use metadata dimensions if available, otherwise calculate from entries
            if (this.currentPuzzleMetadata && this.currentPuzzleMetadata.width && this.currentPuzzleMetadata.height) {
                const width = this.currentPuzzleMetadata.width;
                const height = this.currentPuzzleMetadata.height;
                this.grid = Array(height).fill().map(() => Array(width).fill(null));  // null = black square
                console.log(`Grid size from metadata: ${width} x ${height}`);
            } else {
                // Fallback: Calculate grid dimensions from entries
                let maxX = 0;
                let maxY = 0;

                this.crossword.forEach(entry => {
                    const length = entry.characters.length;

                    if (entry.direction === 'across') {
                        maxX = Math.max(maxX, entry.start_x + length);
                        maxY = Math.max(maxY, entry.start_y + 1);
                    } else {
                        maxX = Math.max(maxX, entry.start_x + 1);
                        maxY = Math.max(maxY, entry.start_y + length);
                    }
                });

                this.grid = Array(maxY).fill().map(() => Array(maxX).fill(null));  // null = black square
                console.log(`Grid size calculated: ${maxX} x ${maxY}`);
            }
        },
        generateGrid() {
            // Grid is already initialized as full black squares (null values) in calculateGridSize
            // This method now just ensures the grid structure is ready
            console.log(`Grid initialized with ${this.grid.length} rows and ${this.grid[0]?.length || 0} columns`);
        },
        placeWords() {
            // Replace black squares with actual cells based on entries
            this.crossword.forEach(entry => {
                const wordLength = entry.characters.length;

                if (entry.direction === 'across') {
                    for (let i = 0; i < wordLength; i++) {
                        this.grid[entry.start_y][entry.start_x + i] = '';  // Empty string for user input
                    }
                } else {  // down
                    for (let i = 0; i < wordLength; i++) {
                        this.grid[entry.start_y + i][entry.start_x] = '';  // Empty string for user input
                    }
                }
            });
            console.log(`Placed ${this.crossword.length} entries in grid`);
        },
        handle_grid_cell_click(rowIndex, cellIndex) {
            const opposite = this.direction === 'across' ? 'down' : 'across';
            const sameCell = Boolean(
                this.selectedCell &&
                this.selectedCell.row === rowIndex &&
                this.selectedCell.col === cellIndex
            );
            if (sameCell) {
                if (this.findWordAt(rowIndex, cellIndex, opposite)) {
                    this.direction = opposite;
                }
            } else if (!this.findWordAt(rowIndex, cellIndex, this.direction) &&
                       this.findWordAt(rowIndex, cellIndex, opposite)) {
                this.direction = opposite;
            }
            this.selectedCell = { row: rowIndex, col: cellIndex };
            this.selectWordAt(rowIndex, cellIndex);
        },
        selectWordAt(rowIndex, cellIndex) {
            // Keep clue-list/grid highlights in sync with the focused cell.
            const entry = this.findCurrentWord(rowIndex, cellIndex);
            if (!entry) return;
            this.activeClueNumber = entry.clue_number;
            this.activeDirection = entry.direction;
        },
        handle_clue_click(event, entry) {
            // Set the direction to match the entry
            this.direction = entry.direction;

            // Set active clue for highlighting
            this.activeClueNumber = entry.clue_number;
            this.activeDirection = entry.direction;
            this.selectedCell = { row: entry.start_y, col: entry.start_x };

            // The cursor goes writable first: the grid node already exists, so
            // focus it synchronously instead of waiting for the selection
            // render to commit — this also folds the cursor render into the
            // same commit. The view scrolls to meet it best-effort on the
            // next frame; input is accepted meanwhile.
            focusEntryStart(this, entry);
        },
        handle_cell_click(event, entry, cellIndex) {
            // Stop event propagation so it doesn't trigger the clue wrapper click
            event.stopPropagation();

            // Set the direction to match the entry
            this.direction = entry.direction;

            // Calculate the actual cell position based on direction and index
            const x = entry.direction === 'across' ? entry.start_x + cellIndex : entry.start_x;
            const y = entry.direction === 'across' ? entry.start_y : entry.start_y + cellIndex;
            this.selectedCell = { row: y, col: x };

            // Focus on the specific cell, synchronously like a clue click: the
            // node exists, so the cursor is writable before the commit.
            focusCell(this, y, x, { deferScroll: true });
        },
        getCurrentAnswer(entry) {
            // Get current user input for an entry
            const answer = [];

            for (let i = 0; i < entry.characters.length; i++) {
                const x = entry.direction === 'across' ? entry.start_x + i : entry.start_x;
                const y = entry.direction === 'across' ? entry.start_y : entry.start_y + i;
                const value = this.grid[y]?.[x];
                answer.push((value === null || value === undefined || value === '') ? ' ' : value);
            }

            return answer;  // Array of characters
        },
        find_solution(rowIndex, cellIndex) {
            // Find the correct answer for a cell
            const cell = this.getCell(cellIndex, rowIndex);
            if (!cell) return null;

            // Return the letters from the Character model
            return cell.letters;
        },
        findWordAt(rowIndex, cellIndex, direction = this.direction) {
            // Find the entry that contains this cell in the specified direction
            for (const entry of this.crossword) {
                if (entry.direction === direction) {
                    const length = entry.characters.length;
                    if (entry.direction === 'across') {
                        if (entry.start_y === rowIndex &&
                            cellIndex >= entry.start_x &&
                            cellIndex < entry.start_x + length) {
                            return entry;
                        }
                    } else {  // down
                        if (entry.start_x === cellIndex &&
                            rowIndex >= entry.start_y &&
                            rowIndex < entry.start_y + length) {
                            return entry;
                        }
                    }
                }
            }
            return null;
        },
        findCurrentWord(rowIndex, cellIndex) {
            return this.findWordAt(rowIndex, cellIndex, this.direction);
        },
        stepClue(delta = 1) {
            if (!this.crossword || this.crossword.length === 0) return null;
            const across = this.crossword
                .filter(entry => entry.direction === 'across')
                .sort((a, b) => a.clue_number - b.clue_number);
            const down = this.crossword
                .filter(entry => entry.direction === 'down')
                .sort((a, b) => a.clue_number - b.clue_number);
            const ordered = [...across, ...down];
            if (ordered.length === 0) return null;

            const step = delta < 0 ? -1 : 1;
            let currentIndex = -1;
            if (this.activeClueNumber !== null && this.activeDirection) {
                currentIndex = ordered.findIndex(
                    entry => entry.clue_number === this.activeClueNumber && entry.direction === this.activeDirection
                );
            }
            if (currentIndex === -1 && this.selectedCell) {
                const current = this.findCurrentWord(this.selectedCell.row, this.selectedCell.col);
                if (current) {
                    currentIndex = ordered.findIndex(
                        entry => entry.clue_number === current.clue_number && entry.direction === current.direction
                    );
                }
            }

            const total = ordered.length;
            let target = null;
            if (currentIndex === -1) {
                const start = step > 0 ? 0 : total - 1;
                for (let offset = 0; offset < total; offset++) {
                    const candidate = ordered[((start + step * offset) % total + total) % total];
                    if (!this.completedWords.has(entryKey(candidate))) {
                        target = candidate;
                        break;
                    }
                }
                if (!target) {
                    target = ordered[start];
                }
            } else {
                for (let offset = 1; offset <= total; offset++) {
                    const candidate = ordered[((currentIndex + step * offset) % total + total) % total];
                    if (!this.completedWords.has(entryKey(candidate))) {
                        target = candidate;
                        break;
                    }
                }
                if (!target) {
                    target = ordered[((currentIndex + step) % total + total) % total];
                }
            }

            let targetRow = target.start_y;
            let targetCol = target.start_x;
            for (let i = 0; i < target.characters.length; i++) {
                const col = target.direction === 'across' ? target.start_x + i : target.start_x;
                const row = target.direction === 'across' ? target.start_y : target.start_y + i;
                const value = this.grid[row]?.[col];
                if (value === '' || value === undefined) {
                    targetRow = row;
                    targetCol = col;
                    break;
                }
            }

            this.direction = target.direction;
            this.activeClueNumber = target.clue_number;
            this.activeDirection = target.direction;
            this.selectedCell = { row: targetRow, col: targetCol };
            focusCell(this, targetRow, targetCol, { deferScroll: true });
            return target;
        },
        isWordEdge(rowIndex, cellIndex, direction) {
            // True when this cell is the last cell going forward, or the first
            // going backward, inside the word currently under the cursor.
            const word = this.findCurrentWord(rowIndex, cellIndex);
            if (!word) return false;
            if (this.direction === 'across') {
                return direction === 'forward'
                    ? cellIndex === word.start_x + word.characters.length - 1
                    : cellIndex === word.start_x;
            }
            return direction === 'forward'
                ? rowIndex === word.start_y + word.characters.length - 1
                : rowIndex === word.start_y;
        },
        move(rowIndex, cellIndex, direction) {
            const sign = direction === 'forward' ? 1 : -1;

            // A word boundary is a hard stop. Finishing a clue used to teleport the
            // reader to the next clue of the same direction, halfway across the
            // grid; the cursor arrived somewhere the eyes had not agreed to go.
            // Crossing a boundary is now a decision, made with a clue click, a cell
            // click, or Tab - never as a side effect of typing the last letter.
            if (this.isWordEdge(rowIndex, cellIndex, direction)) return;

            // Check bounds
            if (this.direction === 'across' && (cellIndex + 1 * sign < 0 || cellIndex + 1 * sign >= this.grid[0].length)) {
                return;
            } else if (this.direction === 'down' && (rowIndex + 1 * sign < 0 || rowIndex + 1 * sign >= this.grid.length)) {
                return;
            }

            let targetX = cellIndex + sign * (this.direction === 'across');
            let targetY = rowIndex + sign * (this.direction === 'down');
            let targetCell = this.grid[targetY][targetX];

            // If target is a valid cell (not black square), move there. The
            // focus lands synchronously — adjacent cell, native scroll — so
            // the keystroke's letter and the cursor commit together.
            if (targetCell !== null) {
                this.selectedCell = { row: targetY, col: targetX };
                focusCell(this, targetY, targetX);
                this.selectWordAt(targetY, targetX);
            } else {
                // Target is a black square, skip over it recursively
                this.move(targetY, targetX, direction);
            }
        },
        handle_crossword_cell_keydown(event, rowIndex, cellIndex) {
            // Check if this is a rebus cell and Space is pressed
            const isRebusCell = this.isRebus(cellIndex, rowIndex);
            if (event.key === ' ') {
                event.preventDefault();
                if (isRebusCell) {
                    this.openRebusMenu(event, rowIndex, cellIndex);
                    return;
                }
                const opposite = this.direction === 'across' ? 'down' : 'across';
                if (this.findWordAt(rowIndex, cellIndex, opposite)) {
                    this.direction = opposite;
                }
                this.selectedCell = { row: rowIndex, col: cellIndex };
                this.selectWordAt(rowIndex, cellIndex);
                return;
            }

            if (event.key === 'Tab') {
                event.preventDefault();
                if (!this.selectedCell) {
                    this.selectedCell = { row: rowIndex, col: cellIndex };
                }
                this.stepClue(event.shiftKey ? -1 : 1);
                return;
            }

            if (event.key === "ArrowRight") {
                if (this.direction === 'across')
                    this.move(rowIndex, cellIndex, 'forward');
                else {
                    this.direction = 'across';
                    this.selectedCell = { row: rowIndex, col: cellIndex };
                    this.selectWordAt(rowIndex, cellIndex);
                }
            } else if (event.key === "ArrowLeft") {
                if (this.direction === 'across')
                    this.move(rowIndex, cellIndex, 'backward');
                else {
                    this.direction = 'across';
                    this.selectedCell = { row: rowIndex, col: cellIndex };
                    this.selectWordAt(rowIndex, cellIndex);
                }
            } else if (event.key === "ArrowDown") {
                if (this.direction === 'down')
                    this.move(rowIndex, cellIndex, 'forward');
                else {
                    this.direction = 'down';
                    this.selectedCell = { row: rowIndex, col: cellIndex };
                    this.selectWordAt(rowIndex, cellIndex);
                }
            } else if (event.key === "ArrowUp") {
                if (this.direction === 'down')
                    this.move(rowIndex, cellIndex, 'backward');
                else {
                    this.direction = 'down';
                    this.selectedCell = { row: rowIndex, col: cellIndex };
                    this.selectWordAt(rowIndex, cellIndex);
                }
            } else if (event.key === "Backspace") {
                this.grid[rowIndex][cellIndex] = '';
                this.$forceUpdate();
                event.preventDefault();
                this.selectedCell = { row: rowIndex, col: cellIndex };
                this.move(rowIndex, cellIndex, 'backward');
            } else if (event.key.length === 1 && /^[a-zA-Z]$/.test(event.key)) {
                // A rebus is typed in its editor, which starts from this letter
                // (replacing the old fill, as typing on any other square does).
                if (isRebusCell) {
                    event.preventDefault();
                    this.openRebusMenu(event, rowIndex, cellIndex, event.key.toUpperCase());
                    return;
                }
                this.grid[rowIndex][cellIndex] = event.key.toUpperCase();
                this.$forceUpdate();
                event.preventDefault();
                this.selectedCell = { row: rowIndex, col: cellIndex };
                this.move(rowIndex, cellIndex, 'forward');
                if (this.isChecking) {
                    this.clearChecks();
                }
            }
        },
        handle_crossword_cell_contextmenu(event, rowIndex, cellIndex) {
            event.preventDefault(); // Prevent the default context menu from appearing

            // Check if this is a rebus cell
            const isRebusCell = this.isRebus(cellIndex, rowIndex);

            if (isRebusCell) {
                // The editor offers the reveal, so that opening it to type an
                // answer never costs one by accident.
                this.openRebusMenu(event, rowIndex, cellIndex);
            } else {
                // Only reveal if the cell is empty
                const currentValue = this.grid[rowIndex][cellIndex];
                if (currentValue === '' || currentValue === null || currentValue === undefined) {
                    this.revealCell(rowIndex, cellIndex);
                }
            }
        },
        revealCell(rowIndex, cellIndex) {
            // Fill one square with its whole answer, at the price of a reveal.
            const solution = this.find_solution(rowIndex, cellIndex);
            if (!solution) return;
            this.grid[rowIndex][cellIndex] = solution.toUpperCase();
            this.$forceUpdate();

            this.noteReveal(rowIndex, cellIndex);

            // Clear any check marks if they're showing
            if (this.isChecking) {
                this.clearChecks();
            }
        },
        openRebusMenu(event, rowIndex, cellIndex, typed = '') {
            // Start from the letter just typed, or else the current value
            this.rebusInputValue = typed || this.grid[rowIndex][cellIndex] || '';
            this.rebusMenuCell = { row: rowIndex, col: cellIndex };

            // Position the menu near the cell
            const cellElement = event.target.closest('.grid-cell');
            if (cellElement) {
                const rect = cellElement.getBoundingClientRect();
                this.rebusMenuPosition = {
                    x: rect.left + rect.width / 2,
                    y: rect.bottom + 10
                };
            } else {
                this.rebusMenuPosition = { x: event.clientX, y: event.clientY };
            }

            this.showRebusMenu = true;

            // Focus the input after menu is shown
            this.$nextTick(() => {
                const input = document.querySelector('.rebus-context-menu-input');
                if (input) {
                    input.focus();
                    // A typed letter is the start of the answer: keep it, and
                    // let the next letter follow it.
                    if (typed) input.setSelectionRange(input.value.length, input.value.length);
                    else input.select();
                }
                this.keepRebusMenuOnScreen(cellElement);
            });
        },
        keepRebusMenuOnScreen(cellElement) {
            // Near the bottom of the window the menu opens above its square;
            // near a side it slides in until all of it shows.
            const menu = document.querySelector('.rebus-context-menu');
            if (!menu) return;
            const gap = 10;
            const { width, height } = menu.getBoundingClientRect();
            const square = cellElement?.getBoundingClientRect();
            let { x, y } = this.rebusMenuPosition;
            if (y + height + gap > window.innerHeight) {
                y = Math.max(gap, (square ? square.top : y) - gap - height);
            }
            x = Math.max(gap + width / 2, Math.min(x, window.innerWidth - gap - width / 2));
            if (x !== this.rebusMenuPosition.x || y !== this.rebusMenuPosition.y) {
                this.rebusMenuPosition = { x, y };
            }
        },
        closeRebusMenu({ restoreFocus = true } = {}) {
            const { row, col } = this.rebusMenuCell;
            const wasOpen = this.showRebusMenu;
            this.showRebusMenu = false;
            this.rebusInputValue = '';
            this.rebusMenuCell = { row: -1, col: -1 };
            // Hand the cursor back to the square, so solving goes on from there.
            if (wasOpen && restoreFocus && row >= 0 && col >= 0) {
                this.selectedCell = { row, col };
                focusCell(this, row, col);
                this.selectWordAt(row, col);
            }
        },
        revealRebus() {
            const { row, col } = this.rebusMenuCell;
            if (row >= 0 && col >= 0) this.revealCell(row, col);
            this.closeRebusMenu();
        },
        saveRebusValue() {
            const { row, col } = this.rebusMenuCell;
            // One square holds one run of letters, however it was spaced
            const value = this.rebusInputValue.toUpperCase().replace(/\s+/g, '');
            if (row >= 0 && col >= 0) {
                this.grid[row][col] = value;
                this.$forceUpdate();

                // Clear any check marks if they're showing
                if (this.isChecking) {
                    this.clearChecks();
                }
            }
            this.closeRebusMenu();
            // A filled square moves the cursor on, as typing a letter does.
            if (value && row >= 0 && col >= 0) this.move(row, col, 'forward');
        },
        handleRebusMenuKeydown(event) {
            if (event.key === 'Enter') {
                event.preventDefault();
                this.saveRebusValue();
            } else if (event.key === 'Escape') {
                event.preventDefault();
                this.closeRebusMenu();
            }
        },
        handleDocumentClick(event) {
            // Close rebus menu if clicking outside of it
            if (this.showRebusMenu) {
                const menu = document.querySelector('.rebus-context-menu');
                if (menu && !menu.contains(event.target)) {
                    // The click has already chosen where the cursor goes.
                    this.closeRebusMenu({ restoreFocus: false });
                }
            }
        },
        clearChecks() {
            this.isChecking = false;
            document.querySelectorAll('.grid-cell input').forEach(input => {
                input.classList.remove('red', 'green');
            });
        },
        revealAll() {
            if (!confirm('Are you sure you want to reveal all answers? This will complete the puzzle and set your points to zero.')) {
                return;
            }

            // Reveal all cells
            this.crossword.forEach(entry => {
                for (let i = 0; i < entry.characters.length; i++) {
                    const x = entry.direction === 'across' ? entry.start_x + i : entry.start_x;
                    const y = entry.direction === 'across' ? entry.start_y : entry.start_y + i;

                    // Only count as a reveal if the cell was empty
                    if (!this.grid[y][x] || this.grid[y][x] === '') {
                        this.revealsUsed++;
                    }

                    this.grid[y][x] = entry.characters[i].letters.toUpperCase();
                }
            });

            this.$forceUpdate();

            // Revealing everything means the puzzle was not solved: the points
            // and the board's light go to zero and stay there for this puzzle.
            this.revealedAll = true;
            this.score = 0;
            this.applyComboState(forfeitCombo(this.comboState(), this.crossword.map(entryKey)));

            // Clear any check marks if they're showing
            if (this.isChecking) {
                this.clearChecks();
            }

            // Mark puzzle as complete
            this.stopTimer();
            const puzzleId = this.getPuzzleId(this.currentPuzzleMetadata);
            if (puzzleId) {
                const day = this.getCurrentDay();
                this.markPuzzleSolved(day, puzzleId);
            }
        },
        async fillCache(day, count) {
            if (!(day in this.cachedCrosswordsCount)) return;
            // Don't start caching if we already have 50 puzzles
            const currentCount = this.cachedCrosswordsCount[day];
            if (currentCount >= 50 || this.activeCaching[day] || this.cachingErrors[day] > 3) {
                return;
            }

            this.activeCaching[day] = true;
            let successfulCaches = 0;
            // Refusals (solved, duplicate, invalid) are not progress: after a
            // run of them the well is dry for now, so stop instead of burning
            // the backend until the request count runs out.
            let consecutiveSkips = 0;

            try {
                for (let i = 0; i < count && this.cachedCrosswordsCount[day] < 50; i++) {
                    try {
                        const response = await axios.get(`${this.baseUrl}/random_crossword/${day}`);
                        if (await this.cacheCrossword(day, response.data)) {
                            successfulCaches++;
                            consecutiveSkips = 0;
                        } else {
                            consecutiveSkips++;
                            if (consecutiveSkips >= 8) break;
                        }
                        this.cachingErrors[day] = 0;
                        await new Promise(resolve => setTimeout(resolve, 100));
                    } catch (error) {
                        console.error(`Error caching ${day} crossword:`, error);
                        this.cachingErrors[day]++;
                        if (this.cachingErrors[day] > 3) break;
                        await new Promise(resolve => setTimeout(resolve, 1000));
                    }
                }
            } finally {
                this.activeCaching[day] = false;

                // Only retry if we need more and haven't hit error limit
                if (this.cachedCrosswordsCount[day] < 50 &&
                    successfulCaches > 0 &&
                    this.cachingErrors[day] <= 3 &&
                    !this.isOffline) {
                    setTimeout(() => this.checkAndStartCaching(), 5000);
                }
            }
        },
        async ensureCachesFilled() {
            const days = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday'];
            let needsCaching = false;

            // First check if any days need caching
            for (const day of days) {
                if (this.cachedCrosswordsCount[day] < 50 && this.cachingErrors[day] <= 3) {
                    needsCaching = true;
                    break;
                }
            }

            // If no days need caching, don't proceed
            if (!needsCaching) return;

            // Otherwise, start caching for days that need it
            for (const day of days) {
                if (this.cachedCrosswordsCount[day] < 50 && this.cachingErrors[day] <= 3) {
                    await this.fillCache(day, 50 - this.cachedCrosswordsCount[day]);
                }
            }
        },
        // New methods for solved puzzles modal
        async openSolvedModal() {
            await this.populateSolvedPuzzlesList();
            this.showSolvedModal = true;
        },
        closeSolvedModal() {
            this.showSolvedModal = false;
        },
        openCacheModal() {
            this.updateCachedCounts(); // Refresh counts before showing
            this.showCacheModal = true;
        },
        closeCacheModal() {
            this.showCacheModal = false;
        },
        async manuallyStartCaching() {
            if (this.isCachingInProgress) {
                this.showNotice('Caching is already in progress!', 'info');
                return;
            }

            // Clear the timestamp to allow immediate caching
            localStorage.removeItem('lastCachingTime');

            // Start caching
            await this.checkAndStartCaching(true);

            // Update the display
            this.updateCachedCounts();
        },
        async populateSolvedPuzzlesList() {
            const days = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'];
            const allSolved = {};

            // Initialize empty arrays for each day
            days.forEach(day => {
                allSolved[day] = [];
            });

            // Fetch from backend database
            try {
                const response = await axios.get(`${this.baseUrl}/api/completed_puzzles`);
                const backendPuzzles = response.data;

                // Group backend puzzles by weekday
                backendPuzzles.forEach(puzzle => {
                    const day = puzzle.weekday;
                    if (allSolved[day]) {
                        allSolved[day].push({
                            id: puzzle.puzzle_date,
                            title: puzzle.title,
                            authors: puzzle.authors,
                            dayOfWeekSolved: day,
                            dateSolved: puzzle.completed_at,
                            timeTaken: puzzle.time_taken,
                            points: puzzle.points,
                            score: puzzle.score // Puzzles finished before points were kept
                        });
                    }
                });

                // Sort puzzles by completion date (most recent first)
                days.forEach(day => {
                    allSolved[day].sort((a, b) => new Date(b.dateSolved) - new Date(a.dateSolved));
                });

            } catch (error) {
                console.error('Error fetching completed puzzles from backend:', error);
                this.showNotice('Unable to load completed puzzles. Please make sure the server is running.', 'error');
            }

            this.solvedPuzzlesList = allSolved;
        },

        async markCurrentPuzzleAsComplete(onConfirmed = undefined) {
            if (!this.currentPuzzleMetadata) {
                this.showNotice?.('No puzzle loaded to mark as complete.', 'warning');
                return false;
            }

            if (!confirm("Are you sure you want to mark this puzzle as complete? You won't see it again.")) return false;
            const puzzleId = this.getPuzzleId(this.currentPuzzleMetadata);
            if (!puzzleId) return false;
            const day = this.getCurrentDay();
            await this.markPuzzleSolved(day, puzzleId);
            await onConfirmed?.();
            this.showNotice?.('Puzzle marked as complete. Loading a new one.', 'info');
            this.loadCrossword(this.selectedWeekday);
            return true;
        },

        // Multiplayer Methods
        openMultiplayerModal() {
            this.showMultiplayerModal = true;
        },
        closeMultiplayerModal() {
            this.showMultiplayerModal = false;
        },
        async startMultiplayerSession() {
            if (!this.currentPuzzleMetadata) return;
            try {
                const response = await axios.post('/api/multiplayer/create', {
                    date: this.currentPuzzleMetadata.date
                });
                this.multiplayerHostKey = response.data.host_key;
                this.multiplayerRoomId = response.data.room_id;

                // Get QRs
                const qr1 = await axios.get(`/api/multiplayer/qr/${this.multiplayerRoomId}/across`);
                this.qrAcross = qr1.data.qr_image;

                const qr2 = await axios.get(`/api/multiplayer/qr/${this.multiplayerRoomId}/down`);
                this.qrDown = qr2.data.qr_image;

                // Join room as spectator/host (the socket is opened on demand;
                // emits are buffered until it connects)
                socket.connect?.();
                socket.emit('join', { room: this.multiplayerRoomId, role: 'host', host_key: this.multiplayerHostKey });

            } catch (error) {
                console.error("Failed to start session:", error);
                this.showNotice('Failed to start multiplayer session.', 'error');
            }
        },
        async createHotspot() {
            try {
                await axios.post('/api/system/wifi');
            } catch (error) {
                this.showNotice('Failed to open system settings.', 'error');
            }
        },

        // Celebration Methods
        celebrateCompletion() {
            // Determine celebration level based on score
            let celebrationLevel = 'basic';
            let soundCount = 1;

            if (this.score >= 90) {
                celebrationLevel = 'spectacular';
                soundCount = 5;
            } else if (this.score >= 70) {
                celebrationLevel = 'great';
                soundCount = 3;
            } else if (this.score >= 50) {
                celebrationLevel = 'good';
                soundCount = 2;
            }

            console.log(`Celebrating with ${celebrationLevel} level! Score: ${this.score}`);

            // Show celebration overlay
            this.showFireworks = true;

            // Play sounds
            this.playCelebrationSounds(soundCount, celebrationLevel);

            // Auto-hide after the finale card has had its moment
            if (this.fireworksTimeout) {
                clearTimeout(this.fireworksTimeout);
            }
            this.fireworksTimeout = setTimeout(() => {
                this.fireworksTimeout = null;
                this.stopFireworks();
            }, 9000);
        },

        stopFireworks() {
            this.showFireworks = false;
            if (this.fireworksTimeout) {
                clearTimeout(this.fireworksTimeout);
                this.fireworksTimeout = null;
            }
        },

        playCelebrationSounds(count, level) {
            // Create AudioContext for sound generation
            const AudioContext = window.AudioContext || window.webkitAudioContext;
            if (!AudioContext) return;

            const audioContext = new AudioContext();

            // Play multiple ascending tones
            for (let i = 0; i < count; i++) {
                setTimeout(() => {
                    this.playVictoryTone(audioContext, i, level);
                }, i * 300);
            }

            // Grand finale sound for spectacular
            if (level === 'spectacular') {
                setTimeout(() => {
                    this.playGrandFinale(audioContext);
                }, count * 300 + 200);
            }
        },

        playVictoryTone(audioContext, index, level) {
            const oscillator = audioContext.createOscillator();
            const gainNode = audioContext.createGain();

            oscillator.connect(gainNode);
            gainNode.connect(audioContext.destination);

            // Ascending scale frequencies
            const frequencies = [523.25, 587.33, 659.25, 783.99, 880.00, 987.77, 1046.50];
            oscillator.frequency.value = frequencies[index % frequencies.length];
            oscillator.type = level === 'spectacular' ? 'sine' : 'triangle';

            gainNode.gain.setValueAtTime(0.3, audioContext.currentTime);
            gainNode.gain.exponentialRampToValueAtTime(0.01, audioContext.currentTime + 0.5);

            oscillator.start(audioContext.currentTime);
            oscillator.stop(audioContext.currentTime + 0.5);
        },

        playGrandFinale(audioContext) {
            // Play a triumphant chord
            const frequencies = [523.25, 659.25, 783.99]; // C major chord

            frequencies.forEach((freq, i) => {
                const oscillator = audioContext.createOscillator();
                const gainNode = audioContext.createGain();

                oscillator.connect(gainNode);
                gainNode.connect(audioContext.destination);

                oscillator.frequency.value = freq;
                oscillator.type = 'sine';

                gainNode.gain.setValueAtTime(0.2, audioContext.currentTime);
                gainNode.gain.exponentialRampToValueAtTime(0.01, audioContext.currentTime + 1.5);

                oscillator.start(audioContext.currentTime);
                oscillator.stop(audioContext.currentTime + 1.5);
            });
        }
    }
};
}
