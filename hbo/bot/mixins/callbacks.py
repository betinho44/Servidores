# language: Python 3 — CallbacksMixin
import io
import json
import zipfile
import asyncio
from collections import OrderedDict

from telegram import InputFile

from config.settings import Config, log
from core.engine import Utils, Formatter
from bot.ui import Keyboards, HelpPanel


class CallbacksMixin:

    async def cb_mode(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        async with self.locks[uid]:
            s = self.sess(uid)
            if s.busy:
                await self.safe_edit(q,
                    "<b>Ocupado</b>\n<hr/>\nOutra operação em andamento.")
                return
            modes = {"mode_check": ("check", "Verificação"),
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
                    f"<b>Ativar TV</b>\n<hr/>\n"
                    f"Envie <code>/tv CODIGO</code>\n\n"
                    f"Cofre: <b>{self.db.count_user_cookies(uid)}</b>\n"
                    f"Modo: <b>direto</b>", Keyboards.back_main())
            else:
                await self.safe_edit(q,
                    f"<b>{title}</b>\n<hr/>\n"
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
            await q.edit_message_reply_markup(reply_markup=Keyboards.check_start(on))
        except Exception:
            pass

    async def cb_refresh_proxy(self, update, context):
        q = update.callback_query
        await self.safe_answer(q, "Atualizando...")
        await self.safe_edit(q, "<b>Atualizando</b>\n<hr/>\n<i>Aguarde…</i>")
        try:
            n = await asyncio.to_thread(self.proxies.refresh_raw)
            await self.safe_edit(q,
                f"<b>Pool atualizado</b>\n<hr/>\nRaw: <b>{n}</b>",
                Keyboards.back_main())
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

    async def cb_reset_check(self, update, context):
        q = update.callback_query
        await self.safe_answer(q, "Reiniciado.")
        self.sess(q.from_user.id).resume_from = 0
        await self.safe_edit(q,
            "<b>Reiniciado</b>\n<hr/>\nPressione <b>Iniciar</b>.",
            Keyboards.start_only())

    async def cb_start_check(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q, "Iniciando...")
        try:
            await self.batcher.flush_now(uid)
        except Exception:
            pass
        s = self.sess(uid)
        if not s.cookies:
            await self._edit_status(
                q.message.chat_id, q.message.message_id,
                "<b>Sem cookies</b>\n<hr/>\nNada para verificar.", None)
            return
        if s.busy:
            await self._edit_status(
                q.message.chat_id, q.message.message_id,
                "<b>Ocupado</b>\n<hr/>\nOutra operação em andamento.", None)
            return
        s.op_id = (s.op_id or 0) + 1
        s._cancel_epoch += 1
        s.stop = False
        s.busy = True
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
            out.append(Formatter.export_cookie_txt(dd, idx))
        buf = io.BytesIO(("\n\n".join(out)).encode("utf-8"))
        await self.ui.send_document(
            q.message.chat_id,
            document=InputFile(buf, filename=f"current_hits_{len(hits)}.txt"),
            caption=(f"<b>Hits parciais</b>\n<hr/>\nTotal: <b>{len(hits)}</b>"))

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
        if self.db.count_user_cookies(uid) == 0:
            await self.safe_edit(q, "<b>Sem cookies</b>\n<hr/>\nCofre vazio.")
            return
        s.me_country = None
        s.me_page = 0
        text, mk = self._me_panel_or_close(uid)
        await self.safe_edit(q, text, mk)

    async def cb_go_to_tv(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        
        s = self.sess(uid)
        hits = s.final_hits or s.live_hits
        if not hits:
            await self.safe_answer(q, "Sem hits para ativar.", show_alert=True)
            return
            
        for _, dd in hits.items():
            try:
                self.db.save_user_cookie(uid, dd)
            except Exception:
                pass
                
        text = (
            f"<b>Ativar TV</b>\n<hr/>\n"
            f"Hits salvos no cofre: <b>{len(hits)}</b>\n\n"
            f"Envie o comando <code>/tv CODIGO</code> (6 dígitos)\n"
            f"Exemplo: <code>/tv 123456</code>\n\n"
            f"<i>Use /tv -p 123456 para priorizar Premium+</i>"
        )
        await self.safe_edit(q, text, Keyboards.back_main())

    async def cb_result_txt(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q, "Gerando arquivo...")
        s = self.sess(uid)
        if not s.final_hits:
            await self.safe_answer(q, "Sem resultados.", show_alert=True)
            return
        out = []
        for idx, (_, dd) in enumerate(s.final_hits.items(), 1):
            out.append(Formatter.export_cookie_txt(dd, idx))
        buf = io.BytesIO(("\n\n".join(out)).encode("utf-8"))
        await self.ui.send_document(
            q.message.chat_id,
            document=InputFile(buf, filename="hits.txt"),
            caption=(f"<b>Resultados</b>\n<hr/>\nTotal: <b>{len(out)}</b>\n\n"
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
                c = Formatter.export_cookie_txt(dd, idx)
                zf.writestr(f"cookie_{idx}.txt", c)
        buf.seek(0)
        await self.ui.send_document(
            q.message.chat_id,
            document=InputFile(buf, filename="hits.zip"),
            caption=(f"<b>Resultados (zip)</b>\n<hr/>\n{Config.WATERMARK}"))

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
        text, mk = self._me_panel_or_close(uid)
        await self.safe_edit(q, text, mk)

    async def cb_me_close(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        s.me_country = None
        s.me_country_page = 0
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
        text, mk = self._me_panel_or_close(uid)
        await self.safe_edit(q, text, mk)

    async def cb_me_inc(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        s.grab_count = max(1, min(10, getattr(s, 'grab_count', 1) + 1))
        await self._render_grab_panel(q, uid)

    async def cb_me_dec(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        s.grab_count = max(1, min(10, getattr(s, 'grab_count', 1) - 1))
        await self._render_grab_panel(q, uid)

    async def cb_me_noop(self, update, context):
        await self.safe_answer(update.callback_query)

    async def cb_me_confirm(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        s = self.sess(uid)
        c = self._find_user_cookie(uid, getattr(s, 'grab_cookie_id', None)) if hasattr(s, 'grab_cookie_id') else None
        if not c:
            await self.safe_answer(q, "Expirado.", show_alert=True)
            return
        cnt = getattr(s, 'grab_count', 1)
        await self.safe_answer(q, f"Enviando {cnt}...")
        await self._send_cookies_batch(context.bot, q.message.chat_id, uid, [c] * cnt, cnt)
        text, mk = self._me_panel_or_close(uid)
        await self.safe_edit(q, text, mk)

    async def cb_me_bulk_cookies(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        cookies = self._get_scope_cookies(uid)
        if not cookies:
            await self.safe_answer(q, "Nada.", show_alert=True)
            return
        await self.safe_answer(q)
        s = self.sess(uid)
        s.bulk_count = max(1, min(getattr(s, 'bulk_count', 1), len(cookies)))
        await self._render_bulk_cookie_panel(q, uid, len(cookies))

    async def cb_me_bk_inc(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        total = len(self._get_scope_cookies(uid))
        s.bulk_count = max(1, min(total, getattr(s, 'bulk_count', 1) + 1))
        await self._render_bulk_cookie_panel(q, uid, total)

    async def cb_me_bk_dec(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        await self.safe_answer(q)
        s = self.sess(uid)
        total = len(self._get_scope_cookies(uid))
        s.bulk_count = max(1, min(total, getattr(s, 'bulk_count', 1) - 1))
        await self._render_bulk_cookie_panel(q, uid, total)

    async def cb_me_bk_confirm(self, update, context):
        q = update.callback_query
        uid = q.from_user.id
        s = self.sess(uid)
        cookies = self._get_scope_cookies(uid)
        if not cookies:
            await self.safe_answer(q, "Nada.", show_alert=True)
            return
        cnt = min(getattr(s, 'bulk_count', 1), len(cookies))
        await self.safe_answer(q, f"Enviando {cnt}...")
        await self.safe_edit(q,
            f"<b>Enviando cookies</b>\n<hr/>\nQuantidade: <b>{cnt}</b>\n\n<i>Aguarde…</i>")
        sent, total = await self._send_cookies_batch(context.bot, q.message.chat_id,
                                                     uid, cookies, cnt)
        text, mk = self._me_panel_or_close(uid)
        await self.safe_edit(q,
            f"<b>Enviados</b>\n<hr/>\n{sent} / {total}\n\n{text}", mk)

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