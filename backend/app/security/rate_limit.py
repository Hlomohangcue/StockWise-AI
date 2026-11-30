"""Bounded process-local login failure limiter."""

from collections import defaultdict, deque
from hashlib import sha256
from threading import Lock
from time import monotonic


class LoginRateLimiter:
    """Limit failed attempts by both email/peer pair and peer address."""

    def __init__(
        self,
        *,
        window_seconds: float = 900,
        identity_limit: int = 5,
        peer_limit: int = 30,
        clock=monotonic,
        max_keys: int = 4096,
    ) -> None:
        self.window_seconds = window_seconds
        self.identity_limit = identity_limit
        self.peer_limit = peer_limit
        self.clock = clock
        self.max_keys = max_keys
        self._identity_failures: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._peer_failures: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    @staticmethod
    def _email_key(email: str) -> str:
        return sha256(email.encode("utf-8")).hexdigest()

    def is_limited(self, email: str, peer: str) -> bool:
        identity_key = (self._email_key(email), peer)
        now = self.clock()
        with self._lock:
            self._prune_all(now)
            return (
                len(self._identity_failures.get(identity_key, ())) >= self.identity_limit
                or len(self._peer_failures.get(peer, ())) >= self.peer_limit
            )

    def record_failure(self, email: str, peer: str) -> None:
        identity_key = (self._email_key(email), peer)
        now = self.clock()
        with self._lock:
            self._prune_all(now)
            self._identity_failures[identity_key].append(now)
            self._peer_failures[peer].append(now)
            self._enforce_bound()

    def clear_identity(self, email: str, peer: str) -> None:
        identity_key = (self._email_key(email), peer)
        with self._lock:
            self._identity_failures.pop(identity_key, None)

    def _prune_all(self, now: float) -> None:
        cutoff = now - self.window_seconds
        for mapping in (self._identity_failures, self._peer_failures):
            stale = []
            for key, timestamps in mapping.items():
                while timestamps and timestamps[0] <= cutoff:
                    timestamps.popleft()
                if not timestamps:
                    stale.append(key)
            for key in stale:
                mapping.pop(key, None)

    def _enforce_bound(self) -> None:
        for mapping in (self._identity_failures, self._peer_failures):
            while len(mapping) > self.max_keys:
                mapping.pop(next(iter(mapping)))


login_rate_limiter = LoginRateLimiter()
