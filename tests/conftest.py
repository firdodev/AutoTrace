import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# keep tests away from the real %APPDATA%\AutoTrace
_tmp = tempfile.mkdtemp(prefix="autotrace-tests-")
os.environ["AUTOTRACE_DATA_DIR"] = _tmp
