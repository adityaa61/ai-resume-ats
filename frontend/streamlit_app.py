import streamlit as st
import sys
from pathlib import Path

# Put the repo root on sys.path so `from frontend.views import ...` resolves
# regardless of the directory streamlit was launched from.
sys.path.insert(0, str(Path(__file__).parent.parent))

# Configure page
st.set_page_config(
    page_title="ATS Resume Scorer",
    page_icon="🎯",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Auth state. Populated by Supabase sign-in / sign-up / OAuth.
# All four are None when signed out, all four are set when signed in.
for key, default in [
    ("access_token", None),
    ("refresh_token", None),
    ("user_id", None),       # Supabase auth user id (uuid); also used by api_client
    ("user_email", None),
    ("auth_error", None),
]:
    if key not in st.session_state:
        st.session_state[key] = default

from frontend.services import supabase_client

if st.session_state.access_token:
    supabase_client.sync_auth_session()

# Handle rejected OAuth callbacks and old email links without requesting email.
if not st.session_state.access_token and (
    'error' in st.query_params or 'error_code' in st.query_params
):
    st.session_state.auth_error = (
        'This sign-in link could not be completed. Please sign in with your email and password.'
    )
    for key in ('error', 'error_code', 'error_description', 'code'):
        st.query_params.pop(key, None)

# Exchange successful OAuth callback codes once.
if (
    not st.session_state.access_token
    and "code" in st.query_params
):
    from frontend.services import supabase_client
    result = supabase_client.exchange_code_for_session(st.query_params["code"])

    # Clear the one-time code while retaining unrelated query parameters.
    st.query_params.pop('code', None)
    if "error" in result:
        st.session_state.auth_error = f"Sign-in failed: {result['error']}"
    else:
        st.session_state.access_token  = result["access_token"]
        st.session_state.refresh_token = result["refresh_token"]
        st.session_state.user_id       = result["user_id"]
        st.session_state.user_email    = result["email"]
        st.rerun()

#Load custom CSS
def load_css():
    try:
        css_path = Path(__file__).parent / 'assets' / 'styles.css'
        with open(css_path, 'r', encoding='utf-8') as f:
            return f'<style>{f.read()}</style>'
    except FileNotFoundError:
        return ''

st.markdown(load_css(), unsafe_allow_html=True)

# Initialize session state for view management
if 'current_view' not in st.session_state:
    st.session_state.current_view = 'landing'

# Sidebar navigation
with st.sidebar:
    st.markdown("## Navigation")
    
    if st.button("🏠 Home", use_container_width=True):
        st.session_state.current_view = 'landing'
        st.rerun()
    
    if st.button("🎯 ATS Scorer", use_container_width=True):
        st.session_state.current_view = 'scorer'
        st.rerun()
    
    if st.button("📊 History", use_container_width=True):
        st.session_state.current_view = 'history'
        st.rerun()
    
    if st.button("📚 Resources", use_container_width=True):
        st.session_state.current_view = 'resources'
        st.rerun()
    
    st.markdown("---")
    st.markdown("### 👤 Account")

    from frontend.services import supabase_client

    if st.session_state.access_token:
        # Signed-in state: show email + sign-out button.
        st.caption(f"Signed in as **{st.session_state.user_email}**")
        if st.button("Sign out", use_container_width=True):
            supabase_client.sign_out()
            for k in ("access_token", "refresh_token", "user_id", "user_email"):
                st.session_state[k] = None
            for k in ('scorer_analysis', 'scorer_pdf_bytes', 'resume_upload',
                      'jd_upload', 'jd_text', 'signin_pw', 'signup_pw', 'signup_pw_confirm'):
                st.session_state.pop(k, None)
            st.rerun()
    else:
        # Signed-out state: tabs for sign-in vs sign-up + Google OAuth button.
        st.caption('You can analyze as a guest. Sign in to save future analyses to your history.')
        if st.session_state.auth_error:
            st.error(st.session_state.auth_error)
            st.session_state.auth_error = None
        tab_in, tab_up = st.tabs(["Sign in", "Sign up"])

        with tab_in:
            with st.form("signin_form", clear_on_submit=False, enter_to_submit=False):
                email = st.text_input("Email", key="signin_email")
                password = st.text_input("Password", type="password", key="signin_pw")
                submitted = st.form_submit_button("Sign in", use_container_width=True)
            if submitted:
                result = supabase_client.sign_in_with_password(email.strip(), password)
                if "error" in result:
                    st.session_state.auth_error = result["error"]
                else:
                    st.session_state.access_token  = result["access_token"]
                    st.session_state.refresh_token = result["refresh_token"]
                    st.session_state.user_id       = result["user_id"]
                    st.session_state.user_email    = result["email"]
                st.rerun()

        with tab_up:
            with st.form("signup_form", clear_on_submit=False, enter_to_submit=False):
                email_up = st.text_input("Email", key="signup_email")
                password_up = st.text_input("Password (min 6 chars)", type="password", key="signup_pw")
                confirm_password = st.text_input("Confirm password", type="password", key="signup_pw_confirm")
                submitted_up = st.form_submit_button("Create account", use_container_width=True)
            if submitted_up:
                if not email_up.strip():
                    st.session_state.auth_error = "Please enter your email address."
                elif len(password_up) < 6:
                    st.session_state.auth_error = "Password must be at least 6 characters."
                elif not confirm_password:
                    st.session_state.auth_error = "Please confirm your password."
                elif password_up != confirm_password:
                    st.session_state.auth_error = "Passwords do not match. Please enter them again."
                else:
                    result = supabase_client.sign_up_with_password(email_up.strip(), password_up)
                    if "error" in result:
                        st.session_state.auth_error = result["error"]
                    else:
                        st.session_state.access_token  = result["access_token"]
                        st.session_state.refresh_token = result["refresh_token"]
                        st.session_state.user_id       = result["user_id"]
                        st.session_state.user_email    = result["email"]
                st.rerun()

        if supabase_client.ENABLE_GOOGLE_AUTH:
            st.markdown("<div style='text-align:center; margin: 8px 0; color:#94a3b8;'>or</div>",
                        unsafe_allow_html=True)
            oauth = supabase_client.google_oauth_url()
            if "error" in oauth:
                st.caption(f"Google sign-in unavailable: {oauth['error']}")
            else:
                st.link_button(
                    "Continue with Google",
                    url=oauth["url"],
                    use_container_width=True,
                )

# Main content area - render based on current view
if st.session_state.current_view == 'landing':
    # Import and render landing page
    from frontend.views import landing
    landing.render()

elif st.session_state.current_view == 'scorer':
    # Import and render scorer page
    from frontend.views import scorer
    scorer.render()

elif st.session_state.current_view == 'history':
    # Import and render history page
    from frontend.views import history
    history.render()

elif st.session_state.current_view == 'resources':
    # Import and render resources page
    from frontend.views import resources
    resources.render()
