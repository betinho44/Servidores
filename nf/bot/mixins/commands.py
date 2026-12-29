# language: Python 3 — mixin: comandos slash
# v2: cmd_start/cmd_chk usam Keyboards.start_msg dinâmico.
import os
import re
import time
import asyncio
import tempfile

from config.settings import Config, Country, log, save_admins
from bot.helpers import (
    NFT_TYPE_ALIASES, NFT_DEFAULT_TYPE, NFT_DEFAULT_COUNT,
    BusyError, _tbl_row,
)
from bot.uploads import SafeZip
from core.engine import (
    Utils, CookieParser, CookiePrecheck, Formatter,
)
from bot.ui import Keyboards, HelpPanel


class CommandsMixin:

    async def cmd_start(self, update, context):
        uid = update.effective_user.id
        async with self.locks[uid]:
            s = self.sess(uid)
            if s.busy:
                await update.message.reply_html("Já está processando.")
                return
            s.mode, s.cookies, s.stop, s.busy = 'check', [], False, False
            s.command = 'start'
            s.status_msg_id = None
            s.final_hits = __import__('collections').OrderedDict()
            s.result_text = None
            uname, tested, tleft = self.user_start_info(update.effective_user)
            text = Keyboards.start_msg(uname, tested, tleft)
            await self._send(update.effective_chat.id, text,
                             reply_markup=Keyboards.main(False))

    async def cmd_chk(self, update, context):
        uid = update.effective_user.id
        async with self.locks[uid]:
            s = self.sess(uid)
            if s.busy:
                await update.message.reply_html("Já está processando.")
                return
            s.mode, s.cookies, s.stop, s.busy = 'check', [], False, False
            s.command = 'chk'
            s.status_msg_id = None
            s.final_hits = __import__('collections').OrderedDict()
            s.result_text = None
            uname, tested, tleft = self.user_start_info(update.effective_user)
            text = Keyboards.start_msg(uname, tested, tleft)
            await self._send(update.effective_chat.id, text,
                             reply_markup=Keyboards.main(True))

    async def cmd_help(self, update, context):
        text, mk = HelpPanel.page(0)
        await self._send(update.effective_chat.id, text, reply_markup=mk)

    async def cmd_me(self, update, context):
        uid = update.effective_user.id
        s = self.sess(uid)
        s.me_country = None
        s.me_country_page = 0
        s.me_page = 0
        s.me_bulk_mode = None
        text, mk = self._me_panel_or_close(uid)
        await self._send(update.effective_chat.id, text, reply_markup=mk)

    async def cmd_ad(self, update, context):
        uid = update.effective_user.id
        if not self.is_owner(uid):
            await update.message.reply_text("Apenas o dono.")
            return
        args = list(context.args or [])

        if not args:
            lines = [
                "<b>Admins</b>",
                "<hr/>",
                f"Dono: <code>{Config.OWNER_ID}</code>",
            ]
            if self.admins:
                lines.append("")
                lines.append("<b>Lista</b>")
                for a in sorted(self.admins):
                    lines.append(f"· <code>{a}</code>")
            else:
                lines.append("")
                lines.append("<i>Nenhum admin adicional.</i>")

            tmps = []
            try:
                tmps = self.db.list_temp_users()
            except Exception:
                tmps = []
            lines.append("")
            lines.append("<b>Temporários ativos</b>")
            if tmps:
                for t in tmps:
                    rest = max(0, t['expires_at'] - int(time.time()))
                    lines.append(
                        f"· <code>{t['user_id']}</code> — expira em "
                        f"<b>{Utils.format_duration(rest)}</b>")
            else:
                lines.append("<i>Nenhum.</i>")

            lines.append("")
            lines.append("<b>Comandos</b>")
            lines.append("<code>/ad +ID</code> — admin permanente")
            lines.append("<code>/ad -r ID</code> — remove permanente")
            lines.append("<code>/ad -t ID TEMPO</code> — acesso temporário")
            lines.append("<code>/ad -rv ID</code> — revoga temporário")
            await self._send(update.effective_chat.id, "\n".join(lines))
            return

        sub = args[0].lower()

        if sub in ('-r', '--remove', 'remove', 'rm', 'del', 'delete'):
            if len(args) < 2:
                return
            raw = re.sub(r'\D', '', args[1])
            if not raw:
                return
            rid = int(raw)
            if rid == int(Config.OWNER_ID) or rid not in self.admins:
                return
            self.admins.discard(rid)
            if save_admins(self.admins):
                await update.message.reply_text(f"Removido: {rid}")
            else:
                await update.message.reply_text("Erro ao persistir remoção.")
            return

        if sub in ('-t', '--temp', 'temp', 'timed'):
            if len(args) < 3:
                await update.message.reply_text(
                    "Uso: <code>/ad -t ID TEMPO</code>\n"
                    "Ex.: <code>/ad -t 123456789 2h</code>",
                    parse_mode='HTML')
                return
            raw = re.sub(r'\D', '', args[1])
            if not raw:
                await update.message.reply_text("ID inválido.")
                return
            tid = int(raw)
            if tid == int(Config.OWNER_ID) or tid in self.admins:
                await update.message.reply_text("Esse ID já é admin permanente.")
                return
            seconds = Utils.parse_duration(args[2])
            if not seconds:
                await update.message.reply_text(
                    "Tempo inválido.\n\n"
                    "Use <code>30s</code>, <code>15m</code>, "
                    "<code>2h</code>, <code>1d</code>, <code>1h30m</code>.",
                    parse_mode='HTML')
                return
            exp = self.db.grant_temp_user(tid, seconds, uid)
            if exp:
                rest = max(0, exp - int(time.time()))
                await update.message.reply_text(
                    f"User-Timed concedido: <code>{tid}</code>\n"
                    f"Expira em <b>{Utils.format_duration(rest)}</b>.",
                    parse_mode='HTML')
            else:
                await update.message.reply_text("Erro ao conceder acesso.")
            return

        if sub in ('-rv', '--revoke', 'revoke', 'rev'):
            if len(args) < 2:
                await update.message.reply_text(
                    "Uso: <code>/ad -rv ID</code>", parse_mode='HTML')
                return
            raw = re.sub(r'\D', '', args[1])
            if not raw:
                await update.message.reply_text("ID inválido.")
                return
            rid = int(raw)
            ok = self.db.revoke_temp_user(rid)
            await update.message.reply_text(
                f"User-Timed revogado: <code>{rid}</code>" if ok
                else f"Nenhum temporário ativo para <code>{rid}</code>.",
                parse_mode='HTML')
            return

        raw = re.sub(r'\D', '', args[0].lstrip('+'))
        if not raw:
            return
        aid = int(raw)
        if aid == int(Config.OWNER_ID) or aid in self.admins:
            return
        self.admins.add(aid)
        if save_admins(self.admins):
            await update.message.reply_text(f"Adicionado: {aid}")
        else:
            await update.message.reply_text("Erro ao persistir adição.")

    async def cmd_tv(self, update, context):
        uid = update.effective_user.id
        chat_id = update.effective_chat.id
        args = list(context.args or [])
        prefer_tier = 'basic'
        if args and args[0] == '-p':
            prefer_tier = 'premium'
            args = args[1:]
        if not args:
            await update.message.reply_text("Uso: /tv 12345678")
            return
        code = re.sub(r'\D', '', args[0])
        if len(code) != 8:
            await update.message.reply_text("O código deve ter 8 dígitos.")
            return
        user_cookies = self.db.get_user_cookies(uid)
        if not user_cookies:
            await update.message.reply_text("Sem cookies no cofre.")
            return
        tb = sum(1 for c in user_cookies if (c.get('tier') or '').lower() == 'basic')
        tp = len(user_cookies) - tb
        pref = "Premium+" if prefer_tier == 'premium' else "Basic"

        initial = (
            f"<b>Ativando TV</b>\n"
            f"<hr/>\n"
            f"Código: <code>{code}</code>\n"
            f"Preferência: <b>{pref}</b>\n"
            f"Cofre: <b>{len(user_cookies)}</b> ({tb} Basic · {tp} Premium+)\n\n"
            f"Modo: <b>direto → fallback proxy</b>\n"
            f"<i>Tentando…</i>"
        )
        status_msg = await self._send(chat_id, initial)
        if not status_msg:
            return
        status_id = status_msg.message_id

        stop_anim = asyncio.Event()
        anim = asyncio.create_task(self._animate(context, chat_id, status_id,
                                                 stop_anim, "Tentando ativar..."))
        try:
            try:
                result, consumed_id = await self.pool.run(
                    uid, self.tv.process_from_user,
                    code, user_cookies, prefer_tier, self.proxies, False,
                    lane="tv")
            except BusyError:
                result, consumed_id = {"success": False,
                                        "error": "pool_busy",
                                        "tried_count": 0}, None
            except Exception as e:
                log.warning(f"cmd_tv pool: {type(e).__name__}: {e}")
                result, consumed_id = {"success": False,
                                        "error": "pool_error",
                                        "tried_count": 0}, None
        finally:
            stop_anim.set()
            try:
                await asyncio.wait_for(anim, timeout=3)
            except Exception:
                anim.cancel()

        if consumed_id:
            try:
                self.db.mark_cookie_used(
                    uid, consumed_id, delete=(prefer_tier == 'premium'))
            except Exception as e:
                log.error(f"mark tv: {e}")
        self.tv.stats["total_logins"] += 1

        if result.get("success"):
            self.tv.stats["successful"] += 1
            tier = result.get('tier', 'premium')
            qual = result.get('video_quality') or 'Desconhecido'
            resp = (
                f"<h2>Netflix • Ativada ✓</h2>"
                f"<table bordered striped>"
                + _tbl_row("TV", f"<code>{code}</code>")
                + _tbl_row("País", Country.display(result.get('country')))
                + _tbl_row("Qualidade", Utils.safe_html(str(qual)))
                + _tbl_row("Plano", Utils.safe_html(result.get('plan','N/A')))
                + f"</table>"
                f"<details><summary><b>Problemas? Veja em quais casos eu mudo:</b></summary>\n"
                f"\n"
                f"Verifique se o acesso foi liberado ( pode ser que só tenha perfil bloqueado com PIN ).\n"
                f"\n"
                f"Teste em algum conteúdo pode dar bloqueio geológico.\n"
                f"</details>"
            )
        elif result.get("error") == "invalid_code":
            self.tv.stats["codes_rejected"] += 1
            resp = (f"<b>TV <code>{code}</code></b>\n"
                    f"<hr/>\n"
                    f"<b>Código inválido</b>\n\n"
                    f"<i>O código está incorreto ou foi rejeitado pelo Netflix.</i>")
        elif result.get("error") == "expired_code":
            self.tv.stats["failed"] += 1
            resp = (f"<b>TV <code>{code}</code></b>\n"
                    f"<hr/>\n"
                    f"<b>Código expirado</b>\n\n"
                    f"<i>Esse código já foi usado ou passou do tempo na TV.</i>")
        elif result.get("error") == "ip_blocked_no_pool":
            self.tv.stats["failed"] += 1
            resp = (f"<b>TV <code>{code}</code></b>\n"
                    f"<hr/>\n"
                    f"<b>IP bloqueado</b> (NSES-500)\n\n"
                    f"<i>Sem proxies disponíveis no pool de TV.</i>")
        elif result.get("error") in ("proxy_transport", "no_cookies_left",
                                      "pool_busy", "pool_error"):
            self.tv.stats["failed"] += 1
            resp = (f"<b>TV <code>{code}</code></b>\n"
                    f"<hr/>\n"
                    f"<b>Falha:</b> {result.get('error')}")
        else:
            self.tv.stats["failed"] += 1
            resp = (f"<b>TV <code>{code}</code></b>\n"
                    f"<hr/>\n"
                    f"{Utils.safe_html(str(result.get('error','')))[:60]}\n\n"
                    f"<i>Tentativas: {result.get('tried_count', 0)}</i>")

        await self._edit_rich(chat_id, status_id, resp)

    async def cmd_nft(self, update, context):
        uid = update.effective_user.id
        chat_id = update.effective_chat.id

        typ = NFT_DEFAULT_TYPE
        limit = NFT_DEFAULT_COUNT

        for raw in (context.args or []):
            tok = (raw or '').strip().lower()
            if not tok:
                continue
            if tok in NFT_TYPE_ALIASES:
                typ = NFT_TYPE_ALIASES[tok]
                continue
            digits = re.sub(r'\D', '', tok)
            if digits:
                try:
                    limit = max(1, int(digits))
                except Exception:
                    pass

        premium = self.db.get_available_premium(uid, limit=limit)
        if not premium:
            await update.message.reply_text(
                "Nenhum cookie Premium disponível (não usado).")
            return

        disp = Formatter._device_label(typ)
        initial = "\n".join([
            "<h2>NFTokens</h2>",
            "<table bordered striped>",
            _tbl_row("Dispositivo", disp),
            _tbl_row("Gerando", f"{min(limit, len(premium))} de {len(premium)}"),
            "</table>",
        ])
        sent_msg = await self._send(chat_id, initial)
        status_id = sent_msg.message_id if sent_msg else None

        sent, total = await self._send_tokens_batch(
            context.bot, chat_id, uid, premium, typ,
            min(limit, len(premium)), delete_after=True)

        linha2 = ("Cookies usados foram removidos do cofre."
                  if sent > 0
                  else "Nenhum token gerado — cookies podem ter "
                       "expirado no servidor. Veja o console.")
        final = "\n".join([
            f"<h2>NFTokens • {disp}</h2>",
            "<table bordered striped>",
            _tbl_row("Enviados", f"{sent} / {total}"),
            "</table>",
            f"<i>{linha2}</i>",
        ])
        if status_id:
            await self._edit_rich(chat_id, status_id, final)
        else:
            await self._send(chat_id, final)

    async def cmd_upload(self, update, context):
        uid = update.effective_user.id
        if update.effective_chat.type != "private":
            await update.message.reply_text(
                "Este comando só funciona em chat privado.")
            return
        if uid not in self.admins and not self.is_owner(uid):
            await update.message.reply_text("Apenas admins.")
            return
        r = update.message.reply_to_message
        if not r or not r.document or not r.document.file_name.lower().endswith('.zip'):
            await update.message.reply_text("Responda a um .zip com /upload")
            return
        if r.document.file_size and r.document.file_size > SafeZip.MAX_TOTAL_BYTES:
            await update.message.reply_text(
                f"Zip grande demais ({r.document.file_size} bytes, "
                f"max {SafeZip.MAX_TOTAL_BYTES}).")
            return

        chat_id = update.effective_chat.id
        sm = await update.message.reply_text("Baixando...")
        sm_id = sm.message_id
        tmp_zip = None
        try:
            f = await context.bot.get_file(r.document.file_id)
            zb = await f.download_as_bytearray()
            if len(zb) > SafeZip.MAX_TOTAL_BYTES:
                await self._edit_rich(chat_id, sm_id,
                    "<b>Upload</b>\n<hr/>\nZip grande demais após download.")
                return
            with tempfile.NamedTemporaryFile(prefix="up_", suffix=".zip", delete=False) as tf:
                tf.write(bytes(zb))
                tmp_zip = tf.name
            extracted, info = await asyncio.to_thread(
                SafeZip.extract_txt, tmp_zip, os.path.dirname(tmp_zip))
            if info.get("error"):
                await self._edit_rich(chat_id, sm_id,
                    f"<b>Upload</b>\n<hr/>\n"
                    f"Zip inválido: {Utils.safe_html(info['error'])}")
                return
            raw_cookies = []
            for nm, content in extracted:
                for _, cd in CookieParser.parse_file(content):
                    if cd.get('NetflixId'):
                        raw_cookies.append(cd)
            seen, dedup = set(), []
            for cd in raw_cookies:
                h = Utils.cookie_hash(cd) or Utils.sha256_json(cd)
                if h not in seen:
                    seen.add(h)
                    dedup.append(cd)

            now = int(time.time())
            alive, expired = [], 0
            for cd in dedup:
                try:
                    ts = CookiePrecheck.expiry_from(cd)
                except Exception:
                    ts = None
                if ts is not None and ts <= now:
                    expired += 1
                    continue
                alive.append(cd)
            dedup = alive

            if not dedup:
                await self._edit_rich(chat_id, sm_id,
                    f"<b>Upload</b>\n<hr/>\n"
                    f"Nada válido no zip.\n\n"
                    f"Vencidos removidos: <b>{expired}</b>")
                return

            await self._edit_rich(chat_id, sm_id,
                f"<b>Verificando</b>\n<hr/>\n"
                f"Cookies na fila: <b>{len(dedup)}</b>\n\n"
                f"<i>Aguarde…</i>")
            added = skipped = dup = busy = 0
            self.proxies.enter_user()
            try:
                for bs in range(0, len(dedup), Config.BATCH_SIZE):
                    batch = dedup[bs:bs + Config.BATCH_SIZE]
                    futures = [asyncio.wait_for(
                        self.pool.run(uid, self.netflix.check_cookie_reliable, ck),
                        timeout=Config.COOKIE_RELIABLE_SECONDS * 3 + 30)
                        for ck in batch]
                    results = await asyncio.gather(*futures, return_exceptions=True)
                    for r_ in results:
                        if isinstance(r_, BusyError):
                            busy += 1
                            continue
                        if isinstance(r_, Exception) or not isinstance(r_, dict) or not r_.get('ok'):
                            skipped += 1
                            continue
                        tier = r_.get('tier') or 'free'
                        if tier == 'free':
                            skipped += 1
                            continue
                        res = self.db.save_user_cookie(uid, r_)
                        if res == "inserted":
                            added += 1
                        elif res == "duplicate":
                            dup += 1
                        else:
                            skipped += 1
            finally:
                try:
                    self.proxies.exit_user()
                except Exception:
                    pass

            lines = [
                "<b>Upload concluído</b>",
                "<hr/>",
                f"Adicionados: <b>{added}</b>",
                f"Duplicados: <b>{dup}</b>",
                f"Vencidos: <b>{expired}</b>",
                f"Ignorados: <b>{skipped}</b>",
            ]
            if busy:
                lines.append(f"Busy: <b>{busy}</b>")
            lines.append("")
            lines.append(f"Vault total: <b>{self.db.count_all_cookies()}</b>")
            await self._edit_rich(chat_id, sm_id, "\n".join(lines))
        except Exception as e:
            try:
                await self._edit_rich(chat_id, sm_id,
                    f"<b>Erro</b>\n<hr/>\n{Utils.safe_html(str(e))}")
            except Exception:
                pass
        finally:
            if tmp_zip:
                try:
                    os.unlink(tmp_zip)
                except Exception:
                    pass

    async def cmd_stats(self, update, context):
        uid = update.effective_user.id
        if uid not in self.admins and not self.is_owner(uid):
            await update.message.reply_text("Apenas admins.")
            return
        s = self.tv.stats
        pools = self.proxies.vivos_all()
        health = "\n".join(self.proxies.targets[n].health.summary()
                           for n in ("yc", "mp", "api", "tv"))
        pool_stats = ""
        try:
            pool_stats = self.pool.summary()
        except Exception:
            pool_stats = "pool: n/a"
        msg = (
            f"<b>Stats</b>\n"
            f"<hr/>\n"
            f"Vault global: <b>{self.db.count_all_cookies()}</b>\n"
            f"Seu cofre: <b>{self.db.count_user_cookies(uid)}</b>\n"
            f"Testadas: <b>{Utils.format_count(self.db.get_tested(uid))}</b>\n\n"
            f"<b>Ativação TV</b>\n"
            f"Tentativas: <b>{s['total_logins']}</b>\n"
            f"Sucessos: <b>{s['successful']}</b>\n"
            f"Falhas: <b>{s['failed']}</b>\n"
            f"Códigos rejeitados: <b>{s['codes_rejected']}</b>\n\n"
            f"Início: {s['started_at']}\n\n"
            f"<b>Pools</b>\n"
            + "\n".join(f"· {n}: <b>{pools[n]}</b>"
                        for n in ("yc","mp","api","tv"))
            + f"\n\n<b>Health</b>\n<code>{health}</code>"
            + f"\n\n<b>Pool</b>\n<code>{pool_stats}</code>"
        )
        await self._send(update.effective_chat.id, msg)