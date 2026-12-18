"""HTML composition for the complete Drop Jump report."""

import html as html_lib
from typing import Sequence

import numpy as np

from app.analysis.averaging import aggregate_mean
from app.config import Config
from app.models import TrialResult
from app.reporting.dropjump_reference import DropJumpReference, PERFORMANCE_FIELDS
from app.reporting.formatting import fmt_mean_sd, fmt_num, infer_measurement_date
from app.reporting.plots import build_biomech_figure, build_performance_bar
from app.reporting.style import LEFT_RED, METROPOLIA_DARK, METROPOLIA_GREY, METROPOLIA_ORANGE, RIGHT_BLUE


ADVANCED_METRIC_HELP = {
    'peak_com_disp_m': (
        'How far the body drops after landing before it starts rising again. The report estimates this from pelvis motion.',
        'Pedley et al. (2025); Kipp et al. (2018)',
    ),
    'peak_com_disp_time_pct': (
        'When the body reaches its lowest point. First ground contact is 0% and take-off is 100%.',
        '',
    ),
    'vertical_stiffness_kn_per_m': (
        'Peak upward force divided by how far the body drops. A higher value means more force for the same drop.',
        'Kipp et al. (2018); Horiuchi et al. (2022)',
    ),
    'spring_correlation': (
        'How closely upward force follows the body’s downward movement during contact. A value closer to 1 means they follow a more similar pattern.',
        'Pedley et al. (2025); Kumar et al. (2025)',
    ),
    'peak_braking_force_timing_pct': (
        'When the strongest upward force occurs while the body is lowering. A smaller percentage means it happened sooner after landing.',
        'Horiuchi et al. (2022); Pedley et al. (2025)',
    ),
    'braking_work_j_per_kg': (
        'How much energy is absorbed as the body slows down after landing, per kilogram of body weight.',
        'Kipp et al. (2018); Pedley et al. (2025)',
    ),
    'propulsive_work_j_per_kg': (
        'How much energy is produced as the body pushes off, per kilogram of body weight.',
        'Kipp et al. (2018); Pedley et al. (2025)',
    ),
}


def metric_help_html(label: str, description: str, sources: str = '') -> str:
    citation = f'<small>{html_lib.escape(sources)}</small>' if sources else ''
    return (
        '<details class="metric-help">'
        f'<summary>{html_lib.escape(label)} <span class="info-icon" aria-hidden="true">i</span></summary>'
        f'<p>{html_lib.escape(description)}{citation}</p></details>'
    )


def metric_card_html(title_html: str, value_html: str, sub_html: str = '') -> str:
    extra = f"<div class='metric-sub'>{sub_html}</div>" if sub_html else ''
    return f"<div class='metric-card'><div class='metric-label'>{title_html}</div><div class='metric-value'>{value_html}</div>{extra}</div>"


def compare_card_html(title_html: str, left_text: str, right_text: str, reference_text: str) -> str:
    rows = [('Left', left_text), ('Right', right_text)]
    if reference_text:
        rows.append(('Reference', reference_text))
    values = ''.join(
        f"<dt class='{side.lower()}-stat'>{side}</dt><dd class='{side.lower()}-stat'>{value}</dd>"
        for side, value in rows
    )
    return f"<div class='metric-card'><div class='metric-label'>{title_html}</div><dl class='side-values'>{values}</dl></div>"


def build_performance_cards(left_results, right_results, reference: DropJumpReference | None) -> str:
    bilateral = right_results is None
    cards = []
    for column, (label, metric, unit, scale, decimals) in enumerate(PERFORMANCE_FIELDS[:3], start=1):
        key = metric, unit
        reference_values = reference.metrics[key] if reference else None
        median = reference.medians.get(key) if reference else None
        reference_text = ''
        if reference_values:
            mean, sd = reference_values
            reference_text = f'{fmt_num(mean * scale, decimals)} ± {fmt_num(sd * scale, decimals)}'
        title = (metric_help_html(label, 'RSI = jump height / contact time')
                 if metric == 'rsi_m_per_s' else html_lib.escape(label))
        left = fmt_mean_sd([getattr(r, metric) * scale for r in left_results], decimals)
        if bilateral:
            sub = f'Reference {reference_text}' if reference_text else ''
            card = metric_card_html(title, left, sub)
        else:
            right = fmt_mean_sd([getattr(r, metric) * scale for r in right_results], decimals)
            card = compare_card_html(title, left, right, reference_text)

        chart = build_performance_bar(left_results, right_results, metric, scale, reference_values, median)
        image = f"<img class='performance-bars' alt='{label} by trial' src='data:image/png;base64,{chart}'>"
        if bilateral:
            cards.append(f"<div class='performance-column'>{card}{image}</div>")
        else:
            cards.append(f"<div class='sdj-metric' style='--metric-column:{column}'>{card}</div>"
                         f"<div class='sdj-chart' style='--metric-column:{column}'>{image}</div>")

    legend = ''
    if reference:
        median_label = " <span class='reference-line'></span> Median" if reference.medians else ''
        legend = (f"<div class='performance-legend'>{html_lib.escape(reference.group_label)}"
                  f" <span class='reference-band'></span> ±1 SD{median_label}</div>")
    if bilateral:
        return f"<div class='cards'>{''.join(cards)}</div>{legend}"

    lsi_summary = ''
    means = [aggregate_mean([r.rsi_m_per_s for r in results])
             for results in (left_results, right_results)]
    if np.isfinite(means).all() and max(means) > 0:
        lsi = 100.0 * min(means) / max(means)
        help_text = metric_help_html(
            'Limb Symmetry Index (LSI)',
            'The lower average RSI as a percentage of the higher average RSI. '
            'At 100%, both legs have the same average RSI.',
        )
        lsi_summary = f"<div class='lsi-summary'>{help_text}<strong>{fmt_num(lsi, 1)}%</strong></div>"
    chart_legend = (
        "<div class='limb-legend'><span><i class='side-swatch left' aria-hidden='true'></i> Left</span>"
        "<span><i class='side-swatch right' aria-hidden='true'></i> Right</span></div>"
    )
    chart_header = f"<div class='sdj-chart-header'>{chart_legend}{lsi_summary}</div>"
    return f"<div class='cards sdj-cards'>{chart_header}{''.join(cards)}</div>{legend}"


def build_advanced_performance_table(left_results, right_results, reference: DropJumpReference | None) -> str:
    result_groups = [left_results] if right_results is None else [left_results, right_results]
    headers = ['Variable', 'Mean ± SD'] if right_results is None else ['Variable', 'Left mean ± SD', 'Right mean ± SD']
    if reference:
        headers.append('Reference mean ± SD')
    rows = []
    for label, metric, unit, scale, decimals in PERFORMANCE_FIELDS[3:]:
        values = [fmt_mean_sd([getattr(r, metric) * scale for r in results], decimals)
                  if results else '—' for results in result_groups]
        if reference:
            mean, sd = reference.metrics[metric, unit]
            values.append(f'{fmt_num(mean * scale, decimals)} ± {fmt_num(sd * scale, decimals)}')
        description, sources = ADVANCED_METRIC_HELP[metric]
        help_text = metric_help_html(label, description, sources)
        cells = ''.join(f'<td>{value}</td>' for value in values)
        rows.append(f'<tr><th scope="row">{help_text}</th>{cells}</tr>')
    headings = ''.join(f'<th>{header}</th>' for header in headers)
    return ('<details class="table-card"><summary>Advanced performance values</summary>'
            f'<table class="metric-table"><thead><tr>{headings}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></details>')


def figure_card_html(alt: str, image_b64: str) -> str:
    if not image_b64:
        return ''
    return f"<div class='figure-card'><img alt='{alt}' src='data:image/png;base64,{image_b64}'></div>"

def render_dj_section(dj_results: Sequence[TrialResult], reference=None) -> str:
    if not dj_results:
        return ''
    dj_graphs = build_biomech_figure('Biomechanics',
                                     dj_results, dj_results, mode='dj', reference=reference)
    return f"""
  <h2 class='section-title'>Drop Jump results (30 cm platform)</h2>
  {build_performance_cards(dj_results, None, reference)}
  {figure_card_html('Drop Jump biomechanical graphs', dj_graphs)}
  {build_advanced_performance_table(dj_results, None, reference)}
"""


def render_sdj_section(title: str, left_results: Sequence[TrialResult], right_results: Sequence[TrialResult],
                       platform_cm: int, reference=None) -> str:
    if not left_results and not right_results:
        return ''
    label = f'Single-Leg Drop Jump ({platform_cm} cm platform)'
    sdj_graphs = build_biomech_figure('Biomechanics',
                                      left_results, right_results, mode='sdj', reference=reference)
    return f"""
  <h2 class='section-title'>{title}</h2>
  {build_performance_cards(left_results, right_results, reference)}
  {figure_card_html(f'{label} biomechanical graphs', sdj_graphs)}
  {build_advanced_performance_table(left_results, right_results, reference)}
"""


def render_report_html(
    dj_results: Sequence[TrialResult],
    sdj_l_results: Sequence[TrialResult],
    sdj_r_results: Sequence[TrialResult],
    sdj30_l_results: Sequence[TrialResult],
    sdj30_r_results: Sequence[TrialResult],
    cfg: Config,
    references: dict[str, DropJumpReference] | None = None,
    measurement_date_override: str | None = None,
) -> str:
    all_results = list(dj_results) + list(sdj_l_results) + list(sdj_r_results) + list(sdj30_l_results) + list(sdj30_r_results)
    measurement_date = infer_measurement_date(all_results)
    if measurement_date_override:
        year, month, day = measurement_date_override.split('-')
        measurement_date = f'{day}.{month}.{year}'
    point_rate = aggregate_mean([r.point_rate_hz for r in all_results])
    force_rate = aggregate_mean([r.raw_force_rate_hz for r in all_results])
    point_rate_text = fmt_num(point_rate, 0) if np.isfinite(point_rate) else '150'
    force_rate_text = fmt_num(force_rate, 0) if np.isfinite(force_rate) else '1200'
    subject_name = html_lib.escape(cfg.subject_name.strip()) if cfg.subject_name.strip() else 'Not specified'

    references = references or {}
    sections = ''.join([
        render_dj_section(dj_results, references.get('DJ30')),
        render_sdj_section('Single-Leg Drop Jump results (15 cm platform)', sdj_l_results, sdj_r_results, platform_cm=15),
        render_sdj_section('Single-Leg Drop Jump results (30 cm platform)', sdj30_l_results, sdj30_r_results, platform_cm=30, reference=references.get('SDJ30')),
    ])
    if not sections.strip():
        sections = "<p class='muted'>No successfully processed DJ, SDJ or SDJ30 trials were found.</p>"

    html = f"""<!doctype html>
<html lang='en'>
<head>
<meta charset='utf-8'>
<meta name='viewport' content='width=device-width, initial-scale=1'>
<title>{subject_name} - Drop Jump Performance Report</title>
<style>
  :root {{
    --orange: {METROPOLIA_ORANGE};
    --grey: {METROPOLIA_GREY};
    --dark: {METROPOLIA_DARK};
    --bg: #ffffff;
    --line: #ececec;
  }}
  body {{ margin:0; background:var(--bg); color:var(--dark); font-family:Inter, Arial, Helvetica, sans-serif; line-height:1.4; }}
  .page {{ max-width:1180px; margin:0 auto; padding:28px 28px 40px; }}
  .brand-bar {{ height:10px; background:var(--orange); border-radius:999px; margin-bottom:20px; }}
  .header {{ display:grid; grid-template-columns:1.55fr 1fr; gap:18px; align-items:start; margin-bottom:24px; }}
  .wordmark {{ font-family:'Space Grotesk', Arial, Helvetica, sans-serif; font-weight:700; letter-spacing:-0.02em; font-size:2.02rem; margin:0 0 6px 0; }}
  .wordmark .accent {{ color:var(--orange); }}
  .subtitle {{ font-family:'Space Grotesk', Arial, Helvetica, sans-serif; font-size:1.18rem; font-weight:700; margin:0 0 10px 0; }}
  .muted {{ color:var(--grey); }}
  .meta-box {{ border:1px solid var(--line); border-radius:16px; padding:16px 18px; }}
  .meta-grid {{ display:grid; grid-template-columns:1fr; gap:10px; font-size:0.94rem; }}
  .meta-item strong {{ display:block; margin-bottom:2px; }}
  h2.section-title {{ font-family:'Space Grotesk', Arial, Helvetica, sans-serif; font-weight:700; font-size:1.45rem; letter-spacing:-0.02em; margin:28px 0 12px; }}
  .cards {{ display:grid; grid-template-columns:repeat(3, minmax(0, 1fr)); gap:12px; margin:12px 0 18px; }}
  .metric-card {{ border:1px solid var(--line); border-top:4px solid var(--orange); border-radius:16px; padding:12px 14px; min-height:92px; background:#fff; }}
  .performance-column {{ display:grid; grid-template-rows:auto 1fr; align-content:start; min-width:0; }}
  .performance-bars {{ width:100%; height:auto; display:block; margin-top:5px; }}
  .performance-legend {{ display:flex; align-items:center; justify-content:center; gap:7px; color:var(--grey); font-size:.82rem; margin:-8px 0 15px; }}
  .reference-band {{ display:inline-block; width:17px; height:9px; background:#e7e7e7; }}
  .reference-line {{ display:inline-block; width:17px; border-top:2px solid #737373; margin-left:6px; }}
  .metric-label {{ font-size:1.04rem; font-weight:700; color:var(--dark); margin-bottom:8px; }}
  .metric-value {{ font-family:'Space Grotesk', Arial, Helvetica, sans-serif; font-weight:700; font-size:1.18rem; line-height:1.2; color:var(--dark); }}
  .metric-sub {{ margin-top:6px; font-size:0.8rem; color:var(--grey); }}
  .side-values {{ display:grid; grid-template-columns:1fr auto; gap:3px 12px; margin:0; font-size:.96rem; }}
  .side-values dt, .side-values dd {{ margin:0; }}
  .side-values dt {{ color:var(--grey); }}
  .side-values dd {{ font-weight:700; font-variant-numeric:tabular-nums; text-align:right; }}
  .side-values .reference-stat {{ color:var(--grey); font-weight:400; font-size:.88rem; }}
  .sdj-metric {{ display:grid; grid-column:var(--metric-column); grid-row:1; min-width:0; }}
  .sdj-chart {{ grid-column:var(--metric-column); grid-row:3; min-width:0; }}
  .sdj-chart-header {{ grid-column:1 / -1; grid-row:2; display:flex; flex-wrap:wrap; align-items:flex-start; justify-content:space-between; gap:6px 20px; font-size:.94rem; }}
  .limb-legend, .limb-legend span {{ display:flex; align-items:center; gap:7px; }}
  .limb-legend {{ gap:16px; }}
  .side-swatch {{ width:24px; height:8px; flex:none; border-radius:1px; }}
  .side-swatch.left {{ background:{LEFT_RED}; }}
  .side-swatch.right {{ background:{RIGHT_BLUE}; }}
  .lsi-summary {{ display:flex; align-items:flex-start; gap:10px; }}
  .figure-card {{ border:1px solid var(--line); border-radius:20px; padding:14px; background:#fff; margin-bottom:18px; }}
  .figure-card img {{ width:100%; height:auto; display:block; }}
  .table-card {{ border:1px solid var(--line); border-radius:18px; padding:14px 16px; background:#fff; margin:8px 0 18px; }}
  .table-title {{ font-family:'Space Grotesk', Arial, Helvetica, sans-serif; font-weight:700; font-size:1.02rem; margin-bottom:10px; }}
  .metric-table {{ width:100%; border-collapse:collapse; font-size:0.92rem; }}
  .metric-table th, .metric-table td {{ border-top:1px solid var(--line); padding:9px 10px; text-align:left; }}
  .metric-table thead th {{ border-top:none; color:var(--grey); font-weight:700; }}
  .metric-table tbody th {{ font-weight:600; color:var(--dark); width:48%; }}
  .metric-table tbody th, .metric-table tbody td {{ vertical-align:top; }}
  .metric-help summary {{ display:flex; align-items:center; gap:7px; width:fit-content; list-style:none; }}
  .metric-help summary::-webkit-details-marker {{ display:none; }}
  .metric-help summary:focus-visible {{ outline:2px solid {RIGHT_BLUE}; outline-offset:3px; border-radius:3px; }}
  .info-icon {{ display:inline-grid; flex:none; place-items:center; width:18px; height:18px; border:1px solid var(--grey); border-radius:50%; color:var(--grey); font:600 12px Arial,sans-serif; }}
  .metric-help summary:hover .info-icon, .metric-help[open] .info-icon {{ background:var(--dark); color:#fff; }}
  .metric-help p {{ font-size:.87rem; font-weight:400; margin:7px 0 0; }}
  .metric-help small {{ display:block; color:var(--grey); margin-top:4px; }}
  summary {{ cursor:pointer; font-weight:600; }}
  @media (max-width: 900px) {{ .header {{ grid-template-columns:1fr; }} }}
  @media (max-width: 640px) {{
    .cards {{ grid-template-columns:1fr; }}
    .sdj-metric, .sdj-chart, .sdj-chart-header {{ grid-column:auto; grid-row:auto; }}
  }}
</style>
</head>
<body>
<div class='page'>
  <div class='brand-bar'></div>
  <div class='header'>
    <div>
      <p class='wordmark'><span class='accent'>Metropolia</span> Movement Laboratory</p>
      <p class='subtitle'>Drop Jump Performance Report</p>
      <p class='muted' style='margin:0;'>Metropolia Movement Laboratory<br>Myllypurontie 1, 00920 Helsinki<br>liikelaboratorio@metropolia.fi</p>
    </div>
    <div class='meta-box'>
      <div class='meta-grid'>
        <div class='meta-item'><strong>Measured person</strong>{subject_name}</div>
        <div class='meta-item'><strong>Measurement date</strong>{measurement_date}</div>
        <div class='meta-item'><strong>Movement information</strong>Collected with 8 FLIR Blackfly S cameras running at {point_rate_text} Hz.</div>
        <div class='meta-item'><strong>Force plates</strong>AMTI HPS400600 running at {force_rate_text} Hz.</div>
        <div class='meta-item'><strong>Analysis software</strong>Theia3D Apex v2026 · Vicon Nexus 2.20.2</div>
        <div class='meta-item'><strong>Signal processing</strong>All force signals and trajectories were low-pass filtered at 15 Hz using a zero-lag 4th order Butterworth filter.</div>
      </div>
    </div>
  </div>

{sections}

</div>
</body>
</html>
"""
    return html
