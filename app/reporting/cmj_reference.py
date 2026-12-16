"""Load a single internal reference for the CMJ performance report."""

import csv
from dataclasses import dataclass
import json
from pathlib import Path

import numpy as np

from app.reporting.cmj_html import FLIGHT_PERFORMANCE, PERFORMANCE, POWER_PERFORMANCE


@dataclass(frozen=True)
class CMJReference:
    label: str
    n: int
    metrics: dict[str, tuple[float, float, int]]
    force_band: tuple[np.ndarray, np.ndarray, np.ndarray] | None


def load_cmj_reference(directory: Path, cfg) -> CMJReference:
    def read_csv(name):
        with (directory / name).open(encoding='utf-8-sig', newline='') as stream:
            return list(csv.DictReader(stream))

    metadata = json.loads((directory / 'metadata.json').read_text(encoding='utf-8'))
    label = metadata.get('report_label', 'Internal reference')
    if not isinstance(label, str) or not label.strip():
        raise ValueError('The reference needs a display name.')
    recorded = metadata['config']
    if len(metadata['counts']['strata_participants']) != 1:
        raise ValueError('Select a reference containing one participant group.')
    stratum, n = next(iter(metadata['counts']['strata_participants'].items()))
    if not isinstance(n, int) or n < 2:
        raise ValueError('The reference needs at least two participants.')
    selection = ('plate_left', 'plate_right', 'vertical_axis', 'threshold_n', 'body_mass_override')
    methods = ('force_source', 'force_filter_hz', 'gravity', 'baseline_start_s',
               'baseline_duration_s', 'baseline_max_cv', 'onset_sd', 'onset_bw_fraction',
               'onset_hold_s', 'flight_hold_s')
    if (any(recorded[key] != getattr(cfg, key) for key in selection)
            or any(recorded['cmj'][key] != getattr(cfg.cmj, key) for key in methods)
            or not np.array_equal(recorded['force_signs'], cfg.force_signs)):
        raise ValueError('The CMJ analysis settings differ from the selected reference.')
    expected = {key for _, key, _, _ in PERFORMANCE}
    optional = {key for _, key, _, _ in FLIGHT_PERFORMANCE + POWER_PERFORMANCE}
    metrics = {}
    legacy_force = None
    for row in read_csv('discrete_reference.csv'):
        key = row['metric']
        if row['stratum'] == stratum and row['scope'] == 'combined' and key == 'peak_vertical_force_n_kg':
            legacy_force = row
        if row['stratum'] == stratum and row['scope'] == 'combined' and key in expected | optional:
            metric_n = int(row['n'])
            if key in optional and metric_n < 2:
                continue
            mean, sd = float(row['mean']), float(row['sd'])
            if (key in metrics or not 2 <= metric_n <= n or (key in expected and metric_n != n)
                    or not np.isfinite([mean, sd]).all() or sd < 0):
                raise ValueError(f'Invalid reference values for {key}.')
            metrics[key] = (mean, sd, metric_n)
    if 'peak_vertical_force_bw' not in metrics and legacy_force is not None:
        mean = float(legacy_force['mean']) / cfg.cmj.gravity
        sd = float(legacy_force['sd']) / cfg.cmj.gravity
        if int(legacy_force['n']) != n or not np.isfinite([mean, sd]).all() or sd < 0:
            raise ValueError('Invalid reference values for peak vertical force.')
        metrics['peak_vertical_force_bw'] = (mean, sd, n)
    if not expected <= metrics.keys():
        raise ValueError('The reference is missing CMJ performance metrics.')

    band = None
    phase = 'braking_propulsion'
    if phase in metadata['phase_events']:
        if metadata['phase_events'][phase] != ['braking_start', 'takeoff']:
            raise ValueError('The reference uses incompatible phase boundaries.')
        rows = read_csv('curve_reference.csv')
        points = sorted((float(r['phase_pct']), float(r['lower']), float(r['upper']), int(r['n']))
                        for r in rows if r['stratum'] == stratum and r['scope'] == 'combined'
                        and r['phase'] == phase and r['metric'] == 'force_bw' and r['unit'] == 'BW')
        data = np.asarray(points, dtype=float)
        if data.shape != (101, 4) or not np.isfinite(data).all():
            raise ValueError(f'Invalid reference band for {phase}.')
        pct, lower, upper, sample_n = data.T
        if not np.array_equal(pct, np.arange(101)) or np.any(lower > upper) or np.any(sample_n != n):
            raise ValueError(f'Invalid reference phase grid, bounds or participant count for {phase}.')
        band = (pct, lower, upper)
    return CMJReference(label.strip(), n, metrics, band)
