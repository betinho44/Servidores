# language: Python 3 — helpers e constantes compartilhadas do bot
import re

DEFAULT_TOKEN_MODE = 'simple'
DEFAULT_TOKEN_TYPE = 'netscape'

PAID_TIERS = ('fan', 'mega', 'ultimate')

DEAD_COOKIE_REASONS = (
    "login_redirect", "cookie_morto", "not_authenticated",
    "etp_rt_not_found", "no_token", "no_subscription", "no_user_id",
    "token_failed", "user_failed", "sub_failed",
)

EXPORT_TYPE_ALIASES = {
    'ns': 'netscape', 'netscape': 'netscape', 'txt': 'netscape',
    'json': 'json',
    'tv': 'tv', 'link': 'tv', 'activation': 'tv',
}
EXPORT_DEFAULT_TYPE = 'netscape'
EXPORT_DEFAULT_COUNT = 1

_TABLE_SPACER = "&nbsp;" * 28

EXPIRED_MSG = (
    "<b>Aviso!</b>\n"
    "<hr/>\n"
    "Seu tempo acabou. Entre em contato com o meu dono "
    "<b>@authentic_hell</b> para conseguir mais tempo.\n\n"
    "<i>By Sr. Hell - 安策</i>"
)


class BusyError(RuntimeError):
    """Compat — FairScheduler não impõe teto de fila."""


def _tbl_row(label, value, bold_label=True):
    lbl = f"<b>{label}</b>" if bold_label else label
    return f"<tr><td>{lbl}</td><td>{value}</td><td>{_TABLE_SPACER}</td></tr>"


def _strip_rich_tags(text):
    if not text:
        return ""
    t = text
    t = re.sub(r'<details[^>]*>', '', t)
    t = re.sub(r'</details>', '', t)
    t = re.sub(r'<summary[^>]*>(.*?)</summary>', r'\n<b>\1</b>', t, flags=re.S)
    t = re.sub(r'<h[1-6]>(.*?)</h[1-6]>', r'\n<b>\1</b>\n', t, flags=re.S)
    t = re.sub(r'<table[^>]*>', '', t)
    t = re.sub(r'</table>', '', t)
    t = re.sub(r'</?tr[^>]*>', '\n', t)
    t = re.sub(r'</?t[dh][^>]*>', ' ', t)
    t = t.replace('<hr/>', '━━━━━━━━━━━━━━━━━━━')
    return t.strip()