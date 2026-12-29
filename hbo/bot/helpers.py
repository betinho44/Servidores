# language: Python 3 — helpers do bot
DEFAULT_TOKEN_MODE = 'simple'
DEFAULT_TOKEN_TYPE = 'mixed'
PAID_TIERS = ('basic', 'premium')

_TABLE_SPACER = "&nbsp;" * 28

EXPIRED_MSG = (
    "<b>Aviso!</b>\n"
    "<hr/>\n"
    "Seu tempo acabou. Entre em contato com o meu dono para conseguir mais tempo.\n\n"
    "<i>HBO Max Bot</i>"
)


class BusyError(RuntimeError):
    pass


def _tbl_row(label, value, bold_label=True):
    lbl = f"<b>{label}</b>" if bold_label else label
    return f"<tr><td>{lbl}</td><td>{value}</td><td>{_TABLE_SPACER}</td></tr>"