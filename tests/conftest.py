import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
# Tests drive the background loop by calling Automation.tick() themselves.
os.environ.setdefault("WAKE_BACKGROUND", "0")
