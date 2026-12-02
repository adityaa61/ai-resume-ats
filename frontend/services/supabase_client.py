import logging
from typing import Any, Dict
import httpx
import streamlit as st
from supabase import Client, create_client

from frontend.services.config import get_setting

logger = logging.getLogger('ats_resume_scorer')

_SIGNUP_UNAVAILABLE = 'Account signup is temporarily unavailable. Please try again later.'


def _secret(key: str, section: str = 'supabase') -> str:
    return get_setting(key, section)


SUPABASE_URL = _secret('SUPABASE_URL')
SUPABASE_ANON_KEY = _secret('SUPABASE_ANON_KEY')
ENABLE_GOOGLE_AUTH = _secret('ENABLE_GOOGLE_AUTH').strip().lower() in ('1', 'true', 'yes')

OAUTH_REDIRECT_URL = (
    _secret('AUTH_REDIRECT_URL')
    or _secret('redirect_uri', 'google_oauth')
    or 'http://localhost:8501'
)


def _missing_config() -> str | None:
    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        return 'Supabase is not configured — set SUPABASE_URL and SUPABASE_ANON_KEY in .env or .streamlit/secrets.toml'
    return None


def get_client() -> Client | None:
    """Keep auth and PKCE state within this browser session, not across users."""
    if _missing_config():
        return None
    if '_supabase_client' not in st.session_state:
        st.session_state['_supabase_client'] = create_client(SUPABASE_URL, SUPABASE_ANON_KEY)
    return st.session_state['_supabase_client']


def _session_dict(session, user) -> Dict[str, Any]:
    return {
        'access_token':  session.access_token,
        'refresh_token': session.refresh_token,
        'user_id':       user.id,
        'email':         user.email,
    }


def _temporary_auth_error(exc: Exception) -> bool:
    """A service outage does not mean the user's session was revoked."""
    status = getattr(exc, 'status', None)
    return (
        isinstance(exc, httpx.RequestError)
        or getattr(exc, 'name', '') in ('AuthRetryableError', 'AuthRetryableFetchError')
        or (isinstance(status, int) and (status >= 500 or status == 429))
    )


def sync_auth_session() -> bool:
    """Use the SDK's refreshed access token for subsequent backend requests."""
    if not st.session_state.get('access_token'):
        return False
    try:
        client = get_client()
        if client is None:
            raise RuntimeError('Authentication is not configured')
        session = client.auth.get_session()
        if session is None and st.session_state.get('refresh_token'):
            session = client.auth.refresh_session(st.session_state['refresh_token']).session
        if session is None:
            raise RuntimeError('No active session')
        current = _session_dict(session, session.user)
        current['user_email'] = current.pop('email')
        st.session_state.update(current)
        return True
    except Exception as exc:
        logger.warning('Session refresh failed: %s', type(exc).__name__)
        if _temporary_auth_error(exc):
            # Retain tokens and private state so the next rerun can retry.
            return True
        for key in ('access_token', 'refresh_token', 'user_id', 'user_email'):
            st.session_state[key] = None
        for key in ('_supabase_client', 'scorer_analysis', 'scorer_pdf_bytes',
                    'resume_upload', 'jd_upload', 'jd_text', 'signin_pw',
                    'signup_pw', 'signup_pw_confirm'):
            st.session_state.pop(key, None)
        st.session_state['auth_error'] = 'Your session has expired. Please sign in again.'
        return False


def sign_in_with_password(email: str, password: str) -> Dict[str, Any]:
    email = email.strip()
    if not email or not password:
        return {'error': 'Please enter your email address and password.'}
    err = _missing_config()
    if err:
        return {'error': err}
    try:
        resp = get_client().auth.sign_in_with_password(
            {'email': email, 'password': password}
        )
        if not resp.session or not resp.user:
            return {'error': 'Invalid credentials'}
        return _session_dict(resp.session, resp.user)
    except Exception as exc:
        logger.warning(f'sign_in_with_password failed: {exc}')
        return {'error': _humanize(exc)}


def sign_up_with_password(email: str, password: str) -> Dict[str, Any]:
    email = email.strip()
    if not email:
        return {'error': 'Please enter your email address.'}
    if len(password) < 6:
        return {'error': 'Password must be at least 6 characters.'}
    err = _missing_config()
    if err:
        return {'error': err}
    try:
        # Supabase controls email delivery. Refuse to create an account while
        # confirmation is enabled instead of inadvertently sending an email.
        settings = httpx.get(
            f"{SUPABASE_URL.rstrip('/')}/auth/v1/settings",
            headers={'apikey': SUPABASE_ANON_KEY},
            timeout=10,
        )
        settings.raise_for_status()
        if settings.json().get('mailer_autoconfirm') is not True:
            logger.error(
                'Password signup blocked: turn Confirm email OFF in Supabase '
                'Authentication > Sign In / Providers > Email.'
            )
            return {'error': _SIGNUP_UNAVAILABLE}
        resp = get_client().auth.sign_up({
            'email': email,
            'password': password,
        })
        if resp.session and resp.user:
            return _session_dict(resp.session, resp.user)
        if resp.user:
            return {'error': 'Your account could not be signed in. Please try signing in with your email and password.'}
        return {'error': 'Sign-up failed'}
    except Exception as exc:
        logger.warning(f'sign_up failed: {exc}')
        return {'error': _humanize(exc)}


def google_oauth_url() -> Dict[str, Any]:
    err = _missing_config()
    if err:
        return {'error': err}
    try:
        resp = get_client().auth.sign_in_with_oauth({
            'provider': 'google',
            'options': {'redirect_to': OAUTH_REDIRECT_URL},
        })
        return {'url': resp.url}
    except Exception as exc:
        logger.warning(f'oauth url generation failed: {exc}')
        return {'error': _humanize(exc)}


def exchange_code_for_session(auth_code: str) -> Dict[str, Any]:
    """Called once after the OAuth provider redirects back with `?code=...`."""
    err = _missing_config()
    if err:
        return {'error': err}
    client = get_client()
    try:
        resp = client.auth.exchange_code_for_session({
            'auth_code': auth_code,
            'redirect_to': OAUTH_REDIRECT_URL,
        })
        if not resp.session or not resp.user:
            return {'error': 'OAuth exchange returned no session'}
        return _session_dict(resp.session, resp.user)
    except Exception as exc:
        logger.warning(f'exchange_code_for_session failed: {exc}')
        return {'error': _humanize(exc)}


def sign_out() -> None:
    if _missing_config():
        return
    try:
        get_client().auth.sign_out()
    except Exception as exc:
        logger.warning(f'sign_out failed: {exc}')
    finally:
        st.session_state.pop('_supabase_client', None)


def _humanize(exc: Exception) -> str:
    msg = str(exc)
    code = getattr(exc, 'code', None)
    messages = {
        'otp_expired': 'This sign-in link is no longer valid. Please sign in with your email and password.',
        'email_not_confirmed': 'This account is not ready to sign in. Please contact support.',
        'invalid_credentials': 'Wrong email or password',
        'email_address_invalid': 'Please enter a valid email address.',
        'over_email_send_rate_limit': _SIGNUP_UNAVAILABLE,
        'over_request_rate_limit': 'Too many attempts. Please wait before trying again.',
        'signup_disabled': 'New account registration is currently disabled.',
        'email_provider_disabled': 'Email sign-in is currently disabled.',
        'bad_code_verifier': 'This sign-in link could not be completed. Please sign in with your email and password.',
        'flow_state_not_found': 'This sign-in link is no longer valid. Try signing in again.',
        'flow_state_expired': 'This sign-in link has expired. Try signing in again.',
    }
    if code in messages:
        return messages[code]
    if _temporary_auth_error(exc) or isinstance(exc, httpx.HTTPStatusError):
        return 'Authentication is temporarily unavailable. Please try again shortly.'
    # supabase errors arrive as "<status>: {json blob}" — surface the human bit
    if 'email not confirmed' in msg.lower():
        return messages['email_not_confirmed']
    if 'invalid_grant' in msg.lower() or 'invalid login' in msg.lower():
        return 'Wrong email or password'
    if 'user already registered' in msg.lower() or 'already been registered' in msg.lower():
        return 'An account with this email already exists — try signing in'
    if 'password should be at least' in msg.lower():
        return 'Password too short (Supabase default is 6 characters)'
    return msg
