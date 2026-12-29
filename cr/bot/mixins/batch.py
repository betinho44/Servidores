# language: Python 3 — mixin: ack e fechamento de lote de upload
import os
import io
import zipfile
import tempfile
import asyncio

from telegram import InputFile

from config.settings import log
from bot.helpers import DEFAULT_TOKEN_MODE  # noqa: F401
from core.engine import (
    Utils, CookieParser, CookiePrecheck, UploadConsolidator,
)
from bot.ui import Keyboards
from bot.uploads import SafeZip, UploadBatch, UploadBatcher


class BatchMixin:

    async def _batch_ack(self, batch, overflow=False):
        if overflow:
            text = (f"<b>Limite do lote atingido</b>\n"
                    f"<hr/>\n"
                    f"Total: <b>{batch.total_bytes // (1024*1024)} MB</b>\n\n"
                    f"<i>Arquivos adicionais serão ignorados até o fechamento.</i>")
        else:
            n = len(batch.received)
            last_name = Utils.safe_html(batch.received[-1][0])
            tail = batch.received[-3:]
            names = "\n".join(
                f"· <code>{Utils.safe_html(x[0])}</code>" for x in tail)
            text = (f"<b>Recebido</b>  ({n})\n"
                    f"<hr/>\n"
                    f"Último: <code>{last_name}</code>\n\n"
                    f"<b>Últimos 3</b>\n"
                    f"{names}\n\n"
                    f"<i>Aguardando mais arquivos ({int(UploadBatcher.WINDOW)}s)…</i>")
        if batch.status_msg_id:
            ok = await self._edit_status(batch.chat_id, batch.status_msg_id, text)
            if ok:
                return
        mid = await self._send_status(batch.chat_id, text)
        if mid:
            batch.status_msg_id = mid
            s = self.sess(batch.uid)
            s.status_msg_id = mid
            s.status_chat_id = batch.chat_id

    async def _close_batch(self, batch: UploadBatch):
        uid = batch.uid
        chat_id = batch.chat_id
        s = self.sess(uid)
        mode = batch.mode
        txt_direto = len(batch.txts)
        zips_count = len(batch.zips)

        prep_text = (f"<b>Recebido</b>  ({len(batch.received)})\n"
                     f"<hr/>\n"
                     f"<i>Preparando lote…</i>")
        if batch.status_msg_id:
            await self._edit_status(chat_id, batch.status_msg_id, prep_text)

        def _extract():
            tz, errs = [], []
            for zp in batch.zips:
                with tempfile.TemporaryDirectory() as td:
                    ext, info = SafeZip.extract_txt(zp, td)
                    if info.get("error"):
                        errs.append(f"{os.path.basename(zp)}: {info['error']}")
                        continue
                    if info.get("rejected"):
                        errs.append(
                            f"{os.path.basename(zp)}: "
                            f"{info['accepted']} ok, {info['rejected']} rejeitados")
                    for nm, ctt in ext:
                        tz.append((f"{os.path.basename(zp)}::{nm}", ctt))
            return tz, errs

        def _consolidate(txt_de_zip):
            items = UploadConsolidator.parse_all(batch.txts + txt_de_zip)
            uniq, rem = UploadConsolidator.dedup(items)
            alive, exp = UploadConsolidator.filter_expired(uniq)
            return items, alive, rem, exp

        txt_de_zip, zip_errors = await asyncio.to_thread(_extract)
        raw_items, unique_items, removed, expired = await asyncio.to_thread(
            _consolidate, txt_de_zip)

        if not unique_items:
            lines = [
                "<b>Lote fechado</b>",
                "<hr/>",
                f"TXT: <b>{txt_direto}</b>",
                f"ZIPs: <b>{zips_count}</b>",
                f"TXT-de-ZIP: <b>{len(txt_de_zip)}</b>",
                "",
                "<i>Nada válido encontrado.</i>",
            ]
            if zip_errors:
                safe_errs = "\n".join(
                    f"· {Utils.safe_html(e)}" for e in zip_errors[:3])
                lines.append("")
                lines.append("<b>Avisos</b>")
                lines.append(safe_errs)
            text = "\n".join(lines)
            if batch.status_msg_id:
                await self._edit_status(chat_id, batch.status_msg_id, text)
            else:
                await self._send_status(chat_id, text)
            return

        if mode == 'clean':
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
                for idx, (_, cd) in enumerate(unique_items, 1):
                    zf.writestr(f"Crunchyroll_Cookie_{idx}.txt", Utils.dict_to_netscape(cd))
            buf.seek(0)
            cap = (f"<b>Limpeza concluída</b>\n"
                   f"<hr/>\n"
                   f"TXT: <b>{txt_direto}</b> · ZIPs: <b>{zips_count}</b>\n\n"
                   f"Brutos: <b>{len(raw_items)}</b>\n"
                   f"Duplicatas: <b>{removed}</b>\n"
                   f"Vencidos: <b>{expired}</b>\n"
                   f"Únicos: <b>{len(unique_items)}</b>")
            await self.ui.send_document(
                chat_id,
                document=InputFile(buf, filename="cookies_limpos.zip"),
                caption=cap)
            if batch.status_msg_id:
                await self._edit_status(chat_id, batch.status_msg_id, cap)
            return

        fh_hash = Utils.sha256_json(unique_items)[:16]
        sess = self.db.load_session(uid, fh_hash, mode)
        resume_from = 0
        if sess:
            saved, last_idx = sess
            if len(saved) == len(unique_items):
                unique_items = saved
                resume_from = last_idx

        s.cookies = unique_items
        s.file_hash = fh_hash
        s.resume_from = resume_from
        s.status_msg_id = batch.status_msg_id
        s.status_chat_id = chat_id

        mode_text = {"check": "Verificação", "nftoken": "Extração"}.get(mode, mode)
        lines = [
            "<b>Lote consolidado</b>",
            "<hr/>",
            f"TXT: <b>{txt_direto}</b>",
            f"ZIPs: <b>{zips_count}</b>",
            f"TXT-de-ZIP: <b>{len(txt_de_zip)}</b>",
            "",
            f"Brutos: <b>{len(raw_items)}</b>",
            f"Duplicatas: <b>{removed}</b>",
            f"Vencidos: <b>{expired}</b>",
            f"Vivos: <b>{len(unique_items)}</b>",
        ]
        if resume_from:
            lines.append("")
            lines.append(f"<i>Retomando a partir da linha {resume_from}</i>")
        if zip_errors:
            safe_errs = "\n".join(
                f"· {Utils.safe_html(e)}" for e in zip_errors[:2])
            lines.append("")
            lines.append("<b>Avisos</b>")
            lines.append(safe_errs)
        lines.append("")
        lines.append(f"<b>{mode_text}</b> · Pronto pra iniciar.")
        text = "\n".join(lines)

        proxy_on = getattr(s, 'proxy_enabled', False)
        if batch.status_msg_id:
            ok = await self._edit_status(chat_id, batch.status_msg_id, text,
                                         Keyboards.check_start(proxy_on))
            if not ok:
                mid = await self._send_status(chat_id, text,
                                              Keyboards.check_start(proxy_on))
                if mid:
                    s.status_msg_id = mid
                    s.status_chat_id = chat_id
        else:
            mid = await self._send_status(chat_id, text,
                                          Keyboards.check_start(proxy_on))
            if mid:
                s.status_msg_id = mid
                s.status_chat_id = chat_id