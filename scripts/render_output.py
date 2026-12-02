"""Stage complete per-post renders before replacing the previous edition."""
import fcntl
import os
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def staged_output(destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Keep the lock in a stable location across directory replacements.
    lock_dir = destination.parent / ".render-locks"
    lock_dir.mkdir(exist_ok=True)
    with (lock_dir / destination.name).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        backup = destination.with_name(f".{destination.name}.previous")
        if backup.exists():
            if destination.exists():
                # A previous promotion succeeded before its cleanup completed.
                shutil.rmtree(backup)
            else:
                backup.rename(destination)
        with tempfile.TemporaryDirectory(prefix=f".{destination.name}.", dir=lock_dir) as temp:
            staged = Path(temp) / "output"
            staged.mkdir()
            yield staged
            if destination.exists():
                destination.rename(backup)
            try:
                staged.rename(destination)
            except BaseException:
                if backup.exists():
                    backup.rename(destination)
                raise
            if backup.exists():
                shutil.rmtree(backup)


def output_root(default):
    return Path(os.environ.get("ATLAS_OUTPUT_DIR", default)).resolve()
