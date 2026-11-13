"""An empty JD comparison must not silently run general scoring."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest
from frontend.views import scorer


class ScorerValidationTests(unittest.TestCase):
    def test_empty_job_description_does_not_call_the_backend(self):
        app_code = '''
import streamlit as st
from frontend.views.scorer import render
st.session_state['access_token'] = 'test-token'
render()
'''
        with patch.object(scorer, '_render_upload_area', return_value=(SimpleNamespace(name='resume.pdf'), None, '')), \
             patch.object(scorer.st, 'radio', return_value='Job Description Comparison'), \
             patch.object(scorer.st, 'button', return_value=True), \
             patch.object(scorer.api_client, 'analyze_resume') as analyze:
            app = AppTest.from_string(app_code).run()
        self.assertFalse(app.exception)
        analyze.assert_not_called()
        self.assertTrue(any('non-empty .txt file' in item.value for item in app.warning))


if __name__ == '__main__':
    unittest.main()
