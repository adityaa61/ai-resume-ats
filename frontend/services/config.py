"""Shared settings for local .env files and Streamlit Community Cloud secrets."""
import os
from pathlib import Path

from dotenv import load_dotenv
import streamlit as st


load_dotenv(Path(__file__).resolve().parents[2] / '.env')


def get_setting(key: str, section: str = '', section_key: str = '') -> str:
    """Prefer environment variables, then flat secrets, then legacy sections."""
    value = os.getenv(key, '').strip()
    if value:
        return value
    try:
        value = st.secrets.get(key, '')
        if not value and section:
            value = st.secrets.get(section, {}).get(section_key or key, '')
        return str(value).strip() if value else ''
    except (KeyError, FileNotFoundError, AttributeError):
        return ''
