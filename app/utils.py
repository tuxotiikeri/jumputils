"""Small filesystem utilities shared by command-line and reporting code."""

from pathlib import Path


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def supplementary_dir(report: Path) -> Path:
    """Keep exports in a report-specific directory outside the report list."""
    return report.parent / 'supplementary analysis' / report.stem
