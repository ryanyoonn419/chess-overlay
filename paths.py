"""Where the overlay finds its files, both as a script and as a packaged app."""
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).parent  # calibration and log, next to the .exe
    RESOURCE_DIR = Path(sys._MEIPASS)      # bundled engine, pieces and icon
else:
    APP_DIR = RESOURCE_DIR = Path(__file__).parent
