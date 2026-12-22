"""Load participant-level reference summaries for the two 30 cm protocols."""

import csv
from dataclasses import dataclass, field
import json
from pathlib import Path

import numpy as np

from app.utils import reference_curve_key


REFERENCE_ROOT = Path(__file__).resolve().parents[2] / 'data' / 'references'
DJ_REFERENCE_DIR = REFERENCE_ROOT / 'dropjump'
GROUP_NAMES = {'all': 'All', 'women': 'Women', 'men': 'Men'}
TEST_TYPES = ('DJ30', 'SDJ30')
PERFORMANCE_FIELDS = (
    ('Jump height (cm)', 'jump_height_m', 'm', 100, 1),
    ('Ground contact time (ms)', 'contact_time_s', 's', 1000, 0),
    ('Reactive Strength Index (RSI)', 'rsi_m_per_s', 'm/s', 1, 2),
    ('Center of mass displacement (cm)', 'peak_com_disp_m', 'm', 100, 1),
    ('Peak CoM displacement timing (%)', 'peak_com_disp_time_pct', '%', 1, 1),
    ('Vertical stiffness (kN/m)', 'vertical_stiffness_kn_per_m', 'kN/m', 1, 1),
    ('Spring correlation', 'spring_correlation', '1', 1, 2),
    ('Peak braking force timing (%)', 'peak_braking_force_timing_pct', '%', 1, 1),
    ('Braking work (J/kg)', 'braking_work_j_per_kg', 'J/kg', 1, 1),
    ('Propulsive work (J/kg)', 'propulsive_work_j_per_kg', 'J/kg', 1, 1),
)


@dataclass(frozen=True)
class DropJumpReference:
    test_type: str
    group: str
    n: int
    bands: dict[tuple[str, str], tuple[np.ndarray, np.ndarray]]
    metrics: dict[tuple[str, str], tuple[float, float]]
    medians: dict[tuple[str, str], float] = field(default_factory=dict)

    @property
    def group_label(self) -> str:
        return f'Reference {GROUP_NAMES[self.group].lower()}'


def load_dropjump_references(directory: Path, group: str) -> dict[str, DropJumpReference]:
    """Load both test types for a chosen group, enforcing the published schema."""
    metadata = json.loads((directory / 'reference_metadata.json').read_text(encoding='utf-8-sig'))
    version = metadata['schema_version']
    if version not in {1, 2} or group not in GROUP_NAMES:
        raise ValueError('Unsupported drop-jump reference schema or group.')
    selected = [item for item in metadata['groups'] if item['subgroup'] == group]
    if len(selected) != len(TEST_TYPES) or {item['test_type'] for item in selected} != set(TEST_TYPES):
        raise ValueError('The selected group needs one DJ30 and one SDJ30 reference.')

    def read_rows(filename):
        with (directory / filename).open(encoding='utf-8-sig', newline='') as stream:
            return list(csv.DictReader(stream))

    units = metadata['sign_and_units']['curve_units']
    if version == 1:
        expected_curves = {reference_curve_key(signal) for signal in units}
    else:
        expected_curves = {(signal, component) for signal, axes in units.items()
                           for component in axes}

    all_curves = read_rows('jump_reference_curves.csv')
    all_values = read_rows('jump_reference_values.csv')
    try:
        all_medians = read_rows('jump_reference_medians.csv')
    except FileNotFoundError:
        all_medians = None
    references = {}
    for item in selected:
        n, test, dataset = item['n'], item['test_type'], item['dataset_id']
        if not isinstance(n, int) or n < 2 or item['limb_role'] != 'pooled':
            raise ValueError(f'Invalid pooled population for {dataset}.')

        def dataset_rows(rows):
            for row in rows:
                if row['dataset_id'] != dataset:
                    continue
                if row['test_type'] != test or row['limb_role'] != 'pooled' or int(row['n']) != n:
                    raise ValueError(f'Invalid test type or participant count in {dataset}.')
                mean, sd, lower, upper = [float(row[key]) for key in ('mean', 'sd', 'lower', 'upper')]
                if (not np.isfinite([mean, sd, lower, upper]).all() or sd < 0
                        or not np.allclose([lower, upper], [mean - sd, mean + sd], atol=1e-9, rtol=1e-10)):
                    raise ValueError(f'Invalid reference statistics in {dataset}.')
                yield row, mean, sd, lower, upper

        curves = {}
        for row, _, _, lower, upper in dataset_rows(all_curves):
            key = reference_curve_key(row['signal']) if version == 1 else (row['signal'], row['component'])
            curves.setdefault(key, []).append((int(row['ground_contact_pct']), lower, upper))
        if curves.keys() != expected_curves:
            raise ValueError(f'Missing or unexpected curve signals in {dataset}.')
        bands = {}
        for signal, points in curves.items():
            pct, lower, upper = np.asarray(sorted(points)).T
            if not np.array_equal(pct, np.arange(101)):
                raise ValueError(f'Invalid contact grid for {dataset} / {signal}.')
            bands[signal] = lower, upper

        metrics = {}
        for row, mean, sd, _, _ in dataset_rows(all_values):
            key = row['metric'], row['unit']
            if key in metrics:
                raise ValueError(f'Duplicate reference metric {key} in {dataset}.')
            metrics[key] = mean, sd
        expected = {(name, unit) for name, units in metadata['discrete']['units_by_metric'].items()
                    for unit in units}
        if metrics.keys() != expected or any((key, unit) not in metrics
                                             for _, key, unit, _, _ in PERFORMANCE_FIELDS):
            raise ValueError(f'Missing or unexpected metrics in {dataset}.')
        medians = {}
        if all_medians is not None:
            bar_metrics = {(key, unit) for _, key, unit, _, _ in PERFORMANCE_FIELDS[:3]}
            for row in all_medians:
                if row['dataset_id'] != dataset:
                    continue
                key, value = (row['metric'], row['unit']), float(row['median'])
                if key not in bar_metrics or key in medians or not np.isfinite(value) or int(row['n']) != n:
                    raise ValueError(f'Invalid reference median {key} in {dataset}.')
                medians[key] = value
            if medians.keys() != bar_metrics:
                raise ValueError(f'Missing reference medians in {dataset}.')
        references[test] = DropJumpReference(test, group, n, bands, metrics, medians)
    return references
