# language: Python 3 — Utils: decodificação, classificação de plano, helpers
import re
import json
import hashlib
import time
import urllib.parse
import html as html_mod
from datetime import datetime, timezone

from core.engine.helpers import _sanitize_cookie_value


class Utils:
    _RE_UNI  = re.compile(r'\\u([0-9a-fA-F]{4})|\\U([0-9a-fA-F]{8})')
    _RE_HEX  = re.compile(r'\\x([0-9a-fA-F]{2})')
    _RE_OCT  = re.compile(r'\\([0-7]{2,3})')
    _DUR_RE  = re.compile(r'(\d+)\s*([smhd])', re.IGNORECASE)
    _BIDI = {'\u202a','\u202b','\u202c','\u202d','\u202e',
             '\u200e','\u200f','\u2066','\u2067','\u2068','\u2069'}

    PLAN_TIERS = {
        "1": "fan",
        "4": "mega",
        "6": "ultimate",
    }

    @staticmethod
    def safe_filename(n):
        return re.sub(r'[^a-zA-Z0-9_\-\.]', '_', n or "file")

    @staticmethod
    def trunc(s, n):
        s = str(s or '')
        return s if len(s) <= n else s[:max(1, n-1)] + '…'

    @staticmethod
    def _uni_sub(m):
        h = m.group(1) or m.group(2)
        try:
            cp = int(h, 16)
            return m.group(0) if 0xD800 <= cp <= 0xDFFF else chr(cp)
        except Exception:
            return m.group(0)

    @staticmethod
    def decode_unicode_escapes(v):
        if not isinstance(v, str) or '\\' not in v:
            return v
        v = Utils._RE_UNI.sub(Utils._uni_sub, v)
        v = Utils._RE_HEX.sub(lambda m: chr(int(m.group(1), 16)), v)
        v = Utils._RE_OCT.sub(lambda m: chr(int(m.group(1), 8)), v)
        for k, x in (('\\n','\n'),('\\r','\r'),('\\t','\t'),
                     ('\\"','"'),("\\'","'"),('\\/','/')):
            if k in v:
                v = v.replace(k, x)
        return v

    @staticmethod
    def decode_percent(v):
        if not isinstance(v, str) or '%' not in v:
            return v
        try:
            return urllib.parse.unquote(v, encoding='utf-8', errors='strict')
        except Exception:
            return v

    @staticmethod
    def strip_controls(v):
        if not isinstance(v, str):
            return v
        return ''.join(c for c in v
                       if (ord(c) >= 32 or c in '\n\r\t') and c not in Utils._BIDI)

    @staticmethod
    def clean_unicode(v):
        if not isinstance(v, str):
            return v
        try:
            v = Utils.decode_unicode_escapes(v)
            v = html_mod.unescape(v)
            v = Utils.decode_percent(v)
            return Utils.strip_controls(v)
        except Exception:
            try:
                return Utils.strip_controls(v)
            except Exception:
                return v

    @staticmethod
    def safe_html(t):
        if t is None:
            return "Desconhecido"
        s = Utils.clean_unicode(str(t))
        return s.replace('&','&amp;').replace('<','&lt;').replace('>','&gt;') if s else "Desconhecido"

    @staticmethod
    def classify_tier_from_streams(streams_str):
        if not streams_str:
            return 'free'
        s = str(streams_str).strip()
        if s in Utils.PLAN_TIERS:
            return Utils.PLAN_TIERS[s]
        return 'premium'

    @staticmethod
    def classify_tier_from_plan(plan_display):
        if not plan_display:
            return 'free'
        p = plan_display.lower()
        if 'ultimate' in p:
            return 'ultimate'
        if 'mega' in p:
            return 'mega'
        if 'fan' in p:
            return 'fan'
        if 'free' in p:
            return 'free'
        return 'premium'

    @staticmethod
    def tier_label(t):
        return {'fan': 'Fan',
                'mega': 'Mega Fan',
                'ultimate': 'Ultimate Fan',
                'premium': 'Premium',
                'free': 'Free'}.get(t, 'Premium')

    @staticmethod
    def dict_to_netscape(cd, domain=".crunchyroll.com"):
        exp = int(time.time()) + 180 * 24 * 3600
        lines = ["# Netscape HTTP Cookie File"]
        for k, v in (cd or {}).items():
            ks = str(k)
            if ks.startswith('__'):
                continue
            vs = _sanitize_cookie_value(v)
            if vs == '':
                continue
            lines.append(f"{domain}\tTRUE\t/\tFALSE\t{exp}\t{ks}\t{vs}")
        return "\n".join(lines)

    @staticmethod
    def dict_to_json(cd):
        clean = _sanitize_cookie_dict(cd)
        return json.dumps(clean, indent=2, ensure_ascii=False)

    @staticmethod
    def sha256_json(o):
        return hashlib.sha256(json.dumps(o, sort_keys=True, default=str).encode()).hexdigest()

    @staticmethod
    def format_duration(s):
        try:
            s = max(0, int(s))
        except Exception:
            return "0:00:00"
        return f"{s // 3600}:{(s % 3600) // 60:02d}:{s % 60:02d}"

    @staticmethod
    def format_time_remaining(seconds):
        if seconds is None:
            return "∞"
        try:
            s = max(0, int(seconds))
        except Exception:
            return "∞"
        h = s // 3600
        m = (s % 3600) // 60
        sec = s % 60
        if h > 0:
            return f"{h}:{m:02d}:{sec:02d} m"
        return f"{m}:{sec:02d} m"

    @staticmethod
    def format_count(n):
        try:
            n = int(n)
        except Exception:
            return "0"
        if n < 0:
            n = 0
        if n < 1000:
            return str(n)
        units = ('k', 'kk', 'kkk', 'kkkk')
        for i, u in enumerate(units):
            base = 1000 ** (i + 1)
            next_base = 1000 ** (i + 2)
            if n < next_base:
                v = n / base
                if v < 10:
                    s = f"{v:.2f}"
                elif v < 100:
                    s = f"{v:.1f}"
                else:
                    s = str(int(v))
                s = s.rstrip('0').rstrip('.')
                return s + u
        return str(n)

    @staticmethod
    def parse_duration(s):
        if not s:
            return None
        s = str(s).strip().lower()
        total = 0
        found = False
        for m in Utils._DUR_RE.finditer(s):
            n = int(m.group(1))
            unit = m.group(2)
            mult = {'s': 1, 'm': 60, 'h': 3600, 'd': 86400}.get(unit)
            if not mult:
                continue
            total += n * mult
            found = True
        if not found or total <= 0:
            return None
        return total

    @staticmethod
    def format_date_only(ts):
        try:
            return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")
        except Exception:
            return "Desconhecido"

    @staticmethod
    def cookie_hash(cd):
        if isinstance(cd, str):
            try:
                cd = json.loads(cd)
            except Exception:
                cd = {}
        if not isinstance(cd, dict):
            return ""
        nid = cd.get('etp_rt') or ""
        return hashlib.sha256(nid.encode()).hexdigest() if nid else ""


from core.engine.helpers import _sanitize_cookie_dict  # noqa: E402