# language: Python 3 — mixin: construção e envio de tokens/cookies em lote
# v2: _send_tokens_batch paraleliza a geração (Semaphore(4)) e usa teto
# curto de reliable em modo direto — evita travar 25s por token.
import asyncio

from config.settings import log
from bot.helpers import (
    DEFAULT_TOKEN_MODE, DEFAULT_TOKEN_TYPE, DEAD_COOKIE_REASONS, BusyError,
)
from core.engine import Formatter


class TokensMixin:

    def _build_token_message(self, uid, td, acc, typ):
        if typ not in ('mobile', 'desktop', 'tv', 'mixed'):
            typ = 'tv'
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
                try:
                    m = await self.pool.run(
                        uid, self._send_rich_sync, chat_id, msg)
                except BusyError:
                    continue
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

        # 4 gerações simultâneas — a lane general do pool serializa o resto.
        # use_proxy=False + max_seconds=8 evita o timeout de 25s por token.
        sem = asyncio.Semaphore(4)

        async def _gen(c):
            ck = self._ck(c)
            async with sem:
                try:
                    td, err = await self.pool.run(
                        uid, self.netflix.generate_nftoken_premium_reliable,
                        ck, should_stop=None, use_proxy=False, max_seconds=8)
                except BusyError:
                    return c, None, "send_busy"
                except Exception as e:
                    return c, None, f"send_err:{type(e).__name__}"
                return c, td, err

        tasks = [asyncio.create_task(_gen(c)) for c in selected]
        for fut in asyncio.as_completed(tasks):
            try:
                c, td, err = await fut
            except Exception as e:
                log.debug(f"[tokens/direct] task falhou: {type(e).__name__}")
                continue

            if not td:
                fails.append((c.get('id'), err or "unknown"))
                log.warning(
                    f"[tokens/direct] skip cid={c.get('id')} "
                    f"tier={c.get('tier')} err={err}")
                if err in DEAD_COOKIE_REASONS and c.get('id') is not None:
                    try:
                        self.db.delete_user_cookie(uid, c['id'])
                        dead_removed += 1
                        log.warning(
                            f"[tokens/direct] cookie morto removido cid={c.get('id')}")
                    except Exception as e:
                        log.debug(f"delete dead cookie: {type(e).__name__}")
                continue

            acc = td.get('account') or {
                'name': c.get('name'),
                'country': c.get('country'),
                'plan': c.get('plan'),
                'tier': c.get('tier'),
            }
            msg = self._build_token_message(uid, td, acc, typ)
            if not msg:
                fails.append((c.get('id'), f"build_none(typ={typ})"))
                log.warning(f"[tokens/direct] build falhou cid={c.get('id')} typ={typ}")
                continue

            try:
                m = await self.pool.run(
                    uid, self._send_rich_sync, chat_id, msg)
            except BusyError:
                fails.append((c.get('id'), "send_busy"))
                continue
            if m is None:
                fails.append((c.get('id'), "send_failed"))
                log.warning(f"[tokens/direct] send falhou cid={c.get('id')} "
                            f"(len={len(msg)}) — ver logs [send_rich]/[Srhell.UI]")
                continue

            sent += 1
            if mark_used and c.get('id') is not None:
                try:
                    self.db.mark_cookie_used(uid, c['id'], delete=delete_after)
                except Exception as e:
                    log.debug(f"mark_cookie_used: {type(e).__name__}")

        if fails and sent == 0:
            motivos = {}
            for _, motivo in fails:
                motivos[motivo] = motivos.get(motivo, 0) + 1
            log.warning(
                f"[tokens/send] 0 enviados · {len(fails)} falhas · "
                f"motivos={motivos} · mortos removidos={dead_removed}")
        return sent, count