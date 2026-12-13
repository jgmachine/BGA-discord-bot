import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

@dataclass
class Config:
    """Central configuration management."""
    discord_token: str
    discord_app_id: Optional[str]
    notify_channel_id: int
    hosting_rotation_channel_id: int
    counting_channel_id: int
    data_dir: Path
    database_path: Path
    target_max: int
    dungeon_channel_id: int = 0

    @classmethod
    def load(cls) -> 'Config':
        """Load configuration from environment variables."""
        load_dotenv()

        data_dir = Path("/data")
        data_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(data_dir, 0o755)
        except PermissionError as e:
            logging.warning(f"Could not chmod {data_dir}: {e}")

        database_path = data_dir / "database.db"

        discord_token = os.getenv("DISCORD_TOKEN", "")
        if not discord_token:
            raise ValueError(
                "DISCORD_TOKEN is not set. The bot cannot start without it."
            )

        return cls(
            discord_token=discord_token,
            discord_app_id=os.getenv("DISCORD_APP_ID"),
            notify_channel_id=int(os.getenv("NOTIFY_CHANNEL_ID", "0")),
            hosting_rotation_channel_id=int(os.getenv("HOSTING_ROTATION_CHANNEL_ID", "0")),
            counting_channel_id=int(os.getenv("COUNTING_CHANNEL_ID", "0")),
            data_dir=data_dir,
            database_path=database_path,
            target_max=int(os.getenv('COUNTING_TARGET_MAX', '100')),
            dungeon_channel_id=int(os.getenv("DUNGEON_CHANNEL_ID", "0")),
        )
