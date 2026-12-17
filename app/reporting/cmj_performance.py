"""Athlete-facing CMJ performance PDF and HTML using the DJ report identity."""

from io import BytesIO
from html import escape
from itertools import cycle
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.offsetbox import AnnotationBbox, OffsetImage
from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Table, TableStyle, Paragraph
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from app.analysis.cmj import body_weight_n, force_in_body_weights, side_peak_vertical_forces, window
from app.reporting.cmj_html import FLIGHT_PERFORMANCE, PERFORMANCE, POWER_PERFORMANCE, sample_summary
from app.reporting.cmj_metadata import measurement_metadata
from app.reporting.formatting import fmt_num
from app.reporting.html import figure_card_html
from app.reporting.plots import fig_to_base64
from app.reporting.style import LEFT_RED, METROPOLIA_ORANGE, METROPOLIA_DARK, METROPOLIA_GREY, RIGHT_BLUE

TITLE = 'CMJ Performance Report'
METRIC_FORMATS = {spec[1]: spec for spec in PERFORMANCE + FLIGHT_PERFORMANCE + POWER_PERFORMANCE}
TABLE_ORDER = (
    'jump_height_m', 'flight_time_s', 'flight_time_jump_height_m',
    'peak_vertical_force_n', 'peak_vertical_force_bw', 'time_to_takeoff_s',
    'peak_propulsive_power_w', 'peak_propulsive_power_w_kg', 'countermovement_depth_m',
    'takeoff_velocity_m_s', 'rsi_mod_m_s', 'braking_impulse_ns', 'propulsive_impulse_ns',
    'braking_time_s', 'propulsion_time_s', 'peak_downward_velocity_m_s',
)
CARDS = (
    ('Jump height', (('jump_height_m', 'cm'),)),
    ('Peak vertical force', (('peak_vertical_force_n', 'N'), ('peak_vertical_force_bw', '× body weight'))),
    ('Countermovement depth', (('countermovement_depth_m', 'cm'),)),
)
OVERVIEW_NOTES = (
    ('Jump height', 'Calculated from the propulsive (push-off) impulse, which gives the take-off speed for the jump.'),
    ('Peak vertical force', 'The highest upward force measured by the plates before you leave the ground.'),
    ('Peak vertical force (BW)', 'Peak force relative to body weight, so people of different body weights can be compared.'),
    ('Countermovement depth', 'How far your center of mass (CoM) drops from standing to the bottom of the dip.'),
    ('Braking impulse', 'How much the net force slows your descent, from its fastest point to the bottom of the dip.'),
    ('Propulsive impulse', 'How much net upward force you produce over the push-off, from the bottom of the dip to take-off.'),
)
FLIGHT_NOTE = 'The flight-time method can overestimate your jump height if you land with your knees bent.'
METADATA_ACCENT = '#a4a8ad'
PHASE_ART = Path(__file__).with_name('assets') / 'cmj_phases.png'
PHASE_CROP_TOP, PHASE_CROP_BOTTOM = .16, .13
BEST_JUMP_COLUMNS = ('Best jump', 'Left', 'Right', 'Combined')


def annotate_force_point(ax, x, force, label, offset, color=METROPOLIA_ORANGE):
    ax.scatter(x, force, s=22, facecolor='white', edgecolor=color, linewidth=1.15, zorder=5)
    ax.annotate(f'{label} · {fmt_num(force, 0)} N', (x, force), xytext=offset,
                textcoords='offset points', ha='center', va='bottom' if offset[1] > 0 else 'top',
                fontsize=8, color=color, arrowprops={'arrowstyle': '-', 'color': color, 'lw': .7})


def report_fonts():
    """The same embedded font in PDF text and figures; Arial matches the DJ UI."""
    import reportlab
    regular, bold = Path('C:/Windows/Fonts/arial.ttf'), Path('C:/Windows/Fonts/arialbd.ttf')
    if not regular.is_file() or not bold.is_file():
        directory = Path(reportlab.__file__).parent/'fonts'
        regular, bold = directory/'Vera.ttf', directory/'VeraBd.ttf'
    for name, path in [('JumputilsSans', regular), ('JumputilsSans-Bold', bold)]:
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, str(path)))
    pdfmetrics.registerFontFamily('JumputilsSans', normal='JumputilsSans', bold='JumputilsSans-Bold')
    font_manager.fontManager.addfont(str(regular))
    font_manager.fontManager.addfont(str(bold))
    return font_manager.FontProperties(fname=str(regular)).get_name()


def best_trial(results):
    return max(results, key=lambda r: r.metrics['jump_height_m'])


def athlete_metadata(results, cfg, measurement_date=None):
    date, _ = measurement_metadata(results, measurement_date)
    mass = cfg.body_mass_override if cfg.body_mass_override is not None else float(np.mean([r.metrics['body_mass_kg'] for r in results]))
    rates = sorted({round(1/np.median(np.diff(r.force_time_s)), 6) for r in results})
    rate_label = ' / '.join(f'{rate:g}' for rate in rates)
    plates = f'{cfg.cmj.force_plate_model} running at {rate_label} Hz.'.strip()
    return [('Measurement date', date), ('Body mass', fmt_num(mass, 1)+' kg'),
            ('Trials', str(len(results))), ('Force plates', plates)]


def card_values(results, reference=None):
    for label, metrics in CARDS:
        values, reference_values = [], []
        for key, unit in metrics:
            _, _, scale, decimals = METRIC_FORMATS[key]
            summary = sample_summary([r.metrics[key]*scale for r in results], decimals)
            values.append(f'{summary} {unit}')
            if reference is not None and key in reference.metrics:
                mean, sd, _ = reference.metrics[key]
                reference_values.append(f'{fmt_num(mean*scale, decimals)} ± {fmt_num(sd*scale, decimals)} {unit}')
        yield label, values, ' · '.join(reference_values)


def best_jump_rows(result):
    sides = side_peak_vertical_forces(result)
    peaks = [sides.get('left', np.nan), sides.get('right', np.nan), result.metrics['peak_vertical_force_n']]
    weight = body_weight_n(result)
    rows = [
        ['Peak vertical force (N)', *(fmt_num(peak, 0) for peak in peaks)],
        ['Peak vertical force (× body weight)', *(fmt_num(peak/weight, 2) for peak in peaks)],
    ]
    for label, key in [('Braking net impulse (N·s)', 'braking_impulse_ns'),
                       ('Propulsive net impulse (N·s)', 'propulsive_impulse_ns')]:
        rows.append([label, *(fmt_num(result.metrics.get(f'{side}_{key}', np.nan), 1)
                              for side in ('left', 'right')), fmt_num(result.metrics[key], 1)])
    return rows


def summary_rows(results, block=None, reference=None):
    """Keep results plain; the highest jump is marked only in its header."""
    block = results if block is None else block
    rows = []
    metrics = [METRIC_FORMATS[key] for key in TABLE_ORDER if any(key in r.metrics for r in results)]
    for label, key, scale, decimals in metrics:
        values = [r.metrics.get(key, np.nan)*scale for r in results]
        cells = [escape(label), escape(sample_summary(values, decimals))]
        if reference is not None:
            stats = reference.metrics.get(key)
            if stats is None:
                cells.append('-')
            else:
                mean, sd, _ = stats
                cells.append(f'{fmt_num(mean*scale, decimals)} ± {fmt_num(sd*scale, decimals)}')
        for r in block:
            value = escape(fmt_num(r.metrics.get(key, np.nan)*scale, decimals))
            cells.append(value)
        rows.append(cells)
    return rows


def style_force_axis(ax, xlabel, ylabel):
    ax.set(xlabel=xlabel, ylabel=ylabel)
    ax.spines[['top', 'right']].set_visible(False)
    ax.tick_params(labelsize=9)


def draw_timeline_poses(ax, result, duration_ms):
    """Keep the poses on the force plot's time scale."""
    picture = plt.imread(PHASE_ART)
    height, width = picture.shape[:2]
    head, foot = int(height*PHASE_CROP_TOP), int(height*(1-PHASE_CROP_BOTTOM))
    edges = np.linspace(0, width, 5, dtype=int)
    onset, bottom, takeoff = (result.events[key] for key in ('onset', 'com_bottom', 'takeoff'))
    deepest_ms = (bottom-onset)*1000
    poses = [(0, 0., 'Start'), (1, deepest_ms, 'Countermovement max depth'),
             (3, 1.06*duration_ms, 'Toe-off')]
    min_gap = min(np.diff([stamp for _, stamp, _ in poses]))
    zoom = min(.122, .72*min_gap/duration_ms)
    for i, stamp, label in poses:
        pose = picture[head:foot, edges[i]:edges[i+1]]
        artist = AnnotationBbox(OffsetImage(pose, zoom=zoom), (stamp, .69),
                                xycoords=ax.get_xaxis_transform(), frameon=False,
                                pad=0, annotation_clip=False)
        ax.add_artist(artist)
        if i < 2:
            label = f'{label}\n{fmt_num(stamp, 0)} ms'
        ax.text(stamp, .055, label, transform=ax.get_xaxis_transform(), linespacing=1.02,
                ha='center', va='top', color=METROPOLIA_GREY, fontsize=7.6, clip_on=False)
    ax.set_axis_off()


def performance_force_figure(results):
    selected = best_trial(results)
    with plt.rc_context({'font.family': report_fonts(), 'font.size': 9.5}):
        show_poses = PHASE_ART.is_file()
        if show_poses:
            fig, (ax, timeline) = plt.subplots(2, 1, figsize=(7.4, 3.89), layout='constrained',
                                               gridspec_kw={'height_ratios': [2.67, 1.05]})
        else:
            fig, ax = plt.subplots(figsize=(7.4, 2.67), layout='constrained')
        onset, takeoff = (selected.events[key] for key in ('onset', 'takeoff'))
        duration_ms = (takeoff-onset)*1000
        time, force = window(selected.force_time_s, selected.curves['force_n'], onset, takeoff)
        for side, label, color in [('l', 'Left', LEFT_RED), ('r', 'Right', RIGHT_BLUE)]:
            key = f'force_{side}_n'
            if key in selected.curves:
                st, sf = window(selected.force_time_s, selected.curves[key], onset, takeoff)
                ax.plot((st-onset)*1000, sf, color=color, lw=1.5, label=label)
        ax.plot((time-onset)*1000, force, color='#737373', lw=2.2, label='Combined')
        t_dip, dip = window(selected.force_time_s, selected.curves['force_n'], onset,
                            selected.events['braking_start'])
        low_point = int(np.argmin(dip))
        annotate_force_point(ax, (t_dip[low_point]-onset)*1000, dip[low_point],
                             'Unweighting', (0, 31), METROPOLIA_GREY)
        main_time = float(time[np.argmax(force)])
        peaks = selected.waveform.get('braking_propulsion_peak_times_s', [])
        peak_forces = np.interp(peaks, selected.force_time_s, selected.curves['force_n'])
        # Keep the existing detector's plateau midpoint when it matches the maximum.
        if len(peaks) and np.isclose(max(peak_forces), max(force)):
            main_time = peaks[int(np.argmax(peak_forces))]
        landmarks = [(main_time, 'Peak vertical force', (0, 14))]
        other = next((stamp for stamp in peaks if not np.isclose(stamp, main_time)), None)
        if other is not None:
            label = 'First force peak' if other < main_time else 'Second force peak'
            landmarks.append((other, label, (0, -14)))
        for stamp, label, offset in landmarks:
            value = float(np.interp(stamp, selected.force_time_s, selected.curves['force_n']))
            annotate_force_point(ax, (stamp-onset)*1000, value, label, offset)
        low, high = ax.dataLim.intervaly
        ax.set_ylim(min(float(low), 0.), float(high)*1.33)
        ax.set_xlim(0, duration_ms*(1.12 if show_poses else 1))
        if show_poses:
            timeline.set_xlim(ax.get_xlim())
            draw_timeline_poses(timeline, selected, duration_ms)
            ax.vlines(duration_ms, 0, float(high)*.18, colors='#8a8a8a',
                      linestyles=':', linewidth=.8)
        ax.set_title(f'Best jump · {selected.trial_name} · {fmt_num(selected.metrics["jump_height_m"]*100)} cm',
                     loc='left', fontweight='bold', color=METROPOLIA_DARK)
        style_force_axis(ax, 'Time from movement onset (ms)', 'Vertical force (N)')
        ax.legend(frameon=False, loc='upper left', ncols=3, handlelength=1.7)
    return fig


def braking_propulsion_figure(results, reference=None):
    selected = best_trial(results)
    with plt.rc_context({'font.family': report_fonts(), 'font.size': 9}):
        fig, ax = plt.subplots(figsize=(7.4, 3.15), layout='constrained')
        if reference is not None and reference.force_band is not None:
            pct, lower, upper = reference.force_band
            ax.fill_between(pct, lower, upper, color='#dfdfdf', alpha=.75, linewidth=0,
                            label=f'{reference.label} ±1 SD', zorder=0)
        ax.axhline(1, color='#6b7176', lw=.8, linestyle=':')
        for r, color in zip(results, cycle(plt.cm.tab10.colors)):
            start, end = (r.events[key] for key in ('braking_start', 'takeoff'))
            t, bw = window(r.force_time_s, force_in_body_weights(r), start, end)
            ax.plot((t-start)/(end-start)*100, bw, label=r.trial_name, color=color,
                    lw=1.8 if r is selected else 1.15)
        start, bottom, end = (selected.events[key] for key in ('braking_start', 'com_bottom', 'takeoff'))
        boundary = (bottom-start)/(end-start)*100
        ax.axvspan(0, boundary, color='#d6f1ef', alpha=.73, lw=0, zorder=-1)
        ax.axvspan(boundary, 100, color='#fff0c3', alpha=.73, lw=0, zorder=-1)
        ax.axvline(boundary, color='#737373', lw=.8, linestyle='--')
        braking = fmt_num(selected.metrics['braking_impulse_ns'], 0)
        propulsion = fmt_num(selected.metrics['propulsive_impulse_ns'], 0)
        for center, label, value in [(boundary/2, 'Braking', braking),
                                     ((100+boundary)/2, 'Propulsion', propulsion)]:
            ax.text(center, .95, f'{label} · {value} N·s', transform=ax.get_xaxis_transform(),
                    ha='center', va='top', color=METROPOLIA_DARK)
        low, high = ax.dataLim.intervaly
        ax.set(xlim=(0, 100), ylim=(min(float(low), 0.), float(high)*1.28))
        ax.set_title(f'Braking and propulsion · net impulses for {selected.trial_name}',
                     loc='left', fontweight='bold', color=METROPOLIA_DARK)
        handles, labels = ax.get_legend_handles_labels()
        ax.legend(handles, labels, frameon=False, loc='upper center', bbox_to_anchor=(.5, -.17),
                  ncols=min(7, len(handles)), fontsize=8)
        style_force_axis(ax, 'Progress from start of braking to take-off (%)',
                         'Combined vertical force (× body weight)')
    return fig



def draw_card(canvas, x, y, width, height, accent=METROPOLIA_ORANGE, border='#ececec'):
    """Draw a rounded card with a colored top edge."""
    canvas.saveState()
    canvas.setStrokeColor(HexColor(border))
    canvas.setLineWidth(.65)
    canvas.setFillColor(HexColor(accent))
    canvas.roundRect(x, y, width, height, 11, fill=1, stroke=1)
    canvas.setFillColor(HexColor('#ffffff'))
    canvas.roundRect(x, y, width, height-3.4, 11, fill=1, stroke=0)
    canvas.roundRect(x, y, width, height, 11, fill=0, stroke=1)
    canvas.restoreState()


def report_notes(results):
    return [FLIGHT_NOTE] if any('flight_time_s' in r.metrics for r in results) else []


def draw_figure(canvas, fig, x, top, width, max_height):
    png = BytesIO()
    graph_height = min(width * fig.get_figheight() / fig.get_figwidth(), max_height)
    fig.savefig(png, format='png', dpi=200)
    plt.close(fig)
    png.seek(0)
    canvas.drawImage(ImageReader(png), x, top-graph_height, width=width, height=graph_height,
                     preserveAspectRatio=True, anchor='c')
    return top-graph_height


def write_performance_pdf(results, cfg, path, measurement_date=None, reference=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    report_fonts()
    canvas = Canvas(str(path), pagesize=A4)
    canvas.setTitle(TITLE)
    width, height = A4
    margin, available = 32, width-64
    blocks = [results[i:i+6] for i in range(0, len(results), 6)]
    subject = cfg.subject_name or 'Not specified'
    dark, orange, grey = (HexColor(c) for c in (METROPOLIA_DARK, METROPOLIA_ORANGE, METROPOLIA_GREY))
    body = ParagraphStyle('body', fontName='JumputilsSans', fontSize=9.4, leading=11.2, textColor=dark)
    label_style = ParagraphStyle('label', parent=body, fontName='JumputilsSans-Bold', alignment=TA_LEFT)
    number_style = ParagraphStyle('number', parent=body, alignment=TA_RIGHT)
    head_style = ParagraphStyle('head', parent=number_style, fontName='JumputilsSans-Bold')

    def page_header(page):
        canvas.setFillColor(orange)
        canvas.roundRect(margin, height-37, available, 5, 2.5, fill=1, stroke=0)
        canvas.setFillColor(grey)
        canvas.setFont('JumputilsSans', 8)
        canvas.drawRightString(width-margin, 27, f'{page} / {len(blocks)+1}')

    page_header(1)
    canvas.setFillColor(orange)
    canvas.setFont('JumputilsSans-Bold', 29)
    canvas.drawString(margin, height-75, 'Metropolia')
    canvas.setFillColor(dark)
    canvas.setFont('JumputilsSans-Bold', 12)
    canvas.drawString(margin+pdfmetrics.stringWidth('Metropolia', 'JumputilsSans-Bold', 29)+12,
                      height-75, 'Movement Laboratory')
    canvas.setFont('JumputilsSans-Bold', 21)
    canvas.drawString(margin, height-127, TITLE)
    canvas.setFont('JumputilsSans', 11)
    canvas.setFillColor(grey)
    canvas.drawString(margin, height-148, subject)
    meta = '<br/>'.join('<b>'+escape(label)+'</b> '+escape(value)
                        for label, value in athlete_metadata(results, cfg, measurement_date))
    card_y, card_w = height-287, (available-24)/3
    card_height = 113
    meta_x, meta_y = width-margin-card_w, height-162
    draw_card(canvas, meta_x, meta_y, card_w, card_height, METADATA_ACCENT, '#cdd0d3')
    paragraph = Paragraph(meta, ParagraphStyle('meta', parent=body, fontSize=8.5, leading=13))
    _, meta_height = paragraph.wrap(card_w-24, card_height-24)
    paragraph.drawOn(canvas, meta_x+12, meta_y+(card_height-meta_height)/2)

    for i, (label, values, reference_text) in enumerate(card_values(results, reference)):
        x = margin+i*(card_w+12)
        draw_card(canvas, x, card_y, card_w, card_height)
        canvas.setFillColor(grey)
        canvas.setFont('JumputilsSans-Bold', 10)
        canvas.drawString(x+12, card_y+89, label)
        canvas.setFillColor(dark)
        canvas.setFont('JumputilsSans-Bold', 16)
        canvas.drawString(x+12, card_y+64, values[0])
        if len(values) > 1:
            canvas.setFont('JumputilsSans-Bold', 12)
            canvas.drawString(x+12, card_y+46, values[1])
        canvas.setFillColor(grey)
        canvas.setFont('JumputilsSans', 8)
        canvas.drawString(x+12, card_y+29, reference.label if reference_text else 'Mean ± SD')
        if reference_text:
            canvas.drawString(x+12, card_y+15, reference_text)

    selected = best_trial(results)
    graph_bottom = draw_figure(canvas, performance_force_figure(results), margin, card_y-19, available, 280)
    details_top = graph_bottom-12
    overview = Table([BEST_JUMP_COLUMNS, *best_jump_rows(selected)],
                     colWidths=[available*.46, *([available*.18]*3)])
    overview.setStyle(TableStyle([
        ('FONTNAME', (0, 0), (-1, -1), 'JumputilsSans'),
        ('FONTNAME', (0, 0), (-1, 0), 'JumputilsSans-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 8.6),
        ('TEXTCOLOR', (0, 0), (-1, -1), dark),
        ('TEXTCOLOR', (1, 0), (1, 0), HexColor(LEFT_RED)),
        ('TEXTCOLOR', (2, 0), (2, 0), HexColor(RIGHT_BLUE)),
        ('ALIGN', (1, 0), (-1, -1), 'RIGHT'),
        ('LINEBELOW', (0, 0), (-1, -1), .4, HexColor('#ececec')),
        ('TOPPADDING', (0, 0), (-1, -1), 2.4), ('BOTTOMPADDING', (0, 0), (-1, -1), 2.4),
    ]))
    _, overview_height = overview.wrap(available, height)
    overview.drawOn(canvas, margin, details_top-overview_height)
    table_bottom = details_top-overview_height
    y = table_bottom-13
    overview_style = ParagraphStyle('overview_note', parent=body, fontSize=8.5, leading=10.4,
                                    textColor=grey)
    for label, note in OVERVIEW_NOTES:
        definition = Paragraph(f'<b>{escape(label)}</b> · {escape(note)}', overview_style)
        _, note_height = definition.wrap(available, height)
        y -= note_height
        definition.drawOn(canvas, margin, y)
        y -= 3
    canvas.showPage()

    for page, block in enumerate(blocks, 2):
        page_header(page)
        canvas.setFillColor(dark)
        canvas.setFont('JumputilsSans-Bold', 19)
        canvas.drawString(margin, height-72, 'CMJ results')
        canvas.setFont('JumputilsSans', 10)
        canvas.drawRightString(width-margin, height-72, subject)
        columns = [164, 73]
        headings = [Paragraph('Variable', label_style), Paragraph('Mean ± SD', head_style)]
        if reference is not None:
            columns.append(72)
            headings.append(Paragraph(escape(reference.label), head_style))
        headings += [Paragraph((f'<font color="{METROPOLIA_ORANGE}" size="7">Best Jump</font><br/>'
                                if r is selected else '')+escape(r.trial_name), head_style) for r in block]
        data = [headings]
        data += [[Paragraph(row[0], label_style)]+[Paragraph(cell, number_style) for cell in row[1:]]
                 for row in summary_rows(results, block, reference)]
        summary = Table(data, colWidths=columns+[(available-sum(columns))/len(block)]*len(block))
        summary.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('VALIGN', (0, 0), (-1, 0), 'BOTTOM'),
            ('LINEBELOW', (0, 0), (-1, -1), .4, HexColor('#ececec')),
            ('TOPPADDING', (0, 0), (-1, -1), 3.2), ('BOTTOMPADDING', (0, 0), (-1, -1), 3.2),
            ('LEFTPADDING', (0, 0), (-1, -1), 5), ('RIGHTPADDING', (0, 0), (-1, -1), 5),
        ]))
        _, table_h = summary.wrap(available, height)
        table_bottom = height-90-table_h
        summary.drawOn(canvas, margin, table_bottom)
        graph_top = table_bottom-20
        notes_y = draw_figure(canvas, braking_propulsion_figure(block, reference), margin, graph_top,
                              available, graph_top-135)-17
        note_style = ParagraphStyle('note', parent=body, fontSize=8.8, leading=11, textColor=grey)
        for note in report_notes(results):
            paragraph = Paragraph(escape(note), note_style)
            _, note_h = paragraph.wrap(available, height)
            notes_y -= note_h
            paragraph.drawOn(canvas, margin, notes_y)
            notes_y -= 6
        canvas.showPage()
    canvas.save()


def render_performance_html(results, cfg, pdf_path, extended_path=None, measurement_date=None, reference=None):
    from urllib.parse import quote
    selected = best_trial(results)
    reference_header = f'<th>{escape(reference.label)}</th>' if reference is not None else ''
    header = '<tr><th>Variable</th><th>Mean ± SD</th>'+reference_header+''.join(
        '<th>'+('<span class="best-jump">Best Jump</span><br/>' if r is selected else '')
        +escape(r.trial_name)+'</th>' for r in results)+'</tr>'
    rows = ''.join('<tr><th>'+row[0]+'</th>'+''.join('<td>'+cell+'</td>' for cell in row[1:])+'</tr>'
                   for row in summary_rows(results, reference=reference))
    cards = ''.join('<section class="metric-card"><div class="metric-label">'+escape(label)+'</div>'
                    +''.join(f'<div class="metric-value">{escape(value)}</div>' for value in values)
                    +f'<div class="metric-label">{escape(reference.label) if ref_text else "Mean ± SD"}</div>'
                    + (f'<div class="metric-label">{escape(ref_text)}</div>' if ref_text else '')
                    +'</section>' for label, values, ref_text in card_values(results, reference))
    overview = figure_card_html('Best jump vertical force and side-view illustrations aligned to the jump timeline',
                                fig_to_base64(performance_force_figure(results)))
    small_header = ''.join(f'<th>{escape(label)}</th>' for label in BEST_JUMP_COLUMNS)
    small_rows = ''.join('<tr><th>'+escape(row[0])+'</th>'
                         +''.join(f'<td>{escape(value)}</td>' for value in row[1:])+'</tr>'
                         for row in best_jump_rows(selected))
    definitions = ''.join(f'<p><b>{escape(label)}</b> · {escape(note)}</p>' for label, note in OVERVIEW_NOTES)
    phases = figure_card_html('Braking and propulsion force relative to body weight',
                              fig_to_base64(braking_propulsion_figure(results, reference)))
    extended = f'<a href="{quote(extended_path.name)}">Extended movement analysis</a>' if extended_path else ''
    meta = '<br/>'.join('<b>'+escape(label)+'</b> '+escape(value)
                        for label, value in athlete_metadata(results, cfg, measurement_date))
    notes = ''.join(f'<p>{escape(note)}</p>' for note in report_notes(results))
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{TITLE}</title>
    <meta name="viewport" content="width=device-width,initial-scale=1"><style>
    body{{font-family:Arial,Helvetica,sans-serif;color:{METROPOLIA_DARK};margin:0}}main{{max-width:980px;padding:28px;margin:auto}}
    .bar{{height:10px;border-radius:9px;background:{METROPOLIA_ORANGE}}}.header{{display:flex;justify-content:space-between;gap:24px;margin:24px 0}}
    .wordmark{{margin:0;font-size:2rem;font-weight:700;letter-spacing:-.02em}}.wordmark span{{color:{METROPOLIA_ORANGE}}}
    .meta{{box-sizing:border-box;font-size:.88rem;line-height:1.65;min-width:195px;
    width:calc((100% - 24px)/3);padding:16px;border:1px solid #cdd0d3;border-top:4px solid {METADATA_ACCENT};
    border-radius:16px;align-self:flex-start}}
    .cards{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}}
    .metric-card{{border:1px solid #eee;border-top:4px solid {METROPOLIA_ORANGE};border-radius:16px;padding:16px}}
    .metric-value{{font-weight:bold;font-size:1.45rem;margin:10px 0}}.metric-value+.metric-value{{font-size:1.12rem}}
    .metric-label{{color:#53565a;font-size:.88rem}}.details{{margin-top:32px}}
    .best-jump-table th:nth-child(2){{color:{LEFT_RED}}}.best-jump-table th:nth-child(3){{color:{RIGHT_BLUE}}}
    .table-scroll{{overflow:auto}}table{{border-collapse:collapse;width:100%;font-size:.94rem}}
    th,td{{padding:9px;border-bottom:1px solid #eee;text-align:right}}th:first-child{{text-align:left}}img{{width:100%;height:auto}}
    a{{color:#b83a00}}h1{{font-size:1.55rem}}.best-jump{{color:{METROPOLIA_ORANGE};font-size:.78rem}}
    @media(max-width:700px){{.header{{display:block}}.meta{{text-align:left}}.cards{{grid-template-columns:1fr}}}}
    @media print{{.details{{break-before:page}}}}
    </style></head><body><main><div class="bar"></div><div class="header"><div><p class="wordmark"><span>Metropolia</span> Movement Laboratory</p>
    <h1>{TITLE}</h1><p>{escape(cfg.subject_name or 'Not specified')}</p></div><div class="meta">{meta}</div></div>
    <p><a href="{quote(pdf_path.name)}">Open PDF</a> {extended}</p><div class="cards">{cards}</div>
    {overview}<div class="table-scroll"><table class="best-jump-table">
    <thead><tr>{small_header}</tr></thead><tbody>{small_rows}</tbody></table></div>
    {definitions}<section class="details"><h2>CMJ results</h2>
    <div class="table-scroll"><table><thead>{header}</thead><tbody>{rows}</tbody></table></div>
    {phases}{notes}</section></main></body></html>'''
