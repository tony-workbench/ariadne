"""Nothing here may write to the list of backups of the person who runs the tests."""

import atexit
import os
import shutil
import tempfile

_own = tempfile.mkdtemp(prefix="ariadne-records-")
atexit.register(shutil.rmtree, _own, ignore_errors=True)
os.environ["ARIADNE_RECORDS"] = os.path.join(_own, "backups.jsonl")
