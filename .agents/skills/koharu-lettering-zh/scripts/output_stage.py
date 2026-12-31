"""Build user-visible outputs on the same volume, inheriting the destination ACL."""
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
from uuid import uuid4


def output_directory(parent, prefix):
    # On Windows Python 3.13+ gives mkdtemp's 0700 directory a private ACL.
    # A same-volume rename retains it, locking the author out of sandbox output.
    # A normal mkdir inherits the job's own rules, including any restrictions.
    path = Path(parent).absolute() / (prefix + uuid4().hex[:12])
    path.mkdir(mode=0o777 if os.name == "nt" else 0o700)
    return path


@contextmanager
def output_stage(parent, prefix=".stage-", *, ignore_cleanup_errors=False):
    """Rename finished children out of this directory before leaving the block."""
    path = output_directory(parent, prefix)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=ignore_cleanup_errors)
