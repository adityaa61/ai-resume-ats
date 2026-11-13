from typing import Any, Dict, List
import streamlit as st


def display_strengths(strengths: List[str]) -> None:
    st.markdown("### 💪 Strengths")
    if not strengths:
        st.info("Keep improving your resume to unlock strengths!")
        return
    for item in strengths:
        st.markdown(f"- {item}")


def display_critical_issues(analysis: Dict[str, Any]) -> None:
    critical = analysis.get("critical_issues") or []
    feedback = analysis.get('detailed_feedback') or []
    if not critical:
        critical = [item.get('issue_title', '') for item in feedback
                    if (item.get('severity_level') or '').lower() in ('critical', 'high')]
    summary = [item for item in analysis.get('issues_summary') or [] if item not in critical]

    if not critical:
        st.success("### ✅ No Critical Issues Found!")
        st.markdown("Your resume doesn't have any urgent issues. Nice work.")
    else:
        st.markdown("### 🚨 Critical Issues")
        st.error("These issues should be addressed first for better ATS performance.")
        for item in critical:
            st.markdown(f"- {item}")

    extra = [s for s in summary if s not in critical]
    if extra:
        with st.expander("📋 Additional flagged items", expanded=False):
            for item in extra:
                st.markdown(f"- {item}")
