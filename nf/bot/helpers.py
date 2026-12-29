# language: Python 3 — helpers e constantes compartilhadas do bot
# BusyError mantido por compat: FairScheduler não levanta mais, mas os
# except espalhados pelo código continuam válidos.

import re

DEFAULT_TOKEN_MODE = 'simple'
DEFAULT_TOKEN_TYPE = 'mixed'

PAID_TIERS = ('basic', 'standard', 'premium')

DEAD_COOKIE_REASONS = ("login_redirect", "login_redirect_proxy",
                       "cookie_morto", "NOT_AUTHENTICATED", "sem_netflix_id")

NFT_TYPE_ALIASES = {
    'mob': 'mobile', 'mobile': 'mobile', 'telefone': 'mobile', 'phone': 'mobile',
    'tv': 'tv', 'television': 'tv', 'televisao': 'tv', 'televisão': 'tv',
    'pc': 'desktop', 'desktop': 'desktop', 'comp': 'desktop',
    'computador': 'desktop', 'computer': 'desktop',
}
NFT_DEFAULT_TYPE = 'tv'
NFT_DEFAULT_COUNT = 1

_TABLE_SPACER = "&nbsp;" * 28

# Aviso enviado a um user temporário cujo tempo expirou. Rate-limited no
# auth_middleware (a cada ~2min por uid) para não floodar.
EXPIRED_MSG = (
    "<b>Aviso!</b>\n"
    "<hr/>\n"
    "Seu tempo acabou. Entre em contato com o meu dono "
    "<b>@authentic_hell</b> para conseguir mais tempo.\n\n"
    "<i>By Sr. Hell - 安策</i>"
)


class BusyError(RuntimeError):
    """Compat — FairScheduler não impõe teto de fila. Nunca levantado,
    mas os `except BusyError` espalhados pelo código continuam válidos."""


def _tbl_row(label, value, bold_label=True):
    lbl = f"<b>{label}</b>" if bold_label else label
    return f"<tr><td>{lbl}</td><td>{value}</td><td>{_TABLE_SPACER}</td></tr>"


def _strip_rich_tags(text):
    """Remove tags que o parser clássico não aceita. Fallback final para
    quando o rich falha e o texto tem <details>, <table>, <hr/> etc."""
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