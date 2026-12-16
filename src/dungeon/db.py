"""SQLite storage for the dungeon, in the bot's shared database."""
import json

from src.database.base import BaseDatabase

from .engine.characters import Player


class DungeonDatabase(BaseDatabase):
    def create_tables(self):
        self._execute("""
            CREATE TABLE IF NOT EXISTS dungeon_players (
                user_id INTEGER PRIMARY KEY,
                data TEXT NOT NULL
            )
        """)
        self._execute("""
            CREATE TABLE IF NOT EXISTS dungeon_state (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)

        self._execute("""
            CREATE TABLE IF NOT EXISTS dungeon_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                at INTEGER NOT NULL,
                run INTEGER,
                round_no INTEGER,
                data TEXT NOT NULL
            )
        """)

    def add_history(self, at, run, round_no, data):
        self._execute("INSERT INTO dungeon_history (at, run, round_no, data) VALUES (?, ?, ?, ?)",
                      (at, run, round_no, data))

    def round_entry(self, run, round_no):
        """One round's history entry (a JSON string), or None."""
        rows = self._execute("SELECT data FROM dungeon_history WHERE run = ? AND round_no = ? "
                             "ORDER BY id DESC LIMIT 1", (run, round_no))
        return rows[0][0] if rows else None

    def history(self, since=0):
        """[(at, run, json)] rounds played since a time, oldest first."""
        return self._execute("SELECT at, run, data FROM dungeon_history WHERE at >= ? ORDER BY id",
                             (since,)) or []

    def reset_game(self):
        """Wipe characters and the expedition (a new version of the game). Keeps the
        message bookkeeping, so the old board is found and replaced."""
        self._execute("DELETE FROM dungeon_players")
        self._execute("DELETE FROM dungeon_state WHERE key = 'expedition'")

    def get_state(self, key):
        rows = self._execute("SELECT value FROM dungeon_state WHERE key = ?", (key,))
        return rows[0][0] if rows else None

    def set_state(self, key, value):
        self._execute("INSERT OR REPLACE INTO dungeon_state (key, value) VALUES (?, ?)", (key, value))

    def get_player_data(self, user_id):
        rows = self._execute("SELECT data FROM dungeon_players WHERE user_id = ?", (user_id,))
        return rows[0][0] if rows else None

    def save_player_data(self, user_id, data):
        self._execute("INSERT OR REPLACE INTO dungeon_players (user_id, data) VALUES (?, ?)",
                      (user_id, data))


class SqliteStore:
    """The engine's storage, backed by SQLite with an in-memory player cache."""

    def __init__(self, db):
        self.db = db
        self.cache = {}

    def get_player(self, user_id):
        if user_id not in self.cache:
            data = self.db.get_player_data(user_id)
            if data is None:
                return None
            self.cache[user_id] = Player.from_dict(json.loads(data))
        return self.cache[user_id]

    def save_player(self, player):
        self.cache[player.user_id] = player
        self.db.save_player_data(player.user_id, json.dumps(player.to_dict()))

    def load_expedition(self):
        data = self.db.get_state("expedition")
        return json.loads(data) if data else None

    def save_expedition(self, data):
        self.db.set_state("expedition", json.dumps(data) if data else None)

    def record_round(self, entry):
        self.db.add_history(entry["at"], entry["run"], entry["round_no"], json.dumps(entry))
