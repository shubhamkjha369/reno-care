"""Clinical decision-support theme (Light Daylight & Obsidian Night-Shift), GDPR-aware RBAC portal, and accessible HTML tables."""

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


def get_ui_locale() -> str:
    locale = st.session_state.get("ui_locale", "EN")
    return locale if locale in ("EN", "IT") else "EN"


def t_label(en_text: str, it_text: str) -> str:
    """Bilingual clinical string resolver supporting EN (default) and IT clinical terminology."""
    return it_text if get_ui_locale() == "IT" else en_text


def live_waveform_svg(color: str = "#1B4965", width: int = 84, height: int = 18) -> str:
    """Restrained static physiologic reference trace for bedside device simulator tab only (zero animation noise)."""
    return (
        f'<svg width="{width}" height="{height}" viewBox="0 0 120 24" fill="none" '
        f'xmlns="http://www.w3.org/2000/svg" style="vertical-align:middle;" aria-hidden="true">'
        f'<path d="M0 13 H22 L28 13 L33 6 L39 20 L45 3 L51 18 L56 13 H78 L83 9 L88 15 L93 13 H120" '
        f'stroke="{color}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" stroke-opacity="0.72"/>'
        f'</svg>'
    )


def inject_clinical_theme() -> None:
    """Inject refined Swiss clinical CSS tokens with WCAG 2.2 AA contrast in both Light and Dark modes."""
    is_dark = get_ui_theme() == "Dark"

    if is_dark:
        bg_app = "#0D1117"
        sidebar_bg = "#11161D"
        card_bg = "#151B23"
        surface_solid = "#151B23"
        surface_hover = "#1E2631"
        micro_bg = "#1A212B"
        input_bg = "#121820"
        border_col = "#2A3441"
        text_primary = "#F3F4F6"
        text_muted = "#9CA3AF"
        title_color = "#F9FAFB"
        accent_primary = "#2C5E8A"
        accent_border = "#4A82B0"
        accent_fg = "#93C5FD"
        chip_bg = "#1A222D"
        chip_fg = "#D1D5DB"
        tab_bg = "#11161D"
        tab_active_bg = "#1F2937"
        tab_active_fg = "#F9FAFB"
        btn_sec_bg = "#1A222D"
        btn_sec_fg = "#E5E7EB"
        btn_sec_hover = "#24303F"
        shadow_sm = "0 1px 2px rgba(0, 0, 0, 0.35)"
    else:
        bg_app = "#F7F8FA"
        sidebar_bg = "#F1F3F6"
        card_bg = "#FFFFFF"
        surface_solid = "#FFFFFF"
        surface_hover = "#F3F5F8"
        micro_bg = "#F5F7FA"
        input_bg = "#FFFFFF"
        border_col = "#D9E0E8"
        text_primary = "#111827"
        text_muted = "#4B5563"
        title_color = "#0F172A"
        accent_primary = "#1B4965"
        accent_border = "#163B52"
        accent_fg = "#1B4965"
        chip_bg = "#F3F5F8"
        chip_fg = "#1F2937"
        tab_bg = "#EAECEF"
        tab_active_bg = "#FFFFFF"
        tab_active_fg = "#111827"
        btn_sec_bg = "#FFFFFF"
        btn_sec_fg = "#111827"
        btn_sec_hover = "#F1F3F6"
        shadow_sm = "0 1px 2px rgba(15, 23, 42, 0.04)"

    st.markdown(
        f"""
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500;600&display=swap');

        html, body, [class*="css"] {{
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
            color: {text_primary};
        }}
        .stApp, [data-testid="stAppViewContainer"] {{
            background-color: {bg_app} !important;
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
            padding-top: 3.6rem !important;
            padding-bottom: 2.5rem !important;
            max-width: 1400px;
        }}
        section[data-testid="stSidebar"] {{
            background-color: {sidebar_bg} !important;
            border-right: 1px solid {border_col};
            color: {text_primary} !important;
        }}
        section[data-testid="stSidebar"] * {{
            color: {text_primary};
        }}
        section[data-testid="stSidebar"] .block-container {{
            padding-top: 1.15rem !important;
        }}
        h1, h2, h3, h4, p, span, label, [data-testid="stMetricValue"], [data-testid="stMetricLabel"] {{
            color: {text_primary};
        }}
        h1, h2, h3, h4 {{
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif !important;
            font-weight: 600 !important;
            letter-spacing: -0.015em;
        }}

        /* Code identifiers & monospace values */
        code, pre, [data-testid="stMarkdownContainer"] code {{
            background-color: {micro_bg} !important;
            color: {accent_fg} !important;
            border: 1px solid {border_col} !important;
            border-radius: 4px !important;
            padding: 0.1rem 0.38rem !important;
            font-family: 'IBM Plex Mono', ui-monospace, monospace !important;
            font-size: 0.84em !important;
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
            border-radius: 6px !important;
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

        /* Restrained institutional button system */
        [data-testid="stBaseButton-secondary"],
        [data-testid="stBaseButton-secondaryFormSubmit"],
        [data-testid="stPopover"] > button,
        button[kind="secondary"],
        button[kind="secondaryFormSubmit"] {{
            background-color: {btn_sec_bg} !important;
            color: {btn_sec_fg} !important;
            border: 1px solid {border_col} !important;
            border-radius: 6px !important;
            font-weight: 500 !important;
        }}
        [data-testid="stBaseButton-secondary"]:hover,
        [data-testid="stBaseButton-secondaryFormSubmit"]:hover,
        [data-testid="stPopover"] > button:hover,
        button[kind="secondary"]:hover,
        button[kind="secondaryFormSubmit"]:hover {{
            background-color: {btn_sec_hover} !important;
            border-color: {accent_border} !important;
        }}
        [data-testid="stBaseButton-primary"],
        [data-testid="stBaseButton-primaryFormSubmit"],
        button[kind="primary"],
        button[kind="primaryFormSubmit"] {{
            background-color: {accent_primary} !important;
            color: #FFFFFF !important;
            border: 1px solid {accent_border} !important;
            border-radius: 6px !important;
            font-weight: 600 !important;
        }}
        [data-testid="stBaseButton-primary"]:hover,
        [data-testid="stBaseButton-primaryFormSubmit"]:hover,
        button[kind="primary"]:hover,
        button[kind="primaryFormSubmit"]:hover {{
            filter: brightness(1.08);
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
            border-radius: 7px !important;
            padding: 2px !important;
            border: 1px solid {border_col} !important;
            flex-wrap: nowrap !important;
        }}
        [data-testid="stSidebar"] [data-testid="stButtonGroup"] > div {{
            flex-wrap: nowrap !important;
            gap: 2px !important;
        }}
        [data-testid="stSidebar"] [data-testid="stButtonGroup"] button {{
            padding: 0.16rem 0.42rem !important;
            font-size: 0.78rem !important;
            min-height: 1.85rem !important;
            white-space: nowrap !important;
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
            border-radius: 5px !important;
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
            border-color: {border_col} !important;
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
            background-color: {accent_primary} !important;
            color: #FFFFFF !important;
            border: 1px solid {accent_border} !important;
            box-shadow: {shadow_sm} !important;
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

        /* Popovers, Modals, Menus, Expanders & File Uploaders */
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
            background-color: {micro_bg} !important;
            color: {text_primary} !important;
            border: 1px solid {border_col} !important;
        }}

        /* Editorial Topbar (minimal Swiss header, zero neon/blur clutter) */
        .rc-topbar {{
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            align-items: flex-end;
            gap: 0.75rem;
            padding: 0.35rem 0 0.75rem 0;
            margin-bottom: 1.05rem;
            border-bottom: 1px solid {border_col};
        }}
        .rc-title {{
            font-family: 'Inter', -apple-system, sans-serif;
            font-size: 1.42rem;
            font-weight: 700;
            color: {title_color};
            margin: 0;
            line-height: 1.2;
            letter-spacing: -0.02em;
        }}
        .rc-sub {{
            font-size: 0.82rem;
            color: {text_muted};
            margin: 0.2rem 0 0 0;
        }}
        .rc-chip-row {{
            display: flex;
            flex-wrap: wrap;
            gap: 0.4rem;
            align-items: center;
        }}
        .rc-chip {{
            display: inline-flex;
            align-items: center;
            padding: 0.18rem 0.55rem;
            border-radius: 4px;
            font-size: 0.70rem;
            font-weight: 600;
            font-family: 'IBM Plex Mono', monospace;
            background: {chip_bg};
            color: {chip_fg};
            border: 1px solid {border_col};
            white-space: nowrap;
        }}
        .rc-chip-demo {{
            background: {"rgba(44, 94, 138, 0.22)" if is_dark else "#EDF2F7"};
            color: {accent_fg};
            border-color: {"rgba(74, 130, 176, 0.45)" if is_dark else "#CBD5E1"};
        }}
        .rc-chip-lvl {{
            background: {micro_bg};
            color: {text_primary};
            border-color: {border_col};
        }}

        /* Precision Metric Tile */
        .rc-kpi {{
            position: relative;
            background: {card_bg};
            border: 1px solid {border_col};
            border-radius: 8px;
            padding: 0.8rem 0.95rem;
            box-shadow: {shadow_sm};
        }}
        .rc-kpi-label {{
            font-size: 0.69rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: {text_muted};
        }}
        .rc-kpi-val {{
            font-family: 'Inter', sans-serif;
            font-size: 1.48rem;
            font-weight: 700;
            color: {text_primary};
            font-variant-numeric: tabular-nums;
            margin: 0.18rem 0 0.12rem 0;
            line-height: 1.15;
        }}
        .rc-kpi-sub {{
            font-size: 0.75rem;
            color: {text_muted};
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }}

        /* Clinical Patient Dossier Banner */
        .rc-dossier {{
            background: {card_bg};
            border: 1px solid {border_col};
            border-left: 4px solid {accent_primary};
            border-radius: 8px;
            padding: 0.9rem 1.1rem;
            margin-bottom: 0.85rem;
            box-shadow: {shadow_sm};
        }}

        /* Semantic Status Badges (symbol + explicit label + color, WCAG AA) */
        .rc-pill {{
            display: inline-flex;
            align-items: center;
            gap: 0.3rem;
            padding: 0.16rem 0.55rem;
            border-radius: 4px;
            font-size: 0.72rem;
            font-weight: 600;
            line-height: 1.3;
            white-space: nowrap;
        }}
        .rc-warn-pill {{
            display: inline-flex;
            align-items: center;
            padding: 0.16rem 0.5rem;
            border-radius: 4px;
            font-size: 0.72rem;
            font-weight: 600;
            background: {"rgba(180, 83, 9, 0.18)" if is_dark else "#FEF3C7"};
            color: {"#FCD34D" if is_dark else "#92400E"};
            border: 1px solid {"rgba(251, 191, 36, 0.35)" if is_dark else "#F59E0B"};
            margin-right: 0.35rem;
            margin-top: 0.2rem;
        }}

        .rc-metric-row {{
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 0.45rem;
            padding: 0.45rem 0;
        }}
        .rc-micro {{
            background: {micro_bg};
            border: 1px solid {border_col};
            border-radius: 6px;
            padding: 0.4rem 0.55rem;
            height: 54px;
            display: flex;
            flex-direction: column;
            justify-content: center;
        }}
        .rc-micro-k {{
            font-size: 0.66rem;
            color: {text_muted};
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }}
        .rc-micro-v {{
            font-family: 'IBM Plex Mono', monospace;
            font-size: 0.88rem;
            color: {text_primary};
            font-weight: 600;
            font-variant-numeric: tabular-nums;
            margin-top: 0.06rem;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }}

        /* Spatial Hospital Ward & Bed Matrix */
        .rc-ward-header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 0.45rem 0.8rem;
            margin: 0.75rem 0 0.45rem 0;
            border-radius: 6px;
            background: {micro_bg};
            border: 1px solid {border_col};
        }}
        .rc-bed-box {{
            border-radius: 7px;
            padding: 0.58rem 0.68rem;
            min-height: 84px;
            height: auto;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            gap: 0.22rem;
            background: {surface_solid};
            border: 1px solid {border_col};
            box-shadow: {shadow_sm};
        }}
        .rc-bed-empty {{
            border-style: dashed !important;
            background: {micro_bg} !important;
        }}
        .rc-bed-id {{
            font-family: 'Inter', sans-serif;
            font-weight: 700;
            font-size: 0.88rem;
            color: {text_primary};
            font-variant-numeric: tabular-nums;
            white-space: nowrap;
            flex-shrink: 0;
        }}
        .rc-bed-meta {{
            font-size: 0.72rem;
            color: {text_muted};
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }}
        .rc-bed-status {{
            font-family: 'IBM Plex Mono', monospace;
            font-size: 0.71rem;
            font-weight: 600;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }}

        /* High-Density Clinical HTML Table */
        .rc-table-wrap {{
            width: 100%;
            overflow-x: auto;
            border: 1px solid {border_col};
            border-radius: 8px;
            background: {surface_solid};
            box-shadow: {shadow_sm};
        }}
        table.rc-table {{
            width: 100%;
            border-collapse: collapse;
            font-size: 0.82rem;
        }}
        table.rc-table th {{
            text-align: left;
            padding: 0.55rem 0.75rem;
            font-size: 0.70rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: {text_muted};
            background: {micro_bg};
            border-bottom: 1px solid {border_col};
            white-space: nowrap;
        }}
        table.rc-table td {{
            padding: 0.5rem 0.75rem;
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

        /* Clinical Workflow Stepper */
        .rc-stepper {{
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 0.5rem;
            margin: 0.45rem 0 0.85rem 0;
        }}
        .rc-step {{
            padding: 0.48rem 0.65rem;
            border-radius: 6px;
            font-size: 0.75rem;
            font-weight: 600;
            border: 1px solid {border_col};
            background: {micro_bg};
            color: {text_muted};
            text-align: center;
        }}
        .rc-step-done {{
            border-color: {"rgba(74, 222, 128, 0.4)" if is_dark else "#86EFAC"};
            background: {"rgba(22, 101, 52, 0.25)" if is_dark else "#DCFCE7"};
            color: {"#86EFAC" if is_dark else "#166534"};
        }}
        .rc-step-active {{
            border-color: {accent_border};
            background: {"rgba(44, 94, 138, 0.28)" if is_dark else "#EDF2F7"};
            color: {accent_fg};
        }}

        div[data-testid="stVerticalBlockBorderWrapper"] {{
            background: {card_bg};
            border-color: {border_col} !important;
            border-radius: 8px !important;
            box-shadow: {shadow_sm};
        }}
        .stTabs [data-baseweb="tab-list"] {{
            gap: 0.3rem;
            background: {tab_bg};
            padding: 0.25rem;
            border-radius: 7px;
            border: 1px solid {border_col};
        }}
        .stTabs [data-baseweb="tab"] {{
            border-radius: 5px;
            padding: 0.34rem 0.85rem;
            font-weight: 500;
            font-size: 0.84rem;
            color: {text_muted};
        }}
        .stTabs [aria-selected="true"] {{
            background: {tab_active_bg} !important;
            color: {tab_active_fg} !important;
            font-weight: 600 !important;
            box-shadow: {shadow_sm};
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_clinical_table(rows: list[dict[str, Any]], kdigo_stage_col: str | None = None) -> None:
    """Render WCAG-compliant Light/Dark adaptive HTML clinical table with tabular numerals."""
    if not rows:
        st.info(t_label("No records available.", "Nessun dato disponibile."))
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


def render_patient_selector(
    user: ClinicalUserAccount,
    dept_patients: list[PatientRecord],
    key_prefix: str,
    select_label: str = "Select Patient",
    search_label: str = "Find Patient (ID, Name, or Bed)",
) -> PatientRecord | None:
    """Shared inline search-by-ID/name + dropdown patient switcher positioned directly on clinical pages."""
    if not dept_patients or not user.identified_chart_access:
        return None

    active_pt = get_authorized_patient(user) or dept_patients[0]
    with st.container(border=True):
        s_col1, s_col2 = st.columns([1.25, 2.45], vertical_alignment="bottom")
        search_q = s_col1.text_input(
            search_label,
            placeholder="Search UHID, MIMIC ID, name, or bed...",
            key=f"{key_prefix}_patient_search",
        ).strip().lower()

        filtered_pts = [
            p
            for p in dept_patients
            if not search_q
            or search_q in p.uhid.lower()
            or search_q in p.display_name.lower()
            or search_q in p.bed_number.lower()
            or search_q in p.unit.lower()
            or search_q in p.primary_etiology.lower()
        ]
        if not filtered_pts:
            st.info(f"No authorized patients matching '{search_q}' in scope '{user.department_label}'. Showing all authorized patients.")
            filtered_pts = dept_patients

        opt_uhids = [p.uhid for p in filtered_pts]
        picker_key = f"{key_prefix}_patient_picker"
        last_key = f"_{key_prefix}_last_uhid"
        existing = st.session_state.get(picker_key)
        if existing not in opt_uhids:
            st.session_state[picker_key] = active_pt.uhid if active_pt.uhid in opt_uhids else opt_uhids[0]
        elif st.session_state.get(last_key) == existing and active_pt.uhid in opt_uhids:
            st.session_state[picker_key] = active_pt.uhid

        picker_kwargs = (
            {"index": opt_uhids.index(active_pt.uhid) if active_pt.uhid in opt_uhids else 0}
            if picker_key not in st.session_state
            else {}
        )
        chosen_uhid = s_col2.selectbox(
            select_label,
            options=opt_uhids,
            format_func=lambda u: next(
                (f"{p.bed_number} · {p.uhid} — {p.display_name}" for p in filtered_pts if p.uhid == u),
                u,
            ),
            key=picker_key,
            **picker_kwargs,
        )
        st.session_state[last_key] = chosen_uhid
        if chosen_uhid != active_pt.uhid:
            set_selected_uhid(chosen_uhid)
            st.rerun()

    chosen = next((p for p in dept_patients if p.uhid == chosen_uhid), active_pt)
    return chosen if can_access_patient(user, chosen) else None


def render_research_team_section() -> None:
    """Render Swiss editorial Research Advisory, Clinical Guidance & AI Research credits cleanly on homepage."""
    is_dark = get_ui_theme() == "Dark"
    link_color = "#93C5FD" if is_dark else "#1B4965"

    st.markdown(
        f"<div style='margin-top:1.15rem;margin-bottom:0.45rem;'>"
        f"<div style='font-size:1.02rem;font-weight:600;letter-spacing:-0.01em;'>"
        f"{t_label('Clinical Guides, Academic Contributors & AI Research', 'Guida Clinica, Collaboratori Accademici e Ricerca AI')}"
        f"</div>"
        f"<div style='font-size:0.78rem;opacity:0.74;'>"
        f"{t_label('Translational Nephrology, Critical Care Leadership & Computational Multi-Omics Research', 'Nefrologia Traslazionale, Terapia Intensiva e Ricerca Computazionale Multi-Omica')}"
        f"</div>"
        f"</div>",
        unsafe_allow_html=True,
    )

    g1, g2 = st.columns(2, gap="medium")
    with g1:
        with st.container(border=True):
            st.markdown(
                f"""
                <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:0.5rem;flex-wrap:wrap;">
                    <div>
                        <div style="font-size:0.96rem;font-weight:700;">Dr. Kumar Digvijay</div>
                        <div style="font-size:0.77rem;font-weight:600;opacity:0.82;">Supporting Researcher &amp; Clinical Guide</div>
                    </div>
                    <span class="rc-chip rc-chip-demo">IRRIV · Vicenza, Italy</span>
                </div>
                <div style="font-size:0.80rem;margin-top:0.45rem;line-height:1.45;">
                    <strong>IRRIV Fellow — Critical Care Nephrology</strong><br/>
                    International Renal Research Institute of Vicenza (IRRIV), Vicenza, Italy (2018–Present)
                </div>
                <div style="font-size:0.77rem;opacity:0.8;margin-top:0.35rem;">
                    Kidney Transplantation · Extracellular Vesicles · Renal Biomarkers · AKI &amp; CKD · Precision Nephrology
                </div>
                <div style="font-size:0.78rem;margin-top:0.45rem;">
                    <a href="https://kumardigvijay.com/" target="_blank" rel="noopener noreferrer" style="color:{link_color};font-weight:600;text-decoration:none;">
                        Translational Nephrology &amp; Biomarker Research (kumardigvijay.com) ↗
                    </a>
                </div>
                """,
                unsafe_allow_html=True,
            )

    with g2:
        with st.container(border=True):
            st.markdown(
                f"""
                <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:0.5rem;flex-wrap:wrap;">
                    <div>
                        <div style="font-size:0.96rem;font-weight:700;">Dr. Tapas Kumar Sahoo</div>
                        <div style="font-size:0.77rem;font-weight:600;opacity:0.82;">Supporting Clinical Guide</div>
                    </div>
                    <span class="rc-chip rc-chip-demo">Critical Care Leadership</span>
                </div>
                <div style="font-size:0.80rem;margin-top:0.45rem;line-height:1.45;">
                    <strong>Associate Director &amp; Head, Critical Care</strong><br/>
                    Medanta Ranchi — Center for Excellence in Critical Care
                </div>
                <div style="font-size:0.77rem;opacity:0.8;margin-top:0.35rem;">
                    General Secretary, NephroCritical Care Society · Director, 360Critical Care · Educational Leadership &amp; Clinical Reformer
                </div>
                <div style="font-size:0.78rem;margin-top:0.45rem;">
                    <a href="https://www.linkedin.com/in/dr-tapas-kumar-sahoo-52854a26/" target="_blank" rel="noopener noreferrer" style="color:{link_color};font-weight:600;text-decoration:none;">
                        LinkedIn Profile ↗
                    </a>
                </div>
                """,
                unsafe_allow_html=True,
            )

    with st.container(border=True):
        st.markdown(
            f"""
            <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap;margin-bottom:0.4rem;">
                <div>
                    <span style="font-size:0.96rem;font-weight:700;">Shubham Jha</span>
                    <span style="font-size:0.79rem;font-weight:600;opacity:0.82;margin-left:0.45rem;">
                        AI Data Scientist &amp; Multi-Omics Specialist
                    </span>
                </div>
                <a href="https://www.linkedin.com/in/shubhamjha369/" target="_blank" rel="noopener noreferrer" style="color:{link_color};font-size:0.78rem;font-weight:600;text-decoration:none;">
                    LinkedIn Profile ↗
                </a>
            </div>
            """,
            unsafe_allow_html=True,
        )
        r_ind, r_col = st.columns(2, gap="medium")
        with r_ind:
            st.markdown(
                """
                <div style="font-size:0.74rem;font-weight:700;text-transform:uppercase;letter-spacing:0.05em;opacity:0.72;margin-bottom:0.25rem;">
                    Independent Research (Manuscripts in Preparation)
                </div>
                <ul style="font-size:0.78rem;line-height:1.45;margin:0;padding-left:1.1rem;">
                    <li><strong>OncoResolve:</strong> Leakage-Free, Calibrated Cross-Platform Breast Cancer Subtyping via Sparse Regularized Machine Learning for Target Prioritization and CRISPR Dependency Validation.</li>
                    <li style="margin-top:0.22rem;"><strong>OncoResolve-Temporal:</strong> Multi-Endpoint Survival Dynamics, Time-Dependent Discrimination, and Instantaneous Hazard Trajectories in Breast Cancer Transcriptomics.</li>
                    <li style="margin-top:0.22rem;"><strong>OncoResolve-Liver:</strong> Leakage-Free Transcriptomic Subtyping, Prognostic Risk Scoring, and Functional Vulnerability Profiling in Hepatocellular Carcinoma.</li>
                </ul>
                """,
                unsafe_allow_html=True,
            )
        with r_col:
            st.markdown(
                """
                <div style="font-size:0.74rem;font-weight:700;text-transform:uppercase;letter-spacing:0.05em;opacity:0.72;margin-bottom:0.25rem;">
                    Collaborative Clinical Biomarker Research
                </div>
                <div style="font-size:0.78rem;line-height:1.48;">
                    <strong>Machine Learning-Derived Six-Analyte Panel and Circulating Novel Biomarker for Anti-PD-1 Response Prediction in Advanced Non-Small Cell Lung Cancer</strong><br/>
                    <span style="opacity:0.84;">
                        Department of Biotechnology &amp; Research, Sir Ganga Ram Hospital (SGRH) — conducted in collaboration with and under the guidance of
                        <strong>Dr. Shyam Aggrawal</strong> (Head of Medical Oncology, SGRH) and <strong>Dr. Kriti Jain</strong> (Senior Research Scientist, SGRH).
                    </span>
                </div>
                """,
                unsafe_allow_html=True,
            )


def render_login_portal() -> None:
    inject_clinical_theme()
    init_storage()
    st.markdown(
        """
        <div class="rc-topbar">
            <div>
                <div class="rc-title">RenalCare Clinical Decision Support</div>
                <div class="rc-sub">Department-Scoped Nephrology, Critical Care &amp; Renal Research Platform</div>
            </div>
            <div class="rc-chip-row">
                <span class="rc-chip rc-chip-demo">GDPR PSEUDONYMIZED COHORTS</span>
                <span class="rc-chip">CLINICAL RESEARCH EDITION</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    left, right = st.columns([0.95, 1.55], gap="large")
    with left:
        with st.container(border=True):
            st.markdown(f"#### {t_label('Institutional Sign In', 'Accesso Istituzionale')}")
            with st.form("rbac_login_form"):
                username = st.text_input("Staff Identifier", placeholder="e.g. dr_mehta")
                pin = st.text_input("Access PIN", type="password", placeholder="••••")
                submitted = st.form_submit_button("Sign In", type="primary", icon=":material/login:", width="stretch")
                if submitted:
                    user = authenticate_user(username, pin)
                    if user is None:
                        st.error("Invalid credentials.")
                    else:
                        set_authenticated_user(user)
                        log_audit_event(user.role, "RBAC_LOGIN", "SYSTEM", f"Signed in as {user.username} ({user.clearance_level} · {user.department_label}).", "IMS / COP")
                        st.rerun()

            st.caption(
                "Decision-support & clinical research environment (non-SaMD). "
                "Evaluation datasets follow GDPR pseudonymization over PhysioNet MIMIC-IV v2.2 & UCI CKD cohorts."
            )

    with right:
        with st.container(border=True):
            st.markdown("#### Clinical & Quality Evaluation Roles")
            accounts = list_demo_accounts()
            clinical_accts = [a for a in accounts if a.role != "Developer / System Admin"]
            dev_accts = [a for a in accounts if a.role == "Developer / System Admin"]
            cols = st.columns(2)
            for idx, acct in enumerate(clinical_accts):
                with cols[idx % 2]:
                    with st.container(border=True):
                        st.markdown(
                            f"<div style='display:flex;justify-content:space-between;align-items:center;'>"
                            f"<strong style='font-size:0.9rem;'>{html.escape(acct.display_name)}</strong>"
                            f"<span class='rc-chip rc-chip-lvl'>{acct.clearance_level}</span>"
                            f"</div>"
                            f"<div style='font-size:0.79rem;font-weight:600;margin-top:0.12rem;'>{html.escape(acct.role)}</div>"
                            f"<div style='font-size:0.74rem;opacity:0.78;margin:0.15rem 0 0.45rem 0;'>"
                            f"{html.escape(acct.department_label)} · <code>{acct.username}</code> / <code>{acct.demo_pin_hint}</code>"
                            f"</div>",
                            unsafe_allow_html=True,
                        )
                        if st.button(f"Sign in · {acct.staff_title}", key=f"quick_login_{acct.username}", width="stretch"):
                            set_authenticated_user(acct)
                            log_audit_event(acct.role, "RBAC_DEMO_LOGIN", "SYSTEM", f"Demo login as {acct.username} ({acct.clearance_level} · {acct.department_label}).", "IMS / COP")
                            st.rerun()

            if dev_accts:
                with st.expander("System Engineering & API Administration"):
                    for acct in dev_accts:
                        st.markdown(
                            f"**{html.escape(acct.display_name)}** · `{acct.username}` / PIN `{acct.demo_pin_hint}` — "
                            f"{html.escape(acct.department_label)} (zero access to patient charts)"
                        )
                        if st.button(f"Sign in · {acct.staff_title}", key=f"quick_login_{acct.username}", width="stretch"):
                            set_authenticated_user(acct)
                            log_audit_event(acct.role, "RBAC_DEMO_LOGIN", "SYSTEM", f"Developer login as {acct.username}.", "IMS")
                            st.rerun()

    render_research_team_section()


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
            <div class="rc-dossier" style="border-left-color:#B91C1C;max-width:680px;margin:2rem auto;">
                <div class="rc-kpi-label" style="color:#B91C1C;">403 · ROLE &amp; DEPARTMENT CLEARANCE BOUNDARY</div>
                <div class="rc-kpi-val" style="font-size:1.3rem;">Access Restricted</div>
                <div style="font-size:0.88rem;margin-top:0.35rem;">
                    Signed in as <strong>{html.escape(user.display_name)}</strong>
                    (<code>{user.clearance_level}</code> · {html.escape(user.role)} · {html.escape(user.department_label)}).
                    This account does not hold authorization for <code>{html.escape(page_key)}</code>.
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
    """Semantic KDIGO status badge pairing distinct geometric glyph + text + WCAG contrast."""
    is_dark = get_ui_theme() == "Dark"
    if stage is None:
        bg, fg, bd = ("rgba(156,163,175,0.16)", "#D1D5DB", "rgba(156,163,175,0.38)") if is_dark else ("#F3F4F6", "#374151", "#D1D5DB")
        return f'<span class="rc-pill" style="background:{bg};color:{fg};border:1px solid {bd};">○ Incomplete</span>'
    if stage == 3:
        bg, fg, bd = ("rgba(185,28,28,0.22)", "#FCA5A5", "rgba(248,113,113,0.45)") if is_dark else ("#FEE2E2", "#991B1B", "#FCA5A5")
        return f'<span class="rc-pill" style="background:{bg};color:{fg};border:1px solid {bd};">◆ Stage 3 AKI</span>'
    if stage == 2:
        bg, fg, bd = ("rgba(180,83,9,0.22)", "#FCD34D", "rgba(251,191,36,0.45)") if is_dark else ("#FEF3C7", "#92400E", "#FCD34D")
        return f'<span class="rc-pill" style="background:{bg};color:{fg};border:1px solid {bd};">▲ Stage 2 AKI</span>'
    if stage == 1:
        bg, fg, bd = ("rgba(30,64,175,0.24)", "#93C5FD", "rgba(96,165,250,0.45)") if is_dark else ("#DBEAFE", "#1E40AF", "#93C5FD")
        return f'<span class="rc-pill" style="background:{bg};color:{fg};border:1px solid {bd};">● Stage 1 AKI</span>'
    bg, fg, bd = ("rgba(22,101,52,0.24)", "#86EFAC", "rgba(74,222,128,0.42)") if is_dark else ("#DCFCE7", "#166534", "#86EFAC")
    return f'<span class="rc-pill" style="background:{bg};color:{fg};border:1px solid {bd};">✓ Stable</span>'


def render_page_header(
    title: str,
    subtitle: str = "",
    show_refs_popover: bool = False,
    data_badge: str = "PSEUDONYMIZED COHORT",
) -> None:
    inject_clinical_theme()
    user = get_current_user()
    safe_title = html.escape(title)
    safe_sub = html.escape(subtitle)

    if user is not None:
        user_chips = (
            f"<span class='rc-chip rc-chip-lvl'>{html.escape(user.clearance_level)} · {html.escape(user.department_label)}</span>"
            f"<span class='rc-chip'>{html.escape(user.display_name)}</span>"
        )
    else:
        user_chips = "<span class='rc-chip'>Unauthenticated</span>"

    if show_refs_popover:
        h_left, h_right = st.columns([5.3, 1.0], vertical_alignment="bottom")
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
                    <span class="rc-chip rc-chip-demo">{html.escape(data_badge)}</span>
                    {user_chips}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    if show_refs_popover and h_right is not None:
        with h_right:
            with st.popover("References", icon=":material/menu_book:", width="stretch"):
                st.caption("Clinical Decision Support (Non-SaMD) · Validated Equations & Guidelines")
                for src in load_renal_drug_reference().get("metadata", {}).get("sources", []):
                    st.markdown(f"- **{src.get('title', '')}** ({src.get('organization', '')})")


def render_metric_card(label: str, value_str: str, helper: str = "", accent: str = "#1B4965") -> None:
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
        "1 · Document Scan & Quality",
        "2 · Knowledge Graph & Guardrails",
        "3 · Clinician Verification (HITL)",
        "4 · Audited Chart Record",
    ]
    blocks = []
    for idx, label in enumerate(labels, start=1):
        cls = "rc-step rc-step-done" if idx < active_step else ("rc-step rc-step-active" if idx == active_step else "rc-step")
        blocks.append(f'<div class="{cls}">{html.escape(label)}</div>')
    st.markdown(f'<div class="rc-stepper">{"".join(blocks)}</div>', unsafe_allow_html=True)
