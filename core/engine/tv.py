# language: Python 3 — TVLogin: ativação de TV Crunchyroll
import re
import json
import time
import random

import requests

from config.settings import Config, log
from core.engine.helpers import PROXY_ERROR_EXCEPTIONS, TVSuccessDetector
from core.engine.utils import Utils


class TVLogin:
    ST_SUCCESS   = "success"
    ST_INVALID   = "invalid_code"
    ST_EXPIRED   = "expired_code"
    ST_BLOCKED   = "ip_blocked"
    ST_TRANSPORT = "transport"
    ST_FAILED    = "failed"

    def __init__(self):
        from datetime import datetime
        self.stats = {"total_logins": 0, "successful": 0, "failed": 0,
                      "codes_rejected": 0,
                      "started_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}

    @staticmethod
    def _ck_tag(c):
        tier = (c.get("tier") or "?")[0].upper()
        cid = c.get("id")
        cc = c.get("country") or "??"
        return f"{tier}{cid}/{cc}" if cid is not None else f"{tier}?/{cc}"

    @staticmethod
    def _state_label(state, reason=""):
        if state == TVLogin.ST_SUCCESS:
            return "OK"
        if state == TVLogin.ST_INVALID:
            return "código-errado"
        if state == TVLogin.ST_EXPIRED:
            return "código-expirado"
        if state == TVLogin.ST_BLOCKED:
            return "sem-slot"
        if state == TVLogin.ST_TRANSPORT:
            return "transporte"
        if state == TVLogin.ST_FAILED:
            return f"falha({reason or '?'})"
        return state

    def _authenticate(self, cd):
        cookie_clean = {k: v for k, v in cd.items() if v}
        cookie_str = '; '.join(f"{k}={v}" for k, v in cookie_clean.items())
        anm_id = cookie_clean.get('ajs_anonymous_id', '')

        headers = {
            "Authorization": Config.CR_BASIC_AUTH,
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": Config.USER_AGENT_MOBILE,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
            "Origin": "https://www.crunchyroll.com",
            "Referer": "https://www.crunchyroll.com/activate",
            "Cookie": cookie_str,
        }
        if anm_id:
            headers["ETP-Anonymous-Id"] = anm_id

        data = {
            "device_id": cookie_clean.get("device_id", Config.DEVICE_ID),
            "device_type": Config.DEVICE_TYPE_ANDROID,
            "grant_type": "etp_rt_cookie",
        }

        s = requests.Session()
        try:
            try:
                r = s.post(Config.CR_AUTH_URL, data=data, headers=headers,
                           timeout=(10, Config.TV_REQUEST_TIMEOUT), verify=False)
            except PROXY_ERROR_EXCEPTIONS:
                return None
            except Exception:
                return None
            if r.status_code != 200:
                try:
                    r.close()
                except Exception:
                    pass
                return None
            try:
                token_data = r.json()
            except Exception:
                return None
            try:
                r.close()
            except Exception:
                pass
            return token_data
        finally:
            try:
                s.close()
            except Exception:
                pass

    def _one_attempt(self, code, cd):
        if not cd.get("etp_rt"):
            return {"state": self.ST_FAILED, "reason": "no_etp_rt"}

        token_data = self._authenticate(cd)
        if not token_data:
            return {"state": self.ST_TRANSPORT, "reason": "auth_failed"}

        access_token = token_data.get("access_token")
        if not access_token:
            return {"state": self.ST_TRANSPORT, "reason": "no_token"}

        headers = {
            "User-Agent": Config.USER_AGENT_MOBILE,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
            "Origin": "https://www.crunchyroll.com",
            "Referer": "https://www.crunchyroll.com/activate",
        }

        try:
            r = requests.post(Config.CR_DEVICE, headers=headers,
                              json={"user_code": code},
                              timeout=(10, Config.TV_REQUEST_TIMEOUT),
                              verify=False)
        except PROXY_ERROR_EXCEPTIONS:
            return {"state": self.ST_TRANSPORT, "reason": "transport"}
        except Exception as e:
            return {"state": self.ST_TRANSPORT,
                    "reason": type(e).__name__}

        try:
            if r.status_code == 200:
                try:
                    body = r.json()
                except Exception:
                    body = {}
                if isinstance(body, dict) and body.get("success"):
                    return {"state": self.ST_SUCCESS, "url": r.url,
                            "why": "json:success"}
                return {"state": self.ST_SUCCESS, "url": r.url,
                        "why": "http200"}

            if r.status_code == 400:
                return {"state": self.ST_INVALID, "reason": "bad_request"}
            if r.status_code == 401:
                return {"state": self.ST_INVALID, "reason": "unauthorized"}
            if r.status_code == 403:
                return {"state": self.ST_INVALID, "reason": "forbidden"}
            if r.status_code == 404:
                return {"state": self.ST_INVALID, "reason": "not_found"}
            if r.status_code == 410:
                return {"state": self.ST_EXPIRED, "reason": "gone"}
            if r.status_code == 429:
                return {"state": self.ST_TRANSPORT, "reason": "rate_limit"}
            if r.status_code >= 500:
                return {"state": self.ST_TRANSPORT,
                        "reason": f"HTTP{r.status_code}"}

            body_text = r.text or ""
            if "user_code_activation_failure" in body_text:
                return {"state": self.ST_INVALID, "reason": "activation_failure"}
            if "user_code_expired" in body_text:
                return {"state": self.ST_EXPIRED, "reason": "expired"}

            return {"state": self.ST_FAILED,
                    "reason": f"HTTP{r.status_code}"}
        finally:
            try:
                r.close()
            except Exception:
                pass

    def _run_phase_sequential(self, code, cookies, phase="p1"):
        r = {
            "success": False, "result": None, "cid": None,
            "tried": 0, "blocked": False,
            "any_rejected": False, "any_expired": False,
            "any_transport": False,
            "last_rejected_country": None,
            "last_expired_country": None,
            "last_reason": None,
            "blocked_count": 0,
        }
        total = len(cookies)
        if total == 0:
            return r

        log.warning(f"[TV/{phase}] início — {total} cookies")

        for idx, c in enumerate(cookies):
            if r["success"]:
                break
            r["tried"] += 1
            ck = c.get("cookie") if isinstance(c.get("cookie"), dict) else {}
            if not ck and isinstance(c.get("cookie"), str):
                try:
                    ck = json.loads(c["cookie"])
                except Exception:
                    ck = {}

            res = self._one_attempt(code, ck)
            state = res.get("state")

            label = self._state_label(state, res.get("reason", ""))
            log.warning(f"[TV/{phase}] {self._ck_tag(c)} → {label}")

            if state == self.ST_SUCCESS:
                r["success"] = True
                r["cid"] = c.get("id")
                r["result"] = {
                    "success": True, "error": None,
                    "country": c.get("country"),
                    "plan": c.get("plan"),
                    "tier": c.get("tier") or "premium",
                    "tried_count": r["tried"],
                    "cookie_id": c.get("id"),
                }
                log.warning(f"[TV/{phase}] SUCESSO em {self._ck_tag(c)}")
                return r

            if state == self.ST_INVALID:
                r["any_rejected"] = True
                r["last_rejected_country"] = c.get("country")
                r["last_reason"] = res.get("reason") or "rejected"
                return r

            if state == self.ST_EXPIRED:
                r["any_expired"] = True
                r["last_expired_country"] = c.get("country")
                continue

            if state == self.ST_TRANSPORT:
                r["any_transport"] = True
                r["last_reason"] = res.get("reason") or "transport"
                continue

        log.warning(f"[TV/{phase}] fim — tried={r['tried']} success=0 "
                    f"invalid={r['any_rejected']} expired={r['any_expired']}")
        return r

    def process_from_user(self, code, user_cookies, prefer_tier=None,
                          pool=None, use_proxy=False):
        if not user_cookies:
            return ({"success": False, "error": "no_cookies_left",
                     "tried_count": 0}, None)

        fan = [c for c in user_cookies if (c.get("tier") or "").lower() == "fan"]
        mega = [c for c in user_cookies if (c.get("tier") or "").lower() == "mega"]
        ultimate = [c for c in user_cookies if (c.get("tier") or "").lower() == "ultimate"]

        for lst in (fan, mega, ultimate):
            random.shuffle(lst)

        if prefer_tier == "fan":
            order = fan + mega + ultimate
        else:
            order = ultimate + mega + fan

        order = order[:Config.TV_MAX_CODE_ATTEMPTS]
        if not order:
            return ({"success": False, "error": "no_cookies_left",
                     "tried_count": 0}, None)

        log.warning(f"[TV] início · código={code} · prefer={prefer_tier or 'ultimate'} · "
                    f"{len(order)} cookies ({len(fan)}F/{len(mega)}M/{len(ultimate)}U)")
        log.warning(f"[TV] ordem: [{','.join(self._ck_tag(c) for c in order)}]")

        p1 = self._run_phase_sequential(code, order, phase="p1")

        if p1["success"]:
            return p1["result"], p1["cid"]

        if p1["any_rejected"]:
            return ({"success": False, "error": "invalid_code",
                     "country": p1["last_rejected_country"],
                     "tried_count": p1["tried"]}, None)
        if p1["any_expired"]:
            return ({"success": False, "error": "expired_code",
                     "country": p1["last_expired_country"],
                     "tried_count": p1["tried"]}, None)

        return ({"success": False,
                 "error": ("transport_error" if p1["any_transport"]
                           else "all_cookies_failed"),
                 "reason": p1["last_reason"],
                 "tried_count": p1["tried"]}, None)