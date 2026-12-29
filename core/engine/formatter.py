# language: Python 3 — Formatter: painel vivo, mensagens de cookie, exportadores
import json
import time

from config.settings import Config, Country
from core.engine.helpers import _sanitize_cookie_dict
from core.engine.utils import Utils


class Formatter:
    EXPORT_LABELS = {
        'netscape': 'Netscape',
        'json': 'JSON',
        'tv': 'TV Link',
    }

    _DEVICE_LABEL = {
        'netscape': 'Netscape',
        'json': 'JSON',
        'tv': 'TV Link',
    }

    @staticmethod
    def _device_label(typ):
        return Formatter._DEVICE_LABEL.get(typ, 'Netscape')

    @staticmethod
    def live_panel(mode, checked, total, fan, mega, ultimate, free, fails, tick=0):
        pct = int((checked / total) * 100) if total else 0
        label = "Verificação" if mode != 'nftoken' else "Extração"
        spins = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
        spin = spins[tick % len(spins)]
        return (
            f"<h2>Crunchyroll</h2>"
            f"<h3>{spin} {label} · Cookies</h3>"
            f"<table bordered striped>"
            f"<tr><td><b>Progresso</b></td><td>{pct}% ({checked}/{total})</td></tr>"
            f"<tr><td><b>Ultimate</b></td><td>{ultimate}</td></tr>"
            f"<tr><td><b>Mega Fan</b></td><td>{mega}</td></tr>"
            f"<tr><td><b>Fan</b></td><td>{fan}</td></tr>"
            f"<tr><td><b>Free</b></td><td>{free}</td></tr>"
            f"<tr><td><b>Falhas</b></td><td>{fails}</td></tr>"
            f"</table>"
        )

    @staticmethod
    def tier_label(t):
        return {'fan': 'Fan',
                'mega': 'Mega Fan',
                'ultimate': 'Ultimate Fan',
                'premium': 'Premium',
                'free': 'Free'}.get(t, 'Premium')

    @staticmethod
    def cookie_message(c):
        flag = Country.flag(c.get('country'))
        cname = Country.name(c.get('country'))
        cd = c.get('cookie') or {}
        if isinstance(cd, str):
            try:
                cd = json.loads(cd)
            except Exception:
                cd = {}
        if not isinstance(cd, dict):
            cd = {}
        cd_clean = _sanitize_cookie_dict(cd)
        ns = Utils.dict_to_netscape(cd_clean).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        exp = c.get('expires_at')
        if not exp:
            try:
                exp = int(c.get('saved_at') or time.time()) + Config.VAULT_HOURS * 3600
            except Exception:
                exp = int(time.time()) + Config.VAULT_HOURS * 3600
        days_left = c.get('days_left', 0)
        return (
            f"<h3>Cookie</h3>"
            f"<table bordered striped>"
            f"<tr><td><b>Email</b></td><td>{Utils.safe_html(c.get('email'))}</td></tr>"
            f"<tr><td>País</td><td>{flag} {Utils.safe_html(cname)}</td></tr>"
            f"<tr><td>Plano</td><td>{Utils.safe_html(c.get('plan'))}</td></tr>"
            f"<tr><td>Dias restantes</td><td>{days_left}</td></tr>"
            f"<tr><td>Expira em</td><td>{Utils.format_date_only(exp)}</td></tr>"
            f"</table>"
            f"<p><b>Tipo:</b> Cookies</p>"
            f"<blockquote>Segure e copie abaixo</blockquote>"
            f"<pre>{ns}</pre>"
        )

    @staticmethod
    def token_message(td, acc, typ):
        """Gera mensagem com os dados do cookie no formato escolhido."""
        cd = (acc or {}).get('cookie') or {}
        cd_clean = _sanitize_cookie_dict(cd)
        flag = Country.flag((acc or {}).get('country'))
        cname = Country.name((acc or {}).get('country'))
        email = Utils.safe_html((acc or {}).get('email'))
        plan = Utils.safe_html((acc or {}).get('plan'))
        days = (acc or {}).get('days_left', 0)
        disp = Formatter._device_label(typ)

        if typ == 'tv':
            url = "https://www.crunchyroll.com/activate"
            body = f'<p><a href="{url}">Abrir página de ativação</a></p>'
        elif typ == 'json':
            body = f"<pre>{Utils.dict_to_json(cd_clean)}</pre>"
        else:
            body = f"<pre>{Utils.dict_to_netscape(cd_clean)}</pre>"

        return (
            f"<h2>Crunchyroll • {disp}</h2>"
            f"<table bordered striped>"
            f"<tr><td><b>Email</b></td><td>{email}</td></tr>"
            f"<tr><td>País</td><td>{flag} {cname}</td></tr>"
            f"<tr><td>Plano</td><td>{plan}</td></tr>"
            f"<tr><td><b>Dias restantes</b></td><td>{days}</td></tr>"
            f"</table>"
            f"<blockquote>Após o login, sua sessão pode ser removida pelo administrador.</blockquote>"
            f"{body}"
        )

    @staticmethod
    def token_message_simple(td, acc, typ):
        return Formatter.token_message(td, acc, typ)

    @staticmethod
    def token_message_mixed(td, acc):
        return Formatter.token_message(td, acc, 'tv')

    @staticmethod
    def export_cookie_txt(dd, idx):
        flag = Country.flag(dd.get('country'))
        cname = Country.name(dd.get('country'))
        tier = dd.get('tier') or 'premium'
        lines = [f"========== HIT #{idx} =========="]
        for key, label in [('email', 'Email'), ('country', 'País'),
                           ('plan', 'Plano'), ('plan_code', 'Código do Plano'),
                           ('days_left', 'Dias Restantes'),
                           ('next_renewal', 'Próxima Renovação'),
                           ('status', 'Status'),
                           ('email_verified', 'Email Verificado'),
                           ('user_id', 'User ID')]:
            v = dd.get(key, 'Desconhecido')
            if key == 'country':
                v = f"{flag} {cname}"
            lines.append(f"{label}: {Utils.clean_unicode(str(v))}")
        lines.append(f"Nível: {Formatter.tier_label(tier)}")
        cd = dd.get('cookie', {})
        if isinstance(cd, dict):
            cd = _sanitize_cookie_dict(cd)
            ns = Utils.dict_to_netscape(cd)
        else:
            ns = str(cd)
        return "\n".join(lines) + "\n\n--- Cookie (Netscape) ---\n" + ns + f"\n\n{Config.WATERMARK}"

    @staticmethod
    def export_token_txt(ti, acc, idx, typ='tv'):
        acc = acc or {}
        tier = acc.get('tier') or 'premium'
        email = acc.get('email', 'Desconhecido')
        plan = acc.get('plan', 'Desconhecido')
        days = acc.get('days_left', 0)
        cd = acc.get('cookie') or {}
        cd_clean = _sanitize_cookie_dict(cd) if isinstance(cd, dict) else {}

        if typ == 'tv':
            url = "https://www.crunchyroll.com/activate"
            body = f"Link: {url}\nUser Code: (fornecido na TV)"
        elif typ == 'json':
            body = Utils.dict_to_json(cd_clean)
        else:
            body = Utils.dict_to_netscape(cd_clean)

        return (f"========== TOKEN #{idx} ==========\n"
                f"Email: {Utils.clean_unicode(str(email))}\n"
                f"País: {Country.flag(acc.get('country'))} {Country.name(acc.get('country'))}\n"
                f"Plano: {Utils.clean_unicode(str(plan))}\n"
                f"Nível: {Formatter.tier_label(tier)}\n"
                f"Dias Restantes: {days}\n"
                f"Tipo: {Formatter.EXPORT_LABELS.get(typ, 'TV')}\n\n"
                f"{body}\n\n{Config.WATERMARK}")