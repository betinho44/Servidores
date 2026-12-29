# language: Python 3 — mixin: painéis (cofre, país, bulk, export)
import os
import json

from collections import defaultdict

from config.settings import Config, Country
from bot.helpers import (
    PAID_TIERS, _tbl_row, DEFAULT_TOKEN_MODE, DEFAULT_TOKEN_TYPE,
)
from core.engine import Formatter, Utils
from bot.ui import Keyboards


class PanelsMixin:

    # ----------------------------- cofre -----------------------------
    def _me_panel_or_close(self, uid):
        text, mk = self._refresh_me_view(uid)
        if not mk:
            mk = Keyboards.close_only()
        return text, mk

    def _me_groups_panel(self, uid, tier_filter=None):
        cookies = self.db.get_user_cookies(uid, tier_filter=tier_filter)
        counts = self.db.tier_counts(uid)
        s = self.sess(uid)
        vault_h = Config.VAULT_HOURS

        fl_display = {
            None:       "Todos",
            'fan':      "Fan [ F ]",
            'mega':     "Mega Fan [ M ]",
            'ultimate': "Ultimate Fan [ U ]",
        }.get(tier_filter, "Todos")

        rows = ["<h2>Cofre</h2>", "<table bordered striped>",
                _tbl_row("Filtro", fl_display)]

        if tier_filter is None:
            rows.append(_tbl_row("Fan [ F ]", counts['fan']))
            rows.append(_tbl_row("Mega Fan [ M ]", counts['mega']))
            rows.append(_tbl_row("Ultimate Fan [ U ]", counts['ultimate']))
        else:
            label = {
                'fan':      "Fan [ F ]",
                'mega':     "Mega Fan [ M ]",
                'ultimate': "Ultimate Fan [ U ]",
            }.get(tier_filter, "Todos")
            rows.append(_tbl_row(label, counts.get(tier_filter, 0)))

        rows.append(_tbl_row("Auto-Clean", f"{vault_h}hr"))
        rows.append("</table>")
        text = "\n".join(rows)

        if not cookies:
            note = ("Nada nesse filtro." if tier_filter else "Cofre vazio.")
            return f"{text}\n<i>{note}</i>", Keyboards.me_groups_empty(counts, tier_filter)

        groups = defaultdict(list)
        for c in cookies:
            groups[c.get('country') or 'XX'].append(c)
        countries = sorted(groups.items(), key=lambda x: -len(x[1]))
        total_pages = max(1, (len(countries) + Config.ME_PER_PAGE - 1) // Config.ME_PER_PAGE)
        page = max(0, min(s.me_page, total_pages - 1))
        s.me_page = page
        page_countries = [(ctry, len(items))
                          for ctry, items in countries[
                              page * Config.ME_PER_PAGE:(page + 1) * Config.ME_PER_PAGE]]

        return text, Keyboards.me_groups(counts, tier_filter, page_countries, page, total_pages)

    def _me_country_panel(self, uid, ctry, tier_filter=None):
        s = self.sess(uid)
        flt = tier_filter if tier_filter in PAID_TIERS else None
        all_c = [c for c in self.db.get_user_cookies(uid, tier_filter=flt)
                 if (c.get('country') or 'XX') == ctry]
        flag = Country.flag(ctry if ctry != 'XX' else '')
        cname = Country.name(ctry) if ctry != 'XX' else 'Desconhecido'
        counts = self.db.tier_counts(uid)
        vault_h = Config.VAULT_HOURS

        fl_display = {
            None:       "Todos",
            'fan':      "Fan [ F ]",
            'mega':     "Mega Fan [ M ]",
            'ultimate': "Ultimate Fan [ U ]",
        }.get(tier_filter, "Todos")

        rows = [f"<h2>Cofre • {flag} {cname}</h2>", "<table bordered striped>",
                _tbl_row("Filtro", fl_display)]

        if tier_filter is None:
            rows.append(_tbl_row("Fan [ F ]", counts['fan']))
            rows.append(_tbl_row("Mega Fan [ M ]", counts['mega']))
            rows.append(_tbl_row("Ultimate Fan [ U ]", counts['ultimate']))
        else:
            label = {
                'fan':      "Fan [ F ]",
                'mega':     "Mega Fan [ M ]",
                'ultimate': "Ultimate Fan [ U ]",
            }.get(tier_filter, "Todos")
            rows.append(_tbl_row(label, counts.get(tier_filter, 0)))

        rows.append(_tbl_row("Neste país", len(all_c)))
        rows.append(_tbl_row("Auto-Clean", f"{vault_h}hr"))
        rows.append("</table>")
        text = "\n".join(rows)

        if not all_c:
            return f"{text}\n<i>Nada nesse país.</i>", Keyboards.me_country_empty()

        total_pages = max(1, (len(all_c) + Config.ME_PER_PAGE - 1) // Config.ME_PER_PAGE)
        page = max(0, min(s.me_country_page, total_pages - 1))
        s.me_country_page = page
        pg = all_c[page * Config.ME_PER_PAGE:(page + 1) * Config.ME_PER_PAGE]
        page_items = [(c['id'], Utils.trunc(c.get('name') or '?', 12),
                       c.get('tier') or 'premium') for c in pg]

        return text, Keyboards.me_country(flag, page_items, page, total_pages)

    def _refresh_me_view(self, uid):
        s = self.sess(uid)
        if s.me_country:
            return self._me_country_panel(uid, s.me_country, tier_filter=s.me_filter)
        return self._me_groups_panel(uid, tier_filter=s.me_filter)

    def _find_user_cookie(self, uid, cid):
        for c in self.db.get_user_cookies(uid):
            if c['id'] == cid:
                return c
        return None

    def _get_scope_cookies(self, uid):
        s = self.sess(uid)
        flt = s.me_filter if s.me_filter in PAID_TIERS else None
        cs = self.db.get_user_cookies(uid, tier_filter=flt)
        if s.me_country:
            return [c for c in cs if (c.get('country') or 'XX') == s.me_country]
        return cs

    def _all_tokens(self, uid):
        s = self.sess(uid)
        out = []
        if s.hits_tmp and os.path.exists(s.hits_tmp):
            try:
                with open(s.hits_tmp, encoding='utf-8') as f:
                    for line in f:
                        try:
                            d = json.loads(line)
                            if d.get('email'):
                                out.append(d)
                        except Exception:
                            pass
            except Exception:
                pass
        return out

    def _scan_hit_cookies(self, uid):
        s = self.sess(uid)
        if s.mode != 'check':
            return []
        out = []
        for _, v in (s.final_hits or {}).items():
            if not isinstance(v, dict):
                continue
            ck = v.get('cookie')
            if not ck:
                continue
            out.append({
                'id': None,
                'tier': v.get('tier') or 'premium',
                'name': v.get('name') or 'Desconhecido',
                'country': v.get('country') or '',
                'plan': v.get('plan') or '',
                'email': v.get('email') or 'Desconhecido',
                'days_left': v.get('days_left', 0),
                'cookie': ck,
                'saved_at': 0,
            })
        return out

    # ----------------------------- grab / bulk -----------------------------
    async def _render_grab_panel(self, q, uid):
        s = self.sess(uid)
        c = self._find_user_cookie(uid, s.grab_cookie_id)
        if not c:
            await self.safe_edit(q,
                "<b>Cookie</b>\n<hr/>\n<i>Expirado.</i>", None)
            return
        tier = c.get('tier') or 'premium'
        text = "\n".join([
            "<h2>Cookie</h2>",
            "<table bordered striped>",
            _tbl_row("Email", Utils.safe_html(c.get('email'))),
            _tbl_row("País", Country.display(c.get('country'))),
            _tbl_row("Plano", Utils.safe_html(c.get('plan'))),
            _tbl_row("Nível", Formatter.tier_label(tier)),
            _tbl_row("Qtd", s.grab_count),
            "</table>",
        ])
        await self.safe_edit(q, text, Keyboards.grab_panel(s.grab_count))

    async def _render_bulk_cookie_panel(self, q, uid, total):
        s = self.sess(uid)
        scope = "do país" if s.me_country else "cofre todo"
        text = "\n".join([
            "<h2>Enviar Cookies</h2>",
            "<table bordered striped>",
            _tbl_row("Contexto", scope),
            _tbl_row("Disponíveis", total),
            _tbl_row("Qtd", s.bulk_count),
            "</table>",
        ])
        await self.safe_edit(q, text, Keyboards.bulk_cookie_panel(s.bulk_count))

    async def _render_bulk_token_panel(self, q, uid, total):
        s = self.sess(uid)
        scope = "do país" if s.me_country else "cofre todo"
        mode_lbl = "Simples" if s.token_mode == 'simple' else "Full"
        text = "\n".join([
            "<h2>Extrair Dados</h2>",
            "<table bordered striped>",
            _tbl_row("Contexto", scope),
            _tbl_row("Disponíveis", total),
            _tbl_row("Modo", mode_lbl),
            _tbl_row("Qtd", s.bulk_count),
            _tbl_row("Formato", Formatter.EXPORT_LABELS[s.bulk_type]),
            "</table>",
        ])
        await self.safe_edit(q, text,
            Keyboards.bulk_token_panel(s.bulk_count, s.bulk_type, s.token_mode))

    # ----------------------------- token selects -----------------------------
    def _render_token_select_vault(self, uid):
        s = self.sess(uid)
        flt = s.me_filter if s.me_filter in PAID_TIERS else None
        cookies = self.db.get_user_cookies(uid, tier_filter=flt)
        if not cookies:
            return "<b>Dados</b>\n<hr/>\n<i>Nada salvo nesse filtro.</i>", None
        cnt = min(s.tok_count, len(cookies))
        s.tok_count = cnt
        typ = s.tok_type
        mode_lbl = "Simples" if s.token_mode == 'simple' else "Full"
        fl = {'fan': "Fan", 'mega': "Mega Fan",
              'ultimate': "Ultimate Fan"}.get(s.me_filter, "Todos")
        text = "\n".join([
            "<h2>Dados</h2>",
            "<table bordered striped>",
            _tbl_row("Filtro", fl),
            _tbl_row("Qtd", f"{cnt} / {len(cookies)}"),
            _tbl_row("Modo", mode_lbl),
            _tbl_row("Formato", Formatter.EXPORT_LABELS[typ]),
            "</table>",
        ])
        return text, Keyboards.token_select_vault(cnt, len(cookies), typ, s.token_mode)

    async def _render_token_select_scan(self, q, uid):
        s = self.sess(uid)
        toks = self._all_tokens(uid)
        cnt = min(s.tok_count, len(toks))
        s.tok_count = cnt
        typ = s.tok_type or DEFAULT_TOKEN_TYPE
        mode_lbl = "Simples" if s.token_mode == 'simple' else "Full"
        text = "\n".join([
            "<h2>Dados</h2>",
            "<table bordered striped>",
            _tbl_row("Qtd", f"{cnt} / {len(toks)}"),
            _tbl_row("Modo", mode_lbl),
            _tbl_row("Formato", Formatter.EXPORT_LABELS[typ]),
            "</table>",
        ])
        await self.safe_edit(q, text,
            Keyboards.token_select_scan(cnt, len(toks), typ, s.token_mode))

    async def _render_token_select_hits(self, q, uid):
        s = self.sess(uid)
        hits = self._scan_hit_cookies(uid)
        cnt = min(s.tok_count, len(hits))
        s.tok_count = cnt
        typ = s.tok_type or DEFAULT_TOKEN_TYPE
        mode_lbl = "Simples" if s.token_mode == 'simple' else "Full"
        text = "\n".join([
            "<h2>Link TV dos hits</h2>",
            "<table bordered striped>",
            _tbl_row("Cookies", f"{cnt} / {len(hits)}"),
            _tbl_row("Modo", mode_lbl),
            _tbl_row("Formato", Formatter.EXPORT_LABELS[typ]),
            "</table>",
        ])
        await self.safe_edit(q, text,
            Keyboards.token_select_hits(cnt, len(hits), typ, s.token_mode))