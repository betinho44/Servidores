# language: Python 3 — constantes de transporte e sanitização
import re
import html as html_mod
import threading

import requests

from config.settings import Config


PROXY_ERROR_EXCEPTIONS = (
    requests.exceptions.ProxyError,
    requests.exceptions.ConnectTimeout,
    requests.exceptions.ReadTimeout,
    requests.exceptions.Timeout,
    requests.exceptions.ConnectionError,
    requests.exceptions.SSLError,
    requests.exceptions.ChunkedEncodingError,
)

_RACE_SEM = None
_RACE_SEM_LOCK = threading.Lock()


def _get_race_sem():
    global _RACE_SEM
    if _RACE_SEM is None:
        with _RACE_SEM_LOCK:
            if _RACE_SEM is None:
                _RACE_SEM = threading.BoundedSemaphore(15)
    return _RACE_SEM


def _sanitize_cookie_dict(cd):
    if not isinstance(cd, dict):
        return {}
    out = {}
    for k, v in cd.items():
        if v is None or v == '':
            continue
        ks = str(k)
        if ks.startswith('__'):
            continue
        out[ks] = str(v)
    return out


def _sanitize_cookie_value(v):
    if v is None:
        return ''
    s = str(v)
    return ''.join(c for c in s if c not in '\t\r\n' and ord(c) >= 32)


# ==================================================================
# TV SUCCESS DETECTOR (Crunchyroll)
# ==================================================================
class TVSuccessDetector:
    STRONG = (
        r'"status"\s*:\s*"success"',
        r'"activated"\s*:\s*true',
        r'"device_activated"\s*:\s*true',
        r'"success"\s*:\s*true',
        r'data-uia="activate-success"',
        r'class="[^"]*\bactivate-success\b[^"]*"',
    )
    URL_MARKERS = ("/activate/success", "/activate/complete")
    ERROR_PATTERNS = (
        r"user_code_activation_failure",
        r"user_code_expired",
        r"code.*invalid",
        r"code.*expired",
        r"código.*inválido",
        r"code not found",
        r"not_found",
    )

    @classmethod
    def is_success(cls, html_text, final_url=None, resp=None):
        try:
            if resp is not None:
                if hasattr(resp, 'json') and callable(resp.json):
                    try:
                        data = resp.json()
                        if isinstance(data, dict) and data.get('success'):
                            return True, "json:success"
                    except Exception:
                        pass
            urls = []
            if final_url:
                urls.append(str(final_url).lower())
            if resp is not None and getattr(resp, "url", None):
                urls.append(str(resp.url).lower())
            for u in urls:
                if any(m in u for m in cls.URL_MARKERS):
                    return True, f"url:success"
            if html_text:
                for p in cls.STRONG:
                    if re.search(p, html_text, re.IGNORECASE):
                        return True, f"strong:{p[:30]}"
                for p in cls.ERROR_PATTERNS:
                    if re.search(p, html_text, re.IGNORECASE):
                        return False, "error_pattern"
        except Exception:
            pass
        return False, "no_signature"

    @classmethod
    def debug_snippet(cls, text, n=220):
        if not text:
            return ""
        t = re.sub(r'<[^>]+>', ' ', text)
        t = html_mod.unescape(t)
        return re.sub(r'\s+', ' ', t).strip()[:n]