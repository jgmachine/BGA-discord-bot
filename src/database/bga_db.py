import logging
import sqlite3
from collections import namedtuple
from .base import BaseDatabase

Game = namedtuple("Game", ["id", "url", "name", "activePlayerId"])
GameExtras = namedtuple("GameExtras", ["thread_id", "turn_since", "warned"])

class BGADatabase(BaseDatabase):
    """BGA-specific database operations."""

    def create_tables(self):
        """Creates BGA-related tables and handles migrations."""
        # First create tables if they don't exist
        self._execute("""
            CREATE TABLE IF NOT EXISTS user_data (
                discord_id INTEGER PRIMARY KEY,
                bga_id TEXT UNIQUE NOT NULL
            )
        """)
        
        # Check if notification columns exist
        results = self._execute("PRAGMA table_info(user_data)")
        columns = [row[1] for row in results] if results else []
        
        # Add notification columns if they don't exist
        if 'dm_enabled' not in columns:
            self._execute("ALTER TABLE user_data ADD COLUMN dm_enabled INTEGER DEFAULT 0")
            logging.info("[DATABASE] Added dm_enabled column")
            
        if 'channel_enabled' not in columns:
            self._execute("ALTER TABLE user_data ADD COLUMN channel_enabled INTEGER DEFAULT 1")
            logging.info("[DATABASE] Added channel_enabled column")

        if 'bga_username' not in columns:
            self._execute("ALTER TABLE user_data ADD COLUMN bga_username TEXT")
            logging.info("[DATABASE] Added bga_username column")
        
        # Create game_data table
        self._execute("""
            CREATE TABLE IF NOT EXISTS game_data (
                id INTEGER PRIMARY KEY,
                url TEXT,
                game_name TEXT,
                active_player_id INTEGER
            )
        """)

        results = self._execute("PRAGMA table_info(game_data)")
        game_columns = [row[1] for row in results] if results else []
        # thread_id: the Discord thread for this game's pings.
        # turn_since: unix time the current active players started their turn.
        # warned: player ids already warned about their clock this turn.
        for column, ddl in [
            ("thread_id", "INTEGER"),
            ("turn_since", "INTEGER"),
            ("warned", "TEXT"),
        ]:
            if column not in game_columns:
                self._execute(f"ALTER TABLE game_data ADD COLUMN {column} {ddl}")
                logging.info(f"[DATABASE] Added game_data.{column} column")

        # One row per player per finished game, for results and leaderboards.
        self._execute("""
            CREATE TABLE IF NOT EXISTS game_results (
                table_id INTEGER NOT NULL,
                game_name TEXT,
                ended_at INTEGER,
                bga_id TEXT NOT NULL,
                player_name TEXT,
                rank INTEGER,
                score INTEGER,
                elo_change INTEGER,
                PRIMARY KEY (table_id, bga_id)
            )
        """)

        # Update announcements already published by this bot.
        self._execute("""
            CREATE TABLE IF NOT EXISTS announcements (
                id TEXT PRIMARY KEY,
                announced_at INTEGER
            )
        """)

        # Looking-for-players posts and who joined them.
        self._execute("""
            CREATE TABLE IF NOT EXISTS lfg_posts (
                message_id INTEGER PRIMARY KEY,
                channel_id INTEGER NOT NULL,
                host_id INTEGER NOT NULL,
                game TEXT NOT NULL,
                seats INTEGER NOT NULL,
                note TEXT,
                members TEXT NOT NULL,
                closed INTEGER DEFAULT 0
            )
        """)
        
        # Handle migration from old dm_enabled to new notification system
        self._migrate_dm_preferences()
        
        logging.info("[DATABASE] BGA tables checked/created successfully.")

    def _migrate_dm_preferences(self):
        """Migrate users from old dm_enabled to new notification system."""
        try:
            results = self._execute(
                "SELECT discord_id, dm_enabled FROM user_data WHERE dm_enabled IS NOT NULL"
            )
            for discord_id, dm_enabled in results:
                if dm_enabled:
                    # If DMs were enabled, enable both channel and DM notifications
                    self._execute(
                        "UPDATE user_data SET channel_enabled = 1, dm_enabled = 1 WHERE discord_id = ?",
                        (discord_id,)
                    )
                # Clear the old dm_enabled value
                self._execute(
                    "UPDATE user_data SET dm_enabled = NULL WHERE discord_id = ?",
                    (discord_id,)
                )
            logging.info("[DATABASE] Successfully migrated DM preferences")
        except Exception as e:
            logging.error(f"[DATABASE] Error migrating DM preferences: {e}")

    def set_notification_preferences(self, discord_id: int, channel: bool, dm: bool):
        """Set notification preferences for a user."""
        if not self.get_user_settings(discord_id):
            logging.warning(f"[DATABASE] User {discord_id} does not exist. Preferences not set.")
            return False
        
        self._execute(
            "UPDATE user_data SET channel_enabled = ?, dm_enabled = ? WHERE discord_id = ?",
            (1 if channel else 0, 1 if dm else 0, discord_id)
        )
        logging.info(f"[DATABASE] User {discord_id} notification preferences updated: channel={channel}, dm={dm}")
        return True

    def get_notification_preferences(self, discord_id: int):
        """Get notification preferences for a user."""
        results = self._execute(
            "SELECT channel_enabled, dm_enabled FROM user_data WHERE discord_id = ?",
            (discord_id,)
        )
        if not results:
            return None
        return {
            'channel_enabled': bool(results[0][0]),
            'dm_enabled': bool(results[0][1])
        }

    # User Management
    def insert_user_data(self, discord_id, bga_id):
        """Adds a new user to the database."""
        try:
            self._execute(
                "INSERT INTO user_data (discord_id, bga_id, dm_enabled) VALUES (?, ?, ?)",
                (discord_id, bga_id, 0)  # Default DM setting to disabled
            )
            logging.info(f"[DATABASE] User {discord_id} linked to BGA {bga_id}.")
        except sqlite3.IntegrityError:
            logging.warning(f"[DATABASE] User {discord_id} already exists.")

    def link_user(self, discord_id, bga_id, bga_username):
        """Link or re-link a Discord user to a BGA player id.

        Raises sqlite3.IntegrityError if that BGA id is linked to someone else.
        """
        if self.get_user_settings(discord_id):
            self._execute(
                "UPDATE user_data SET bga_id = ?, bga_username = ? WHERE discord_id = ?",
                (str(bga_id), bga_username, discord_id),
            )
        else:
            self._execute(
                "INSERT INTO user_data (discord_id, bga_id, bga_username, dm_enabled) "
                "VALUES (?, ?, ?, 0)",
                (discord_id, str(bga_id), bga_username),
            )
        logging.info(f"[DATABASE] User {discord_id} linked to BGA {bga_username} ({bga_id}).")

    def get_all_links(self):
        """Return [(discord_id, bga_id, bga_username)] for every linked user."""
        results = self._execute("SELECT discord_id, bga_id, bga_username FROM user_data")
        return list(results) if results else []

    def delete_user_data(self, discord_id):
        """Removes a user from the database."""
        self._execute("DELETE FROM user_data WHERE discord_id = ?", (discord_id,))
        logging.info(f"[DATABASE] User {discord_id} removed.")

    def get_discord_id_by_bga_id(self, bga_id):
        """Finds a Discord ID from a BGA ID."""
        results = self._execute(
            "SELECT discord_id FROM user_data WHERE bga_id = ?", 
            (bga_id,)
        )
        return results[0][0] if results else None

    def get_all_bga_ids(self):
        """Retrieves all BGA IDs."""
        results = self._execute("SELECT bga_id FROM user_data")
        return [row[0] for row in results] if results else []

    def get_user_settings(self, discord_id: int):
        """Get all settings for a user."""
        results = self._execute(
            "SELECT bga_id, channel_enabled, dm_enabled, bga_username FROM user_data "
            "WHERE discord_id = ?",
            (discord_id,)
        )
        if not results:
            return None
        return {
            'bga_id': results[0][0],
            'channel_enabled': bool(results[0][1]),
            'dm_enabled': bool(results[0][2]),
            'bga_username': results[0][3],
        }

    # Game Management
    def insert_game_data(self, id, url, game_name, active_player_id):
        """Adds a new game entry."""
        try:
            self._execute(
                "INSERT INTO game_data (id, url, game_name, active_player_id) VALUES (?, ?, ?, ?)",
                (id, url, game_name, active_player_id)
            )
            logging.info(f"[DATABASE] Game {id} added ({game_name}).")
        except sqlite3.Error as e:
            logging.error(f"[DATABASE ERROR] {e}")

    def delete_game_data(self, id):
        """Removes a game entry."""
        self._execute("DELETE FROM game_data WHERE id = ?", (id,))
        logging.info(f"[DATABASE] Game {id} removed.")

    def update_active_player(self, id, active_player_id):
        """Updates the active player for a game."""
        self._execute(
            "UPDATE game_data SET active_player_id = ? WHERE id = ?",
            (active_player_id, id)
        )
        logging.info(f"[DATABASE] Game {id} updated: Active Player → {active_player_id}.")

    def get_active_player(self, id):
        """Retrieves the active player ID for a game."""
        results = self._execute("SELECT active_player_id FROM game_data WHERE id = ?", (id,))
        return results[0][0] if results else None

    def get_game_extras(self, game_id):
        """Thread id, turn start time and clock-warned players for a game."""
        results = self._execute(
            "SELECT thread_id, turn_since, warned FROM game_data WHERE id = ?", (game_id,)
        )
        if not results:
            return GameExtras(None, None, "")
        thread_id, turn_since, warned = results[0]
        return GameExtras(thread_id, turn_since, warned or "")

    def set_game_thread(self, game_id, thread_id):
        self._execute("UPDATE game_data SET thread_id = ? WHERE id = ?", (thread_id, game_id))

    def start_turn(self, game_id, active_player_id, turn_since):
        """Record new active players, when their turn began, and reset clock warnings."""
        self._execute(
            "UPDATE game_data SET active_player_id = ?, turn_since = ?, warned = '' WHERE id = ?",
            (active_player_id, turn_since, game_id),
        )
        logging.info(f"[DATABASE] Game {game_id} updated: Active Player → {active_player_id}.")

    def set_active_players(self, game_id, active_player_id):
        """Update active players without restarting the turn (someone finished early)."""
        self._execute(
            "UPDATE game_data SET active_player_id = ? WHERE id = ?", (active_player_id, game_id)
        )

    def set_warned(self, game_id, warned):
        self._execute("UPDATE game_data SET warned = ? WHERE id = ?", (warned, game_id))

    def save_game_results(self, table_id, game_name, ended_at, rows):
        """rows: [(bga_id, player_name, rank, score, elo_change)]"""
        for bga_id, player_name, rank, score, elo_change in rows:
            self._execute(
                "INSERT OR REPLACE INTO game_results "
                "(table_id, game_name, ended_at, bga_id, player_name, rank, score, elo_change) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (table_id, game_name, ended_at, str(bga_id), player_name, rank, score, elo_change),
            )
        logging.info(f"[DATABASE] Saved results for table {table_id} ({len(rows)} players).")

    # Update announcements
    def is_announced(self, announcement_id):
        return bool(self._execute(
            "SELECT 1 FROM announcements WHERE id = ?", (announcement_id,)
        ))

    def mark_announced(self, announcement_id):
        self._execute(
            "INSERT OR IGNORE INTO announcements (id, announced_at) "
            "VALUES (?, strftime('%s','now'))",
            (announcement_id,),
        )

    # Looking for players
    def create_lfg(self, message_id, channel_id, host_id, game, seats, note):
        self._execute(
            "INSERT INTO lfg_posts (message_id, channel_id, host_id, game, seats, note, members) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (message_id, channel_id, host_id, game, seats, note, str(host_id)),
        )

    def get_lfg(self, message_id):
        results = self._execute(
            "SELECT message_id, channel_id, host_id, game, seats, note, members, closed "
            "FROM lfg_posts WHERE message_id = ?",
            (message_id,),
        )
        if not results:
            return None
        row = results[0]
        return {
            "message_id": row[0], "channel_id": row[1], "host_id": row[2], "game": row[3],
            "seats": row[4], "note": row[5],
            "members": [int(m) for m in row[6].split(",") if m],
            "closed": bool(row[7]),
        }

    def update_lfg(self, message_id, members, closed):
        self._execute(
            "UPDATE lfg_posts SET members = ?, closed = ? WHERE message_id = ?",
            (",".join(str(m) for m in members), 1 if closed else 0, message_id),
        )

    def get_game_by_id(self, game_id):
        """Retrieves a game by its ID."""
        results = self._execute(
            "SELECT id, url, game_name, active_player_id FROM game_data WHERE id = ?",
            (game_id,)
        )
        return Game(*results[0]) if results else None

    def get_all_games(self):
        """Retrieves all games from the database."""
        results = self._execute("SELECT id, url, game_name, active_player_id FROM game_data")
        return [Game(*game) for game in results] if results else []
