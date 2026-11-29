"""ULID generation: 48-bit millisecond timestamp + 80 random bits, Crockford base32.

IDs sort lexicographically by creation time and are monotonic within one process,
even when several are generated inside the same millisecond.
"""

from __future__ import annotations

import secrets
import threading
import time

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_RANDOM_BITS = 80
_RANDOM_MAX = (1 << _RANDOM_BITS) - 1
ID_LENGTH = 26

_lock = threading.Lock()
_last_ms = -1
_last_random = 0


def _encode(value: int) -> str:
    chars: list[str] = []
    for _ in range(ID_LENGTH):
        chars.append(_ALPHABET[value & 31])
        value >>= 5
    return "".join(reversed(chars))


def new_id(now_ms: int | None = None) -> str:
    """Return a new sortable 26-character ULID string."""
    global _last_ms, _last_random
    with _lock:
        ms = time.time_ns() // 1_000_000 if now_ms is None else now_ms
        if ms <= _last_ms:
            ms = _last_ms
            rand = _last_random + 1
            if rand > _RANDOM_MAX:  # astronomically unlikely; borrow the next millisecond
                ms += 1
                rand = secrets.randbits(_RANDOM_BITS)
        else:
            rand = secrets.randbits(_RANDOM_BITS)
        _last_ms, _last_random = ms, rand
        return _encode((ms << _RANDOM_BITS) | rand)


def is_valid_id(value: str) -> bool:
    """True if ``value`` looks like an ID produced by :func:`new_id`."""
    return len(value) == ID_LENGTH and all(ch in _ALPHABET for ch in value) and value[0] <= "7"
