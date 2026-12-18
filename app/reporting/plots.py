"""Matplotlib chart generation for report sections."""

import base64
import io
from typing import Optional, Sequence, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.gridspec import GridSpec
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import FormatStrFormatter, MaxNLocator
import numpy as np

from app.analysis.averaging import aggregate_curves, aggregate_mean, grouped_pairs
from app.c3d.events import find_true_bouts
from app.models import TrialResult
from app.reporting.dropjump_reference import DropJumpReference
from app.reporting.formatting import fmt_num
from app.reporting.style import (
    AXIS_LABEL_ANGLES,
    AXIS_LABEL_MOMENT,
    BAR_GREY,
    DECIMAL_FMT,
    GREY_DASH,
    LEFT_FILL,
    LEFT_RED,
    METROPOLIA_DARK,
    RIGHT_BLUE,
    RIGHT_FILL,
)


def performance_bar_ticks(metric: str, bilateral: bool, maximum: float) -> np.ndarray:
    if metric == 'jump_height_m':
        step, minimum_top = (5, 20) if maximum <= 20 else (10, 40)
    elif metric == 'contact_time_s':
        step, minimum_top = 100, 500
    elif bilateral:
        step, minimum_top = .5, 2
    else:
        step, minimum_top = (.25, .5) if maximum <= .5 else (.5, 1)
    intervals = int(np.ceil(max(minimum_top, maximum) / step))
    return np.arange(intervals + 1) * step


def expand_ylim_to_data(default_ylim: Tuple[float, float], left: Optional[Tuple[np.ndarray, np.ndarray]], right: Optional[Tuple[np.ndarray, np.ndarray]], pad_fraction: float = 0.08, band=None) -> Tuple[float, float]:
    ymin, ymax = map(float, default_ylim)
    vals = list(band) if band is not None else []
    for item in (left, right):
        if item is None:
            continue
        mean_v, sd_v = item
        vals.append(np.asarray(mean_v, dtype=float) - np.asarray(sd_v, dtype=float))
        vals.append(np.asarray(mean_v, dtype=float) + np.asarray(sd_v, dtype=float))
    finite_vals = [v[np.isfinite(v)] for v in vals if np.isfinite(v).any()]
    if not finite_vals:
        return ymin, ymax
    arr = np.concatenate(finite_vals)
    data_min = float(np.nanmin(arr))
    data_max = float(np.nanmax(arr))
    if data_min < ymin:
        ymin = data_min - pad_fraction * max(abs(data_min), 1.0)
    if data_max > ymax:
        ymax = data_max + pad_fraction * max(abs(data_max), 1.0)
    return ymin, ymax

def get_default_ylim(title: str) -> Optional[Tuple[float, float]]:
    # Joint angles
    if title.startswith('Hip - Sagittal'):
        return (0.0, 80.0)
    if title.startswith('Hip - Frontal'):
        return (-13.0, 10.0)
    if title.startswith('Knee - Sagittal'):
        return (0.0, 85.0)
    if title.startswith('Knee - Frontal'):
        return (-6.0, 6.0)
    if title.startswith('Ankle - Sagittal'):
        return (-35.0, 35.0)

    # Joint moments
    if title.startswith('Hip moment - Sagittal'):
        return (-1.0, 5.0)
    if title.startswith('Knee moment - Sagittal'):
        return (-1.0, 5.0)
    if title.startswith('Ankle moment - Sagittal'):
        return (-1.0, 5.0)
    if title.startswith('Knee moment - Frontal'):
        return (-1.5, 1.5)

    # GRF is plotted as N/kg. The user-facing fixed scale request was in N-like magnitudes;
    # these defaults keep the normalized curves comparable and readable.
    if title.startswith('GRF vertical'):
        return (-2.0, 70.0)
    if title.startswith('GRF sagittal'):
        return (-5.0, 5.0)
    if title.startswith('GRF horizontal'):
        return (-5.0, 5.0)
    return None

def style_axis(ax, title: str, ylabel: str, ylim: Optional[Tuple[float, float]] = None) -> None:
    ax.set_title(title, fontsize=12, color=METROPOLIA_DARK, pad=9, fontweight='bold')
    ax.set_facecolor('white')
    ax.grid(False)
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    ax.spines['left'].set_color('#8b8b8b')
    ax.spines['bottom'].set_color('#8b8b8b')
    ax.tick_params(colors=METROPOLIA_DARK, labelsize=10.5)
    ax.yaxis.set_major_locator(MaxNLocator(nbins=5, integer=True, min_n_ticks=1))
    ax.yaxis.set_major_formatter(FormatStrFormatter('%.0f'))
    ax.xaxis.set_major_formatter(FormatStrFormatter('%.0f'))
    ax.set_ylabel(ylabel, fontsize=10.5, color=METROPOLIA_DARK)
    if ylim is not None:
        ax.set_ylim(*ylim)

def compute_overlay_ylim(left: Optional[Tuple[np.ndarray, np.ndarray]], right: Optional[Tuple[np.ndarray, np.ndarray]], band=None) -> Optional[Tuple[float, float]]:
    vals = list(band) if band is not None else []
    for item in (left, right):
        if item is None:
            continue
        mean_v, sd_v = item
        vals.append(np.asarray(mean_v, dtype=float) - np.asarray(sd_v, dtype=float))
        vals.append(np.asarray(mean_v, dtype=float) + np.asarray(sd_v, dtype=float))
    finite_vals = [v[np.isfinite(v)] for v in vals if np.isfinite(v).any()]
    if not finite_vals:
        return None
    arr = np.concatenate(finite_vals)
    ymin, ymax = float(np.min(arr)), float(np.max(arr))
    span = max(ymax - ymin, 1e-6)
    pad = 0.14 * span
    return ymin - pad, ymax + pad

def add_difference_bar(ax, left_mean: Optional[np.ndarray], right_mean: Optional[np.ndarray], threshold_pct: float = 10.0) -> None:
    if left_mean is None or right_mean is None:
        return
    l = np.asarray(left_mean, dtype=float)
    r = np.asarray(right_mean, dtype=float)
    scale = max(np.nanpercentile(np.abs(np.r_[l, r]), 95), 1e-6)
    denom = np.maximum(np.maximum(np.abs(l), np.abs(r)), 0.1 * scale)
    mask = 100.0 * np.abs(l - r) / denom > threshold_pct
    if not np.any(mask):
        return
    x = np.linspace(0, 100, len(l))
    ymin, ymax = ax.get_ylim()
    y = ymin + 0.04 * (ymax - ymin)
    for s, e in find_true_bouts(mask):
        ax.hlines(y, x[s], x[min(e - 1, len(x) - 1)], color='black', linewidth=4, zorder=6)

def plot_overlay(ax, left: Optional[Tuple[np.ndarray, np.ndarray]], right: Optional[Tuple[np.ndarray, np.ndarray]], title: str, ylabel: str, peak_left: Optional[float] = None, peak_right: Optional[float] = None, dashed_mode: str = 'none', band=None) -> None:
    style_axis(ax, title, ylabel)
    if band is not None:
        ax.fill_between(np.arange(101), *band, color='#d0d0d0', alpha=.50,
                        linewidth=0, zorder=0)
    if left is not None:
        mean_l, sd_l = left
        x = np.linspace(0, 100, len(mean_l))
        ax.fill_between(x, mean_l - sd_l, mean_l + sd_l, color=LEFT_FILL, linewidth=0)
        ax.plot(x, mean_l, color=LEFT_RED, linewidth=2.4)
    if right is not None:
        mean_r, sd_r = right
        x = np.linspace(0, 100, len(mean_r))
        ax.fill_between(x, mean_r - sd_r, mean_r + sd_r, color=RIGHT_FILL, linewidth=0)
        ax.plot(x, mean_r, color=RIGHT_BLUE, linewidth=2.4)
    ax.set_xlim(0, 100)
    ax.set_xticks([0, 20, 40, 60, 80, 100])
    default_ylim = get_default_ylim(title)
    if default_ylim is not None:
        ax.set_ylim(*expand_ylim_to_data(default_ylim, left, right, band=band))
    else:
        ylim = compute_overlay_ylim(left, right, band=band)
        if ylim is not None:
            ax.set_ylim(*ylim)
    if dashed_mode == 'dj' and peak_left is not None and np.isfinite(peak_left):
        ax.axvline(peak_left, color=GREY_DASH, linestyle='--', linewidth=1.8, zorder=5)
    elif dashed_mode == 'sdj':
        if peak_left is not None and np.isfinite(peak_left):
            ax.axvline(peak_left, color=LEFT_RED, linestyle='--', linewidth=1.8, zorder=5)
        if peak_right is not None and np.isfinite(peak_right):
            ax.axvline(peak_right, color=RIGHT_BLUE, linestyle='--', linewidth=1.8, zorder=5)

def fig_to_base64(fig: plt.Figure) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format='png', dpi=180, bbox_inches='tight', facecolor='white')
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode('ascii')

def build_performance_bar(
    left_results: Sequence[TrialResult], right_results: Sequence[TrialResult] | None,
    metric: str, scale: float,
    reference: tuple[float, float] | None, median: float | None,
) -> str:
    fig, ax = plt.subplots(figsize=(3.6, 2.45), layout='constrained', facecolor='white')
    style_axis(ax, '', '')
    bilateral = right_results is None

    def scaled(result):
        return getattr(result, metric) * scale if result is not None else np.nan

    if bilateral:
        labels = [f'#{i + 1}' for i in range(len(left_results))]
        series = [(np.arange(len(labels)), [scaled(r) for r in left_results], BAR_GREY, .66)]
    else:
        labels, left, right = grouped_pairs(left_results, right_results)
        x = np.arange(len(labels))
        series = [(x - .21, [scaled(r) for r in left], LEFT_RED, .42),
                  (x + .21, [scaled(r) for r in right], RIGHT_BLUE, .42)]

    limits = [value for _, values, _, _ in series for value in values if np.isfinite(value)]
    if reference is not None:
        mean, sd = reference
        lower, upper = (mean - sd) * scale, (mean + sd) * scale
        ax.axhspan(lower, upper, color='#d0d0d0', alpha=.50, linewidth=0, zorder=0)
        limits.append(upper)
    if median is not None:
        ax.axhline(median * scale, color='#737373', linewidth=1.3, zorder=1)
        limits.append(median * scale)

    ticks = performance_bar_ticks(metric, bilateral, max(limits, default=0.))
    top = ticks[-1] + .24 * (ticks[1] - ticks[0])
    ax.set_yticks(ticks)
    ax.yaxis.set_major_formatter(DECIMAL_FMT)
    ax.set_ylim(0, top)
    ax.set_xticks(np.arange(len(labels)), labels)
    label_decimals = {'jump_height_m': 1, 'contact_time_s': 0}
    if bilateral:
        label_decimals['rsi_m_per_s'] = 2
    for positions, values, color, width in series:
        ax.bar(positions, values, color=color, width=width, zorder=2)
        if metric in label_decimals:
            for pos, value in zip(positions, values):
                if np.isfinite(value):
                    ax.text(pos, value + .025 * top, fmt_num(value, label_decimals[metric]),
                            ha='center', va='bottom', color=METROPOLIA_DARK, fontsize=9, zorder=4)
    return fig_to_base64(fig)


def build_biomech_figure(title: str, left_results: Sequence[TrialResult],
                         right_results: Sequence[TrialResult], mode: str,
                         reference: DropJumpReference | None = None) -> str:
    rows = 4
    fig = plt.figure(figsize=(13.2, 3.4 * rows), facecolor='white')
    gs = GridSpec(rows, 3, figure=fig, top=.865, hspace=.52, wspace=.38)

    def kin_extractor_factory(joint: str, axis_idx: int):
        def _extractor(res: TrialResult, side: str):
            arr = res.normalized_kinematics.get(side, {}).get(joint)
            if arr is None or axis_idx >= arr.shape[1]:
                return None
            vals = arr[:, axis_idx]
            return vals if np.isfinite(vals).any() else None
        return _extractor

    def moment_extractor_factory(joint: str, axis_idx: int):
        def _extractor(res: TrialResult, side: str):
            arr = res.normalized_moments.get(f'{side}_{joint}')
            if arr is None or axis_idx >= arr.shape[1]:
                return None
            vals = arr[:, axis_idx]
            return vals if np.isfinite(vals).any() else None
        return _extractor

    def force_extractor_factory(axis_idx: int):
        def _extractor(res: TrialResult, side: str):
            arr = res.normalized_forces.get(side)
            if arr is None:
                return None
            vals = arr[:, axis_idx].copy()
            # Flip right ML/horizontal force for easier magnitude comparison.
            if axis_idx == 1 and side == 'R':
                vals = -vals
            return vals
        return _extractor

    limb_dj = reference is not None and mode == 'dj'
    peak_left = aggregate_mean([r.limb_com_timing_pct.get('L', np.nan) if limb_dj
                                else r.peak_com_disp_time_pct for r in left_results])
    peak_right = aggregate_mean([r.limb_com_timing_pct.get('R', np.nan) if limb_dj
                                 else r.peak_com_disp_time_pct for r in right_results])

    plot_specs = [
        ('Hip - Sagittal (degrees)', 'Hip', 0, 'angle', AXIS_LABEL_ANGLES['X']),
        ('Hip - Frontal (degrees)', 'Hip', 1, 'angle', AXIS_LABEL_ANGLES['Y']),
        ('Hip moment - Sagittal (Nm/kg)', 'Hip', 0, 'moment', AXIS_LABEL_MOMENT['X']),
        ('Knee - Sagittal (degrees)', 'Knee', 0, 'angle', AXIS_LABEL_ANGLES['X']),
        ('Knee - Frontal (degrees)', 'Knee', 1, 'angle', AXIS_LABEL_ANGLES['Y']),
        ('Knee moment - Sagittal (Nm/kg)', 'Knee', 0, 'moment', AXIS_LABEL_MOMENT['X']),
        ('Ankle - Sagittal (degrees)', 'Ankle', 0, 'angle', AXIS_LABEL_ANGLES['X']),
        ('Knee moment - Frontal (Nm/kg)', 'Knee', 1, 'moment', AXIS_LABEL_MOMENT['Y']),
        ('Ankle moment - Sagittal (Nm/kg)', 'Ankle', 0, 'moment', AXIS_LABEL_MOMENT['X']),
        ('GRF vertical (N/kg)', None, 2, 'force', ''),
        ('Knee power (W/kg)', 'Knee', 0, 'power', ''),
        ('Ankle power (W/kg)', 'Ankle', 0, 'power', ''),
    ]

    for idx, (ptitle, joint, axis_idx, kind, ylabel) in enumerate(plot_specs):
        r, c = divmod(idx, 3)
        ax = fig.add_subplot(gs[r, c])
        axis = 'xyz'[axis_idx]
        if kind == 'angle':
            signal = f'angle_{joint.lower()}_{axis}'
            extractor = kin_extractor_factory(joint, axis_idx)
        elif kind == 'moment':
            signal = f'moment_{joint.lower()}_{axis}'
            extractor = moment_extractor_factory(joint, axis_idx)
        elif kind == 'power':
            signal = f'power_{joint.lower()}'

            def extractor(res, side):
                values = res.normalized_powers.get(side, {}).get(joint.lower())
                return values if values is not None and np.isfinite(values).any() else None
        else:
            signal = f'grf_{axis}'
            extractor = force_extractor_factory(axis_idx)

        left = aggregate_curves(left_results, 'L', extractor)
        right = aggregate_curves(right_results, 'R', extractor)
        band = reference.bands[signal] if reference else None
        dashed = ('sdj' if limb_dj else mode) if signal == 'grf_z' else 'none'
        plot_overlay(ax, left, right, ptitle, ylabel, peak_left, peak_right, dashed, band)
        if r == rows - 1:
            ax.set_xlabel('Ground Contact (%)', fontsize=10.5, color=METROPOLIA_DARK)

    handles = [
        Line2D([0], [0], color=LEFT_RED, lw=2.4, label='Left'),
        Line2D([0], [0], color=RIGHT_BLUE, lw=2.4, label='Right'),
    ]
    if reference:
        handles.append(Patch(facecolor='#d0d0d0', alpha=.50, edgecolor='none',
                             label=reference.group_label))
    handles.append(Line2D([0], [0], color=GREY_DASH, linestyle='--', lw=1.8, label='Peak CoM'))
    fig.legend(handles=handles, loc='upper center', frameon=False, ncol=len(handles),
               bbox_to_anchor=(0.5, .946), fontsize=10)
    fig.suptitle(title, fontsize=15, color=METROPOLIA_DARK, fontweight='bold', y=.98)
    return fig_to_base64(fig)
