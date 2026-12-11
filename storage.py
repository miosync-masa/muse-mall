"""Storage layer for Muse Mall.

Two implementations share one small Redis-like interface:

- ``MemoryStorage``  : in-process dicts. Used for local dev and tests
                       when Upstash env vars are absent.
- ``UpstashStorage`` : Upstash Redis over its REST API (urllib only).

The mall keeps all state in Redis-style keys (see README), so the app
process itself is stateless: Render may sleep or restart freely.
"""
from __future__ import annotations

import json
import urllib.request


class MemoryStorage:
    def __init__(self):
        self._strings = {}
        self._hashes = {}
        self._sets = {}
        self._lists = {}

    # --- strings -----------------------------------------------------
    def get(self, key):
        return self._strings.get(key)

    def set(self, key, value):
        self._strings[key] = str(value)
        return True

    def incr(self, key):
        val = int(self._strings.get(key, "0")) + 1
        self._strings[key] = str(val)
        return val

    # --- hashes ------------------------------------------------------
    def hset(self, key, mapping):
        h = self._hashes.setdefault(key, {})
        for k, v in mapping.items():
            h[str(k)] = str(v)
        return len(mapping)

    def hgetall(self, key):
        return dict(self._hashes.get(key, {}))

    # --- sets --------------------------------------------------------
    def sadd(self, key, *members):
        s = self._sets.setdefault(key, set())
        before = len(s)
        for m in members:
            s.add(str(m))
        return len(s) - before

    def smembers(self, key):
        return sorted(self._sets.get(key, set()))

    # --- lists -------------------------------------------------------
    def rpush(self, key, *values):
        lst = self._lists.setdefault(key, [])
        for v in values:
            lst.append(str(v))
        return len(lst)

    def lrange(self, key, start=0, stop=-1):
        lst = self._lists.get(key, [])
        if stop == -1:
            return list(lst[start:])
        return list(lst[start:stop + 1])


class UpstashStorage:
    """Upstash Redis REST client (https://upstash.com/docs/redis)."""

    def __init__(self, rest_url, rest_token):
        self._url = rest_url.rstrip("/")
        self._token = rest_token

    def _cmd(self, *args):
        body = json.dumps([str(a) for a in args]).encode("utf-8")
        req = urllib.request.Request(
            self._url,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if payload.get("error"):
            raise RuntimeError(f"Upstash error: {payload['error']}")
        return payload.get("result")

    # --- strings -----------------------------------------------------
    def get(self, key):
        return self._cmd("GET", key)

    def set(self, key, value):
        self._cmd("SET", key, value)
        return True

    def incr(self, key):
        return int(self._cmd("INCR", key))

    # --- hashes ------------------------------------------------------
    def hset(self, key, mapping):
        args = ["HSET", key]
        for k, v in mapping.items():
            args += [str(k), str(v)]
        return int(self._cmd(*args))

    def hgetall(self, key):
        flat = self._cmd("HGETALL", key) or []
        return {flat[i]: flat[i + 1] for i in range(0, len(flat), 2)}

    # --- sets --------------------------------------------------------
    def sadd(self, key, *members):
        return int(self._cmd("SADD", key, *members))

    def smembers(self, key):
        return self._cmd("SMEMBERS", key) or []

    # --- lists -------------------------------------------------------
    def rpush(self, key, *values):
        return int(self._cmd("RPUSH", key, *values))

    def lrange(self, key, start=0, stop=-1):
        return self._cmd("LRANGE", key, start, stop) or []


def storage_from_env(env):
    url = env.get("UPSTASH_REDIS_REST_URL")
    token = env.get("UPSTASH_REDIS_REST_TOKEN")
    if url and token:
        return UpstashStorage(url, token)
    return MemoryStorage()
