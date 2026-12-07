"""Clinical glassmorphism (Dark & Light), RBAC portal, SVG waveforms, and responsive HTML tables."""

from __future__ import annotations

import html
from typing import Any
import streamlit as st

from models.schemas import PatientRecord
from services.auth_service import (
    ClinicalUserAccount,
    PageKey,
    authenticate_user,
    can_access_patient,
    filter_patients_for_user,
    get_account_by_username,
    has_page_access,
    list_demo_accounts,
)
from services.clinical_service import load_renal_drug_reference
from services.patient_service import init_storage, list_patients, log_audit_event


def get_ui_theme() -> str:
    mode = st.session_state.get("ui_theme", "Light")
    return mode if mode in ("Dark", "Light") else "Light"


def live_waveform_svg(color: str = "#06B6D4", width: int = 120, height: int = 24) -> str:
    return (
        f'<svg width="{width}" height="{height}" viewBox="0 0 120 24" fill="none" '
        f'xmlns="http://www.w3.org/2000/svg" style="vertical-align:middle;">'
        f'<path d="M0 13 H22 L28 13 L33 6 L39 20 L45 3 L51 18 L56 13 H78 L83 9 L88 15 L93 13 H120" '
        f'stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" stroke-opacity="0.28"/>'
        f'<path class="rc-wave-trace" d="M0 13 H22 L28 13 L33 6 L39 20 L45 3 L51 18 L56 13 H78 L83 9 L88 15 L93 13 H120" '
        f'stroke="{color}" stroke-width="2.0" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="42 120"/>'
        f'</svg>'
    )


def inject_clinical_theme() -> None:
    """Inject cohesive Dark & Light CSS tokens styling cards, buttons, segmented controls, and tables."""
    is_dark = get_ui_theme() == "Dark"

    if is_dark:
        bg_app = "#060D1A"
        bg_glow = (
            "radial-gradient(circle at 12% 0%, rgba(6, 182, 212, 0.11), transparent 38%),"
            "radial-gradient(circle at 88% 8%, rgba(59, 130, 246, 0.08), transparent 34%),"
            "linear-gradient(rgba(56, 189, 248, 0.025) 1px, transparent 1px),"
            "linear-gradient(90deg, rgba(56, 189, 248, 0.025) 1px, transparent 1px)"
        )
        sidebar_bg = "linear-gradient(180deg, rgba(10, 20, 38, 0.98) 0%, rgba(6, 13, 26, 0.99) 100%)"
        card_bg = "linear-gradient(155deg, rgba(15, 29, 52, 0.88), rgba(9, 18, 34, 0.95))"
        surface_solid = "#0C182B"
        surface_hover = "#13233F"
        micro_bg = "rgba(6, 13, 26, 0.72)"
        input_bg = "#0C182B"
        border_col = "rgba(56, 189, 248, 0.24)"
        text_primary = "#F8FAFC"
        text_muted = "#94A3B8"
        title_grad = "linear-gradient(90deg, #F8FAFC 0%, #7DD3FC 100%)"
        chip_bg = "rgba(15, 32, 58, 0.92)"
        chip_fg = "#CBD5E1"
        tab_bg = "rgba(10, 20, 38, 0.8)"
        tab_active_bg = "rgba(6, 182, 212, 0.22)"
        tab_active_fg = "#67E8F9"
        btn_sec_bg = "#0F1E36"
        btn_sec_fg = "#E2E8F0"
        btn_sec_hover = "#162A4A"
    else:
        bg_app = "#F4F7FB"
        bg_glow = (
            "radial-gradient(circle at 12% 0%, rgba(8, 145, 178, 0.07), transparent 40%),"
            "radial-gradient(circle at 88% 8%, rgba(37, 99, 235, 0.05), transparent 36%),"
            "linear-gradient(rgba(15, 41, 66, 0.025) 1px, transparent 1px),"
            "linear-gradient(90deg, rgba(15, 41, 66, 0.025) 1px, transparent 1px)"
        )
        sidebar_bg = "linear-gradient(180deg, #FFFFFF 0%, #F1F5F9 100%)"
        card_bg = "linear-gradient(155deg, rgba(255, 255, 255, 0.97), rgba(248, 250, 252, 0.99))"
        surface_solid = "#FFFFFF"
        surface_hover = "#F8FAFC"
        micro_bg = "#F1F5F9"
        input_bg = "#FFFFFF"
        border_col = "#CBD5E1"
        text_primary = "#0F172A"
        text_muted = "#475569"
        title_grad = "linear-gradient(90deg, #0F172A 0%, #0891B2 100%)"
        chip_bg = "#F1F5F9"
        chip_fg = "#1E293B"
        tab_bg = "#E2E8F0"
        tab_active_bg = "#FFFFFF"
        tab_active_fg = "#0891B2"
        btn_sec_bg = "#FFFFFF"
        btn_sec_fg = "#0F172A"
        btn_sec_hover = "#F1F5F9"

    st.markdown(
        f"""
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap');

        html, body, [class*="css"] {{
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
            color: {text_primary};
        }}
        .stApp, [data-testid="stAppViewContainer"] {{
            background-color: {bg_app} !important;
            background-image: {bg_glow};
            background-size: 100% 100%, 100% 100%, 42px 42px, 42px 42px;
            color: {text_primary} !important;
        }}
        header[data-testid="stHeader"] {{
            background: transparent !important;
        }}
        header[data-testid="stHeader"] button,
        header[data-testid="stHeader"] svg {{
            color: {text_primary} !important;
            fill: {text_primary} !important;
        }}
        .block-container, [data-testid="stMainBlockContainer"] {{
            padding-top: 4.1rem !important;
            padding-bottom: 2.5rem !important;
            max-width: 1440px;
        }}
        section[data-testid="stSidebar"] {{
            background: {sidebar_bg} !important;
            border-right: 1px solid {border_col};
            color: {text_primary} !important;
        }}
        section[data-testid="stSidebar"] * {{
            color: {text_primary};
        }}
        section[data-testid="stSidebar"] .block-container {{
            padding-top: 1.25rem !important;
        }}
        h1, h2, h3, h4, p, span, label, [data-testid="stMetricValue"], [data-testid="stMetricLabel"] {{
            color: {text_primary};
        }}
        h1, h2, h3, h4 {{
            font-family: 'Space Grotesk', 'Inter', sans-serif !important;
            letter-spacing: -0.02em;
        }}

        /* Cleanly re-theme inline code pills, inputs, buttons, popovers, dropdowns, steppers, and dialogs */
        code, pre, [data-testid="stMarkdownContainer"] code {{
            background-color: {micro_bg} !important;
            color: {"#67E8F9" if is_dark else "#0E7490"} !important;
            border: 1px solid {border_col} !important;
            border-radius: 6px !important;
            padding: 0.12rem 0.42rem !important;
            font-family: 'JetBrains Mono', monospace !important;
        }}
        [data-testid="stCaptionContainer"], .stCaption, small {{
            color: {text_muted} !important;
        }}
        [data-testid="stWidgetLabel"] *, [data-testid="stCheckbox"] label, [data-testid="stCheckbox"] span {{
            color: {text_primary} !important;
        }}
        [data-baseweb="select"] > div,
        [data-baseweb="input"],
        [data-baseweb="input"] > div,
        [data-baseweb="textarea"],
        [data-baseweb="textarea"] > div,
        [data-testid="stNumberInputContainer"],
        textarea, input {{
            background-color: {input_bg} !important;
            color: {text_primary} !important;
            border-color: {border_col} !important;
        }}
        [data-testid="stNumberInput"] button,
        button[data-testid="stNumberInputStepDown"],
        button[data-testid="stNumberInputStepUp"] {{
            background-color: {micro_bg} !important;
            color: {text_primary} !important;
            border-left: 1px solid {border_col} !important;
        }}
        [data-testid="stNumberInput"] button:hover,
        button[data-testid="stNumberInputStepDown"]:hover,
        button[data-testid="stNumberInputStepUp"]:hover {{
            background-color: {surface_hover} !important;
        }}
        [data-testid="stNumberInput"] button svg,
        button[data-testid="stNumberInputStepDown"] svg,
        button[data-testid="stNumberInputStepUp"] svg,
        [data-baseweb="select"] svg,
        [data-testid="stPopover"] > button svg,
        [data-testid="stExpander"] summary svg {{
            color: {text_primary} !important;
            fill: {text_primary} !important;
        }}
        [data-testid="stBaseButton-secondary"],
        [data-testid="stBaseButton-secondaryFormSubmit"],
        [data-testid="stPopover"] > button,
        button[kind="secondary"],
        button[kind="secondaryFormSubmit"] {{
            background-color: {btn_sec_bg} !important;
            color: {btn_sec_fg} !important;
            border: 1px solid {border_col} !important;
        }}
        [data-testid="stBaseButton-secondary"]:hover,
        [data-testid="stBaseButton-secondaryFormSubmit"]:hover,
        [data-testid="stPopover"] > button:hover,
        button[kind="secondary"]:hover,
        button[kind="secondaryFormSubmit"]:hover {{
            background-color: {btn_sec_hover} !important;
            border-color: #0891B2 !important;
        }}
        [data-testid="stBaseButton-primary"],
        [data-testid="stBaseButton-primaryFormSubmit"],
        button[kind="primary"],
        button[kind="primaryFormSubmit"] {{
            background-color: #0891B2 !important;
            color: #FFFFFF !important;
            border: 1px solid #06B6D4 !important;
        }}
        [data-testid="stBaseButton-primary"] *,
        [data-testid="stBaseButton-primaryFormSubmit"] *,
        button[kind="primary"] *,
        button[kind="primaryFormSubmit"] * {{
            color: #FFFFFF !important;
            fill: #FFFFFF !important;
        }}
        /* Segmented controls & pills (stButtonGroup / segmented_control / segmented_controlActive) */
        [data-testid="stButtonGroup"],
        [data-baseweb="button-group"] {{
            background-color: {tab_bg} !important;
            border-radius: 10px !important;
            padding: 2px !important;
            border: 1px solid {border_col} !important;
        }}
        [data-testid="stButtonGroup"] button,
        [data-baseweb="button-group"] button,
        button[data-testid="stBaseButton-segmented_control"],
        button[kind="segmented_control"],
        button[data-testid="stBaseButton-pills"],
        button[kind="pills"] {{
            background-color: transparent !important;
            color: {chip_fg} !important;
            border: 1px solid transparent !important;
        }}
        [data-testid="stButtonGroup"] button *,
        [data-baseweb="button-group"] button *,
        button[data-testid="stBaseButton-segmented_control"] *,
        button[kind="segmented_control"] *,
        button[data-testid="stBaseButton-pills"] *,
        button[kind="pills"] * {{
            color: {chip_fg} !important;
            fill: {chip_fg} !important;
        }}
        [data-testid="stButtonGroup"] button:hover,
        [data-baseweb="button-group"] button:hover,
        button[data-testid="stBaseButton-segmented_control"]:hover,
        button[kind="segmented_control"]:hover,
        button[data-testid="stBaseButton-pills"]:hover,
        button[kind="pills"]:hover {{
            background-color: {surface_hover} !important;
            color: {text_primary} !important;
            border-color: #0891B2 !important;
        }}
        [data-testid="stButtonGroup"] button:hover *,
        [data-baseweb="button-group"] button:hover *,
        button[data-testid="stBaseButton-segmented_control"]:hover *,
        button[kind="segmented_control"]:hover * {{
            color: {text_primary} !important;
            fill: {text_primary} !important;
        }}
        button[data-testid="stBaseButton-segmented_controlActive"],
        button[data-testid="stBaseButton-segmented_controlActive"]:hover,
        button[kind="segmented_controlActive"],
        button[kind="segmented_controlActive"]:hover,
        button[data-testid="stBaseButton-pillsActive"],
        button[kind="pillsActive"],
        [data-testid="stButtonGroup"] button[aria-checked="true"],
        [data-testid="stButtonGroup"] button[aria-pressed="true"],
        [data-baseweb="button-group"] button[aria-checked="true"],
        [data-baseweb="button-group"] button[aria-pressed="true"] {{
            background-color: {"#0E7490" if is_dark else "#0891B2"} !important;
            color: #FFFFFF !important;
            border: 1px solid {"#22D3EE" if is_dark else "#0E7490"} !important;
            box-shadow: 0 1px 4px rgba(0, 0, 0, {"0.35" if is_dark else "0.14"}) !important;
        }}
        button[data-testid="stBaseButton-segmented_controlActive"] *,
        button[kind="segmented_controlActive"] *,
        button[data-testid="stBaseButton-pillsActive"] *,
        button[kind="pillsActive"] *,
        [data-testid="stButtonGroup"] button[aria-checked="true"] *,
        [data-testid="stButtonGroup"] button[aria-pressed="true"] *,
        [data-baseweb="button-group"] button[aria-checked="true"] *,
        [data-baseweb="button-group"] button[aria-pressed="true"] * {{
            color: #FFFFFF !important;
            fill: #FFFFFF !important;
        }}
        /* Popover containers, inner BaseWeb portal divs, Dialog modals, Dropdown menus, Expanders, File Dropzones */
        [data-baseweb="popover"],
        [data-baseweb="popover"] > div,
        [data-baseweb="popover"] > div > div,
        [data-testid="stPopoverBody"],
        [data-testid="stPopoverBody"] > div,
        [data-baseweb="modal"] [role="dialog"],
        [data-baseweb="modal"] [role="dialog"] > div,
        [data-testid="stDialog"] [role="dialog"],
        [data-testid="stDialog"] [role="dialog"] > div,
        [data-baseweb="menu"],
        [data-baseweb="menu"] > div,
        [role="listbox"],
        ul[role="listbox"],
        [role="menu"],
        [data-testid="stExpander"],
        [data-testid="stExpander"] details,
        [data-testid="stExpander"] summary {{
            background-color: {surface_solid} !important;
            color: {text_primary} !important;
            border-color: {border_col} !important;
        }}
        li[role="option"],
        [role="menu"] li,
        [role="menu"] button {{
            background-color: {surface_solid} !important;
            color: {text_primary} !important;
        }}
        li[role="option"]:hover,
        li[role="option"][aria-selected="true"],
        [role="menu"] li:hover,
        [role="menu"] button:hover {{
            background-color: {surface_hover} !important;
            color: {text_primary} !important;
        }}
        [data-baseweb="popover"] label,
        [data-baseweb="popover"] label *,
        [data-baseweb="popover"] p,
        [data-testid="stPopoverBody"] p,
        [data-testid="stPopoverBody"] [data-testid="stWidgetLabel"] *,
        [data-testid="stDialog"] label,
        [data-testid="stDialog"] p,
        [data-testid="stDialog"] [data-testid="stWidgetLabel"] *,
        [role="listbox"] *,
        [role="menu"] * {{
            color: {text_primary} !important;
        }}
        [data-testid="stForm"] {{
            border-color: {border_col} !important;
            background-color: transparent !important;
        }}
        [data-testid="stFileUploaderDropzone"] {{
            background-color: {micro_bg} !important;
            border-color: {border_col} !important;
            color: {text_primary} !important;
        }}
        [data-baseweb="tag"] {{
            background-color: rgba(6, 182, 212, 0.16) !important;
            color: {text_primary} !important;
            border: 1px solid rgba(6, 182, 212, 0.35) !important;
        }}

        @keyframes rcFadeSlideUp {{
            from {{ opacity: 0; transform: translateY(6px); }}
            to {{ opacity: 1; transform: translateY(0); }}
        }}
        @keyframes rcPulseBeaconRed {{
            0% {{ box-shadow: 0 0 0 0 rgba(239, 68, 68, 0.65); }}
            70% {{ box-shadow: 0 0 0 8px rgba(239, 68, 68, 0); }}
            100% {{ box-shadow: 0 0 0 0 rgba(239, 68, 68, 0); }}
        }}
        @keyframes rcPulseBeaconCyan {{
            0% {{ box-shadow: 0 0 0 0 rgba(8, 145, 178, 0.65); }}
            70% {{ box-shadow: 0 0 0 7px rgba(8, 145, 178, 0); }}
            100% {{ box-shadow: 0 0 0 0 rgba(8, 145, 178, 0); }}
        }}
        @keyframes rcWaveFlow {{
            0% {{ stroke-dashoffset: 162; }}
            100% {{ stroke-dashoffset: 0; }}
        }}
        .rc-wave-trace {{
            animation: rcWaveFlow 2.6s linear infinite;
        }}
        .rc-dot-crit {{
            display: inline-block;
            width: 8px;
            height: 8px;
            border-radius: 50%;
            background: #EF4444;
            margin-right: 6px;
            animation: rcPulseBeaconRed 1.8s infinite;
        }}
        .rc-dot-live {{
            display: inline-block;
            width: 7px;
            height: 7px;
            border-radius: 50%;
            background: #06B6D4;
            margin-right: 6px;
            animation: rcPulseBeaconCyan 2.2s infinite;
        }}

        .rc-topbar {{
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            align-items: center;
            gap: 0.75rem;
            padding: 0.9rem 1.15rem;
            margin-top: 0.25rem;
            margin-bottom: 1rem;
            border-radius: 14px;
            background: {card_bg};
            backdrop-filter: blur(14px);
            border: 1px solid {border_col};
            box-shadow: 0 4px 18px rgba(2, 8, 20, 0.09);
            animation: rcFadeSlideUp 0.3s ease-out;
        }}
        .rc-title {{
            font-family: 'Space Grotesk', 'Inter', sans-serif;
            font-size: 1.45rem;
            font-weight: 700;
            background: {title_grad};
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            margin: 0;
            line-height: 1.25;
        }}
        .rc-sub {{
            font-size: 0.82rem;
            color: {text_muted};
            margin: 0.18rem 0 0 0;
        }}
        .rc-chip-row {{
            display: flex;
            flex-wrap: wrap;
            gap: 0.45rem;
            align-items: center;
        }}
        .rc-chip {{
            display: inline-flex;
            align-items: center;
            padding: 0.22rem 0.65rem;
            border-radius: 999px;
            font-size: 0.72rem;
            font-weight: 600;
            font-family: 'JetBrains Mono', monospace;
            background: {chip_bg};
            color: {chip_fg};
            border: 1px solid {border_col};
            white-space: nowrap;
        }}
        .rc-chip-demo {{
            background: rgba(6, 182, 212, 0.14);
            color: {"#67E8F9" if is_dark else "#0E7490"};
            border-color: rgba(6, 182, 212, 0.4);
        }}
        .rc-chip-lvl {{
            background: rgba(139, 92, 246, 0.14);
            color: {"#DDD6FE" if is_dark else "#5B21B6"};
            border-color: rgba(139, 92, 246, 0.35);
        }}

        .rc-kpi {{
            position: relative;
            background: {card_bg};
            backdrop-filter: blur(14px);
            border: 1px solid {border_col};
            border-radius: 14px;
            padding: 0.9rem 1.05rem;
            box-shadow: 0 4px 16px rgba(2, 8, 20, 0.06);
            transition: transform 0.2s cubic-bezier(0.22, 1, 0.36, 1), border-color 0.2s ease, box-shadow 0.2s ease;
            animation: rcFadeSlideUp 0.35s ease-out both;
        }}
        .rc-kpi:hover {{
            transform: translateY(-2px);
            border-color: #0891B2;
            box-shadow: 0 8px 22px rgba(6, 182, 212, 0.14);
        }}
        .rc-kpi-label {{
            font-size: 0.71rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: {text_muted};
        }}
        .rc-kpi-val {{
            font-family: 'Space Grotesk', 'Inter', sans-serif;
            font-size: 1.65rem;
            font-weight: 700;
            color: {text_primary};
            font-variant-numeric: tabular-nums;
            margin: 0.18rem 0 0.12rem 0;
            line-height: 1.15;
        }}
        .rc-kpi-sub {{
            font-size: 0.76rem;
            color: {text_muted};
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }}

        .rc-pill {{
            display: inline-flex;
            align-items: center;
            padding: 0.2rem 0.62rem;
            border-radius: 999px;
            font-size: 0.73rem;
            font-weight: 600;
            line-height: 1.25;
            white-space: nowrap;
        }}
        .rc-warn-pill {{
            display: inline-flex;
            align-items: center;
            padding: 0.18rem 0.55rem;
            border-radius: 6px;
            font-size: 0.72rem;
            font-weight: 600;
            background: {"rgba(245, 158, 11, 0.16)" if is_dark else "#FEF3C7"};
            color: {"#FCD34D" if is_dark else "#92400E"};
            border: 1px solid {"rgba(251, 191, 36, 0.35)" if is_dark else "#FCD34D"};
            margin-right: 0.35rem;
            margin-top: 0.2rem;
        }}
        .rc-bed-sub {{
            font-size: 0.78rem;
            color: {text_muted};
            margin-top: 0.2rem;
            min-height: 2.3rem;
            line-height: 1.15rem;
            overflow: hidden;
        }}
        .rc-metric-row {{
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 0.5rem;
            padding: 0.55rem 0 0.45rem 0;
        }}
        .rc-micro {{
            background: {micro_bg};
            border: 1px solid {border_col};
            border-radius: 8px;
            padding: 0.42rem 0.55rem;
            height: 58px;
            display: flex;
            flex-direction: column;
            justify-content: center;
        }}
        .rc-micro-k {{
            font-size: 0.67rem;
            color: {text_muted};
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.04em;
        }}
        .rc-micro-v {{
            font-family: 'JetBrains Mono', monospace;
            font-size: 0.90rem;
            color: {text_primary};
            font-weight: 600;
            font-variant-numeric: tabular-nums;
            margin-top: 0.08rem;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }}
        .rc-flags-row {{
            min-height: 30px;
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            gap: 0.25rem;
            margin-bottom: 0.45rem;
        }}

        /* Spatial Hospital Bed Tiles (minimalist outside view) */
        .rc-ward-header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 0.5rem 0.85rem;
            margin: 0.75rem 0 0.55rem 0;
            border-radius: 10px;
            background: {micro_bg};
            border: 1px solid {border_col};
        }}
        .rc-bed-box {{
            border-radius: 10px;
            padding: 0.65rem 0.75rem;
            height: 86px;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            background: {surface_solid};
            border: 1px solid {border_col};
            transition: transform 0.16s ease, border-color 0.16s ease;
        }}
        .rc-bed-box:hover {{
            transform: translateY(-1px);
            border-color: #0891B2;
        }}
        .rc-bed-empty {{
            border-style: dashed !important;
            background: {micro_bg} !important;
            opacity: 0.88;
        }}
        .rc-bed-id {{
            font-family: 'Space Grotesk', sans-serif;
            font-weight: 700;
            font-size: 0.96rem;
            color: {text_primary};
        }}
        .rc-bed-meta {{
            font-size: 0.73rem;
            color: {text_muted};
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }}
        .rc-bed-status {{
            font-family: 'JetBrains Mono', monospace;
            font-size: 0.72rem;
            font-weight: 600;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }}

        /* Dual-theme responsive HTML clinical table (zero Glide canvas dark/light glitch) */
        .rc-table-wrap {{
            width: 100%;
            overflow-x: auto;
            border: 1px solid {border_col};
            border-radius: 10px;
            background: {surface_solid};
        }}
        table.rc-table {{
            width: 100%;
            border-collapse: collapse;
            font-size: 0.83rem;
        }}
        table.rc-table th {{
            text-align: left;
            padding: 0.55rem 0.7rem;
            font-size: 0.72rem;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            color: {text_muted};
            background: {micro_bg};
            border-bottom: 1px solid {border_col};
            white-space: nowrap;
        }}
        table.rc-table td {{
            padding: 0.52rem 0.7rem;
            color: {text_primary};
            border-bottom: 1px solid {border_col};
            font-variant-numeric: tabular-nums;
            white-space: nowrap;
        }}
        table.rc-table tr:last-child td {{
            border-bottom: none;
        }}
        table.rc-table tr:hover td {{
            background: {surface_hover};
        }}

        .rc-stepper {{
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 0.55rem;
            margin: 0.5rem 0 0.85rem 0;
        }}
        .rc-step {{
            padding: 0.55rem 0.75rem;
            border-radius: 10px;
            font-size: 0.76rem;
            font-weight: 600;
            border: 1px solid {border_col};
            background: {micro_bg};
            color: {text_muted};
            text-align: center;
        }}
        .rc-step-done {{
            border-color: rgba(16, 185, 129, 0.48);
            background: rgba(16, 185, 129, 0.14);
            color: {"#6EE7B7" if is_dark else "#047857"};
        }}
        .rc-step-active {{
            border-color: rgba(6, 182, 212, 0.65);
            background: rgba(6, 182, 212, 0.16);
            color: {"#67E8F9" if is_dark else "#0E7490"};
        }}

        div[data-testid="stVerticalBlockBorderWrapper"] {{
            background: {card_bg};
            border-color: {border_col} !important;
            border-radius: 14px !important;
            box-shadow: 0 4px 18px rgba(0, 0, 0, {"0.22" if is_dark else "0.05"});
        }}
        .stTabs [data-baseweb="tab-list"] {{
            gap: 0.45rem;
            background: {tab_bg};
            padding: 0.3rem;
            border-radius: 10px;
            border: 1px solid {border_col};
        }}
        .stTabs [data-baseweb="tab"] {{
            border-radius: 8px;
            padding: 0.38rem 0.9rem;
            font-weight: 600;
            font-size: 0.85rem;
            color: {text_muted};
        }}
        .stTabs [aria-selected="true"] {{
            background: {tab_active_bg} !important;
            color: {tab_active_fg} !important;
        }}

        @media (prefers-reduced-motion: reduce) {{
            .rc-wave-trace, .rc-dot-crit, .rc-dot-live, .rc-kpi, .rc-topbar {{
                animation: none !important;
                transition: none !important;
            }}
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_clinical_table(rows: list[dict[str, Any]], kdigo_stage_col: str | None = None) -> None:
    """Render crisp Dark/Light adaptive HTML table without canvas mismatch or clipped headers."""
    if not rows:
        st.info("No records.")
        return
    headers = list(rows[0].keys())
    ths = "".join(f"<th>{html.escape(str(h))}</th>" for h in headers)
    trs: list[str] = []
    for row in rows:
        tds: list[str] = []
        for h in headers:
            val = row.get(h)
            if kdigo_stage_col and h == kdigo_stage_col and isinstance(val, (int, type(None))):
                tds.append(f"<td>{kdigo_pill_html(val)}</td>")
            else:
                tds.append(f"<td>{html.escape(str(val if val is not None else '—'))}</td>")
        trs.append("<tr>" + "".join(tds) + "</tr>")

    st.markdown(
        f"<div class='rc-table-wrap'><table class='rc-table'><thead><tr>{ths}</tr></thead>"
        f"<tbody>{''.join(trs)}</tbody></table></div>",
        unsafe_allow_html=True,
    )


def get_current_user() -> ClinicalUserAccount | None:
    uname = st.session_state.get("auth_username")
    return get_account_by_username(uname)


def set_authenticated_user(user: ClinicalUserAccount) -> None:
    st.session_state["auth_username"] = user.username
    st.session_state["active_role"] = user.role
    allowed_pts = filter_patients_for_user(list_patients(), user)
    if allowed_pts and user.identified_chart_access:
        current = st.session_state.get("selected_uhid")
        if current not in {p.uhid for p in allowed_pts}:
            st.session_state["selected_uhid"] = allowed_pts[0].uhid
    else:
        st.session_state.pop("selected_uhid", None)


def logout_user() -> None:
    st.session_state.pop("auth_username", None)
    st.session_state.pop("active_role", None)
    st.session_state.pop("selected_uhid", None)


def get_active_role() -> str:
    user = get_current_user()
    return user.role if user is not None else "Guest (Unauthenticated)"


def get_selected_uhid(patients: list[PatientRecord]) -> str | None:
    if not patients:
        return None
    valid_ids = [p.uhid for p in patients]
    current = st.session_state.get("selected_uhid")
    if current not in valid_ids:
        current = valid_ids[0]
        st.session_state["selected_uhid"] = current
    return current


def set_selected_uhid(uhid: str) -> None:
    st.session_state["selected_uhid"] = uhid


def get_department_patients(user: ClinicalUserAccount) -> list[PatientRecord]:
    return filter_patients_for_user(list_patients(), user)


def get_authorized_patient(user: ClinicalUserAccount) -> PatientRecord | None:
    dept_patients = get_department_patients(user)
    if not user.identified_chart_access:
        return None
    uhid = get_selected_uhid(dept_patients)
    if not uhid:
        return None
    patient = next((p for p in dept_patients if p.uhid == uhid), None)
    return patient if can_access_patient(user, patient) else None


def render_login_portal() -> None:
    inject_clinical_theme()
    init_storage()
    st.markdown(
        f"""
        <div class="rc-topbar">
            <div>
                <div class="rc-title">RenalCare OS · Access Portal</div>
                <div class="rc-sub">Department-scoped &amp; clearance-gated clinical telemetry workspace</div>
            </div>
            <div class="rc-chip-row">
                {live_waveform_svg("#0891B2", 92, 20)}
                <span class="rc-chip rc-chip-demo"><span class="rc-dot-live"></span>DEMO RBAC</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    left, right = st.columns([1.0, 1.55])
    with left:
        with st.container(border=True):
            st.markdown("#### Staff Sign In")
            with st.form("rbac_login_form"):
                username = st.text_input("Staff Username", placeholder="e.g. rn_priya_micu")
                pin = st.text_input("4-Digit PIN", type="password", placeholder="••••")
                submitted = st.form_submit_button("Sign In", type="primary", icon=":material/login:", width="stretch")
                if submitted:
                    user = authenticate_user(username, pin)
                    if user is None:
                        st.error("Invalid username or PIN.")
                    else:
                        set_authenticated_user(user)
                        log_audit_event(user.role, "RBAC_LOGIN", "SYSTEM", f"Signed in as {user.username} ({user.clearance_level} · {user.department_label}).", "IMS / COP")
                        st.rerun()

    with right:
        with st.container(border=True):
            st.markdown("#### Demo Department Accounts (1-Click Switch)")
            accounts = list_demo_accounts()
            clinical_accts = [a for a in accounts if a.role != "Developer / System Admin"]
            dev_accts = [a for a in accounts if a.role == "Developer / System Admin"]
            cols = st.columns(2)
            for idx, acct in enumerate(clinical_accts):
                with cols[idx % 2]:
                    with st.container(border=True):
                        st.markdown(
                            f"<div style='display:flex;justify-content:space-between;align-items:center;'>"
                            f"<strong>{html.escape(acct.display_name)}</strong>"
                            f"<span class='rc-chip rc-chip-lvl'>{acct.clearance_level}</span>"
                            f"</div>"
                            f"<div style='font-size:0.78rem;color:#0891B2;font-weight:600;'>{html.escape(acct.role)}</div>"
                            f"<div style='font-size:0.74rem;opacity:0.78;margin:0.15rem 0 0.45rem 0;'>"
                            f"{html.escape(acct.department_label)} · <code>{acct.username}</code> / PIN <code>{acct.demo_pin_hint}</code>"
                            f"</div>",
                            unsafe_allow_html=True,
                        )
                        if st.button(f"Sign in · {acct.staff_title}", key=f"quick_login_{acct.username}", width="stretch"):
                            set_authenticated_user(acct)
                            log_audit_event(acct.role, "RBAC_DEMO_LOGIN", "SYSTEM", f"Demo login as {acct.username} ({acct.clearance_level} · {acct.department_label}).", "IMS / COP")
                            st.rerun()

            for acct in dev_accts:
                with st.container(border=True):
                    st.markdown(
                        f"<div style='display:flex;justify-content:space-between;align-items:center;'>"
                        f"<strong>{html.escape(acct.display_name)}</strong>"
                        f"<span class='rc-chip rc-chip-demo'>DEV ONLY</span>"
                        f"</div>"
                        f"<div style='font-size:0.78rem;color:#0891B2;font-weight:600;'>{html.escape(acct.role)}</div>"
                        f"<div style='font-size:0.74rem;opacity:0.78;margin:0.15rem 0 0.45rem 0;'>"
                        f"{html.escape(acct.department_label)} · <code>{acct.username}</code> / PIN <code>{acct.demo_pin_hint}</code>"
                        f"</div>",
                        unsafe_allow_html=True,
                    )
                    if st.button(f"Sign in · {acct.staff_title}", key=f"quick_login_{acct.username}", width="stretch"):
                        set_authenticated_user(acct)
                        log_audit_event(acct.role, "RBAC_DEMO_LOGIN", "SYSTEM", f"Developer login as {acct.username}.", "IMS")
                        st.rerun()


def require_auth_and_page(page_key: PageKey) -> ClinicalUserAccount:
    init_storage()
    user = get_current_user()
    if user is None:
        render_login_portal()
        st.stop()

    if not has_page_access(user, page_key):
        inject_clinical_theme()
        log_audit_event(
            user.role,
            "RBAC_ACCESS_DENIED",
            "SYSTEM",
            f"Blocked {user.username} ({user.clearance_level} · {user.department_label}) from '{page_key}'.",
            "IMS",
        )
        st.markdown(
            f"""
            <div class="rc-kpi" style="border-top:3px solid #EF4444;max-width:680px;margin:2rem auto;">
                <div class="rc-kpi-label" style="color:#EF4444;">403 · DEPARTMENT &amp; CLEARANCE BOUNDARY</div>
                <div class="rc-kpi-val" style="font-size:1.35rem;">Access Restricted</div>
                <div style="font-size:0.88rem;margin-top:0.4rem;">
                    Signed in as <strong>{html.escape(user.display_name)}</strong>
                    (<code>{user.clearance_level}</code> · {html.escape(user.role)} · {html.escape(user.department_label)}).
                    This department role is not assigned access to <code>{html.escape(page_key)}</code>.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        c1, c2 = st.columns(2)
        with c1:
            if user.allowed_pages == ["interoperability"]:
                if st.button("Open Interoperability & Dev Settings", icon=":material/hub:", type="primary", width="stretch"):
                    st.switch_page("pages/06_Interoperability_and_n8n.py")
            elif st.button("Return to Overview", icon=":material/home:", type="primary", width="stretch"):
                st.switch_page("app.py")
        with c2:
            if st.button("Sign Out & Switch User", icon=":material/logout:", width="stretch"):
                logout_user()
                st.rerun()
        st.stop()
    return user


def kdigo_pill_html(stage: int | None) -> str:
    is_dark = get_ui_theme() == "Dark"
    if stage is None:
        bg, fg = ("rgba(148,163,184,0.16)", "#CBD5E1") if is_dark else ("#F1F5F9", "#475569")
        return f'<span class="rc-pill" style="background:{bg};color:{fg};border:1px solid rgba(148,163,184,0.35);">Incomplete</span>'
    if stage == 3:
        bg, fg = ("rgba(239,68,68,0.18)", "#FCA5A5") if is_dark else ("#FEE2E2", "#B91C1C")
        return f'<span class="rc-pill" style="background:{bg};color:{fg};border:1px solid rgba(239,68,68,0.5);"><span class="rc-dot-crit"></span>Stage 3 AKI</span>'
    if stage == 2:
        bg, fg = ("rgba(245,158,11,0.16)", "#FCD34D") if is_dark else ("#FEF3C7", "#B45309")
        return f'<span class="rc-pill" style="background:{bg};color:{fg};border:1px solid rgba(245,158,11,0.45);">Stage 2 AKI</span>'
    if stage == 1:
        bg, fg = ("rgba(14,165,233,0.16)", "#7DD3FC") if is_dark else ("#E0F2FE", "#0369A1")
        return f'<span class="rc-pill" style="background:{bg};color:{fg};border:1px solid rgba(56,189,248,0.45);">Stage 1 AKI</span>'
    bg, fg = ("rgba(16,185,129,0.15)", "#6EE7B7") if is_dark else ("#DCFCE7", "#15803D")
    return f'<span class="rc-pill" style="background:{bg};color:{fg};border:1px solid rgba(16,185,129,0.42);">Stable</span>'


def render_page_header(
    title: str,
    subtitle: str = "",
    show_refs_popover: bool = False,
    data_badge: str = "OPEN CLINICAL DATA",
) -> None:
    inject_clinical_theme()
    user = get_current_user()
    safe_title = html.escape(title)
    safe_sub = html.escape(subtitle)
    wave = live_waveform_svg("#0891B2", 92, 20)

    if user is not None:
        user_chips = (
            f"<span class='rc-chip rc-chip-lvl'>{html.escape(user.clearance_level)} · {html.escape(user.department_label)}</span>"
            f"<span class='rc-chip'>{html.escape(user.display_name)}</span>"
        )
    else:
        user_chips = "<span class='rc-chip'>Unauthenticated</span>"

    if show_refs_popover:
        h_left, h_right = st.columns([5.3, 0.9], vertical_alignment="center")
    else:
        h_left = st.container()
        h_right = None

    with h_left:
        sub_html = f"<div class='rc-sub'>{safe_sub}</div>" if safe_sub else ""
        st.markdown(
            f"""
            <div class="rc-topbar">
                <div>
                    <div class="rc-title">{safe_title}</div>
                    {sub_html}
                </div>
                <div class="rc-chip-row">
                    {wave}
                    <span class="rc-chip rc-chip-demo"><span class="rc-dot-live"></span>{html.escape(data_badge)}</span>
                    {user_chips}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    if show_refs_popover and h_right is not None:
        with h_right:
            with st.popover("Sources", icon=":material/menu_book:", width="stretch"):
                st.caption("Track A Non-SaMD Prototype · Decision-support calculations only")
                for src in load_renal_drug_reference().get("metadata", {}).get("sources", []):
                    st.markdown(f"- {src}")


def render_metric_card(label: str, value_str: str, helper: str = "", accent: str = "#0891B2") -> None:
    safe_label = html.escape(label)
    safe_val = html.escape(value_str)
    safe_helper = html.escape(helper)
    st.markdown(
        f"""
        <div class="rc-kpi" style="border-top: 2px solid {accent};">
            <div class="rc-kpi-label">{safe_label}</div>
            <div class="rc-kpi-val">{safe_val}</div>
            <div class="rc-kpi-sub">{safe_helper}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_pipeline_stepper(active_step: int) -> None:
    labels = [
        "1 · Quality & Region Scan",
        "2 · Drug Guardrail Check",
        "3 · HITL Clinical Gate",
        "4 · Audited Chart Commit",
    ]
    blocks = []
    for idx, label in enumerate(labels, start=1):
        cls = "rc-step rc-step-done" if idx < active_step else ("rc-step rc-step-active" if idx == active_step else "rc-step")
        blocks.append(f'<div class="{cls}">{html.escape(label)}</div>')
    st.markdown(f'<div class="rc-stepper">{"".join(blocks)}</div>', unsafe_allow_html=True)
