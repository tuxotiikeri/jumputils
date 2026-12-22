"""Small filesystem utilities shared by command-line and reporting code."""

from datetime import date
from pathlib import Path
import re


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def supplementary_dir(report: Path) -> Path:
    """Keep exports in a report-specific directory outside the report list."""
    return report.parent / 'supplementary analysis' / report.stem


def safe_filename(value: str) -> str:
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value.strip())
    value = re.sub(r"[\s_]+", "_", value)
    return value.strip(" ._") or "measured_person"


def jump_report_stem(subject: str, day: date) -> str:
    return f"{safe_filename(subject)}_jumps_{day:%d_%m_%Y}"


def next_report_path(directory: Path, stem: str) -> Path:
    output = directory / f'{stem}.html'
    candidates = (output, output.with_suffix('.pdf'), directory / f'{stem}_cmj.html',
                  directory / f'{stem}_cmj.pdf', supplementary_dir(output))
    if not any(path.exists() for path in candidates):
        return output

    number = 2
    while True:
        copy_directory = directory / f'{stem}_{number}'
        try:
            copy_directory.mkdir()
            return copy_directory / output.name
        except FileExistsError:
            number += 1


def reference_curve_key(signal: str) -> tuple[str, str]:
    """Map the legacy research signal name to a pooled Nexus channel and component."""
    if signal.startswith('moment_'):
        _, joint, axis = signal.split('_')
        return f'{joint.title()}Moment', axis.upper()
    if signal.startswith('power_'):
        return f'{signal.split("_", 1)[1].title()}Power', 'Z'
    return signal, ''
