"""Offline checks for settings shared between local and hosted deployments."""
import os
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.routes import router
from backend.core import config as backend_config
from frontend.services import api_client, config, supabase_client


class FrontendSettingsTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.secrets = {}
        self.enterContext(patch.object(config.st, 'secrets', self.secrets))

    def test_environment_overrides_cloud_and_legacy_settings(self):
        os.environ['BACKEND_URL'] = 'https://environment.example/'
        self.secrets.update({'BACKEND_URL': 'https://cloud.example',
                             'backend': {'url': 'https://legacy.example'}})
        self.assertEqual(api_client._backend_url(), 'https://environment.example')

    def test_cloud_flat_secrets_configure_backend_and_supabase(self):
        self.secrets.update({'BACKEND_URL': 'https://api.example/',
                             'SUPABASE_URL': 'https://database.example',
                             'SUPABASE_ANON_KEY': 'public-key',
                             'AUTH_REDIRECT_URL': 'https://frontend.example'})
        self.assertEqual(api_client._backend_url(), 'https://api.example')
        self.assertEqual(supabase_client._secret('SUPABASE_URL'), 'https://database.example')
        self.assertEqual(supabase_client._secret('SUPABASE_ANON_KEY'), 'public-key')
        self.assertEqual(supabase_client._secret('AUTH_REDIRECT_URL'), 'https://frontend.example')

    def test_legacy_secret_sections_still_work(self):
        self.secrets.update({'backend': {'url': 'https://legacy.example/'},
                             'supabase': {'SUPABASE_ANON_KEY': 'legacy-public'},
                             'google_oauth': {'redirect_uri': 'https://frontend.example'}})
        self.assertEqual(api_client._backend_url(), 'https://legacy.example')
        self.assertEqual(supabase_client._secret('SUPABASE_ANON_KEY'), 'legacy-public')
        self.assertEqual(supabase_client._secret('redirect_uri', 'google_oauth'),
                         'https://frontend.example')

    def test_no_configuration_defaults_to_local_backend(self):
        self.assertEqual(api_client._backend_url(), 'http://localhost:8000')

    def test_local_environment_works_without_a_secrets_file(self):
        os.environ['BACKEND_URL'] = 'http://127.0.0.1:8000/'
        with patch.object(config.st, 'secrets', None):
            self.assertEqual(api_client._backend_url(), 'http://127.0.0.1:8000')
            self.assertEqual(config.get_setting('UNSET_SETTING'), '')

    def test_requests_use_configured_host_and_bearer_token(self):
        self.secrets['BACKEND_URL'] = 'https://render-api.example/'
        with patch.object(api_client.requests, 'get') as request:
            api_client.get_history('access-token')
        request.assert_called_once_with(
            'https://render-api.example/api/v1/history',
            headers={'Authorization': 'Bearer access-token'}, timeout=30,
        )


class BackendReadinessTests(unittest.TestCase):
    def test_health_is_unavailable_until_both_models_are_loaded(self):
        app = FastAPI()
        app.include_router(router)
        with TestClient(app) as client:
            response = client.get('/api/v1/health')
            self.assertEqual(response.status_code, 503)
            app.state.nlp = object()
            response = client.get('/api/v1/health')
            self.assertEqual(response.status_code, 503)
            self.assertFalse(response.json()['embedder_loaded'])
            app.state.embedder = object()
            response = client.get('/api/v1/health')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {
                'status': 'healthy', 'nlp_loaded': True, 'embedder_loaded': True,
            })

    def test_missing_configuration_names_variables_without_exposing_values(self):
        with patch.multiple(backend_config, SUPABASE_URL='', SUPABASE_KEY='',
                            GROQ_API_KEY='private-test-value'):
            with self.assertRaises(RuntimeError) as error:
                backend_config.validate_runtime_config()
        self.assertIn('SUPABASE_URL', str(error.exception))
        self.assertIn('SUPABASE_KEY', str(error.exception))
        self.assertNotIn('private-test-value', str(error.exception))

    def test_asymmetric_tokens_do_not_require_a_jwt_secret(self):
        with patch.multiple(backend_config, SUPABASE_URL='https://database.example',
                            SUPABASE_KEY='backend-key', GROQ_API_KEY='groq-key',
                            SUPABASE_JWT_SECRET=''):
            backend_config.validate_runtime_config()


if __name__ == '__main__':
    unittest.main()
