"""Compare a generated directory with its snapshot; ``STACKFORM_UPDATE_SNAPSHOTS=1`` refreshes the snapshot first."""

import os
import shutil
from pathlib import Path

SNAPSHOTS = Path(__file__).parents[2] / "snapshots"
UPDATE_SNAPSHOTS = "STACKFORM_UPDATE_SNAPSHOTS"


def tree(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): path.read_text()
        for path in sorted(root.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }


def assert_matches_snapshot(output: Path, snapshot: Path) -> None:
    if os.environ.get(UPDATE_SNAPSHOTS):
        shutil.copytree(output, snapshot, dirs_exist_ok=True)

    assert tree(output) == tree(snapshot)
