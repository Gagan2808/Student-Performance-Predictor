"""Convenience entry point: `python train.py` trains and saves both models."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from student_performance.train import main

if __name__ == "__main__":
    main()
