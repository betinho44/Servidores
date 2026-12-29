# language: Python 3 — Tracer: marcação de slot e logs de debug limitados
import time
import threading

from config.settings import Config, log


class Tracer:
    _lock = threading.Lock()
    _count = 0
    _t0 = time.time()
    _last_pool_warn = 0.0
    _seen_tags = set()
    POOL_WARN_COOLDOWN = 90.0

    @classmethod
    def reset(cls):
        with cls._lock:
            cls._count = 0
            cls._t0 = time.time()
            cls._last_pool_warn = 0.0
            cls._seen_tags = set()

    @classmethod
    def next_slot(cls):
        with cls._lock:
            cls._count += 1
            return cls._count

    @classmethod
    def enabled(cls, slot):
        if not getattr(Config, "TRACE_ENABLED", False):
            return False
        return 0 < slot <= Config.DEBUG_FIRST_N

    @classmethod
    def _first(cls, slot, tag):
        with cls._lock:
            key = (slot, tag)
            if key in cls._seen_tags:
                return False
            cls._seen_tags.add(key)
            return True

    @classmethod
    def ms(cls):
        return int((time.time() - cls._t0) * 1000)

    @classmethod
    def t(cls, slot, msg, tag=None, once=True):
        if not cls.enabled(slot):
            return
        if tag is not None and once and not cls._first(slot, tag):
            return
        try:
            log.debug(f"[{cls.ms():05d}ms] {msg}")
        except Exception:
            pass

    @classmethod
    def pool_warn(cls, msg):
        now = time.time()
        with cls._lock:
            if now - cls._last_pool_warn < cls.POOL_WARN_COOLDOWN:
                return
            cls._last_pool_warn = now
        try:
            log.debug(f"[{cls.ms():05d}ms] {msg}")
        except Exception:
            pass