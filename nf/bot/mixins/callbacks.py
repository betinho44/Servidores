# language: Python 3 — mixin: callbacks (botões inline) e file_upload
# v2: cb_grab_tokens espera task fechar antes de ler _all_tokens.
# v3: cb_back_main/cb_me_close/help_exit usam Keyboards.start_msg dinâmico.
import io
import os
import json
import time
import zipfile
import asyncio

from collections import OrderedDict

from telegram import InputFile

from config.settings import Config, log
from bot.helpers import (
    PAID_TIERS, DEFAULT_TOKEN_MODE, DEFAULT_TOKEN_TYPE, BusyError,
)
from core.engine import (
    Utils, Formatter, CookieState, StickyProxy, Tracer,
)
from bot.ui import Keyboards, HelpPanel


class CallbacksMixin:

    # --------------------------- navegação base ---------------------------
    async def cb_mode(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        async with self.locks[uid]:
            s = self.sess(uid)
            if s.busy:
                await self.safe_edit(q,
                    "<b>Ocupado</b>\n"
                    "<hr/>\n"
                    "Outra operação em andamento.\n\n"
                    "Aguarde ou use Parar.")
                return
            modes = {"mode_check": ("check", "Verificação"),
                     "mode_nftoken": ("nftoken", "NF Token"),
                     "mode_clean": ("clean", "Limpeza"),
                     "mode_tvlogin": ("tvlogin", None)}
            if q.data not in modes:
                return
            mode, title = modes[q.data]
            s.mode, s.cookies, s.stop, s.busy = mode, [], False, False
            s.status_msg_id = None
            s.final_hits = OrderedDict()
            s.result_text = None
            if mode == "tvlogin":
                await self.safe_edit(q,
                    f"<b>Login TV</b>\n"
                    f"<hr/>\n"
                    f"Envie <code>/tv CODIGO</code>\n\n"
                    f"Cofre: <b>{self.db.count_user_cookies(uid)}</b>\n"
                    f"Modo: <b>direto → fallback proxy</b>", Keyboards.back_main())
            else:
                await self.safe_edit(q,
                    f"<b>{title}</b>\n"
                    f"<hr/>\n"
                    f"Envie <code>.txt</code> / <code>.json</code> / <code>.zip</code>.\n\n"
                    f"<i>Janela de 4s entre arquivos — mesmo lote.</i>",
                    Keyboards.back_main())

    async def cb_back_main(self, update, context):
        q = update.callback_query
        await self.safe_answer(q)
        uid = q.from_user.id
        s = self.sess(uid)
        wp = s.command == 'chk'
        uname, tested, tleft = self.user_start_info(q.from_user)
        text = Keyboards.start_msg(uname, tested, tleft)
        await self.safe_edit(q, text, Keyboards.main(wp))

    async def cb_check_proxy(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        on = q.data.endswith(":on")
        if s.proxy_enabled == on:
            return
        s.proxy_enabled = on
        self._save_proxy_pref(uid, on)
        try:
            await q.edit_message_reply_markup(
                reply_markup=Keyboards.check_start(on))
        except Exception:
            pass

    async def cb_refresh_proxy(self, update, context):
        q = update.callback_query
        await self.safe_answer(q, "Atualizando pools...")
        await self.safe_edit(q,
            "<b>Atualizando pools</b>\n"
            "<hr/>\n"
            "<i>Aguarde…</i>")
        try:
            n_raw = await asyncio.to_thread(self.proxies.refresh_raw)
            sizes = await asyncio.to_thread(self.proxies.build_all)
            text = (f"<b>Pool atualizado</b>\n"
                    f"<hr/>\n"
                    f"Raw: <b>{n_raw}</b>\n\n"
                    + "\n".join(f"· {n}: <b>{sizes[n]}</b>"
                                for n in ("yc","mp","api","tv")))
            await self.safe_edit(q, text, Keyboards.back_main())
        except Exception as e:
            await self.safe_edit(q,
                f"<b>Erro</b>\n<hr/>\n{Utils.safe_html(str(e))}",
                Keyboards.back_main())

    async def file_upload(self, update, context):
        if update.effective_chat.type != "private":
            return
        uid = update.effective_user.id
        s = self.sess(uid)
        if s.busy:
            await update.message.reply_html("Já processando.")
            return
        doc = update.message.document
        name = doc.file_name or "file"
        low = name.lower()
        if not low.endswith(('.txt', '.json', '.zip')):
            await update.message.reply_html("Formato não aceito.")
            return
        try:
            f = await doc.get_file()
            data = await f.download_as_bytearray()
        except Exception as e:
            log.error(f"download: {type(e).__name__}")
            return
        if low.endswith('.zip'):
            await self.batcher.add_zip(uid, update.effective_chat.id, name, bytes(data))
        else:
            await self.batcher.add_txt(uid, update.effective_chat.id, name,
                                       bytes(data).decode('utf-8', errors='ignore'))

    # --------------------------- start / stop / reset ---------------------------
    async def cb_reset_check(self, update, context):
        q = update.callback_query
        await self.safe_answer(q, "Reiniciado.")
        self.sess(q.from_user.id).resume_from = 0
        await self.safe_edit(q,
            "<b>Reiniciado</b>\n"
            "<hr/>\n"
            "Pressione <b>Iniciar</b>.",
            Keyboards.start_only())

    async def cb_start_check(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q, "Iniciando...")
        try:
            await self.batcher.flush_now(uid)
        except Exception as e:
            log.error(f"flush_now: {e}")
        s = self.sess(uid)
        if not s.cookies:
            await self._edit_status(
                q.message.chat_id, q.message.message_id,
                "<b>Sem cookies</b>\n<hr/>\nNada para verificar.", None)
            return
        if s.busy or s.recheck_busy:
            await self._edit_status(
                q.message.chat_id, q.message.message_id,
                "<b>Ocupado</b>\n<hr/>\nOutra operação em andamento.", None)
            return
        s.op_id = (s.op_id or 0) + 1
        s._cancel_epoch += 1
        s.stop = False
        s.busy = True
        s.grab_panel = False
        s.final_hits = OrderedDict()
        s.result_text = None
        s.live_hits = OrderedDict()
        s.status_msg_id = q.message.message_id
        s.status_chat_id = q.message.chat_id
        my_op_id = s.op_id
        s.task = context.application.create_task(
            self._process_cookies(q.message.chat_id, s.cookies, uid, context,
                                  s.mode, s.resume_from, s.file_hash,
                                  status_msg_id=q.message.message_id,
                                  my_op_id=my_op_id,
                                  use_proxy=s.proxy_enabled))

    async def cb_stop(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        s = self.sess(uid)
        s.stop = True
        s._cancel_epoch += 1
        try:
            await self.safe_answer(q, "Parando...")
        except Exception:
            pass
        if s.task and not s.task.done():
            try:
                s.task.cancel()
            except Exception:
                pass

    # --------------------------- hits / grab / result ---------------------------
    async def cb_get_hits(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q, "Gerando arquivo...")
        s = self.sess(uid)
        hits = s.final_hits or s.live_hits
        if not hits:
            await self.safe_answer(q, "Sem hits.", show_alert=True)
            return
        out = []
        for idx, (_, dd) in enumerate(hits.items(), 1):
            if s.mode == 'nftoken':
                ti = dd.get('token_info', {})
                out.append(Formatter.export_token_txt(ti, ti.get('account', {}), idx, 'tv'))
            else:
                out.append(Formatter.export_cookie_txt(dd, idx))
        buf = io.BytesIO(("\n\n".join(out)).encode("utf-8"))
        await self.ui.send_document(
            q.message.chat_id,
            document=InputFile(buf, filename=f"current_hits_{len(hits)}.txt"),
            caption=(f"<b>Hits parciais</b>\n"
                     f"<hr/>\n"
                     f"Total: <b>{len(hits)}</b>"))

    async def cb_grab_cookies(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        async with self.locks[uid]:
            s = self.sess(uid)
            s.stop = True
            s._cancel_epoch += 1
            if s.task and not s.task.done():
                try:
                    s.task.cancel()
                except Exception:
                    pass
            s.grab_panel = True
        if self.db.count_user_cookies(uid) == 0:
            await self.safe_edit(q,
                "<b>Sem cookies</b>\n"
                "<hr/>\n"
                "O cofre está vazio.")
            return
        s.me_country = None
        s.me_country_page = 0
        s.me_page = 0
        s.me_bulk_mode = None
        text, mk = self._me_panel_or_close(uid)
        await self.safe_edit(q, text, mk)

    async def cb_grab_tokens(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)

        s.stop = True
        s._cancel_epoch += 1

        task = s.task
        if task and not task.done():
            try:
                task.cancel()
            except Exception:
                pass
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=4.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
            except Exception:
                pass

        toks = self._all_tokens(uid)
        if not toks:
            await self.safe_answer(q, "Sem tokens.", show_alert=True)
            return
        if s.token_mode not in ('simple', 'full'):
            s.token_mode = DEFAULT_TOKEN_MODE
        if s.tok_type not in ('mobile', 'desktop', 'tv', 'mixed'):
            s.tok_type = DEFAULT_TOKEN_TYPE
        s.tok_count = max(1, min(s.tok_count, len(toks)))
        await self._render_token_select_scan(q, uid)

    async def cb_result_txt(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q, "Gerando arquivo...")
        s = self.sess(uid)
        if not s.final_hits:
            await self.safe_answer(q, "Sem resultados.", show_alert=True)
            return
        out = []
        tmp = s.hits_tmp
        if tmp and os.path.exists(tmp):
            with open(tmp, encoding='utf-8') as f:
                for idx, line in enumerate(f, 1):
                    try:
                        d = json.loads(line)
                    except Exception:
                        continue
                    if s.mode == 'nftoken':
                        acc = d.get('account') or {'name': 'Desconhecido',
                                                    'country': '',
                                                    'plan': 'Desconhecido'}
                        out.append(Formatter.export_token_txt(d, acc, idx, 'tv'))
                    else:
                        out.append(Formatter.export_cookie_txt(d, idx))
        else:
            for idx, (_, dd) in enumerate(s.final_hits.items(), 1):
                if s.mode == 'nftoken':
                    ti = dd.get('token_info', {})
                    out.append(Formatter.export_token_txt(ti, ti.get('account', {}), idx, 'tv'))
                else:
                    out.append(Formatter.export_cookie_txt(dd, idx))
        buf = io.BytesIO(("\n\n".join(out)).encode("utf-8"))
        await self.ui.send_document(
            q.message.chat_id,
            document=InputFile(buf, filename="tokens.txt" if s.mode == 'nftoken' else "hits.txt"),
            caption=(f"<b>Resultados</b>\n"
                     f"<hr/>\n"
                     f"Total: <b>{len(out)}</b>\n\n"
                     f"{Config.WATERMARK}"))

    async def cb_result_zip(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q, "Gerando arquivo...")
        s = self.sess(uid)
        if not s.final_hits:
            await self.safe_answer(q, "Sem resultados.", show_alert=True)
            return
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
            for idx, (_, dd) in enumerate(s.final_hits.items(), 1):
                if s.mode == 'nftoken':
                    ti = dd.get('token_info', {})
                    c = Formatter.export_token_txt(ti, ti.get('account', {}), idx, 'tv')
                else:
                    c = Formatter.export_cookie_txt(dd, idx)
                zf.writestr(f"{'token' if s.mode=='nftoken' else 'cookie'}_{idx}.txt", c)
        buf.seek(0)
        await self.ui.send_document(
            q.message.chat_id,
            document=InputFile(buf, filename="tokens.zip" if s.mode == 'nftoken' else "hits.zip"),
            caption=(f"<b>Resultados (zip)</b>\n"
                     f"<hr/>\n"
                     f"{Config.WATERMARK}"))

    async def cb_scan_tokens(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        hits = self._scan_hit_cookies(uid)
        if not hits:
            await self.safe_answer(q, "Sem cookies no resultado.", show_alert=True)
            return
        if s.token_mode not in ('simple', 'full'):
            s.token_mode = DEFAULT_TOKEN_MODE
        if s.tok_type not in ('mobile', 'desktop', 'tv', 'mixed'):
            s.tok_type = DEFAULT_TOKEN_TYPE
        s.tok_count = max(1, min(s.tok_count, len(hits)))
        await self._render_token_select_hits(q, uid)

    # --------------------------- token-select-hits ---------------------------
    async def _tk_step_h(self, update, delta):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        n = len(self._scan_hit_cookies(uid))
        s.tok_count = max(1, min(n, s.tok_count + delta))
        await self._render_token_select_hits(q, uid)

    async def cb_tk_inc_h(self, update, context):
        await self._tk_step_h(update, +1)

    async def cb_tk_dec_h(self, update, context):
        await self._tk_step_h(update, -1)

    async def cb_tk_type_h(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        s.tok_type = q.data.split(":", 1)[1]
        self._save_token_pref(uid, typ=s.tok_type)
        await self._render_token_select_hits(q, uid)

    async def cb_tk_mode_h(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        s.token_mode = q.data.split(":", 1)[1]
        if s.tok_type == 'mixed':
            s.tok_type = 'tv'
            self._save_token_pref(uid, typ='tv')
        self._save_token_pref(uid, mode=s.token_mode)
        await self._render_token_select_hits(q, uid)

    async def cb_tk_confirm_h(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        s = self.sess(uid)
        hits = self._scan_hit_cookies(uid)
        if not hits:
            await self.safe_answer(q, "Sem cookies no resultado.", show_alert=True)
            return
        cnt = min(s.tok_count, len(hits))
        typ = s.tok_type or DEFAULT_TOKEN_TYPE
        if typ not in ('mobile', 'desktop', 'tv', 'mixed'):
            typ = DEFAULT_TOKEN_TYPE
        await self.safe_answer(q, f"Gerando {cnt}...")
        try:
            await self.safe_edit(q,
                f"<b>Gerando tokens</b>\n"
                f"<hr/>\n"
                f"Quantidade: <b>{cnt}</b>\n"
                f"Tipo: <b>{Formatter.TOKEN_LABELS[typ]}</b>\n\n"
                f"<i>Aguarde…</i>", None)
        except Exception:
            pass
        sent, total = await self._send_tokens_batch(
            context.bot, q.message.chat_id, uid, hits, typ, cnt,
            delete_after=False, mark_used=False)
        header = (f"<b>Tokens gerados</b>\n"
                  f"<hr/>\n"
                  f"Enviados: <b>{sent} / {total}</b>")
        if sent == 0:
            header += "\n\n<i>Nenhum token gerado — cookies podem ter expirado no servidor.</i>"
        result_text = s.result_text or "<b>Concluído</b>"
        try:
            await self.safe_edit(q, f"{header}\n\n{result_text}", Keyboards.result(s.mode))
        except Exception:
            pass

    async def cb_scan_tokens_back(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        result_text = s.result_text or "<b>Concluído</b>"
        await self.safe_edit(q, result_text, Keyboards.result(s.mode))

    # --------------------------- painel /me ---------------------------
    async def cb_me_filter(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        s.me_filter = q.data.split(":", 1)[1] or None
        s.me_page = 0
        s.me_country_page = 0
        text, mk = self._me_panel_or_close(uid)
        await self.safe_edit(q, text, mk)

    async def cb_me_refresh(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q, "Atualizado.")
        s = self.sess(uid)
        s.me_country = None
        s.me_country_page = 0
        s.me_bulk_mode = None
        text, mk = self._me_panel_or_close(uid)
        await self.safe_edit(q, text, mk)

    async def cb_me_close(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        s.me_country = None
        s.me_country_page = 0
        s.me_bulk_mode = None
        wp = s.command == 'chk'
        uname, tested, tleft = self.user_start_info(q.from_user)
        text = Keyboards.start_msg(uname, tested, tleft)
        await self.safe_edit(q, text, Keyboards.main(wp))

    async def cb_me_paginate(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        s.me_page = max(0, s.me_page - 1) if q.data.endswith("prev") else s.me_page + 1
        text, mk = self._me_groups_panel(uid, tier_filter=s.me_filter)
        await self.safe_edit(q, text, mk)

    async def cb_me_country_paginate(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        s.me_country_page = (max(0, s.me_country_page - 1) if q.data.endswith("prev")
                             else s.me_country_page + 1)
        if not s.me_country:
            return
        text, mk = self._me_country_panel(uid, s.me_country, tier_filter=s.me_filter)
        await self.safe_edit(q, text, mk)

    async def cb_me_group(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        ctry = q.data.split(":", 1)[1]
        s = self.sess(uid)
        s.me_country = ctry
        s.me_country_page = 0
        s.me_bulk_mode = None
        text, mk = self._me_country_panel(uid, ctry, tier_filter=s.me_filter)
        await self.safe_edit(q, text, mk)

    async def cb_me_cookie(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        cid = int(q.data.split(":", 1)[1])
        if not self._find_user_cookie(uid, cid):
            await self.safe_answer(q, "Expirado.", show_alert=True)
            return
        await self.safe_answer(q)
        s = self.sess(uid)
        s.grab_cookie_id = cid
        s.grab_count = 1
        await self._render_grab_panel(q, uid)

    async def cb_me_back_ctx(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        self.sess(uid).me_bulk_mode = None
        text, mk = self._me_panel_or_close(uid)
        await self.safe_edit(q, text, mk)

    async def _grab_step(self, update, delta):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        s.grab_count = max(1, min(10, s.grab_count + delta))
        await self._render_grab_panel(q, uid)

    async def cb_me_inc(self, update, context):
        await self._grab_step(update, +1)

    async def cb_me_dec(self, update, context):
        await self._grab_step(update, -1)

    async def cb_me_noop(self, update, context):
        await self.safe_answer(update.callback_query)

    async def cb_me_confirm(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        s = self.sess(uid)
        c = self._find_user_cookie(uid, s.grab_cookie_id) if s.grab_cookie_id else None
        if not c:
            await self.safe_answer(q, "Expirado.", show_alert=True)
            return
        cnt = s.grab_count
        await self.safe_answer(q, f"Enviando {cnt}...")
        await self._send_cookies_batch(context.bot, q.message.chat_id, uid, [c] * cnt, cnt)
        text, mk = self._me_panel_or_close(uid)
        await self.safe_edit(q, text, mk)

    async def cb_me_dedup(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q, "Deduplicando...")
        await self.safe_edit(q,
            "<b>Deduplicando</b>\n<hr/>\n<i>Aguarde…</i>", None)
        try:
            removed, total = await asyncio.to_thread(self.db.deduplicate_user_cookies, uid)
        except Exception:
            removed, total = 0, 0
        self.sess(uid).me_bulk_mode = None
        text, mk = self._me_panel_or_close(uid)
        await self.safe_edit(q,
            f"<b>Deduplicação concluída</b>\n"
            f"<hr/>\n"
            f"Analisados: <b>{total}</b>\n"
            f"Removidos: <b>{removed}</b>\n\n"
            f"{text}", mk)

    # --------------------------- recheck ---------------------------
    async def cb_me_recheck_cancel(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        s = self.sess(uid)
        s.recheck_cancel = True
        try:
            await self.safe_answer(q, "Cancelando...")
        except Exception:
            pass
        async def _force_free():
            try:
                await asyncio.sleep(8.0)
                if s.recheck_cancel and s.recheck_busy:
                    log.warning("recheck: forçando liberação após timeout de cancel")
                    s.recheck_busy = False
                    s.recheck_cancel = False
            except Exception:
                pass
        try:
            context.application.create_task(_force_free())
        except Exception:
            asyncio.create_task(_force_free())

    async def cb_me_recheck(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        s = self.sess(uid)
        if s.recheck_busy:
            await self.safe_answer(q, "Re-check rodando.", show_alert=True)
            return
        if s.busy:
            await self.safe_answer(q, "Scan rodando.", show_alert=True)
            return
        cookies = self.db.get_user_cookies(uid)
        if not cookies:
            await self.safe_answer(q, "Cofre vazio.", show_alert=True)
            return
        await self.safe_answer(q, "Iniciando re-check...")
        total = len(cookies)
        s.recheck_busy = True
        s.recheck_cancel = False
        s.me_bulk_mode = None
        Tracer.reset()

        stats = {'done': 0, 'online': 0, 'offline': 0, 'transient': 0,
                 'basic': 0, 'standard': 0, 'premium': 0}
        tick = 0

        def _text(t):
            pct = int((stats['done'] / total) * 100) if total else 0
            spins = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
            spin = spins[t % len(spins)]
            return (
                f"<h2>Netflix</h2>"
                f"<h3>{spin} Re-check em andamento</h3>"
                f"<table bordered striped>"
                f"<tr><td><b>Progresso</b></td><td>{pct}% ({stats['done']}/{total})</td></tr>"
                f"<tr><td><b>Online</b></td><td>{stats['online']}</td></tr>"
                f"<tr><td><b>Offline</b></td><td>{stats['offline']}</td></tr>"
                f"<tr><td><b>Rede</b></td><td>{stats['transient']}</td></tr>"
                f"<tr><td><b>Basic</b></td><td>{stats['basic']}</td></tr>"
                f"<tr><td><b>Standard</b></td><td>{stats['standard']}</td></tr>"
                f"<tr><td><b>Premium+</b></td><td>{stats['premium']}</td></tr>"
                f"</table>"
            )

        chat_id = q.message.chat_id
        msg_id = q.message.message_id

        stop_flag = lambda: s.recheck_cancel
        sticky = StickyProxy(self.proxies, target="yc")

        await self._edit_rich(chat_id, msg_id, _text(tick), Keyboards.recheck_cancel())

        async def process_one(c, slot=0):
            ck = self._ck(c)
            if slot:
                ck['__dbg_slot'] = slot
            cid = c['id']
            r = None
            for _attempt in range(2):
                if s.recheck_cancel:
                    break
                try:
                    r = await asyncio.wait_for(
                        self.pool.run(
                            uid, self.netflix.check_cookie_sticky, ck, sticky,
                            should_stop=stop_flag, target="yc",
                            use_proxy=s.proxy_enabled),
                        timeout=Config.COOKIE_RELIABLE_SECONDS * 3 + 30)
                except BusyError:
                    stats['transient'] += 1
                    stats['done'] += 1
                    return
                except Exception:
                    r = None
                st = (r or {}).get('state') if isinstance(r, dict) else None
                ok = isinstance(r, dict) and r.get('ok')
                if ok:
                    break
                if st in (CookieState.NETWORK_ERROR, CookieState.TIMEOUT,
                          CookieState.SERVICE_ERROR) or r is None:
                    continue
                break

            stats['done'] += 1
            ok = isinstance(r, dict) and r.get('ok')
            if not ok:
                st = (r or {}).get('state') if isinstance(r, dict) else None
                if st in (CookieState.NETWORK_ERROR, CookieState.TIMEOUT,
                          CookieState.SERVICE_ERROR) or r is None:
                    stats['transient'] += 1
                    return
                try:
                    self.db.delete_user_cookie(uid, cid)
                except Exception:
                    pass
                stats['offline'] += 1
                return
            tier = r.get('tier') or 'premium'
            if tier == 'free':
                try:
                    self.db.delete_user_cookie(uid, cid)
                except Exception:
                    pass
                stats['offline'] += 1
                return
            try:
                self.db.update_user_cookie_recheck(uid, cid, r)
            except Exception:
                pass
            stats['online'] += 1
            if tier == 'basic':
                stats['basic'] += 1
            elif tier == 'standard':
                stats['standard'] += 1
            else:
                stats['premium'] += 1

        self.proxies.enter_user()
        try:
            for bs in range(0, total, Config.BATCH_SIZE):
                if s.recheck_cancel:
                    break
                batch = cookies[bs:bs + Config.BATCH_SIZE]
                tasks = set()
                for i, c in enumerate(batch):
                    slot = Tracer.next_slot() if (bs + i) < Config.DEBUG_FIRST_N else 0
                    tasks.add(asyncio.create_task(process_one(c, slot)))
                while tasks:
                    if s.recheck_cancel:
                        for t in tasks:
                            t.cancel()
                        break
                    done, tasks = await asyncio.wait(
                        tasks, timeout=1.2, return_when=asyncio.FIRST_COMPLETED)
                    if done:
                        for t in done:
                            try:
                                await t
                            except Exception:
                                pass
                    tick += 1
                    _mk = (Keyboards.recheck_cancelling()
                           if s.recheck_cancel else Keyboards.recheck_cancel())
                    await self._edit_rich(chat_id, msg_id, _text(tick), _mk)
                    if tick % 3 == 0:
                        await self._reassert_markup(context.bot, chat_id, msg_id, _mk)
                if s.recheck_cancel:
                    break
        finally:
            s.recheck_busy = False
            try:
                self.proxies.exit_user()
            except Exception:
                pass

        cancelled = s.recheck_cancel
        s.recheck_cancel = False
        text, mk = self._me_panel_or_close(uid)
        header = "Re-check cancelado" if cancelled else "Re-check concluído"
        final_txt = (f"<h2>Netflix</h2>"
                     f"<h3>{header}</h3>"
                     f"<table bordered striped>"
                     f"<tr><td><b>Online</b></td>"
                     f"<td>{stats['online']} "
                     f"(Basic {stats['basic']} · Std {stats['standard']} · "
                     f"Premium+ {stats['premium']})</td></tr>"
                     f"<tr><td><b>Offline</b></td><td>{stats['offline']}</td></tr>"
                     f"<tr><td><b>Rede</b></td><td>{stats['transient']}</td></tr>"
                     f"</table>"
                     f"\n{text}")
        try:
            await self._edit_rich(chat_id, msg_id, final_txt, mk)
        except Exception as e:
            log.warning(f"recheck final paint: {type(e).__name__}: {e}")
            try:
                await self._edit_status(chat_id, msg_id, final_txt, mk)
            except Exception:
                pass

    # --------------------------- bulk ---------------------------
    async def cb_me_bulk_cookies(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        cookies = self._get_scope_cookies(uid)
        if not cookies:
            await self.safe_answer(q, "Nada.", show_alert=True)
            return
        await self.safe_answer(q)
        s = self.sess(uid)
        s.me_bulk_mode = 'cookies'
        s.bulk_count = max(1, min(s.bulk_count, len(cookies)))
        await self._render_bulk_cookie_panel(q, uid, len(cookies))

    async def cb_me_bulk_tokens(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        cookies = self._get_scope_cookies(uid)
        if not cookies:
            await self.safe_answer(q, "Nada.", show_alert=True)
            return
        await self.safe_answer(q)
        s = self.sess(uid)
        if s.token_mode not in ('simple', 'full'):
            s.token_mode = DEFAULT_TOKEN_MODE
        if s.bulk_type not in ('mobile', 'desktop', 'tv', 'mixed'):
            s.bulk_type = DEFAULT_TOKEN_TYPE
        s.me_bulk_mode = 'tokens'
        s.bulk_count = max(1, min(s.bulk_count, len(cookies)))
        await self._render_bulk_token_panel(q, uid, len(cookies))

    async def _bulk_step(self, update, delta):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        total = len(self._get_scope_cookies(uid))
        s.bulk_count = max(1, min(total, s.bulk_count + delta))
        if s.me_bulk_mode == 'tokens':
            await self._render_bulk_token_panel(q, uid, total)
        else:
            await self._render_bulk_cookie_panel(q, uid, total)

    async def cb_me_bk_inc(self, update, context):
        await self._bulk_step(update, +1)

    async def cb_me_bk_dec(self, update, context):
        await self._bulk_step(update, -1)

    async def cb_me_bk_type(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        s.bulk_type = q.data.split(":", 1)[1]
        self._save_token_pref(uid, typ=s.bulk_type)
        total = len(self._get_scope_cookies(uid))
        await self._render_bulk_token_panel(q, uid, total)

    async def cb_me_bk_mode(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        s.token_mode = q.data.split(":", 1)[1]
        if s.bulk_type == 'mixed':
            s.bulk_type = 'tv'
            self._save_token_pref(uid, typ='tv')
        self._save_token_pref(uid, mode=s.token_mode)
        total = len(self._get_scope_cookies(uid))
        await self._render_bulk_token_panel(q, uid, total)

    async def cb_me_bk_confirm(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        s = self.sess(uid)
        if s.recheck_busy or s.busy:
            await self.safe_answer(q, "Ocupado.", show_alert=True)
            return
        cookies = self._get_scope_cookies(uid)
        if not cookies:
            await self.safe_answer(q, "Nada.", show_alert=True)
            return
        cnt = min(s.bulk_count, len(cookies))
        if s.me_bulk_mode == 'tokens':
            typ = s.bulk_type or DEFAULT_TOKEN_TYPE
            if typ not in ('mobile', 'desktop', 'tv', 'mixed'):
                typ = DEFAULT_TOKEN_TYPE
            await self.safe_answer(q, f"Gerando {cnt}...")
            try:
                await self.safe_edit(
                    q,
                    f"<b>Gerando tokens</b>\n"
                    f"<hr/>\n"
                    f"Quantidade: <b>{cnt}</b>\n"
                    f"Tipo: <b>{Formatter.TOKEN_LABELS[typ]}</b>\n\n"
                    f"<i>Aguarde…</i>", None)
            except Exception:
                pass
            sent, total = await self._send_tokens_batch(
                context.bot, q.message.chat_id, uid, cookies, typ, cnt,
                delete_after=False)
            s.me_bulk_mode = None
            text, mk = self._me_panel_or_close(uid)
            header = (f"<b>Tokens gerados</b>\n"
                      f"<hr/>\n"
                      f"Enviados: <b>{sent} / {total}</b>")
            if sent == 0:
                header += "\n\n<i>Nenhum token gerado.</i>"
            try:
                await self.safe_edit(q, f"{header}\n\n{text}", mk)
            except Exception:
                pass
        else:
            await self.safe_answer(q, f"Enviando {cnt}...")
            await self.safe_edit(q,
                f"<b>Enviando cookies</b>\n"
                f"<hr/>\n"
                f"Quantidade: <b>{cnt}</b>\n\n"
                f"<i>Aguarde…</i>", None)
            sent, total = await self._send_cookies_batch(context.bot, q.message.chat_id,
                                                         uid, cookies, cnt)
            s.me_bulk_mode = None
            text, mk = self._me_panel_or_close(uid)
            await self.safe_edit(q,
                f"<b>Enviados</b>\n"
                f"<hr/>\n"
                f"{sent} / {total}\n\n"
                f"{text}", mk)

    # --------------------------- tokens no cofre ---------------------------
    async def cb_me_tokens(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        if s.token_mode not in ('simple', 'full'):
            s.token_mode = DEFAULT_TOKEN_MODE
        if s.tok_type not in ('mobile', 'desktop', 'tv', 'mixed'):
            s.tok_type = DEFAULT_TOKEN_TYPE
        s.tok_count = max(1, s.tok_count)
        text, mk = self._render_token_select_vault(uid)
        await self.safe_edit(q, text, mk)

    async def _tk_step(self, update, delta, scan=False):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        if scan:
            n = len(self._all_tokens(uid))
        else:
            flt = s.me_filter if s.me_filter in PAID_TIERS else None
            n = len(self.db.get_user_cookies(uid, tier_filter=flt))
        s.tok_count = max(1, min(n, s.tok_count + delta))
        if scan:
            await self._render_token_select_scan(q, uid)
        else:
            text, mk = self._render_token_select_vault(uid)
            await self.safe_edit(q, text, mk)

    async def cb_tk_inc(self, update, context):
        await self._tk_step(update, +1, scan=False)

    async def cb_tk_dec(self, update, context):
        await self._tk_step(update, -1, scan=False)

    async def cb_tk_inc_s(self, update, context):
        await self._tk_step(update, +1, scan=True)

    async def cb_tk_dec_s(self, update, context):
        await self._tk_step(update, -1, scan=True)

    async def cb_tk_type(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        s.tok_type = q.data.split(":", 1)[1]
        self._save_token_pref(uid, typ=s.tok_type)
        text, mk = self._render_token_select_vault(uid)
        await self.safe_edit(q, text, mk)

    async def cb_tk_mode(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        s.token_mode = q.data.split(":", 1)[1]
        if s.tok_type == 'mixed':
            s.tok_type = 'tv'
            self._save_token_pref(uid, typ='tv')
        self._save_token_pref(uid, mode=s.token_mode)
        text, mk = self._render_token_select_vault(uid)
        await self.safe_edit(q, text, mk)

    async def cb_tk_noop(self, update, context):
        await self.safe_answer(update.callback_query)

    async def cb_tk_confirm(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        s = self.sess(uid)
        flt = s.me_filter if s.me_filter in PAID_TIERS else None
        cookies = self.db.get_user_cookies(uid, tier_filter=flt)
        if not cookies:
            await self.safe_answer(q, "Nada.", show_alert=True)
            return
        cnt = min(s.tok_count, len(cookies))
        typ = s.tok_type or DEFAULT_TOKEN_TYPE
        if typ not in ('mobile', 'desktop', 'tv', 'mixed'):
            typ = DEFAULT_TOKEN_TYPE
        await self.safe_answer(q, f"Gerando {cnt}...")
        try:
            await self.safe_edit(q,
                f"<b>Gerando tokens</b>\n"
                f"<hr/>\n"
                f"Quantidade: <b>{cnt}</b>\n"
                f"Tipo: <b>{Formatter.TOKEN_LABELS[typ]}</b>\n\n"
                f"<i>Aguarde…</i>", None)
        except Exception:
            pass
        sent, total = await self._send_tokens_batch(
            context.bot, q.message.chat_id, uid, cookies, typ, cnt,
            delete_after=False)
        text, mk = self._render_token_select_vault(uid)
        header = (f"<b>Tokens gerados</b>\n"
                  f"<hr/>\n"
                  f"Enviados: <b>{sent} / {total}</b>")
        if sent == 0:
            header += "\n\n<i>Nenhum gerado — veja console.</i>"
        if not mk:
            try:
                await self.safe_edit(q, f"{header}\n\nCofre vazio.", None)
            except Exception:
                pass
        else:
            try:
                await self.safe_edit(q, f"{header}\n\n{text}", mk)
            except Exception:
                pass

    async def cb_token_select(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        toks = self._all_tokens(uid)
        if not toks:
            await self.safe_answer(q, "Sem tokens.", show_alert=True)
            return
        await self.safe_answer(q)
        s = self.sess(uid)
        if s.token_mode not in ('simple', 'full'):
            s.token_mode = DEFAULT_TOKEN_MODE
        if s.tok_type not in ('mobile', 'desktop', 'tv', 'mixed'):
            s.tok_type = DEFAULT_TOKEN_TYPE
        s.tok_count = max(1, min(s.tok_count, len(toks)))
        await self._render_token_select_scan(q, uid)

    async def cb_tk_type_s(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        s.tok_type = q.data.split(":", 1)[1]
        self._save_token_pref(uid, typ=s.tok_type)
        await self._render_token_select_scan(q, uid)

    async def cb_tk_mode_s(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        s.token_mode = q.data.split(":", 1)[1]
        if s.tok_type == 'mixed':
            s.tok_type = 'tv'
            self._save_token_pref(uid, typ='tv')
        self._save_token_pref(uid, mode=s.token_mode)
        await self._render_token_select_scan(q, uid)

    async def cb_tk_confirm_s(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        s = self.sess(uid)
        toks = self._all_tokens(uid)
        if not toks:
            await self.safe_answer(q, "Sem tokens.", show_alert=True)
            return
        cnt = min(s.tok_count, len(toks))
        typ = s.tok_type or DEFAULT_TOKEN_TYPE
        await self.safe_answer(q, f"Enviando {cnt}...")
        sent = 0
        for i in range(cnt):
            d = toks[i]
            acc = d.get('account') or {'name': 'Desconhecido', 'country': '',
                                        'plan': 'Desconhecido'}
            td = {'token': d.get('token', ''), 'expires': d.get('expires', ''),
                  'duration_str': d.get('duration_str'), 'duration': d.get('duration')}
            msg = self._build_token_message(uid, td, acc, typ)
            if not msg:
                continue
            try:
                m = await self.pool.run(
                    uid, self._send_rich_sync, q.message.chat_id, msg)
            except BusyError:
                continue
            if m is not None:
                sent += 1

    # --------------------------- help ---------------------------
    async def help_cb(self, update, context):
        q = update.callback_query
        d = q.data
        if d == "help_noop":
            await self.safe_answer(q)
            return
        await self.safe_answer(q)
        if d == "open_help":
            text, mk = HelpPanel.page(0)
            await self.safe_edit(q, text, mk)
            return
        if d == "help_exit":
            uid = q.from_user.id
            s = self.sess(uid)
            wp = s.command == 'chk'
            uname, tested, tleft = self.user_start_info(q.from_user)
            text = Keyboards.start_msg(uname, tested, tleft)
            await self.safe_edit(q, text, Keyboards.main(wp))
            return
        if d.startswith("help_p:"):
            text, mk = HelpPanel.page(int(d.split(":")[1]))
            await self.safe_edit(q, text, mk)
            return
        if d.startswith("help_i:"):
            text, mk = HelpPanel.detail(int(d.split(":")[1]))
            await self.safe_edit(q, text, mk)
            return