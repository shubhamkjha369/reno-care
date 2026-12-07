"""Restrained institutional sidebar with role clearance scoping and Light/Dark appearance selector."""

from __future__ import annotations

import html
import streamlit as st

from components.ui_helpers import (
    get_current_user,
    get_ui_locale,
    get_ui_theme,
    logout_user,
)
from integrations.abdm_simulator import get_integration_status
from services.auth_service import PageKey, has_action_permission, has_page_access
from services.patient_service import init_storage

_NAV_ITEMS: list[tuple[PageKey, str, str, str]] = [
    ("overview", "app.py", "Overview", ":material/space_dashboard:"),
    ("icu_board", "pages/01_ICU_Kidney_Board.py", "Ward & Beds", ":material/grid_view:"),
    ("patient_chart", "pages/02_Patient_Renal_Chart.py", "Patient Chart", ":material/monitoring:"),
    ("rrt_drugs", "pages/03_RRT_and_Drug_Guardrails.py", "RRT & Meds", ":material/medication:"),
    ("ocr_hitl", "pages/04_OCR_and_Agent_Intake.py", "OCR + HITL", ":material/document_scanner:"),
    ("ckd_transplant", "pages/05_Post_AKI_CKD_and_Transplant.py", "CKD & Transplant", ":material/biotech:"),
    ("interoperability", "pages/06_Interoperability_and_n8n.py", "Interoperability", ":material/hub:"),
    ("nabh_audit", "pages/07_Reports_and_NABH_Audit.py", "Quality & Audit", ":material/fact_check:"),
]


def render_shared_sidebar(active_page: PageKey | None = None) -> None:
    """Render minimal institutional navigation scoped strictly to authenticated clearance."""
    init_storage()
    user = get_current_user()
    current_theme = get_ui_theme()
    current_locale = get_ui_locale()

    with st.sidebar:
        st.markdown(
            """
            <div style="margin-bottom:0.45rem;">
                <div style="font-size:1.15rem;font-weight:700;letter-spacing:-0.02em;">RenalCare Clinical</div>
                <div style="font-size:0.69rem;opacity:0.68;letter-spacing:0.05em;text-transform:uppercase;">Nephrology Decision Support</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        col_th, col_loc = st.columns([1.18, 1.0], gap="small")
        with col_th:
            chosen_theme = st.segmented_control(
                "Appearance",
                options=["Light", "Dark"],
                default=current_theme,
                key="sidebar_theme_mode",
                label_visibility="collapsed",
            )
            if chosen_theme and chosen_theme != st.session_state.get("ui_theme"):
                st.session_state["ui_theme"] = chosen_theme
                st.rerun()
        with col_loc:
            chosen_loc = st.segmented_control(
                "Language",
                options=["EN", "IT"],
                default=current_locale,
                key="sidebar_locale_mode",
                label_visibility="collapsed",
            )
            if chosen_loc and chosen_loc != st.session_state.get("ui_locale"):
                st.session_state["ui_locale"] = chosen_loc
                st.rerun()

        if user is None:
            st.caption("Authentication required for clinical modules.")
            return

        st.markdown(
            f"""
            <div class="rc-kpi" style="padding:0.6rem 0.72rem;margin:0.45rem 0 0.55rem 0;">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:0.35rem;">
                    <strong style="font-size:0.86rem;">{html.escape(user.display_name)}</strong>
                    <span class="rc-chip rc-chip-lvl">{user.clearance_level}</span>
                </div>
                <div style="font-size:0.76rem;font-weight:600;margin-top:0.12rem;">{html.escape(user.role)}</div>
                <div style="font-size:0.71rem;opacity:0.72;margin-top:0.08rem;">{html.escape(user.department_label)}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if st.button("Sign Out / Switch User", key="sidebar_logout_btn", icon=":material/logout:", width="stretch"):
            logout_user()
            st.rerun()

        st.divider()
        st.caption("CLINICAL MODULES" if user.role != "Developer / System Admin" else "DEVELOPER MODULES")
        for page_key, file_path, label, icon in _NAV_ITEMS:
            if has_page_access(user, page_key):
                btn_type = "primary" if active_page == page_key else "secondary"
                if st.button(label, key=f"nav_{page_key}", icon=icon, type=btn_type, width="stretch"):
                    st.switch_page(file_path)

        if not user.identified_chart_access and user.allowed_units:
            st.divider()
            st.caption("Pseudonymized quality governance scope (GDPR; individual charts restricted).")

        if has_action_permission(user, "manage_integrations"):
            st.divider()
            with st.popover("Dev Settings & Status", icon=":material/tune:", width="stretch"):
                st.caption("Developer-Only Integration & Data Controls")
                statuses = get_integration_status()
                for key, info in statuses.items():
                    label = key.replace("_", " ").upper()
                    badge = "Configured" if "Configured" in info["status"] else "Unconfigured"
                    st.markdown(f"**{label}** · `{badge}`")
                st.divider()
                if st.button("Reset Showcase Dataset", key="reset_demo_seed_btn", icon=":material/refresh:", width="stretch"):
                    init_storage(force_reset=True)
                    st.success("Open clinical cohort restored.")
                    st.rerun()
