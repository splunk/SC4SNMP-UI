from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
from stat import S_IMODE
from uuid import uuid4


@contextmanager
def values_files_lock(directory, *, shared=False):
    # The lock has its own stable inode because exports replace the YAML files.
    lock_path = Path(directory) / ".sc4snmp-values.lock"
    with lock_path.open("a+b") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_SH if shared else fcntl.LOCK_EX)
        yield


def dump_yaml_atomically(yaml, path, contents):
    destination = Path(path).resolve()
    try:
        mode = S_IMODE(destination.stat().st_mode)
    except FileNotFoundError:
        mode = None
    temporary = destination.with_name(f".{destination.name}.{uuid4().hex}.tmp")
    descriptor = os.open(
        temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode if mode is not None else 0o666,
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            if mode is not None:
                os.fchmod(stream.fileno(), mode)
            yaml.dump(contents, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
