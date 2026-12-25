from .base import BaseDatabase

class CountingDatabase(BaseDatabase):
    """Database operations for the counting game."""
    
    def create_tables(self):
        """Creates counting game tables and handles schema migrations."""
        # Create base tables
        self._execute('''
            CREATE TABLE IF NOT EXISTS counting_game_state (
                id INTEGER PRIMARY KEY,
                current_count INTEGER NOT NULL,
                target_number INTEGER NOT NULL,
                last_counter INTEGER
            )
        ''')
        
        self._execute('''
            CREATE TABLE IF NOT EXISTS counting_game_scores (
                user_id INTEGER PRIMARY KEY,
                wins INTEGER NOT NULL DEFAULT 0
            )
        ''')
        
        # Check if win_streak column exists
        results = self._execute("PRAGMA table_info(counting_game_scores)")
        columns = [row[1] for row in results]
        
        # Add win_streak column if it doesn't exist
        if 'win_streak' not in columns:
            self._execute('''
                ALTER TABLE counting_game_scores 
                ADD COLUMN win_streak INTEGER NOT NULL DEFAULT 0
            ''')

        # The current round's rules and hidden numbers, as JSON (one row).
        self._execute('''
            CREATE TABLE IF NOT EXISTS counting_round (
                id INTEGER PRIMARY KEY,
                data TEXT NOT NULL
            )
        ''')
        # 12 Days of Christmas event: gifts won, numbers counted, totals, once-only posts.
        self._execute('''
            CREATE TABLE IF NOT EXISTS xmas_gifts (
                user_id INTEGER NOT NULL,
                day INTEGER NOT NULL,
                qty INTEGER NOT NULL,
                won_at INTEGER
            )
        ''')
        # kind: "win" (hit a hidden number) or "pear" (day 1's bonus pear tree)
        if 'kind' not in [row[1] for row in self._execute("PRAGMA table_info(xmas_gifts)")]:
            self._execute("ALTER TABLE xmas_gifts ADD COLUMN kind TEXT NOT NULL DEFAULT 'win'")
        self._execute('''
            CREATE TABLE IF NOT EXISTS xmas_counts (
                user_id INTEGER PRIMARY KEY,
                counted INTEGER NOT NULL DEFAULT 0
            )
        ''')
        self._execute('''
            CREATE TABLE IF NOT EXISTS xmas_stats (
                key TEXT PRIMARY KEY,
                value INTEGER NOT NULL DEFAULT 0
            )
        ''')
        self._execute('''
            CREATE TABLE IF NOT EXISTS xmas_flags (
                key TEXT PRIMARY KEY
            )
        ''')

    def get_round(self):
        results = self._execute("SELECT data FROM counting_round WHERE id = 1")
        return results[0][0] if results else None

    def save_round(self, data):
        self._execute(
            "INSERT OR REPLACE INTO counting_round (id, data) VALUES (1, ?)", (data,)
        )

    def add_gift(self, user_id, day, qty, kind="win"):
        self._execute(
            "INSERT INTO xmas_gifts (user_id, day, qty, won_at, kind) "
            "VALUES (?, ?, ?, strftime('%s','now'), ?)",
            (user_id, day, qty, kind),
        )

    def season_standings(self, limit=15):
        """The 12 Days scoreboard, kept apart from all-time wins:
        [(user_id, gifts, wins, "days with gifts" comma list)], most gifts first."""
        return self._execute(
            "SELECT user_id, SUM(qty) AS gifts, SUM(kind = 'win') AS wins, "
            "GROUP_CONCAT(DISTINCT day) FROM xmas_gifts "
            "GROUP BY user_id ORDER BY gifts DESC, wins DESC, MIN(won_at) LIMIT ?",
            (limit,),
        ) or []

    def badges(self):
        """{user_id: set of event days they won a gift on}: the 12 Days badges."""
        found = {}
        for user_id, day in self._execute("SELECT DISTINCT user_id, day FROM xmas_gifts") or []:
            found.setdefault(user_id, set()).add(day)
        return found

    def has_badge(self, user_id, day):
        return bool(self._execute(
            "SELECT 1 FROM xmas_gifts WHERE user_id = ? AND day = ? LIMIT 1", (user_id, day)))

    def player_score(self, user_id):
        """(all-time wins, streak, rank on the all-time board, players on it)."""
        row = self._execute(
            "SELECT wins, win_streak FROM counting_game_scores WHERE user_id = ?", (user_id,))
        wins, streak = tuple(row[0]) if row else (0, 0)
        above = self._execute(
            "SELECT COUNT(*) FROM counting_game_scores WHERE wins > ?", (wins,))[0][0]
        players = self._execute("SELECT COUNT(*) FROM counting_game_scores")[0][0]
        return wins, streak, above + 1, players

    def total_wins(self):
        return self._execute("SELECT COALESCE(SUM(wins), 0) FROM counting_game_scores")[0][0]

    def gift_total(self, user_id):
        results = self._execute(
            "SELECT COALESCE(SUM(qty), 0) FROM xmas_gifts WHERE user_id = ?", (user_id,)
        )
        return results[0][0] if results else 0

    def gift_leaders(self, limit=10):
        """[(user_id, total gifts)] best first."""
        return self._execute(
            "SELECT user_id, SUM(qty) AS total FROM xmas_gifts "
            "GROUP BY user_id ORDER BY total DESC LIMIT ?",
            (limit,),
        ) or []

    def add_count(self, user_id):
        self._execute(
            "INSERT INTO xmas_counts (user_id, counted) VALUES (?, 1) "
            "ON CONFLICT(user_id) DO UPDATE SET counted = counted + 1",
            (user_id,),
        )

    def count_totals(self):
        """(total numbers counted, top counter id or None, their count)."""
        total = self._execute("SELECT COALESCE(SUM(counted), 0) FROM xmas_counts")
        top = self._execute(
            "SELECT user_id, counted FROM xmas_counts ORDER BY counted DESC LIMIT 1"
        )
        return (total[0][0] if total else 0,
                top[0][0] if top else None,
                top[0][1] if top else 0)

    def add_stat(self, key, amount=1):
        self._execute(
            "INSERT INTO xmas_stats (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = value + ?",
            (key, amount, amount),
        )

    def get_stat(self, key):
        results = self._execute("SELECT value FROM xmas_stats WHERE key = ?", (key,))
        return results[0][0] if results else 0

    def star_holders(self):
        """Everyone who unwrapped a Christmas star (kept as once-only flags)."""
        rows = self._execute("SELECT key FROM xmas_flags WHERE key LIKE 'xmas-star-%'") or []
        return {int(key.rsplit("-", 1)[1]) for key, in rows}

    def claim_flag(self, key):
        """True the first time a key is claimed, False ever after (once-only posts)."""
        if self._execute("SELECT 1 FROM xmas_flags WHERE key = ?", (key,)):
            return False
        self._execute("INSERT OR IGNORE INTO xmas_flags (key) VALUES (?)", (key,))
        return True

    def get_game_state(self):
        """Get current game state."""
        results = self._execute(
            "SELECT current_count, target_number, last_counter FROM counting_game_state WHERE id = 1"
        )
        return results[0] if results else None

    def save_game_state(self, current_count, target_number, last_counter):
        """Save current game state."""
        self._execute(
            """INSERT OR REPLACE INTO counting_game_state (id, current_count, target_number, last_counter)
            VALUES (1, ?, ?, ?)""",
            (current_count, target_number, last_counter)
        )

    def reset_other_streaks(self, winner_id):
        """Reset win streaks for all players except the winner."""
        self._execute(
            """UPDATE counting_game_scores 
            SET win_streak = 0 
            WHERE user_id != ?""",
            (winner_id,)
        )

    def record_win_and_increment_streak(self, user_id):
        """Record a win and increment streak for the user."""
        self._execute(
            """INSERT INTO counting_game_scores (user_id, wins, win_streak)
            VALUES (?, 1, 1)
            ON CONFLICT(user_id) DO UPDATE 
            SET wins = wins + 1,
                win_streak = win_streak + 1""",
            (user_id,)
        )

    def record_win(self, user_id):
        """Record a win for the user."""
        self._execute(
            """INSERT INTO counting_game_scores (user_id, wins)
            VALUES (?, 1)
            ON CONFLICT(user_id) DO UPDATE SET wins = wins + 1""",
            (user_id,)
        )

    def get_leaderboard(self, limit=10):
        """Get top winners."""
        return self._execute(
            """SELECT user_id, wins FROM counting_game_scores 
            ORDER BY wins DESC LIMIT ?""",
            (limit,)
        )

    def get_leaderboard_with_streaks(self, limit=10):
        """Get top winners with their streak information."""
        return self._execute(
            """SELECT user_id, wins, win_streak 
            FROM counting_game_scores 
            ORDER BY wins DESC LIMIT ?""",
            (limit,)
        )
