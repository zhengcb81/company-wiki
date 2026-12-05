"""Operator-side feedback coordination over public receipts and owner job ports."""

import importlib.util
from pathlib import Path
import sys

# The scheduled entry points run from a source checkout. Append src/ only when
# company_wiki is not already installed in the active environment.
_SRC = Path(__file__).resolve().parents[2] / "src"
if importlib.util.find_spec("company_wiki") is None and (_SRC / "company_wiki").is_dir() and str(_SRC) not in sys.path:
    sys.path.append(str(_SRC))
