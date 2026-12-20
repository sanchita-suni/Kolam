import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
SAMPLE_PLATE = ROOT / "tests" / "fixtures" / "sample_plate.json"
