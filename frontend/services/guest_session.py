"""Keep guest credentials only in the current Streamlit session."""
import time

import requests
import streamlit as st

from frontend.services import api_client


def credentials() -> dict:
    if st.session_state.get('access_token'):
        return {'access_token': st.session_state['access_token']}
    session = st.session_state.get('guest_session')
    if not session or session['expires_at'] <= time.time() + 5:
        session = api_client.create_guest_session()
        st.session_state['guest_session'] = session
    return {'guest_token': session['guest_token']}


def call_as_visitor(operation, **kwargs):
    """Recover once after a backend restart without replaying completed work."""
    try:
        return operation(**kwargs, **credentials())
    except requests.HTTPError as exc:
        if (st.session_state.get('access_token') or exc.response is None
                or exc.response.status_code != 401
                or exc.response.headers.get('X-Guest-Session-Expired') != 'true'):
            raise
        # The backend rejects this token before parsing/inference/PDF rendering.
        st.session_state.pop('guest_session', None)
        return operation(**kwargs, **credentials())
