"""Where the application keeps its data."""

import os
from pathlib import Path

from taskhub import ORIGINAL_NAME

DATABASE_FILENAME = "taskhub.db"

# Set this to use a separate data folder, e.g. during development or testing.
DATA_DIR_ENV_VAR = "TASKHUB_DATA_DIR"


def data_directory() -> Path:
    """Return the per-user data folder, which is never the installation folder.

    Local (not Roaming) AppData is used because syncing a live SQLite file
    between machines can corrupt it.
    """
    override = os.environ.get(DATA_DIR_ENV_VAR)
    if override:
        return Path(override)

    local_app_data = os.environ.get("LOCALAPPDATA")
    base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
    return base / ORIGINAL_NAME


def database_path() -> Path:
    return data_directory() / DATABASE_FILENAME


# A company logo that comes with the application. It belongs to the company, so it is not
# in the public repository, and only part of a build that is asked to include it.
INCLUDED_LOGO = Path(__file__).parent.parent / "branding" / "sidebar-logo.png"


def logo_path() -> Path:
    """Return where the user can place a logo, shown instead of the included one."""
    return data_directory() / "logo.png"
