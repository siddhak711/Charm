"""Paths inside the agent's one files folder. The same confinement the built-in file tools have."""

from pathlib import Path

from ..repo import files_dir


def inside(path: str, must_exist: bool = False) -> Path:
    """The real file a folder path such as "/notes/cv.pdf" names. Raises ValueError outside the folder."""
    root = files_dir().resolve()
    target = (root / path.strip().lstrip("/")).resolve()
    if target == root or not target.is_relative_to(root):
        raise ValueError(f"{path!r} is not a file inside the files folder")
    if must_exist and not target.is_file():
        raise ValueError(f"there is no file {shown(target)} in the files folder")
    return target


def shown(target: Path) -> str:
    """A real path, written the way the agent's file tools write it."""
    return "/" + target.relative_to(files_dir().resolve()).as_posix()


def folder_file(path: str) -> Path:
    """An existing file in the files folder, for the person to download. Raises ValueError outside it."""
    return inside(path, must_exist=True)
