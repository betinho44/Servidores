# language: Python 3 — camada de UI/interação com a API do Telegram
import asyncio
import logging
import re as _re
import time
import warnings
from collections import defaultdict

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Message
from telegram.error import BadRequest, RetryAfter, TimedOut, NetworkError
from telegram.warnings import PTBUserWarning

from config.settings import HELP_ITEMS, HELP_PER_PAGE, Country
from core.engine import Formatter, Utils

log = logging.getLogger("Crunchyroll.UI")


# ==================================================================
# TECLADOS INLINE
# ==================================================================
class Keyboards:

    @staticmethod
    def start_msg(username=None, tested_count=0, time_left_sec=None):
        try:
            name = Utils.safe_html(username) if username else "Usuário"
        except Exception:
            name = "Usuário"
        try:
            tested_s = Utils.format_count(tested_count)
        except Exception:
            tested_s = "0"
        try:
            time_s = Utils.format_time_remaining(time_left_sec)
        except Exception:
            time_s = "∞"
        return (
            "<b>CrunchyRoll VIP Bot</b>\n"
            "<hr/>\n"
            f"<b>Usuário</b> · {name}\n"
            f"<b>Testadas</b> · {tested_s}\n"
            f"<b>Tempo restante</b> · {time_s}\n\n"
            "<i>Verifique, valide e ative TVs Crunchyroll.</i>\n\n"
            "<b>Passo 1</b> · Escolha um modo\n"
            "<b>Passo 2</b> · Envie .txt / .json / .lce / .zip\n"
            "<b>Passo 3</b> · Receba os resultados"
        )

    @staticmethod
    def main(with_proxy=False):
        rows = [[InlineKeyboardButton("Verificar Conta", callback_data="mode_check"),
                 InlineKeyboardButton("Obter Dados", callback_data="mode_nftoken")],
                [InlineKeyboardButton("Limpar Cookies", callback_data="mode_clean"),
                 InlineKeyboardButton("Login TV", callback_data="mode_tvlogin")]]
        if with_proxy:
            rows.append([InlineKeyboardButton("Atualizar", callback_data="refresh_proxy")])
        rows.append([InlineKeyboardButton("Ajuda", callback_data="open_help")])
        return InlineKeyboardMarkup(rows)

    @staticmethod
    def live(mode):
        lbl, cb = (("Pegue Dados", "grab_tokens") if mode == 'nftoken'
                   else ("Pegue Cookies", "grab_cookies"))
        return InlineKeyboardMarkup([
            [InlineKeyboardButton("Parar", callback_data="stop_check"),
             InlineKeyboardButton("Pegue hits", callback_data="get_hits")],
            [InlineKeyboardButton(lbl, callback_data=cb)]])

    @staticmethod
    def live_stopping(mode):
        return InlineKeyboardMarkup([
            [InlineKeyboardButton("Parando...", callback_data="stop_check")],
        ])

    @staticmethod
    def result(mode):
        rows = [[InlineKeyboardButton("Arquivo .txt", callback_data="result_txt"),
                 InlineKeyboardButton("Arquivo .zip", callback_data="result_zip")]]
        if mode == 'nftoken':
            rows.append([InlineKeyboardButton("Seus Dados", callback_data="token_select")])
        elif mode == 'check':
            rows.append([InlineKeyboardButton("Pegar TV Link", callback_data="scan_tokens")])
        return InlineKeyboardMarkup(rows)

    @staticmethod
    def back_main():
        return InlineKeyboardMarkup(
            [[InlineKeyboardButton("Voltar", callback_data="back_main")]])

    @staticmethod
    def check_start(proxy_on=False):
        def mk(on):
            lbl = "ON ( Lento )" if on else "OFF ( rápido )"
            return f"[ {lbl} ]" if on == proxy_on else lbl
        return InlineKeyboardMarkup([
            [InlineKeyboardButton(mk(True),  callback_data="check_proxy:on"),
             InlineKeyboardButton(mk(False), callback_data="check_proxy:off")],
            [InlineKeyboardButton("Iniciar", callback_data="start_check"),
             InlineKeyboardButton("Reiniciar", callback_data="reset_check")],
        ])

    @staticmethod
    def start_only():
        return InlineKeyboardMarkup(
            [[InlineKeyboardButton("Iniciar", callback_data="start_check")]])

    @staticmethod
    def recheck_cancel():
        return InlineKeyboardMarkup(
            [[InlineKeyboardButton("Cancelar", callback_data="me_recheck_cancel")]])

    @staticmethod
    def recheck_cancelling():
        return InlineKeyboardMarkup(
            [[InlineKeyboardButton("Cancelando...", callback_data="me_recheck_cancel")]])

    @staticmethod
    def close_only():
        return InlineKeyboardMarkup(
            [[InlineKeyboardButton("Fechar", callback_data="me_close")]])

    @staticmethod
    def _filter_row(counts, tier_filter):
        def mark(l, k):
            return f"[ {l} ]" if tier_filter == k else l
        return [
            [InlineKeyboardButton(mark("Todos", None), callback_data="me_filter:")],
            [
                InlineKeyboardButton(mark(f"F ({counts['fan']})", 'fan'),
                                     callback_data="me_filter:fan"),
                InlineKeyboardButton(mark(f"M ({counts['mega']})", 'mega'),
                                     callback_data="me_filter:mega"),
                InlineKeyboardButton(mark(f"U ({counts['ultimate']})", 'ultimate'),
                                     callback_data="me_filter:ultimate"),
            ],
        ]

    @staticmethod
    def nav_row(page, total_pages, prefix):
        left = (InlineKeyboardButton("«", callback_data=f"{prefix}:prev") if page > 0
                else InlineKeyboardButton("·", callback_data="me_noop"))
        mid = InlineKeyboardButton(f"{page+1}/{total_pages}", callback_data="me_noop")
        right = (InlineKeyboardButton("»", callback_data=f"{prefix}:next")
                 if page < total_pages - 1
                 else InlineKeyboardButton("·", callback_data="me_noop"))
        return [left, mid, right]

    @staticmethod
    def me_groups(counts, tier_filter, page_countries, page, total_pages):
        rows = list(Keyboards._filter_row(counts, tier_filter))
        for i in range(0, len(page_countries), 2):
            row = []
            for ctry, n in page_countries[i:i + 2]:
                flag = Country.flag(ctry if ctry != 'XX' else '')
                cname = Country.name(ctry) if ctry != 'XX' else 'Desconhecido'
                cname = Utils.trunc(cname, 10)
                row.append(InlineKeyboardButton(f"{flag} {cname} ({n})",
                                                callback_data=f"me_grp:{ctry}"))
            rows.append(row)
        rows.append(Keyboards.nav_row(page, total_pages, "me_pg"))
        rows.append([InlineKeyboardButton("Cookies", callback_data="me_bulk_cookies"),
                     InlineKeyboardButton("Dados", callback_data="me_bulk_tokens")])
        rows.append([InlineKeyboardButton("Deduplicar", callback_data="me_dedup"),
                     InlineKeyboardButton("Re-checkar", callback_data="me_recheck")])
        rows.append([InlineKeyboardButton("Fechar", callback_data="me_close")])
        return InlineKeyboardMarkup(rows)

    @staticmethod
    def me_groups_empty(counts, tier_filter):
        return InlineKeyboardMarkup([
            *Keyboards._filter_row(counts, tier_filter),
            [InlineKeyboardButton("Deduplicar", callback_data="me_dedup"),
             InlineKeyboardButton("Re-checkar", callback_data="me_recheck")],
            [InlineKeyboardButton("Fechar", callback_data="me_close")]])

    @staticmethod
    def me_country(flag, page_items, page, total_pages):
        rows = []
        for i in range(0, len(page_items), 2):
            row = []
            for cid, nm, tier in page_items[i:i + 2]:
                tag = {'fan': '[F]', 'mega': '[M]', 'ultimate': '[U]'}.get(tier, '[P]')
                row.append(InlineKeyboardButton(f"{tag} {nm}", callback_data=f"me_ck:{cid}"))
            rows.append(row)
        rows.append(Keyboards.nav_row(page, total_pages, "me_cpg"))
        rows.append([InlineKeyboardButton(f"Cookies {flag}".rstrip(), callback_data="me_bulk_cookies"),
                     InlineKeyboardButton(f"Dados {flag}".rstrip(), callback_data="me_bulk_tokens")])
        rows.append([InlineKeyboardButton("Deduplicar", callback_data="me_dedup"),
                     InlineKeyboardButton("Re-checkar", callback_data="me_recheck")])
        rows.append([InlineKeyboardButton("Voltar", callback_data="me_refresh")])
        return InlineKeyboardMarkup(rows)

    @staticmethod
    def me_country_empty():
        return InlineKeyboardMarkup([
            [InlineKeyboardButton("Deduplicar", callback_data="me_dedup"),
             InlineKeyboardButton("Re-checkar", callback_data="me_recheck")],
            [InlineKeyboardButton("Voltar", callback_data="me_refresh")]])

    @staticmethod
    def grab_panel(count):
        return InlineKeyboardMarkup([
            [InlineKeyboardButton("−", callback_data="me_dec"),
             InlineKeyboardButton(f"{count}", callback_data="me_noop"),
             InlineKeyboardButton("+", callback_data="me_inc")],
            [InlineKeyboardButton("Confirmar e Enviar", callback_data="me_confirm")],
            [InlineKeyboardButton("Voltar", callback_data="me_back_ctx")]])

    @staticmethod
    def bulk_cookie_panel(count):
        return InlineKeyboardMarkup([
            [InlineKeyboardButton("−", callback_data="me_bk_dec"),
             InlineKeyboardButton(f"{count}", callback_data="me_noop"),
             InlineKeyboardButton("+", callback_data="me_bk_inc")],
            [InlineKeyboardButton("Confirmar e Enviar", callback_data="me_bk_confirm")],
            [InlineKeyboardButton("Voltar", callback_data="me_back_ctx")]])

    @staticmethod
    def _mode_row(mode, prefix):
        def mark(m):
            label = "Simples" if m == 'simple' else "Full"
            return f"[ {label} ]" if m == mode else label
        return [
            InlineKeyboardButton(mark('simple'), callback_data=f"{prefix}:simple"),
            InlineKeyboardButton(mark('full'),   callback_data=f"{prefix}:full"),
        ]

    @staticmethod
    def _token_type_rows(typ, prefix):
        def mark(t):
            return f"[ {Formatter.EXPORT_LABELS[t]} ]" if t == typ else Formatter.EXPORT_LABELS[t]
        return [
            [InlineKeyboardButton(mark('netscape'), callback_data=f"{prefix}:netscape"),
             InlineKeyboardButton(mark('json'), callback_data=f"{prefix}:json"),
             InlineKeyboardButton(mark('tv'), callback_data=f"{prefix}:tv")],
        ]

    @staticmethod
    def bulk_token_panel(count, typ, mode):
        rows = [
            Keyboards._mode_row(mode, "me_bk_mode"),
            [InlineKeyboardButton("−", callback_data="me_bk_dec"),
             InlineKeyboardButton(f"{count}", callback_data="me_noop"),
             InlineKeyboardButton("+", callback_data="me_bk_inc")],
        ]
        rows += Keyboards._token_type_rows(typ, "me_bk_type")
        rows.append([InlineKeyboardButton("Confirmar e Enviar", callback_data="me_bk_confirm")])
        rows.append([InlineKeyboardButton("Voltar", callback_data="me_back_ctx")])
        return InlineKeyboardMarkup(rows)

    @staticmethod
    def token_select_vault(count, total, typ, mode):
        rows = [
            Keyboards._mode_row(mode, "tk_mode"),
            [InlineKeyboardButton("−", callback_data="tk_dec"),
             InlineKeyboardButton(f"{count} / {total}", callback_data="tk_noop"),
             InlineKeyboardButton("+", callback_data="tk_inc")],
        ]
        rows += Keyboards._token_type_rows(typ, "tk_type")
        rows.append([InlineKeyboardButton("Confirmar e Enviar", callback_data="tk_confirm")])
        rows.append([InlineKeyboardButton("Voltar", callback_data="me_refresh")])
        return InlineKeyboardMarkup(rows)

    @staticmethod
    def token_select_scan(count, total, typ, mode):
        rows = [
            Keyboards._mode_row(mode, "tk_mode_s"),
            [InlineKeyboardButton("−", callback_data="tk_dec_s"),
             InlineKeyboardButton(f"{count} / {total}", callback_data="tk_noop"),
             InlineKeyboardButton("+", callback_data="tk_inc_s")],
        ]
        rows += Keyboards._token_type_rows(typ, "tk_type_s")
        rows.append([InlineKeyboardButton("Confirmar e Enviar", callback_data="tk_confirm_s")])
        return InlineKeyboardMarkup(rows)

    @staticmethod
    def token_select_hits(count, total, typ, mode):
        rows = [
            Keyboards._mode_row(mode, "tk_mode_h"),
            [InlineKeyboardButton("−", callback_data="tk_dec_h"),
             InlineKeyboardButton(f"{count} / {total}", callback_data="tk_noop"),
             InlineKeyboardButton("+", callback_data="tk_inc_h")],
        ]
        rows += Keyboards._token_type_rows(typ, "tk_type_h")
        rows.append([InlineKeyboardButton("Confirmar e Enviar", callback_data="tk_confirm_h")])
        rows.append([InlineKeyboardButton("Voltar", callback_data="scan_tokens_back")])
        return InlineKeyboardMarkup(rows)


# ==================================================================
# HELP PANEL
# ==================================================================
class HelpPanel:
    @staticmethod
    def page(page):
        total = (len(HELP_ITEMS) + HELP_PER_PAGE - 1) // HELP_PER_PAGE
        page = max(0, min(page, total - 1))
        start = page * HELP_PER_PAGE
        items = HELP_ITEMS[start:start + HELP_PER_PAGE]
        rows = []
        for i in range(0, len(items), 2):
            row = []
            for off, (cmd, _, _) in enumerate(items[i:i + 2]):
                idx = start + i + off
                row.append(InlineKeyboardButton(cmd, callback_data=f"help_i:{idx}"))
            rows.append(row)
        nav = [
            InlineKeyboardButton("«", callback_data=f"help_p:{page-1}") if page > 0
            else InlineKeyboardButton("·", callback_data="help_noop"),
            InlineKeyboardButton(f"{page+1}/{total}", callback_data="help_noop"),
            InlineKeyboardButton("»", callback_data=f"help_p:{page+1}") if page < total-1
            else InlineKeyboardButton("·", callback_data="help_noop"),
        ]
        rows.append(nav)
        rows.append([InlineKeyboardButton("Sair", callback_data="help_exit")])
        text = ("<b>Ajuda · CrunchyRoll VIP</b>\n"
                "<hr/>\n"
                "Clique em um item para ver detalhes e exemplos de uso.\n"
                f"Página <b>{page+1}</b> de <b>{total}</b>.")
        return text, InlineKeyboardMarkup(rows)

    @staticmethod
    def detail(idx):
        if idx < 0 or idx >= len(HELP_ITEMS):
            idx = 0
        cmd, short, detail = HELP_ITEMS[idx]
        page = idx // HELP_PER_PAGE
        short_lines = [l.strip() for l in (short or "").split("\n") if l.strip()]
        short_block = "".join(f"<p><i>{l}</i></p>" for l in short_lines)
        text = (f"<b>{cmd}</b>\n"
                "<hr/>\n"
                f"{short_block}\n"
                f"{detail}")
        mk = InlineKeyboardMarkup([
            [InlineKeyboardButton("Voltar", callback_data=f"help_p:{page}")],
            [InlineKeyboardButton("Sair", callback_data="help_exit")]])
        return text, mk


# ==================================================================
# NORMALIZAÇÃO RICH
# ==================================================================
_RICH_PROTECT_RE = _re.compile(
    r'<(code|pre)\b[^>]*>.*?</\1>',
    flags=_re.S | _re.I,
)
_RICH_SINGLE_NL_RE = _re.compile(r'(?<!\n)\n(?!\n)')
_RICH_STASH_RE = _re.compile(r'\x00K(\d+)\x00')

_RICH_BLOCK_TAGS = (
    'hr', 'table', 'thead', 'tbody', 'tr', 'td', 'th',
    'details', 'summary', 'blockquote',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
    'p', 'pre', 'div', 'ul', 'ol', 'li',
)


def _rich_normalize_newlines(text):
    if not text or '\n' not in text:
        return text

    stash = []
    def _keep(m):
        stash.append(m.group(0))
        return f"\x00K{len(stash) - 1}\x00"

    out = _RICH_PROTECT_RE.sub(_keep, text)

    for tag in _RICH_BLOCK_TAGS:
        out = _re.sub(rf'\n(?=</?{tag}\b)', '', out)
        out = _re.sub(rf'(</{tag}>)\n', r'\1', out)
        out = _re.sub(rf'(<{tag}\b[^>]*>)\n', r'\1', out)

    out = out.replace('\n\n', '<br/><br/>')
    out = _RICH_SINGLE_NL_RE.sub('<br/>', out)

    out = _RICH_STASH_RE.sub(lambda m: stash[int(m.group(1))], out)
    return out


# ==================================================================
# UI DO TELEGRAM
# ==================================================================
class TelegramUI:
    BRAILLE = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
    EDIT_MIN_INTERVAL = 1.0
    RICH_MAX_CHARS = 4096
    CLASSIC_SPLIT_CHARS = 3800
    API_TIMEOUT = 20.0
    PANEL_FIXED_LINES = 12

    def __init__(self):
        self.app = None
        self._edit_locks = defaultdict(asyncio.Lock)
        self._last_edit = {}
        self._rich_fail_count = 0
        self._classic_fail_count = 0

    def attach(self, app):
        self.app = app
        return self

    def pad_to_lines(self, text, n=None):
        if not text:
            return text
        n = n or self.PANEL_FIXED_LINES
        body = text
        hr_count = body.count("<hr/>")
        lines = body.split("\n")
        visible = len(lines) + hr_count
        if visible >= n:
            return body
        filler = "\n" * (n - visible)
        return body + filler

    async def answer_callback(self, query, text=None, **kw):
        try:
            if text is None:
                await query.answer(**kw)
            else:
                await query.answer(text, **kw)
            return True
        except BadRequest as e:
            log.debug(f"answer_callback: {e}")
            return False
        except Exception as e:
            log.debug(f"answer_callback: {type(e).__name__}: {e}")
            return False

    async def _do_rich(self, method, payload):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", PTBUserWarning)
                coro = self.app.bot.do_api_request(
                    method, api_kwargs=payload, return_type=Message)
                res = await asyncio.wait_for(coro, timeout=self.API_TIMEOUT)
            return True, res, None
        except BadRequest as e:
            return False, None, e
        except RetryAfter as e:
            return False, None, e
        except (TimedOut, NetworkError) as e:
            return False, None, e
        except asyncio.TimeoutError:
            return False, None, TimeoutError("api_timeout")
        except Exception as e:
            return False, None, e

    async def send_rich_message(self, chat_id, text, reply_markup=None,
                                pad=False):
        if self.app is None:
            log.warning("send_rich_message: app não anexado")
            return None
        if not text:
            return None

        text = _rich_normalize_newlines(text)
        if pad:
            text = self.pad_to_lines(text)

        if len(text) <= self.RICH_MAX_CHARS:
            payload = {"chat_id": chat_id, "rich_message": {"html": text}}
            if reply_markup is not None:
                payload["reply_markup"] = reply_markup.to_dict()
            ok, res, err = await self._do_rich("sendRichMessage", payload)
            if ok and res is not None:
                return res
            self._rich_fail_count += 1
            if err is not None:
                log.warning(
                    f"sendRichMessage falhou (#{self._rich_fail_count}): "
                    f"{type(err).__name__}: {err} — fallback clássico")
        return await self._send_classic(chat_id, text, reply_markup)

    async def edit_rich_message(self, chat_id, msg_id, text, reply_markup=None,
                                pad=False):
        if not msg_id or self.app is None:
            return False
        key = (chat_id, msg_id)
        lock = self._edit_locks[key]
        rich_done = False

        async with lock:
            now = time.time()
            last = self._last_edit.get(key, 0.0)
            gap = now - last
            if 0 < gap < self.EDIT_MIN_INTERVAL:
                try:
                    await asyncio.sleep(self.EDIT_MIN_INTERVAL - gap)
                except Exception:
                    pass

            text = _rich_normalize_newlines(text)
            if pad:
                text = self.pad_to_lines(text)

            if len(text) <= self.RICH_MAX_CHARS:
                payload = {
                    "chat_id": chat_id,
                    "message_id": msg_id,
                    "rich_message": {"html": text},
                }
                if reply_markup is not None:
                    payload["reply_markup"] = reply_markup.to_dict()
                ok, _, err = await self._do_rich("editMessageText", payload)
                if ok:
                    self._last_edit[key] = time.time()
                    rich_done = True
                elif isinstance(err, BadRequest):
                    s = str(err).lower()
                    if "message is not modified" in s:
                        self._last_edit[key] = time.time()
                        rich_done = True
                    else:
                        log.debug(f"editMessageText(rich): {err}")
                elif err is not None:
                    log.debug(f"editMessageText(rich): {type(err).__name__}: {err}")

        if rich_done:
            return True
        return await self.edit_message(chat_id, msg_id, text, reply_markup)

    async def _send_classic(self, chat_id, text, reply_markup=None):
        plain = _rich_to_classic(text or "")
        if not plain:
            return None

        try:
            return await self.app.bot.send_message(
                chat_id, plain, parse_mode='HTML', reply_markup=reply_markup)
        except BadRequest as e:
            log.warning(f"send_message HTML recusado: {e}")

        plain2 = _strip_html(plain)
        if len(plain2) <= self.CLASSIC_SPLIT_CHARS:
            try:
                return await self.app.bot.send_message(
                    chat_id, plain2, reply_markup=reply_markup)
            except Exception as e:
                self._classic_fail_count += 1
                log.error(f"send_message plain falhou: {type(e).__name__}: {e}")
                return None

        chunk = plain2[:self.CLASSIC_SPLIT_CHARS]
        try:
            return await self.app.bot.send_message(
                chat_id, chunk, reply_markup=reply_markup)
        except Exception as e:
            self._classic_fail_count += 1
            log.error(f"send_message split falhou: {type(e).__name__}: {e}")
            return None

    async def edit_message(self, chat_id, msg_id, text,
                           reply_markup=None, parse_mode='HTML'):
        if not msg_id or self.app is None:
            return False
        key = (chat_id, msg_id)
        lock = self._edit_locks[key]
        async with lock:
            now = time.time()
            last = self._last_edit.get(key, 0.0)
            gap = now - last
            if 0 < gap < self.EDIT_MIN_INTERVAL:
                try:
                    await asyncio.sleep(self.EDIT_MIN_INTERVAL - gap)
                except Exception:
                    pass
            try:
                await self.app.bot.edit_message_text(
                    chat_id=chat_id, message_id=msg_id, text=text,
                    parse_mode=parse_mode, reply_markup=reply_markup)
                self._last_edit[key] = time.time()
                return True
            except BadRequest as e:
                s = str(e).lower()
                if "message is not modified" in s:
                    self._last_edit[key] = time.time()
                    return True
                if "message to edit not found" in s:
                    return False
                log.debug(f"edit_message: {e}")
                return False
            except Exception as e:
                log.debug(f"edit_message: {type(e).__name__}: {e}")
                return False

    async def send_message(self, chat_id, text,
                           reply_markup=None, parse_mode='HTML',
                           disable_web_page_preview=False):
        if self.app is None:
            return None
        try:
            return await self.app.bot.send_message(
                chat_id, text, parse_mode=parse_mode,
                reply_markup=reply_markup,
                disable_web_page_preview=disable_web_page_preview)
        except BadRequest as e:
            log.warning(f"send_message HTML recusado: {e}")
            plain = _strip_html(text)
            try:
                return await self.app.bot.send_message(
                    chat_id, plain, reply_markup=reply_markup)
            except Exception as e2:
                log.error(f"send_message fallback: {e2}")
                return None
        except Exception as e:
            log.error(f"send_message: {type(e).__name__}: {e}")
            return None

    async def send_document(self, chat_id, document, caption=None,
                            parse_mode='HTML'):
        if self.app is None:
            return None
        try:
            return await self.app.bot.send_document(
                chat_id, document=document, caption=caption,
                parse_mode=parse_mode)
        except Exception as e:
            log.error(f"send_document: {type(e).__name__}: {e}")
            return None

    async def animate(self, bot, chat_id, msg_id, stop_event, base_text):
        idx = 0
        delay = 0.4
        while not stop_event.is_set():
            f = self.BRAILLE[idx % len(self.BRAILLE)]
            try:
                await bot.edit_message_text(chat_id=chat_id, message_id=msg_id,
                                            text=f"{f} {base_text}")
            except BadRequest:
                pass
            except Exception:
                pass
            idx += 1
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass
            delay = min(delay * 1.15, 2.0)

    async def error_handler(self, update, context):
        err = context.error
        if isinstance(err, BadRequest):
            msg = str(err).lower()
            if any(s in msg for s in ("query is too old", "query id is invalid",
                                      "response timeout", "message is not modified")):
                return
        if err is None:
            return
        log.warning(f"Handler: {type(err).__name__}: {err}")


# ==================================================================
# HELPERS
# ==================================================================
_TAG_RE = None


def _strip_html(s):
    global _TAG_RE
    if _TAG_RE is None:
        _TAG_RE = _re.compile(r'<[^>]+>')
    return _TAG_RE.sub('', s or '')


def _rich_to_classic(text):
    if not text:
        return ""
    out = text
    out = out.replace("<br/>", "\n").replace("<br />", "\n").replace("<br>", "\n")
    out = out.replace("<blockquote expandable>", "<blockquote>")
    out = _re.sub(r'<h[1-6]>(.*?)</h[1-6]>', r'<b>\1</b>\n', out, flags=_re.S)
    out = _re.sub(r'<p>(.*?)</p>', r'\1\n', out, flags=_re.S)
    out = _re.sub(r'<ul>(.*?)</ul>', lambda m: _ul_to_text(m.group(1)), out, flags=_re.S)
    out = _re.sub(r'<ol>(.*?)</ol>', lambda m: _ol_to_text(m.group(1)), out, flags=_re.S)
    out = _re.sub(r'<table[^>]*>(.*?)</table>',
                  lambda m: _table_to_text(m.group(1)), out, flags=_re.S)
    out = _re.sub(r'<details[^>]*>(.*?)</details>',
                  lambda m: _details_to_text(m.group(1)), out, flags=_re.S)
    out = _re.sub(r'<summary[^>]*>(.*?)</summary>', r'<b>\1</b>\n', out, flags=_re.S)
    out = out.replace('<hr/>', '━━━━━━━━━━━━━━━━━━━')
    return out


def _ul_to_text(inner):
    items = _re.findall(r'<li>(.*?)</li>', inner, flags=_re.S)
    return "\n".join(f"· {i.strip()}" for i in items if i.strip())


def _ol_to_text(inner):
    items = _re.findall(r'<li>(.*?)</li>', inner, flags=_re.S)
    return "\n".join(f"{n}. {i.strip()}" for n, i in enumerate(items, 1))


def _table_to_text(inner):
    rows = _re.findall(r'<tr>(.*?)</tr>', inner, flags=_re.S)
    lines = []
    for r in rows:
        cells = _re.findall(r'<t[dh][^>]*>(.*?)</t[dh]>', r, flags=_re.S)
        lines.append("  ".join(c.strip() for c in cells))
    return "\n".join(lines)


def _details_to_text(inner):
    inner = _re.sub(r'<summary[^>]*>(.*?)</summary>', r'\1\n', inner, flags=_re.S)
    return inner