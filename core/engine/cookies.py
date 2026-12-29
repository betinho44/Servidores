# language: Python 3 — CookieState, CookiePrecheck, CookieParser,
# UploadConsolidator. Especializado em Crunchyroll (etp_rt).
import re
import json
import time
import urllib.parse
from datetime import datetime, timezone

from config.settings import Config
from core.engine.utils import Utils


class CookieState:
    VALID_COOKIE = "VALID_COOKIE"; EXPIRED_COOKIE = "EXPIRED_COOKIE"
    INVALID_COOKIE = "INVALID_COOKIE"; NOT_AUTHENTICATED = "NOT_AUTHENTICATED"
    NETWORK_ERROR = "NETWORK_ERROR"; TIMEOUT = "TIMEOUT"
    SERVICE_ERROR = "SERVICE_ERROR"; PARSE_ERROR = "PARSE_ERROR"
    TRANSIENT = {NETWORK_ERROR, TIMEOUT, SERVICE_ERROR}


class CookiePrecheck:
    EXPIRY_KEYS = ('expires_at', 'expires', 'Expires', 'expirationDate', 'expire_time', 'exp')

    @staticmethod
    def parse_ts(v):
        if v is None or v == '':
            return None
        if isinstance(v, (int, float)):
            n = int(v)
            if n > 10_000_000_000:
                n //= 1000
            return n if n > 0 else None
        if not isinstance(v, str):
            return None
        s = v.strip().strip('"\'')
        if not s:
            return None
        if s.isdigit():
            n = int(s)
            if n > 10_000_000_000:
                n //= 1000
            return n if n > 0 else None
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%SZ",
                    "%Y-%m-%d %H:%M:%S", "%Y-%m-%d",
                    "%a, %d-%b-%Y %H:%M:%S GMT"):
            try:
                dt = datetime.strptime(s, fmt)
                if dt.tzinfo is None and fmt.endswith(("Z", "GMT")):
                    dt = dt.replace(tzinfo=timezone.utc)
                return int(dt.timestamp())
            except Exception:
                continue
        return None

    @classmethod
    def structural(cls, cd):
        if not isinstance(cd, dict):
            return False, "not_dict"
        etp = cd.get('etp_rt')
        if not etp or not isinstance(etp, str):
            return False, "etp_rt_not_found"
        etp = etp.strip()
        if len(etp) < 20:
            return False, "etp_rt_too_short"
        if any(c.isspace() for c in etp):
            return False, "etp_rt_whitespace"
        return True, None

    @classmethod
    def expiry_from(cls, cd):
        for k in cls.EXPIRY_KEYS:
            if k in cd:
                ts = cls.parse_ts(cd[k])
                if ts is not None:
                    return ts
        return None

    @classmethod
    def precheck(cls, cd):
        ok, reason = cls.structural(cd)
        if not ok:
            return CookieState.PARSE_ERROR, {'reason': reason}
        ts = cls.expiry_from(cd)
        if ts is not None and ts <= int(time.time()):
            return CookieState.EXPIRED_COOKIE, {'expires_at': ts}
        return CookieState.VALID_COOKIE, {'expires_at': ts}


class CookieParser:
    UUID_RE = re.compile(
        r'([a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})',
        re.IGNORECASE)

    @classmethod
    def _extract_etp_rt(cls, text):
        patterns = [
            r'etp_rt[=\s]+([a-f0-9-]{20,})',
            r'etp_rt["\']?\s*:\s*["\']([^"\']+)',
            r'rt_id["\']?\s*:\s*["\']([^"\']+)',
            r'ETP_RT[=\s]+([a-f0-9-]+)',
            r'etp_rt\s+([a-f0-9-]{20,})',
            r'etp_rt[=\s]*([a-f0-9-]+)',
        ]
        for pattern in patterns:
            m = re.search(pattern, text, re.IGNORECASE)
            if m:
                v = m.group(1).strip()
                if len(v) >= 20:
                    return v
        # fallback: primeiro UUID 36-char
        m = cls.UUID_RE.search(text)
        if m:
            return m.group(1)
        return None

    @classmethod
    def _decode_jwt(cls, jwt):
        try:
            if not jwt.startswith('eyJ') or '.' not in jwt:
                return {}
            parts = jwt.split('.')
            if len(parts) < 2:
                return {}
            payload = parts[1]
            payload += '=' * (4 - len(payload) % 4)
            import base64
            decoded = base64.urlsafe_b64decode(payload)
            data = json.loads(decoded)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        return {}

    @classmethod
    def _try_netscape(cls, text):
        cookies = {}
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith('//'):
                continue
            if line.startswith('#HttpOnly_'):
                line = line[10:]
            elif line.startswith('#'):
                continue
            parts = line.split('\t')
            if len(parts) >= 7:
                name = parts[5].strip()
                value = parts[6].strip()
                if name and value:
                    cookies[name] = value
            elif '=' in line:
                k, _, v = line.partition('=')
                k = k.strip()
                v = v.strip()
                if k and v and not k.startswith('#'):
                    cookies[k] = v
        return cookies

    @classmethod
    def _try_json(cls, text):
        try:
            obj = json.loads(text)
        except Exception:
            return {}
        if isinstance(obj, dict):
            if all(isinstance(v, (str, int, float)) for v in obj.values()):
                return {str(k): str(v) for k, v in obj.items() if v not in (None, "")}
        return {}

    @classmethod
    def parse_file(cls, text):
        if not text:
            return []
        text = text.lstrip('\ufeff').strip()
        if not text:
            return []

        combined = {}
        combined.update(cls._try_netscape(text))
        if not combined.get('etp_rt'):
            combined.update(cls._try_json(text))
        if not combined.get('etp_rt'):
            etp = cls._extract_etp_rt(text)
            if etp:
                combined['etp_rt'] = etp

        jwt = combined.get('etp_jwt')
        if jwt:
            data = cls._decode_jwt(jwt)
            if data:
                if not combined.get('etp_rt') and data.get('rt_id'):
                    combined['etp_rt'] = str(data['rt_id'])
                if data.get('anonymous_id') and not combined.get('ajs_anonymous_id'):
                    combined['ajs_anonymous_id'] = str(data['anonymous_id'])
                if data.get('device_id') and not combined.get('device_id'):
                    combined['device_id'] = str(data['device_id'])

        if not combined.get('etp_rt'):
            return []

        return [(f"cp_{Utils.sha256_json(combined)[:8]}", combined)]


class UploadConsolidator:
    @staticmethod
    def parse_all(txt_files):
        out = []
        for name, content in txt_files:
            for idx, (_, cd) in enumerate(CookieParser.parse_file(content)):
                if cd.get('etp_rt'):
                    out.append((f"{Utils.safe_filename(name)}_{idx}", cd))
        return out

    @staticmethod
    def dedup(items):
        seen, uniq = set(), []
        for nm, cd in items:
            h = Utils.cookie_hash(cd) or Utils.sha256_json(cd)
            if h in seen:
                continue
            seen.add(h)
            uniq.append((nm, cd))
        return uniq, len(items) - len(uniq)

    @staticmethod
    def filter_expired(items):
        now = int(time.time())
        alive, expired = [], 0
        for nm, cd in items:
            try:
                ts = CookiePrecheck.expiry_from(cd)
            except Exception:
                ts = None
            if ts is not None and ts <= now:
                expired += 1
                continue
            alive.append((nm, cd))
        return alive, expired