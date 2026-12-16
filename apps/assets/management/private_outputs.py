import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from django.conf import settings


def prepare_private_output_path(value: str | Path) -> Path:
    requested = Path(value).expanduser()
    if not requested.name or requested.name in {".", ".."}:
        raise ValueError("Private output requires a file name.")
    parent = requested.parent.resolve(strict=True)
    output = parent / requested.name
    repository_root = Path(settings.BASE_DIR).resolve()
    ignored_root = repository_root / "artifacts" / "generated"
    if output.is_relative_to(repository_root) and not output.is_relative_to(
        ignored_root
    ):
        raise ValueError("Private output inside the checkout must use artifacts/generated.")
    return output


def write_exclusive_private_output(path: Path, content: bytes) -> None:
    if not isinstance(content, bytes):
        raise TypeError("Private output content must be bytes.")
    stream = NamedTemporaryFile(
        mode="wb",
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
        delete=False,
    )
    temporary_path = Path(stream.name)
    try:
        with stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary_path, path)
        try:
            directory_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError:
            pass
    finally:
        temporary_path.unlink(missing_ok=True)
