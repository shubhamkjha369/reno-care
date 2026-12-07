"""Restrained Swiss publication-grade Plotly clinical charts & instrument gauges."""

from __future__ import annotations

from collections import defaultdict

import plotly.graph_objects as go
from plotly.subplots import make_subplots

from components.ui_helpers import get_ui_theme
from models.schemas import PatientRecord
from services.clinical_service import compute_ckd_epi_2021_egfr, evaluate_kdigo_aki
from utils.formatting import to_ist_aware


def _hud_layout() -> dict:
    is_dark = get_ui_theme() == "Dark"
    return {
        "template": "plotly_dark" if is_dark else "plotly_white",
        "paper_bgcolor": "rgba(0,0,0,0)",
        "plot_bgcolor": "#151B23" if is_dark else "#FFFFFF",
        "font": {"color": "#F3F4F6" if is_dark else "#111827", "family": "Inter, sans-serif", "size": 12},
        "title_color": "#F9FAFB" if is_dark else "#111827",
        "tick_color": "#D1D5DB" if is_dark else "#374151",
        "grid_color": "rgba(156,163,175,0.14)" if is_dark else "rgba(17,24,39,0.08)",
        "scr_color": "#60A5FA" if is_dark else "#1B4965",
        "egfr_color": "#34D399" if is_dark else "#0F766E",
        "base_color": "#4ADE80" if is_dark else "#166534",
        "marker_border": "#0D1117" if is_dark else "#FFFFFF",
    }


def build_scr_egfr_trend_chart(patient: PatientRecord) -> go.Figure | None:
    if not patient.scr_series:
        return None
    pts = sorted(patient.scr_series, key=lambda x: to_ist_aware(x.timestamp))
    ts = [p.timestamp.strftime("%d %b %H:%M") for p in pts]
    scr_vals = [p.value_mg_dl for p in pts]
    egfr_vals = [compute_ckd_epi_2021_egfr(p.value_mg_dl, patient.age_years, patient.sex)[0] for p in pts]

    st_cfg = _hud_layout()
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    # Exact linear interpolation avoids spline overshoot artifacts on discrete clinical lab reads
    fig.add_trace(
        go.Scatter(
            x=ts,
            y=scr_vals,
            mode="lines+markers",
            name="SCr (mg/dL)",
            line={"color": st_cfg["scr_color"], "width": 2.4, "shape": "linear"},
            marker={"size": 7, "color": st_cfg["scr_color"], "line": {"color": st_cfg["marker_border"], "width": 1.2}},
        ),
        secondary_y=False,
    )

    if any(v is not None for v in egfr_vals):
        fig.add_trace(
            go.Scatter(
                x=ts,
                y=egfr_vals,
                mode="lines+markers",
                name="2021 eGFR (mL/min)",
                line={"color": st_cfg["egfr_color"], "width": 2.0, "dash": "dot", "shape": "linear"},
                marker={"size": 6, "symbol": "diamond", "color": st_cfg["egfr_color"]},
            ),
            secondary_y=True,
        )

    if patient.baseline_scr_mg_dl is not None:
        fig.add_hline(
            y=patient.baseline_scr_mg_dl,
            line_dash="dash",
            line_color=st_cfg["base_color"],
            line_width=1.4,
            annotation_text=f"Baseline {patient.baseline_scr_mg_dl:.2f}",
            annotation_position="top right",
            secondary_y=False,
        )

    fig.update_layout(
        template=st_cfg["template"],
        paper_bgcolor=st_cfg["paper_bgcolor"],
        plot_bgcolor=st_cfg["plot_bgcolor"],
        font=st_cfg["font"],
        height=345,
        margin={"l": 50, "r": 50, "t": 44, "b": 68},
        legend={
            "orientation": "h",
            "yanchor": "top",
            "y": -0.22,
            "xanchor": "left",
            "x": 0,
            "font": {"size": 11, "color": st_cfg["tick_color"]},
        },
        title={
            "text": "Serum Creatinine & 2021 eGFR Trajectory",
            "x": 0.01,
            "y": 0.96,
            "yanchor": "top",
            "font": {"size": 13.5, "color": st_cfg["title_color"]},
        },
        hovermode="x unified",
    )
    fig.update_xaxes(showgrid=False, tickfont={"size": 10.5, "color": st_cfg["tick_color"]})
    fig.update_yaxes(
        title_text="SCr (mg/dL)",
        secondary_y=False,
        rangemode="tozero",
        gridcolor=st_cfg["grid_color"],
        tickfont={"color": st_cfg["tick_color"]},
        title_font={"size": 11.5, "color": st_cfg["tick_color"]},
    )
    fig.update_yaxes(
        title_text="eGFR (mL/min)",
        secondary_y=True,
        rangemode="tozero",
        showgrid=False,
        tickfont={"color": st_cfg["tick_color"]},
        title_font={"size": 11.5, "color": st_cfg["tick_color"]},
    )
    return fig


def build_uo_kdigo_chart(patient: PatientRecord) -> go.Figure | None:
    if not patient.uo_series:
        return None
    st_cfg = _hud_layout()
    is_dark = get_ui_theme() == "Dark"
    pts = sorted(patient.uo_series, key=lambda x: to_ist_aware(x.timestamp))
    ts = [u.timestamp.strftime("%m-%d %H:%M") for u in pts]

    crit_col = "#F87171" if is_dark else "#B91C1C"
    warn_col = "#FBBF24" if is_dark else "#D97706"
    ok_col = "#60A5FA" if is_dark else "#33658A"

    fig = go.Figure()
    if patient.admission_weight_kg and patient.admission_weight_kg > 0:
        w = patient.admission_weight_kg
        rates = [round((u.volume_ml / u.duration_hours) / w, 3) for u in pts]
        colors = [crit_col if r < 0.3 else (warn_col if r < 0.5 else ok_col) for r in rates]
        fig.add_trace(go.Bar(x=ts, y=rates, name="Urine Output (mL/kg/h)", marker_color=colors, marker_line_width=0))
        fig.add_hline(y=0.5, line_dash="dash", line_color=warn_col, line_width=1.2, annotation_text="0.5 KDIGO S1/S2")
        fig.add_hline(y=0.3, line_dash="dot", line_color=crit_col, line_width=1.2, annotation_text="0.3 KDIGO S3")
        fig.update_yaxes(title_text="mL/kg/h", rangemode="tozero", gridcolor=st_cfg["grid_color"], tickfont={"color": st_cfg["tick_color"]}, title_font={"size": 11.5, "color": st_cfg["tick_color"]})
    else:
        vols = [round(u.volume_ml / u.duration_hours, 1) for u in pts]
        fig.add_trace(go.Bar(x=ts, y=vols, name="Urine Output (mL/h)", marker_color="#64748B"))
        fig.update_yaxes(title_text="mL/h", rangemode="tozero", gridcolor=st_cfg["grid_color"], tickfont={"color": st_cfg["tick_color"]}, title_font={"size": 11.5, "color": st_cfg["tick_color"]})

    fig.update_layout(
        template=st_cfg["template"],
        paper_bgcolor=st_cfg["paper_bgcolor"],
        plot_bgcolor=st_cfg["plot_bgcolor"],
        font=st_cfg["font"],
        height=345,
        margin={"l": 50, "r": 22, "t": 44, "b": 42},
        title={
            "text": "Hourly Urine Output Rate",
            "x": 0.01,
            "y": 0.96,
            "yanchor": "top",
            "font": {"size": 13.5, "color": st_cfg["title_color"]},
        },
        showlegend=False,
    )
    fig.update_xaxes(showgrid=False, tickfont={"size": 10.5, "color": st_cfg["tick_color"]})
    return fig


def build_fluid_balance_chart(patient: PatientRecord) -> go.Figure | None:
    if not patient.fluid_entries:
        return None
    st_cfg = _hud_layout()
    is_dark = get_ui_theme() == "Dark"
    entries = sorted(patient.fluid_entries, key=lambda x: to_ist_aware(x.timestamp))
    ts = [e.timestamp.strftime("%m-%d %H:%M") for e in entries]
    intakes = [round(e.intake_iv_ml + e.intake_oral_feed_ml + e.intake_blood_ml, 1) for e in entries]
    outputs = [round(e.output_urine_ml + e.output_uf_ml + e.output_drain_ml, 1) for e in entries]
    cum_net: list[float] = []
    running = 0.0
    for inc, out in zip(intakes, outputs):
        running += inc - out
        cum_net.append(round(running, 1))

    fig = go.Figure()
    fig.add_trace(go.Bar(x=ts, y=intakes, name="Intake (mL)", marker_color="#60A5FA" if is_dark else "#33658A"))
    fig.add_trace(go.Bar(x=ts, y=outputs, name="Output + UF (mL)", marker_color="#34D399" if is_dark else "#2F855A"))
    fig.add_trace(
        go.Scatter(
            x=ts,
            y=cum_net,
            mode="lines+markers",
            name="Cumulative Net (mL)",
            line={"color": "#F87171" if is_dark else "#B91C1C", "width": 2.2, "shape": "linear"},
            marker={"size": 6},
        )
    )
    fig.update_layout(
        template=st_cfg["template"],
        paper_bgcolor=st_cfg["paper_bgcolor"],
        plot_bgcolor=st_cfg["plot_bgcolor"],
        font=st_cfg["font"],
        barmode="group",
        height=330,
        margin={"l": 50, "r": 20, "t": 44, "b": 66},
        legend={
            "orientation": "h",
            "yanchor": "top",
            "y": -0.22,
            "xanchor": "left",
            "x": 0,
            "font": {"size": 11, "color": st_cfg["tick_color"]},
        },
        title={
            "text": "Cumulative Fluid Balance (mL)",
            "x": 0.01,
            "y": 0.96,
            "yanchor": "top",
            "font": {"size": 13.5, "color": st_cfg["title_color"]},
        },
        hovermode="x unified",
    )
    fig.update_xaxes(showgrid=False, tickfont={"size": 10.5, "color": st_cfg["tick_color"]})
    fig.update_yaxes(title_text="Volume (mL)", gridcolor=st_cfg["grid_color"], tickfont={"color": st_cfg["tick_color"]}, title_font={"size": 11.5, "color": st_cfg["tick_color"]})
    return fig


def build_unit_stage_distribution_chart(patients: list[PatientRecord]) -> go.Figure:
    st_cfg = _hud_layout()
    is_dark = get_ui_theme() == "Dark"
    counts: dict[str, int] = defaultdict(int)
    for p in patients:
        ev = evaluate_kdigo_aki(p)
        if ev.overall_stage is None:
            counts["Incomplete"] += 1
        elif ev.overall_stage == 0:
            counts["Stable"] += 1
        else:
            counts[f"Stage {ev.overall_stage}"] += 1

    ordered = ["Stage 3", "Stage 2", "Stage 1", "Stable", "Incomplete"]
    colors = (
        ["#DC2626", "#D97706", "#3B82F6", "#16A34A", "#64748B"]
        if is_dark
        else ["#B91C1C", "#B45309", "#1E40AF", "#166534", "#6B7280"]
    )
    vals = [counts[k] for k in ordered]

    fig = go.Figure(
        go.Bar(
            x=vals,
            y=ordered,
            orientation="h",
            marker_color=colors,
            text=vals,
            textposition="outside",
            textfont={"color": st_cfg["tick_color"], "size": 11, "weight": "bold"},
        )
    )
    fig.update_layout(
        template=st_cfg["template"],
        paper_bgcolor=st_cfg["paper_bgcolor"],
        plot_bgcolor=st_cfg["plot_bgcolor"],
        font=st_cfg["font"],
        height=230,
        margin={"l": 16, "r": 26, "t": 36, "b": 22},
        title={"text": "Cohort KDIGO Acuity Distribution", "font": {"size": 13.5, "color": st_cfg["title_color"]}},
        yaxis={"autorange": "reversed", "gridcolor": "rgba(0,0,0,0)", "tickfont": {"color": st_cfg["tick_color"]}},
    )
    fig.update_xaxes(dtick=1, rangemode="tozero", gridcolor=st_cfg["grid_color"], tickfont={"color": st_cfg["tick_color"]})
    return fig


def build_radial_gauge_chart(
    value: float,
    title: str,
    max_val: float,
    suffix: str = "%",
    bar_color: str = "#1B4965",
    green_band: tuple[float, float] | None = None,
    height: int = 195,
) -> go.Figure:
    """Restrained clinical dial gauge with clean tabular numerals and hairline borders."""
    is_dark = get_ui_theme() == "Dark"
    steps = [{"range": [0, max_val], "color": "#1E2631" if is_dark else "#EAECEF"}]
    if green_band is not None:
        steps.append({"range": [green_band[0], min(green_band[1], max_val)], "color": "rgba(22, 163, 74, 0.24)" if is_dark else "rgba(22, 101, 52, 0.16)"})

    display_title = f"{title} ({suffix.strip()})" if suffix.strip() and suffix.strip() != "%" else title
    num_suffix = "%" if suffix.strip() == "%" else ""

    fig = go.Figure(
        go.Indicator(
            mode="gauge+number",
            value=value,
            number={"suffix": num_suffix, "font": {"size": 20, "color": "#F9FAFB" if is_dark else "#111827", "family": "Inter, sans-serif"}},
            title={"text": display_title, "font": {"size": 11.5, "color": "#9CA3AF" if is_dark else "#4B5563"}},
            gauge={
                "axis": {"range": [0, max_val], "nticks": 5, "tickcolor": "#6B7280", "tickfont": {"size": 10, "color": "#9CA3AF" if is_dark else "#4B5563"}},
                "bar": {"color": bar_color, "thickness": 0.6},
                "bgcolor": "#151B23" if is_dark else "#FFFFFF",
                "borderwidth": 1,
                "bordercolor": "#2A3441" if is_dark else "#D9E0E8",
                "steps": steps,
            },
        )
    )
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        height=height,
        margin={"l": 26, "r": 26, "t": 36, "b": 12},
    )
    return fig
