"""Permite que `pytest` encuentre `server.py` al ejecutarse desde backend/."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
