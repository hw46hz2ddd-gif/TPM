import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from django.core.management.base import CommandError


def write_exclusive_output(path: Path, content: bytes) -> None:
    try:
        stream = NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        )
    except OSError as error:
        raise CommandError(f"Cannot create output {path}: {error}") from error
    temporary_path = Path(stream.name)
    try:
        with stream:
            stream.write(content)
        # A hard link installs the complete workbook atomically and fails if
        # another writer already owns the destination. Never unlink that path.
        os.link(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)
