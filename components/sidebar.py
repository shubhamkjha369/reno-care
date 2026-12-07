"""Department-scoped sidebar: dynamic RBAC nav, Dark/Light mode toggle, scoped patient picker."""

from __future__ import annotations

import html
import streamlit as st

from components.ui_helpers import (
    get_current_user,
    get_department_patients,
    get_selected_uhid,
    get_ui_theme,
    live_waveform_svg,
    logout_user,
    set_selected_uhid,
)
from integrations.abdm_simulator import get_integration_status
from services.auth_service import PageKey, has_action_permission, has_page_access
from services.patient_service import init_storage

_NAV_ITEMS: list[tuple[PageKey, str, str, str]] = [
    ("overview", "app.py", "Overview", ":material/space_dashboard:"),
    ("icu_board", "pages/01_ICU_Kidney_Board.py", "ICU Board", ":material/grid_view:"),
    ("patient_chart", "pages/02_Patient_Renal_Chart.py", "Patient Chart", ":material/monitoring:"),
    ("rrt_drugs", "pages/03_RRT_and_Drug_Guardrails.py", "RRT & Meds", ":material/medication:"),
    ("ocr_hitl", "pages/04_OCR_and_Agent_Intake.py", "OCR + HITL", ":material/document_scanner:"),
    ("ckd_transplant", "pages/05_Post_AKI_CKD_and_Transplant.py", "CKD & Transplant", ":material/biotech:"),
    ("interoperability", "pages/06_Interoperability_and_n8n.py", "Interoperability", ":material/hub:"),
    ("nabh_audit", "pages/07_Reports_and_NABH_Audit.py", "NABH Audit", ":material/fact_check:"),
]


def render_shared_sidebar(active_page: PageKey | None = None) -> None:
    """Render sidebar strictly scoped to authenticated user's department, plus live Dark/Light mode."""
    init_storage()
    user = get_current_user()
    current_theme = get_ui_theme()

    with st.sidebar:
        st.markdown(
            f"""
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.25rem;">
                <div>
                    <div style="font-family:'Space Grotesk',sans-serif;font-size:1.22rem;font-weight:700;letter-spacing:-0.02em;">
                        RenalCare <span style="color:#06B6D4;">OS</span>
                    </div>
                    <div style="font-size:0.70rem;opacity:0.65;">DEPARTMENT RBAC WORKSPACE</div>
                </div>
                {live_waveform_svg("#06B6D4", 56, 20)}
            </div>
            """,
            unsafe_allow_html=True,
        )

        chosen_theme = st.segmented_control(
            "Appearance",
            options=["Dark", "Light"],
            default=current_theme,
            key="sidebar_theme_mode",
            label_visibility="collapsed",
        )
        if chosen_theme and chosen_theme != st.session_state.get("ui_theme"):
            st.session_state["ui_theme"] = chosen_theme
            st.rerun()

        if user is None:
            st.caption("Sign in required to access clinical modules.")
            return

        st.markdown(
            f"""
            <div style="background:rgba(6,182,212,0.08);border:1px solid rgba(6,182,212,0.28);border-radius:10px;padding:0.6rem 0.75rem;margin:0.45rem 0 0.65rem 0;">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                    <strong style="font-size:0.88rem;">{html.escape(user.display_name)}</strong>
                    <span class="rc-chip rc-chip-lvl">{user.clearance_level}</span>
                </div>
                <div style="font-size:0.76rem;color:#06B6D4;font-weight:600;margin-top:0.1rem;">{html.escape(user.role)}</div>
                <div style="font-size:0.72rem;opacity:0.75;margin-top:0.1rem;">Scope: {html.escape(user.department_label)}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if st.button("Sign Out / Switch User", key="sidebar_logout_btn", icon=":material/logout:", width="stretch"):
            logout_user()
            st.rerun()

        st.divider()
        st.caption("ASSIGNED MODULES")
        for page_key, file_path, label, icon in _NAV_ITEMS:
            if has_page_access(user, page_key):
                btn_type = "primary" if active_page == page_key else "secondary"
                if st.button(label, key=f"nav_{page_key}", icon=icon, type=btn_type, width="stretch"):
                    st.switch_page(file_path)

        dept_patients = get_department_patients(user)
        if user.identified_chart_access and dept_patients:
            st.divider()
            valid_ids = [p.uhid for p in dept_patients]
            current_uhid = get_selected_uhid(dept_patients)
            sb_existing = st.session_state.get("sidebar_patient_select")
            if sb_existing in valid_ids and st.session_state.get("_sidebar_last_uhid") != sb_existing:
                current_uhid = sb_existing
                set_selected_uhid(sb_existing)
            elif current_uhid in valid_ids:
                st.session_state["sidebar_patient_select"] = current_uhid

            labels = {p.uhid: f"{p.bed_number} · {p.display_name}" for p in dept_patients}
            sb_kwargs = (
                {"index": valid_ids.index(current_uhid) if current_uhid in labels else 0}
                if "sidebar_patient_select" not in st.session_state
                else {}
            )
            chosen_uhid = st.selectbox(
                f"Patient ({user.department_label})",
                options=valid_ids,
                format_func=lambda u: labels.get(u, u),
                key="sidebar_patient_select",
                **sb_kwargs,
            )
            st.session_state["_sidebar_last_uhid"] = chosen_uhid
            set_selected_uhid(chosen_uhid)
        elif not user.identified_chart_access and user.allowed_units:
            st.divider()
            st.caption("De-identified quality governance scope (patient bedside charts hidden).")

        if has_action_permission(user, "manage_integrations"):
            st.divider()
            with st.popover("Dev Settings & Status", icon=":material/tune:", width="stretch"):
                st.caption("Developer-Only Integration & Data Controls")
                statuses = get_integration_status()
                for key, info in statuses.items():
                    label = key.replace("_", " ").upper()
                    badge = "🟢 Ready" if "Configured" in info["status"] else "⚪ Unconfigured"
                    st.markdown(f"**{label}** · {badge}")
                st.divider()
                if st.button("Reset Showcase Dataset", key="reset_demo_seed_btn", icon=":material/refresh:", width="stretch"):
                    init_storage(force_reset=True)
                    st.success("Open showcase dataset restored.")
                    st.rerun()
