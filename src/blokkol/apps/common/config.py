"""Runtime configuration, injected at startup (AGENTS.md rule 4: no hard-coded paths)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from blokkol.apps.common.paths import default_db_path, default_export_dir


@dataclass(frozen=True)
class Config:
    db_path: Path = field(default_factory=default_db_path)
    export_dir: Path = field(default_factory=default_export_dir)

    @classmethod
    def from_db_arg(cls, db: str | Path | None) -> Config:
        """Build a config from an optional ``--db`` value, else the platform default."""
        return cls(db_path=Path(db).expanduser()) if db else cls()
