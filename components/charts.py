"""Dual-theme Plotly clinical telemetry charts & non-overlapping radial HUD gauges."""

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
        "plot_bgcolor": "rgba(10, 22, 40, 0.55)" if is_dark else "#FFFFFF",
        "font": {"color": "#E2E8F0" if is_dark else "#0F172A", "family": "Inter, sans-serif", "size": 12},
        "title_color": "#F8FAFC" if is_dark else "#0F172A",
        "tick_color": "#CBD5E1" if is_dark else "#334155",
        "grid_color": "rgba(148,163,184,0.12)" if is_dark else "rgba(15,23,42,0.08)",
    }


def build_scr_egfr_trend_chart(patient: PatientRecord) -> go.Figure | None:
    if not patient.scr_series:
        return None
    pts = sorted(patient.scr_series, key=lambda x: to_ist_aware(x.timestamp))
    ts = [p.timestamp.strftime("%m-%d %H:%M") for p in pts]
    scr_vals = [p.value_mg_dl for p in pts]
    egfr_vals = [compute_ckd_epi_2021_egfr(p.value_mg_dl, patient.age_years, patient.sex)[0] for p in pts]

    st_cfg = _hud_layout()
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Scatter(
            x=ts,
            y=scr_vals,
            mode="lines+markers",
            name="SCr (mg/dL)",
            line={"color": "#06B6D4", "width": 3, "shape": "spline"},
            marker={"size": 7, "color": "#22D3EE", "line": {"color": "#0F172A", "width": 1.2}},
            fill="tozeroy",
            fillcolor="rgba(6, 182, 212, 0.12)",
        ),
        secondary_y=False,
    )

    if any(v is not None for v in egfr_vals):
        fig.add_trace(
            go.Scatter(
                x=ts,
                y=egfr_vals,
                mode="lines+markers",
                name="2021 eGFR",
                line={"color": "#8B5CF6", "width": 2.2, "dash": "dot", "shape": "spline"},
                marker={"size": 6, "symbol": "diamond"},
            ),
            secondary_y=True,
        )

    if patient.baseline_scr_mg_dl is not None:
        fig.add_hline(
            y=patient.baseline_scr_mg_dl,
            line_dash="dash",
            line_color="#10B981",
            annotation_text=f"Base {patient.baseline_scr_mg_dl}",
            secondary_y=False,
        )

    fig.update_layout(
        template=st_cfg["template"],
        paper_bgcolor=st_cfg["paper_bgcolor"],
        plot_bgcolor=st_cfg["plot_bgcolor"],
        font=st_cfg["font"],
        height=310,
        margin={"l": 44, "r": 44, "t": 44, "b": 30},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.03, "x": 0, "font": {"color": st_cfg["tick_color"]}},
        title={"text": "SCr & 2021 eGFR Telemetry", "font": {"size": 14, "color": st_cfg["title_color"]}},
        hovermode="x unified",
    )
    fig.update_xaxes(gridcolor=st_cfg["grid_color"], tickfont={"color": st_cfg["tick_color"]})
    fig.update_yaxes(title_text="SCr (mg/dL)", secondary_y=False, rangemode="tozero", gridcolor=st_cfg["grid_color"], tickfont={"color": st_cfg["tick_color"]}, title_font={"color": st_cfg["tick_color"]})
    fig.update_yaxes(title_text="eGFR", secondary_y=True, rangemode="tozero", showgrid=False, tickfont={"color": st_cfg["tick_color"]}, title_font={"color": st_cfg["tick_color"]})
    return fig


def build_uo_kdigo_chart(patient: PatientRecord) -> go.Figure | None:
    if not patient.uo_series:
        return None
    st_cfg = _hud_layout()
    pts = sorted(patient.uo_series, key=lambda x: to_ist_aware(x.timestamp))
    ts = [u.timestamp.strftime("%m-%d %H:%M") for u in pts]

    fig = go.Figure()
    if patient.admission_weight_kg and patient.admission_weight_kg > 0:
        w = patient.admission_weight_kg
        rates = [round((u.volume_ml / u.duration_hours) / w, 3) for u in pts]
        colors = ["#EF4444" if r < 0.3 else ("#F59E0B" if r < 0.5 else "#06B6D4") for r in rates]
        fig.add_trace(go.Bar(x=ts, y=rates, name="UO (mL/kg/h)", marker_color=colors, marker_line_width=0))
        fig.add_hline(y=0.5, line_dash="dash", line_color="#F59E0B", annotation_text="0.5 mL/kg/h")
        fig.add_hline(y=0.3, line_dash="dot", line_color="#EF4444", annotation_text="0.3 mL/kg/h")
        fig.update_yaxes(title_text="mL/kg/h", rangemode="tozero", gridcolor=st_cfg["grid_color"], tickfont={"color": st_cfg["tick_color"]}, title_font={"color": st_cfg["tick_color"]})
    else:
        vols = [round(u.volume_ml / u.duration_hours, 1) for u in pts]
        fig.add_trace(go.Bar(x=ts, y=vols, name="UO (mL/h)", marker_color="#64748B"))
        fig.update_yaxes(title_text="mL/h", rangemode="tozero", gridcolor=st_cfg["grid_color"], tickfont={"color": st_cfg["tick_color"]}, title_font={"color": st_cfg["tick_color"]})

    fig.update_layout(
        template=st_cfg["template"],
        paper_bgcolor=st_cfg["paper_bgcolor"],
        plot_bgcolor=st_cfg["plot_bgcolor"],
        font=st_cfg["font"],
        height=310,
        margin={"l": 44, "r": 18, "t": 44, "b": 30},
        title={"text": "Hourly Urine Output", "font": {"size": 14, "color": st_cfg["title_color"]}},
    )
    fig.update_xaxes(gridcolor=st_cfg["grid_color"], tickfont={"color": st_cfg["tick_color"]})
    return fig


def build_fluid_balance_chart(patient: PatientRecord) -> go.Figure | None:
    if not patient.fluid_entries:
        return None
    st_cfg = _hud_layout()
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
    fig.add_trace(go.Bar(x=ts, y=intakes, name="Intake", marker_color="#0EA5E9"))
    fig.add_trace(go.Bar(x=ts, y=outputs, name="Output+UF", marker_color="#10B981"))
    fig.add_trace(
        go.Scatter(
            x=ts,
            y=cum_net,
            mode="lines+markers",
            name="Cum Net",
            line={"color": "#EF4444", "width": 2.5, "shape": "spline"},
        )
    )
    fig.update_layout(
        template=st_cfg["template"],
        paper_bgcolor=st_cfg["paper_bgcolor"],
        plot_bgcolor=st_cfg["plot_bgcolor"],
        font=st_cfg["font"],
        barmode="group",
        height=280,
        margin={"l": 44, "r": 18, "t": 42, "b": 28},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.03, "x": 0, "font": {"color": st_cfg["tick_color"]}},
        title={"text": "Fluid Balance & Cumulative Net (mL)", "font": {"size": 14, "color": st_cfg["title_color"]}},
    )
    fig.update_xaxes(tickfont={"color": st_cfg["tick_color"]})
    fig.update_yaxes(title_text="mL", gridcolor=st_cfg["grid_color"], tickfont={"color": st_cfg["tick_color"]}, title_font={"color": st_cfg["tick_color"]})
    return fig


def build_unit_stage_distribution_chart(patients: list[PatientRecord]) -> go.Figure:
    st_cfg = _hud_layout()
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
    colors = ["#EF4444", "#F59E0B", "#0EA5E9", "#10B981", "#64748B"]
    vals = [counts[k] for k in ordered]

    fig = go.Figure(
        go.Bar(
            x=vals,
            y=ordered,
            orientation="h",
            marker_color=colors,
            text=vals,
            textposition="auto",
            textfont={"color": "#FFFFFF", "weight": "bold"},
        )
    )
    fig.update_layout(
        template=st_cfg["template"],
        paper_bgcolor=st_cfg["paper_bgcolor"],
        plot_bgcolor=st_cfg["plot_bgcolor"],
        font=st_cfg["font"],
        height=235,
        margin={"l": 14, "r": 18, "t": 36, "b": 20},
        title={"text": "Acuity Mix", "font": {"size": 14, "color": st_cfg["title_color"]}},
        yaxis={"autorange": "reversed", "gridcolor": "rgba(0,0,0,0)", "tickfont": {"color": st_cfg["tick_color"]}},
    )
    fig.update_xaxes(dtick=1, rangemode="tozero", gridcolor=st_cfg["grid_color"], tickfont={"color": st_cfg["tick_color"]})
    return fig


def build_radial_gauge_chart(
    value: float,
    title: str,
    max_val: float,
    suffix: str = "%",
    bar_color: str = "#0891B2",
    green_band: tuple[float, float] | None = None,
    height: int = 200,
) -> go.Figure:
    """Clean non-overlapping radial gauge putting units inside title so arc digits stay centered."""
    is_dark = get_ui_theme() == "Dark"
    steps = [{"range": [0, max_val], "color": "rgba(30, 41, 59, 0.72)" if is_dark else "#E2E8F0"}]
    if green_band is not None:
        steps.append({"range": [green_band[0], min(green_band[1], max_val)], "color": "rgba(16, 185, 129, 0.25)"})

    display_title = f"{title} ({suffix.strip()})" if suffix.strip() and suffix.strip() != "%" else title
    num_suffix = "%" if suffix.strip() == "%" else ""

    fig = go.Figure(
        go.Indicator(
            mode="gauge+number",
            value=value,
            number={"suffix": num_suffix, "font": {"size": 21, "color": "#F8FAFC" if is_dark else "#0F172A", "family": "Space Grotesk, sans-serif"}},
            title={"text": display_title, "font": {"size": 12, "color": "#94A3B8" if is_dark else "#475569"}},
            gauge={
                "axis": {"range": [0, max_val], "nticks": 5, "tickcolor": "#64748B", "tickfont": {"size": 10, "color": "#94A3B8" if is_dark else "#475569"}},
                "bar": {"color": bar_color, "thickness": 0.62},
                "bgcolor": "rgba(10, 22, 40, 0.6)" if is_dark else "#F8FAFC",
                "borderwidth": 1,
                "bordercolor": "rgba(56, 189, 248, 0.2)" if is_dark else "#CBD5E1",
                "steps": steps,
            },
        )
    )
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        height=height,
        margin={"l": 28, "r": 28, "t": 38, "b": 14},
    )
    return fig
