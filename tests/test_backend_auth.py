"""Verify real JWT signatures and HTTP auth failures without external services."""
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
import jwt

from backend.api import auth


class BackendAuthTests(unittest.TestCase):
    secret = 'offline-test-secret-at-least-32-bytes'
    issuer = 'https://auth.example.invalid/auth/v1'

    def setUp(self):
        self.enterContext(patch.object(auth, 'SUPABASE_URL', 'https://auth.example.invalid'))
        self.enterContext(patch.object(auth, 'SUPABASE_JWT_SECRET', self.secret))
        app = FastAPI()

        @app.get('/private')
        def private(user_id: str = Depends(auth.get_current_user)):
            return {'user_id': user_id}

        self.client = self.enterContext(TestClient(app))

    def claims(self):
        return {'sub': 'owner', 'aud': 'authenticated', 'iss': self.issuer,
                'iat': int(time.time()), 'exp': int(time.time()) + 300}

    def request(self, token):
        return self.client.get('/private', headers={'Authorization': f'Bearer {token}'})

    def test_valid_legacy_hs256_token_authenticates(self):
        response = self.request(jwt.encode(self.claims(), self.secret, algorithm='HS256'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'user_id': 'owner'})

    def test_valid_es256_token_authenticates_using_jwks(self):
        key = ec.generate_private_key(ec.SECP256R1())
        jwks = Mock()
        jwks.get_signing_key_from_jwt.return_value = SimpleNamespace(key=key.public_key())
        with patch.object(auth, '_get_jwks_client', return_value=jwks):
            response = self.request(jwt.encode(self.claims(), key, algorithm='ES256', headers={'kid': 'test'}))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['user_id'], 'owner')

    def test_missing_or_malformed_token_is_unauthorized(self):
        self.assertEqual(self.client.get('/private').status_code, 401)
        response = self.request('not-a-token')
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.headers['www-authenticate'], 'Bearer')

    def test_invalid_claims_are_unauthorized(self):
        cases = [
            {'exp': int(time.time()) - 60}, {'iss': 'https://other.example.invalid/auth/v1'},
            {'aud': 'service_role'}, {'sub': ''},
        ]
        for changes in cases:
            with self.subTest(changes=changes):
                response = self.request(jwt.encode({**self.claims(), **changes}, self.secret, algorithm='HS256'))
                self.assertEqual(response.status_code, 401)

    def test_missing_required_claims_are_unauthorized(self):
        for field in ('exp', 'sub', 'aud'):
            with self.subTest(field=field):
                claims = self.claims()
                del claims[field]
                response = self.request(jwt.encode(claims, self.secret, algorithm='HS256'))
                self.assertEqual(response.status_code, 401)

    def test_invalid_signature_is_unauthorized(self):
        response = self.request(jwt.encode(self.claims(), 'wrong-secret-at-least-32-bytes-long', algorithm='HS256'))
        self.assertEqual(response.status_code, 401)

    def test_signing_key_outage_is_retryable_and_does_not_expose_details(self):
        with patch.object(auth, '_verify_token', side_effect=jwt.PyJWKClientConnectionError('private details')):
            response = self.request('token')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.headers['retry-after'], '10')
        self.assertNotIn('private details', response.text)

    def test_unknown_signing_key_is_unauthorized(self):
        with patch.object(auth, '_verify_token', side_effect=jwt.PyJWKClientError('unknown key')):
            response = self.request('token')
        self.assertEqual(response.status_code, 401)

    def test_missing_hs256_secret_reports_server_configuration_error(self):
        token = jwt.encode(self.claims(), self.secret, algorithm='HS256')
        with patch.object(auth, 'SUPABASE_JWT_SECRET', ''):
            response = self.request(token)
        self.assertEqual(response.status_code, 500)
        self.assertIn('not configured', response.json()['detail'])


if __name__ == '__main__':
    unittest.main()
