"""Temporary guest identities and bounded, process-local usage limits."""
from collections import deque
from dataclasses import dataclass
import math
import secrets
import time
from uuid import UUID, uuid4

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials
import jwt

from backend.api.auth import _bearer_scheme, get_current_user
from backend.core.config import (
    GUEST_ANALYSES_PER_HOUR, GUEST_GLOBAL_ANALYSES_PER_HOUR,
    GUEST_GLOBAL_PDFS_PER_HOUR, GUEST_PDFS_PER_HOUR,
    GUEST_SESSIONS_PER_MINUTE,
)


@dataclass(frozen=True)
class Visitor:
    user_id: str | None = None
    guest_id: str | None = None


class GuestSessions:
    """No resume data or guest accounts; restart invalidates guest tokens/quotas."""

    lifetime = 3600
    issuer = 'ats-resume-scorer-guest'
    audience = 'resume-guest'

    def __init__(self):
        self._secret = secrets.token_urlsafe(48)
        self._issued = deque()
        self._global = {'analysis': deque(), 'pdf': deque()}
        self._usage: dict[tuple[str, str], deque] = {}

    @staticmethod
    def _prune(events: deque, now: float, window: int) -> None:
        while events and events[0] <= now - window:
            events.popleft()

    @staticmethod
    def _limited(events: deque, now: float, window: int, message: str) -> None:
        retry_after = max(1, math.ceil(events[0] + window - now))
        raise HTTPException(429, message, headers={'Retry-After': str(retry_after)})

    def issue(self) -> dict:
        now = time.monotonic()
        self._prune(self._issued, now, 60)
        if len(self._issued) >= GUEST_SESSIONS_PER_MINUTE:
            self._limited(self._issued, now, 60, 'Guest sessions are busy. Please try again shortly.')
        self._issued.append(now)
        guest_id = str(uuid4())
        issued_at = int(time.time())
        expires_at = issued_at + self.lifetime
        token = jwt.encode({
            'sub': guest_id, 'iss': self.issuer, 'aud': self.audience,
            'iat': issued_at, 'exp': expires_at,
        }, self._secret, algorithm='HS256')
        return {'guest_id': guest_id, 'guest_token': token, 'expires_at': expires_at}

    def verify(self, token: str) -> str:
        try:
            if len(token) > 2048:
                raise ValueError('Token too long')
            claims = jwt.decode(
                token, self._secret, algorithms=['HS256'], audience=self.audience,
                issuer=self.issuer, options={'require': ['sub', 'exp', 'iat']},
            )
            guest_id = claims['sub']
            if str(UUID(guest_id, version=4)) != guest_id:
                raise ValueError('Invalid guest ID')
            return guest_id
        except (jwt.PyJWTError, ValueError, TypeError, AttributeError):
            raise HTTPException(
                401, 'Your guest session expired or is invalid. Please try again to start a new session.',
                headers={'X-Guest-Session-Expired': 'true'},
            ) from None

    def consume(self, guest_id: str, action: str) -> None:
        now = time.monotonic()
        # Only retain active quota timestamps, bounded by the shared quotas.
        for key, events in list(self._usage.items()):
            self._prune(events, now, self.lifetime)
            if not events:
                del self._usage[key]
        shared = self._global[action]
        self._prune(shared, now, self.lifetime)
        personal = self._usage.get((guest_id, action), deque())
        personal_limit, shared_limit = (
            (GUEST_ANALYSES_PER_HOUR, GUEST_GLOBAL_ANALYSES_PER_HOUR)
            if action == 'analysis' else (GUEST_PDFS_PER_HOUR, GUEST_GLOBAL_PDFS_PER_HOUR)
        )
        if len(personal) >= personal_limit:
            self._limited(personal, now, self.lifetime,
                          'Guest usage limit reached. Please wait or sign in to continue.')
        if len(shared) >= shared_limit:
            self._limited(shared, now, self.lifetime,
                          'Guest capacity is currently full. Please try later or sign in.')
        personal.append(now)
        shared.append(now)
        self._usage[(guest_id, action)] = personal


def guest_sessions(request: Request) -> GuestSessions:
    sessions = getattr(request.app.state, 'guest_sessions', None)
    if sessions is None:
        sessions = request.app.state.guest_sessions = GuestSessions()
    return sessions


def _visitor(request: Request, creds: HTTPAuthorizationCredentials | None, action: str) -> Visitor:
    # A bad account token must never silently downgrade to guest access.
    if 'authorization' in request.headers:
        return Visitor(user_id=get_current_user(creds))
    token = request.headers.get('X-Guest-Token', '')
    if not token:
        raise HTTPException(401, 'Start a guest session or sign in to continue.')
    sessions = guest_sessions(request)
    guest_id = sessions.verify(token)
    sessions.consume(guest_id, action)
    return Visitor(guest_id=guest_id)


async def analysis_visitor(
    request: Request, creds: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> Visitor:
    return _visitor(request, creds, 'analysis')


async def pdf_visitor(
    request: Request, creds: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> Visitor:
    return _visitor(request, creds, 'pdf')
