# language: Python 3 — PanelsMixin
from collections import defaultdict
from config.settings import Config, Country
from bot.helpers import PAID_TIERS, _tbl_row
from core.engine import Utils, Formatter
from bot.ui import Keyboards


class PanelsMixin:

    def _me_panel_or_close(self, uid):
        text, mk = self._refresh_me_view(uid)
        if not mk:
            mk = Keyboards.close_only()
        return text, mk

    def _me_groups_panel(self, uid, tier_filter=None):
        cookies = self.db.get_user_cookies(uid, tier_filter=tier_filter)
        counts = self.db.tier_counts(uid)
        s = self.sess(uid)

        fl_display = {None: "Todos", 'free': "Free [ F ]",
                      'premium': "Premium [ P+ ]"}.get(tier_filter, "Todos")

        rows = ["<h2>Cofre</h2>", "<table bordered striped>",
                _tbl_row("Filtro", fl_display)]
        if tier_filter is None:
            rows.append(_tbl_row("Free [ F ]", counts['free']))
            rows.append(_tbl_row("Premium [ P+ ]", counts['premium']))
        else:
            label = {'free': "Free", 'premium': "Premium"}.get(tier_filter, "Todos")
            rows.append(_tbl_row(label, counts.get(tier_filter, 0)))
        rows.append(_tbl_row("Auto-Clean", f"{Config.VAULT_HOURS}hr"))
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

        rows = [f"<h2>Cofre • {flag} {cname}</h2>", "<table bordered striped>",
                _tbl_row("Neste país", len(all_c)),
                _tbl_row("Total do cofre", f"{counts['free']}F / {counts['premium']}P"),
                _tbl_row("Auto-Clean", f"{Config.VAULT_HOURS}hr"),
                "</table>"]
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

    async def _render_grab_panel(self, q, uid):
        s = self.sess(uid)
        c = self._find_user_cookie(uid, getattr(s, 'grab_cookie_id', None)) if hasattr(s, 'grab_cookie_id') else None
        if not c:
            await self.safe_edit(q,
                "<b>Cookie</b>\n<hr/>\n<i>Expirado.</i>", None)
            return
        tier = c.get('tier') or 'premium'
        text = "\n".join([
            "<h2>Cookie</h2>", "<table bordered striped>",
            _tbl_row("Nome", Utils.safe_html(c.get('name'))),
            _tbl_row("País", Country.display(c.get('country'))),
            _tbl_row("Plano", Utils.safe_html(c.get('plan'))),
            _tbl_row("Nível", Formatter.tier_label(tier)),
            _tbl_row("Qtd", getattr(s, 'grab_count', 1)),
            "</table>",
        ])
        await self.safe_edit(q, text, Keyboards.grab_panel(getattr(s, 'grab_count', 1)))

    async def _render_bulk_cookie_panel(self, q, uid, total):
        s = self.sess(uid)
        scope = "do país" if s.me_country else "cofre todo"
        text = "\n".join([
            "<h2>Enviar Cookies</h2>", "<table bordered striped>",
            _tbl_row("Contexto", scope),
            _tbl_row("Disponíveis", total),
            _tbl_row("Qtd", getattr(s, 'bulk_count', 1)),
            "</table>",
        ])
        await self.safe_edit(q, text, Keyboards.bulk_cookie_panel(getattr(s, 'bulk_count', 1)))