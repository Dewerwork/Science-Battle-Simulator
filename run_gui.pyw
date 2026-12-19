"""Double-click to open the Science Battle Simulator GUI (Windows, no console)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gui.app import main  # noqa: E402

main()
