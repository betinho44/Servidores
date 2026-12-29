# language: Python 3 — mixin: construção e envio de dados/cookies em lote
import asyncio

from config.settings import log
from bot.helpers import (
    DEFAULT_TOKEN_MODE, DEFAULT_TOKEN_TYPE, DEAD_COOKIE_REASONS, BusyError,
)
from core.engine import Formatter


class TokensMixin:

    def _build_token_message(self, uid, td, acc, typ):
        if typ not in ('netscape', 'json', 'tv', 'mixed'):
            typ = 'netscape'
        if typ == 'mixed':
            return Formatter.token_message_mixed(td, acc)
        s = self.sess(uid)
        mode = getattr(s, 'token_mode', None)
        if mode not in ('simple', 'full'):
            mode = DEFAULT_TOKEN_MODE
        if mode == 'simple':
            return Formatter.token_message_simple(td, acc, typ)
        return Formatter.token_message(td, acc, typ)

    async def _send_cookies_batch(self, bot, chat_id, uid, cookies, count=None):
        count = min(count or len(cookies), len(cookies))
        sent = 0
        removed = []
        for c in cookies[:count]:
            try:
                msg = Formatter.cookie_message(c)
                if not msg:
                    continue
                m = await self._send(chat_id, msg)
                if m is not None:
                    sent += 1
                    removed.append(c['id'])
            except Exception as e:
                log.debug(f"_send_cookies_batch: {type(e).__name__}: {e}")
        for cid in removed:
            try:
                self.db.delete_user_cookie(uid, cid)
            except Exception:
                pass
        return sent, count

    async def _send_tokens_batch(self, bot, chat_id, uid, cookies, typ,
                                 count=None, delete_after=False, mark_used=True):
        count = min(count or len(cookies), len(cookies))
        selected = cookies[:count]
        sent = 0
        fails = []
        dead_removed = 0

        for c in selected:
            acc = {
                'email': c.get('email', 'Desconhecido'),
                'plan': c.get('plan', 'Desconhecido'),
                'country': c.get('country', ''),
                'tier': c.get('tier', 'premium'),
                'days_left': c.get('days_left', 0),
                'cookie': self._ck(c),
            }
            msg = self._build_token_message(uid, {}, acc, typ)
            if not msg:
                fails.append((c.get('id'), "build_none"))
                continue
            try:
                m = await self._send(chat_id, msg)
            except Exception as e:
                fails.append((c.get('id'), f"send_err:{type(e).__name__}"))
                continue
            if m is None:
                fails.append((c.get('id'), "send_failed"))
                continue
            sent += 1
            if mark_used and c.get('id') is not None:
                try:
                    self.db.mark_cookie_used(uid, c['id'], delete=delete_after)
                except Exception:
                    pass

        if fails and sent == 0:
            motivos = {}
            for _, motivo in fails:
                motivos[motivo] = motivos.get(motivo, 0) + 1
            log.warning(
                f"[tokens/send] 0 enviados · {len(fails)} falhas · "
                f"motivos={motivos} · mortos removidos={dead_removed}")
        return sent, count