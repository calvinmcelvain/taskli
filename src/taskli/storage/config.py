"""The config file."""

from pathlib import Path

from ..env import CONFIG_FILE_NAME
from ..models.config import Config
from .documents import CONFIG


def config_file_path(storage_dir: Path) -> Path:
    """Return the config file's path."""

    return storage_dir / CONFIG_FILE_NAME


def load_config(storage_dir: Path) -> Config:
    """Load the config from disk, creating it with defaults if missing."""

    path = config_file_path(storage_dir)
    if not path.exists():
        config = Config()
        save_config(storage_dir, config)

        return config

    return CONFIG.read(path)


def save_config(storage_dir: Path, config: Config) -> None:
    """Persist the config to its JSON file."""

    CONFIG.write(config_file_path(storage_dir), config)

    return None
