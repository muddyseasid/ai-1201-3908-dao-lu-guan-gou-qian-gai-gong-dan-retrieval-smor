from pathlib import Path
import os
import sys

source = str(Path(__file__).resolve().parents[1] / "src")
if source not in sys.path:
    sys.path.insert(0, source)
paths = os.environ.get("PYTHONPATH", "").split(os.pathsep)
if source not in paths:
    os.environ["PYTHONPATH"] = os.pathsep.join([source, *(path for path in paths if path)])
