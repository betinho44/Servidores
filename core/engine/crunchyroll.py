# language: Python 3 — CrunchyrollClient: check de cookie + extração de plano
import re
import time

import requests

from config.settings import Config, log
from core.engine.helpers import PROXY_ERROR_EXCEPTIONS, _sanitize_cookie_dict
from core.engine.cookies import CookieState, CookiePrecheck
from core.engine.utils import Utils


class CrunchyrollClient:
    DIRECT_RELIABLE_SECONDS = 10

    @staticmethod
    def _pd(p):
        return {"http": p, "https": p}

    @staticmethod
    def _parse_json(resp):
        try:
            return resp.json()
        except Exception:
            return None

    def _check_cookie_via_proxy(self, cd, proxy):
        state, meta = CookiePrecheck.precheck(cd)
        if state == CookieState.PARSE_ERROR:
            return {"ok": False, "state": CookieState.PARSE_ERROR,
                    "reason": meta.get('reason'), "cookie": cd}, False
        if state == CookieState.EXPIRED_COOKIE:
            return {"ok": False, "state": CookieState.EXPIRED_COOKIE,
                    "reason": "expired_local", "cookie": cd}, False
        if not cd.get("etp_rt"):
            return {"ok": False, "state": CookieState.PARSE_ERROR,
                    "reason": "etp_rt_not_found", "cookie": cd}, False

        cookie_clean = _sanitize_cookie_dict(cd)
        s = requests.Session()
        try:
            s.cookies.update(cookie_clean)
            cookie_str = '; '.join(f"{k}={v}" for k, v in cookie_clean.items())
            anm_id = cookie_clean.get('ajs_anonymous_id', '')

            headers = {
                "Authorization": Config.CR_BASIC_AUTH,
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": Config.USER_AGENT_WEB,
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "en-US,en;q=0.9",
                "Origin": "https://www.crunchyroll.com",
                "Referer": "https://www.crunchyroll.com/",
                "Cookie": cookie_str,
            }
            if anm_id:
                headers["ETP-Anonymous-Id"] = anm_id

            data = {
                "device_id": cookie_clean.get("device_id", Config.DEVICE_ID),
                "device_type": Config.DEVICE_TYPE_WEB,
                "grant_type": "etp_rt_cookie",
            }
            pd = self._pd(proxy) if proxy else None
            try:
                r = s.post(Config.CR_AUTH_URL, data=data, headers=headers,
                           proxies=pd, timeout=(10, 20), verify=False)
            except PROXY_ERROR_EXCEPTIONS:
                return None, True
            except Exception:
                return None, True

            if r.status_code != 200:
                try:
                    r.close()
                except Exception:
                    pass
                if r.status_code == 403:
                    return {"ok": False, "state": CookieState.NOT_AUTHENTICATED,
                            "reason": "cookie_morto", "cookie": cd}, False
                if r.status_code >= 500:
                    return None, True
                return {"ok": False, "state": CookieState.SERVICE_ERROR,
                        "reason": f"HTTP{r.status_code}", "cookie": cd}, False

            token_data = self._parse_json(r)
            try:
                r.close()
            except Exception:
                pass
            if not token_data or 'access_token' not in token_data:
                return {"ok": False, "state": CookieState.INVALID_COOKIE,
                        "reason": "no_token", "cookie": cd}, False

            access_token = token_data['access_token']
            account_id = token_data.get('account_id', '')
            external_id = token_data.get('external_id', '')

            # user info
            me_headers = {
                "Authorization": f"Bearer {access_token}",
                "User-Agent": Config.USER_AGENT_WEB,
                "Accept": "application/json, text/plain, */*",
                "Cookie": cookie_str,
            }
            try:
                me = s.get(Config.CR_ME_URL, headers=me_headers,
                           proxies=pd, timeout=(10, 20), verify=False)
            except PROXY_ERROR_EXCEPTIONS:
                return None, True
            except Exception:
                return None, True

            if me.status_code != 200:
                try:
                    me.close()
                except Exception:
                    pass
                return {"ok": False, "state": CookieState.NOT_AUTHENTICATED,
                        "reason": "user_failed", "cookie": cd}, False

            me_data = self._parse_json(me) or {}
            try:
                me.close()
            except Exception:
                pass

            user_id = me_data.get('external_id') or external_id
            email = me_data.get('email') or 'Desconhecido'
            email_verified = bool(me_data.get('email_verified', False))

            if not user_id:
                return {"ok": False, "state": CookieState.INVALID_COOKIE,
                        "reason": "no_user_id", "cookie": cd}, False

            # subscription
            sub_url = Config.CR_SUBS_V4.format(account_id=account_id)
            try:
                sub = s.get(sub_url, headers=me_headers,
                            proxies=pd, timeout=(10, 20), verify=False)
            except PROXY_ERROR_EXCEPTIONS:
                return None, True
            except Exception:
                return None, True

            if sub.status_code != 200:
                try:
                    sub.close()
                except Exception:
                    pass
                return {"ok": False, "state": CookieState.NOT_AUTHENTICATED,
                        "reason": "sub_failed", "cookie": cd}, False

            sub_data = self._parse_json(sub) or {}
            try:
                sub.close()
            except Exception:
                pass

            subscriptions = sub_data.get('subscriptions') or []
            if not subscriptions:
                # free account
                return {
                    "ok": True, "state": CookieState.VALID_COOKIE,
                    "tier": "free", "premium": False,
                    "name": email.split('@')[0] if '@' in email else email,
                    "country": "Desconhecido",
                    "plan": "Free",
                    "plan_code": "free",
                    "email": email,
                    "email_verified": "Sim" if email_verified else "Não",
                    "next_renewal": "",
                    "days_left": 0,
                    "status": "free",
                    "user_id": user_id,
                    "cookie": cd,
                }, False

            subscription = subscriptions[0]
            plan = subscription.get('plan', {}) or {}
            tier_info = plan.get('tier', {}) or {}
            plan_display = tier_info.get('text') or 'Desconhecido'
            plan_code = str(tier_info.get('value') or 'premium')

            if plan_display in ('Desconhecido', 'Unknown') or not plan_display:
                plan_display = plan.get('name', {}).get('value', 'Desconhecido')
                plan_display = plan_display.replace('cr_', '').replace('_', ' ').title()

            next_renewal = subscription.get('nextRenewalDate', '')
            days_left = 0
            if next_renewal:
                try:
                    from datetime import datetime, timezone
                    renewal_date = datetime.strptime(
                        next_renewal.replace('Z', '+00:00'),
                        "%Y-%m-%dT%H:%M:%S%z")
                    now = datetime.now(timezone.utc)
                    days_left = max(0, (renewal_date - now).days)
                except Exception:
                    pass

            country_code = subscription.get('countryCode') or plan.get('countryCode') or ''
            status = subscription.get('status', 'Unknown')

            tier = Utils.classify_tier_from_plan(plan_display)
            if tier == 'free' and plan_code:
                tier = Utils.PLAN_TIERS.get(plan_code.split('-')[0], 'premium')

            return {
                "ok": True, "state": CookieState.VALID_COOKIE,
                "tier": tier, "premium": tier != 'free',
                "name": email.split('@')[0] if '@' in email else email,
                "country": country_code or "Desconhecido",
                "plan": plan_display,
                "plan_code": plan_code,
                "email": email,
                "email_verified": "Sim" if email_verified else "Não",
                "next_renewal": next_renewal,
                "days_left": days_left,
                "status": status,
                "user_id": user_id,
                "cookie": cd,
            }, False
        finally:
            try:
                s.close()
            except Exception:
                pass

    def check_cookie_reliable(self, cd, max_attempts=None, max_seconds=None,
                              should_stop=None, use_proxy=True):
        ms = max_seconds if max_seconds is not None else Config.CHECK_RELIABLE_SECONDS
        start = time.time()
        last = None
        while time.time() - start < ms:
            if should_stop and should_stop():
                return {"ok": False, "state": CookieState.NETWORK_ERROR,
                        "reason": "cancelled", "cookie": cd}
            r, is_t = self._check_cookie_via_proxy(cd, None)
            if is_t or r is None:
                last = {"ok": False, "state": CookieState.NETWORK_ERROR,
                        "reason": "direct", "cookie": cd}
                time.sleep(0.4)
                continue
            state = r.get("state")
            if state in (CookieState.NETWORK_ERROR, CookieState.TIMEOUT,
                         CookieState.SERVICE_ERROR):
                last = r
                time.sleep(0.15)
                continue
            return r
        return last or {"ok": False, "state": CookieState.NETWORK_ERROR,
                        "reason": "direct", "cookie": cd}