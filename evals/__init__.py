import sys
from pathlib import Path

# So `python -m evals.run_evals` can import the application packages.
_SRC = str(Path(__file__).resolve().parents[1] / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)
