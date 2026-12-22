// Solver behavior for the React mobile client (frozen port; the Vue
// originals are shelved in git history).
export function createOptions({ axios, socket, ROOM_ID, INITIAL_ROLE, setTimeout, clearTimeout, setInterval, clearInterval, requestAnimationFrame, cancelAnimationFrame }) {
  return {
    el: '#app',
    delimiters: ['[[', ']]'],
    data: {
        role: INITIAL_ROLE,
        crossword: [],
        grid: {}, // Map "row,col" -> value
        activeEntry: null,
        activeCharIndex: 0,
        showSwapRequest: false,
        puzzleDate: null,
        isChecking: false,
        checkedGrid: {}, // The letters as they stood when Check was pressed
        bet: null, // The room's points and bonus, kept by the computer hosting it
        betResult: null, // How the last check went, shown for a moment
        betResultTimer: null,
        solvedKeys: [] // List of "clue_number-direction" for solved entries
    },
    computed: {
        myEntries() {
            if (!this.crossword) return [];
            return this.crossword.filter(e => e.direction === this.role);
        },
        sortedEntries() {
            return [...this.myEntries].sort((a, b) => {
                const aSolved = this.solvedKeys.includes(`${a.clue_number}-${a.direction}`);
                const bSolved = this.solvedKeys.includes(`${b.clue_number}-${b.direction}`);
                if (aSolved === bSolved) {
                    return a.clue_number - b.clue_number;
                }
                return aSolved ? 1 : -1;
            });
        },
        checkButtonLabel() {
            return this.isChecking ? "Clear Errors" : "Check";
        }
    },
    methods: {
        toggleCheck() {
            if (!this.isChecking) {
                // Enter check mode
                this.isChecking = true;
                this.checkedGrid = { ...this.grid };
                // Checking settles the room's bet, on the host's screen
                socket.emit('request_check', { room: ROOM_ID });
            } else {
                // Clear errors and exit check mode
                this.clearIncorrectAndMarkSolved();
                this.isChecking = false;
            }
        },
        receiveBet(bet) {
            const check = bet?.check;
            // A check this phone already knew of (or one from before it joined) is not news
            if (this.bet && check && check.id !== this.bet.check?.id && check.bonus > 0) {
                this.betResult = { clean: check.clean, bonus: check.bonus };
                clearTimeout(this.betResultTimer);
                this.betResultTimer = setTimeout(() => { this.betResult = null; }, 5000);
            }
            this.bet = bet;
        },
        clearIncorrectAndMarkSolved() {
            // First, identify fully correct entries BEFORE clearing anything
            // (Actually, we can just check if they are correct now)

            // 1. Mark solved entries
            this.myEntries.forEach(entry => {
                const key = `${entry.clue_number}-${entry.direction}`;
                if (this.solvedKeys.includes(key)) return; // Already solved

                const isPerfect = entry.characters.every((char, idx) => {
                    return this.wasChecked(entry, idx) && this.isCellCorrect(entry, idx);
                });

                if (isPerfect) {
                    this.solvedKeys.push(key);
                }
            });

            // 2. Clear incorrect cells
            // We iterate over all entries to find incorrect cells.
            // Note: A cell might be part of two entries. If it's wrong in one, it's wrong in both.
            // We can just iterate over all myEntries and clear incorrect cells.
            this.myEntries.forEach(entry => {
                entry.characters.forEach((char, idx) => {
                    const val = this.getCellValue(entry, idx);
                    if (val && this.wasChecked(entry, idx) && !this.isCellCorrect(entry, idx)) {
                        // It's incorrect, clear it
                        const { row, col } = this.getCoordinates(entry, idx);

                        // Only clear if it hasn't been cleared yet (to avoid double emit)
                        if (this.grid[`${row},${col}`]) {
                            this.$set(this.grid, `${row},${col}`, '');
                            socket.emit('update_cell', {
                                room: ROOM_ID,
                                row: row,
                                col: col,
                                value: ''
                            });
                        }
                    }
                });
            });
        },
        // A check speaks only for the letters it saw. One typed since, here or by
        // the partner, stays unjudged until the next check settles the bet.
        wasChecked(entry, idx) {
            const { row, col } = this.getCoordinates(entry, idx);
            const key = `${row},${col}`;
            return Boolean(this.grid[key]) && this.grid[key] === this.checkedGrid[key];
        },
        isEntryFilled(entry) {
            return entry.characters.every((char, idx) => {
                return !!this.getCellValue(entry, idx);
            });
        },
        isCellCorrect(entry, idx) {
            const val = this.getCellValue(entry, idx);
            if (!val) return false;
            const correctVal = entry.characters[idx].letters.toUpperCase();
            return val.toUpperCase() === correctVal;
        },
        async loadPuzzle(date) {
            try {
                const response = await axios.get(`/crossword_by_date/${date}`);
                this.crossword = response.data.entries;
            } catch (error) {
                console.error("Failed to load puzzle:", error);
                alert("Failed to load puzzle data.");
            }
        },
        getCellValue(entry, index) {
            const { row, col } = this.getCoordinates(entry, index);
            return this.grid[`${row},${col}`] || '';
        },
        getCoordinates(entry, index) {
            let row = entry.start_y;
            let col = entry.start_x;
            if (entry.direction === 'across') {
                col += index;
            } else {
                row += index;
            }
            return { row, col };
        },
        selectEntry(entry) {
            this.activeEntry = entry;
            this.activeCharIndex = 0;
            this.$nextTick(() => {
                if (this.$refs.hiddenInput && this.$refs.hiddenInput[0]) {
                    this.$refs.hiddenInput[0].focus();
                }
            });
        },
        focusInput(entry, index) {
            this.activeEntry = entry;
            this.activeCharIndex = index;
            this.$nextTick(() => {
                if (this.$refs.hiddenInput && this.$refs.hiddenInput[0]) {
                    this.$refs.hiddenInput[0].focus();
                }
            });
        },
        handleInput(e) {
            const val = e.target.value;
            if (!val) return;

            const char = val.slice(-1).toUpperCase();
            e.target.value = ''; // Clear input

            // Update local grid immediately for responsiveness
            // A rebus square takes letters until it holds as many as its
            // answer; typing on a full one starts it over.
            const { row, col } = this.getCoordinates(this.activeEntry, this.activeCharIndex);
            const size = this.activeEntry.characters[this.activeCharIndex].letters.length;
            const current = this.grid[`${row},${col}`] || '';
            const value = size > 1 && current.length < size ? current + char : char;
            this.$set(this.grid, `${row},${col}`, value);

            // Emit update
            socket.emit('update_cell', {
                room: ROOM_ID,
                row: row,
                col: col,
                value
            });

            // Move to next char once this square is full
            if (value.length >= size && this.activeCharIndex < this.activeEntry.characters.length - 1) {
                this.activeCharIndex++;
            }
        },
        handleKeydown(e) {
            if (e.key === 'Backspace') {
                const { row, col } = this.getCoordinates(this.activeEntry, this.activeCharIndex);

                // If current cell is empty, move back and delete there
                // (a rebus gives up one letter at a time)
                if (!this.grid[`${row},${col}`] && this.activeCharIndex > 0) {
                    this.activeCharIndex--;
                    const prevCoords = this.getCoordinates(this.activeEntry, this.activeCharIndex);
                    const value = (this.grid[`${prevCoords.row},${prevCoords.col}`] || '').slice(0, -1);
                    this.$set(this.grid, `${prevCoords.row},${prevCoords.col}`, value);
                    socket.emit('update_cell', {
                        room: ROOM_ID,
                        row: prevCoords.row,
                        col: prevCoords.col,
                        value
                    });
                } else {
                    // Just delete current
                    const value = (this.grid[`${row},${col}`] || '').slice(0, -1);
                    this.$set(this.grid, `${row},${col}`, value);
                    socket.emit('update_cell', {
                        room: ROOM_ID,
                        row: row,
                        col: col,
                        value
                    });
                }
            }
        },
        requestSwap() {
            socket.emit('request_swap', { room: ROOM_ID });
            alert("Swap request sent!");
        },
        confirmSwap() {
            socket.emit('confirm_swap', { room: ROOM_ID });
            this.showSwapRequest = false;
            // Optimistic swap
            this.role = this.role === 'across' ? 'down' : 'across';
        }
    },
    mounted() {
        socket.emit('join', { room: ROOM_ID, role: this.role });

        socket.on('game_state', (data) => {
            this.grid = data.grid;
            if (data.bet) this.receiveBet(data.bet);
            if (!this.puzzleDate && data.puzzle_date) {
                this.puzzleDate = data.puzzle_date;
                this.loadPuzzle(this.puzzleDate);
            }
        });

        socket.on('room_bet', (bet) => this.receiveBet(bet));

        socket.on('cell_updated', (data) => {
            this.$set(this.grid, `${data.row},${data.col}`, data.value);
        });

        socket.on('swap_requested', () => {
            this.showSwapRequest = true;
        });

        socket.on('swap_confirmed', () => {
            this.role = this.role === 'across' ? 'down' : 'across';
            this.activeEntry = null; // Deselect to avoid confusion
        });
    }
};
}
