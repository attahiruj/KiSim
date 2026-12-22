"""KiCad action: Start the simulation in the open schematic.

Run by KiCad; see kisim.actions.
"""

import sys
from pathlib import Path

# KiCad runs this file directly, from this folder, so the kisim package is one level up
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kisim import actions  # noqa: E402

if __name__ == "__main__":
    sys.exit(actions.start())
