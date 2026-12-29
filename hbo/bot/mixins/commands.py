# language: Python 3 — CommandsMixin
import re
import time
import asyncio
from collections import OrderedDict

from config.settings import Config, log, save_admins, Country
from bot.helpers import _tbl_row
from core.engine import Utils, Formatter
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
            s.final_hits = OrderedDict()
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
            s.final_hits = OrderedDict()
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
        text, mk = self._me_panel_or_close(uid)
        await self._send(update.effective_chat.id, text, reply_markup=mk)

    async def cmd_ad(self, update, context):
        uid = update.effective_user.id
        if not self.is_owner(uid):
            await update.message.reply_text("Apenas o dono.")
            return
        args = list(context.args or [])
        if not args:
            lines = ["<b>Admins</b>", "<hr/>",
                     f"Dono: <code>{Config.OWNER_ID}</code>"]
            if self.admins:
                lines += ["", "<b>Lista</b>"]
                for a in sorted(self.admins):
                    lines.append(f"· <code>{a}</code>")
            lines += ["", "<b>Comandos</b>",
                      "<code>/ad +ID</code> — admin",
                      "<code>/ad -r ID</code> — remove",
                      "<code>/ad -t ID TEMPO</code> — temporário",
                      "<code>/ad -rv ID</code> — revoga"]
            await self._send(update.effective_chat.id, "\n".join(lines))
            return
        sub = args[0].lower()
        if sub in ('-r', 'remove', 'rm', 'del'):
            if len(args) < 2:
                return
            rid = int(re.sub(r'\D', '', args[1]) or 0)
            if rid == int(Config.OWNER_ID) or rid not in self.admins:
                return
            self.admins.discard(rid)
            if save_admins(self.admins):
                await update.message.reply_text(f"Removido: {rid}")
            return
        if sub in ('-t', 'temp'):
            if len(args) < 3:
                await update.message.reply_text(
                    "Uso: <code>/ad -t ID TEMPO</code>", parse_mode='HTML')
                return
            tid = int(re.sub(r'\D', '', args[1]) or 0)
            seconds = Utils.parse_duration(args[2])
            if not seconds:
                await update.message.reply_text("Tempo inválido.")
                return
            exp = self.db.grant_temp_user(tid, seconds, uid)
            if exp:
                rest = max(0, exp - int(time.time()))
                await update.message.reply_text(
                    f"Temp concedido: <code>{tid}</code>\n"
                    f"Expira em <b>{Utils.format_duration(rest)}</b>.",
                    parse_mode='HTML')
            return
        if sub in ('-rv', 'revoke'):
            if len(args) < 2:
                return
            rid = int(re.sub(r'\D', '', args[1]) or 0)
            ok = self.db.revoke_temp_user(rid)
            await update.message.reply_text(
                f"Revogado: <code>{rid}</code>" if ok
                else f"Nenhum temp ativo para <code>{rid}</code>.",
                parse_mode='HTML')
            return
        aid = int(re.sub(r'\D', '', args[0].lstrip('+')) or 0)
        if aid == int(Config.OWNER_ID) or aid in self.admins:
            return
        self.admins.add(aid)
        if save_admins(self.admins):
            await update.message.reply_text(f"Adicionado: {aid}")

    async def cmd_tv(self, update, context):
        uid = update.effective_user.id
        chat_id = update.effective_chat.id
        args = list(context.args or [])
        prefer_tier = 'basic'
        if args and args[0] == '-p':
            prefer_tier = 'premium'
            args = args[1:]
        if not args:
            await update.message.reply_text("Uso: /tv 123456")
            return
        code = re.sub(r'\D', '', args[0])
        if len(code) != 6:
            await update.message.reply_text("Código deve ter 6 dígitos.")
            return
        user_cookies = self.db.get_user_cookies(uid)
        if not user_cookies:
            await update.message.reply_text("Sem cookies no cofre.")
            return
        basic_n = sum(1 for c in user_cookies if (c.get('tier') or '').lower() == 'basic')
        premium_n = sum(1 for c in user_cookies if (c.get('tier') or '').lower() == 'premium')
        pref = "Premium+" if prefer_tier == 'premium' else "Basic"

        initial = (
            f"<b>Ativando TV</b>\n<hr/>\n"
            f"Código: <code>{code}</code>\n"
            f"Preferência: <b>{pref}</b>\n"
            f"Cofre: <b>{len(user_cookies)}</b> ({basic_n} Basic · {premium_n} Premium+)\n\n"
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
                    code, user_cookies, prefer_tier, lane="tv")
            except Exception as e:
                log.warning(f"cmd_tv: {type(e).__name__}: {e}")
                result, consumed_id = {"success": False,
                                        "error": "pool_error", "tried_count": 0}, None
        finally:
            stop_anim.set()
            try:
                await asyncio.wait_for(anim, timeout=3)
            except Exception:
                anim.cancel()

        if consumed_id:
            try:
                self.db.mark_cookie_used(uid, consumed_id, delete=(prefer_tier == 'premium'))
            except Exception:
                pass
        self.tv.stats["total_logins"] += 1

        if result.get("success"):
            self.tv.stats["successful"] += 1
            resp = (
                f"<h2>HBO Max • TV Ativada ✓</h2>"
                f"<table bordered striped>"
                + _tbl_row("TV", f"<code>{code}</code>")
                + _tbl_row("País", Country.display(result.get('country')))
                + _tbl_row("Plano", Utils.safe_html(result.get('plan', 'N/A')))
                + f"</table>"
            )
        elif result.get("error") == "invalid_code":
            self.tv.stats["codes_rejected"] += 1
            resp = (f"<b>TV <code>{code}</code></b>\n<hr/>\n"
                    f"<b>Código inválido</b>\n\n"
                    f"<i>O código está incorreto ou foi rejeitado.</i>")
        elif result.get("error") == "no_premium_4k":
            resp = (f"<b>TV <code>{code}</code></b>\n<hr/>\n"
                    f"<b>Sem Premium no cofre</b>\n\n"
                    f"<i>Ative sem -p ou adquira Premium.</i>")
        elif result.get("error") in ("proxy_transport", "no_cookies_left", "pool_error"):
            self.tv.stats["failed"] += 1
            resp = (f"<b>TV <code>{code}</code></b>\n<hr/>\n"
                    f"<b>Falha:</b> {result.get('error')}")
        else:
            self.tv.stats["failed"] += 1
            resp = (f"<b>TV <code>{code}</code></b>\n<hr/>\n"
                    f"{Utils.safe_html(str(result.get('error', '')))[:60]}\n\n"
                    f"<i>Tentativas: {result.get('tried_count', 0)}</i>")

        await self._edit_rich(chat_id, status_id, resp)

    async def cmd_stats(self, update, context):
        uid = update.effective_user.id
        if uid not in self.admins and not self.is_owner(uid):
            await update.message.reply_text("Apenas admins.")
            return
        s = self.tv.stats
        pool_stats = "n/a"
        try:
            pool_stats = self.pool.summary()
        except Exception:
            pass
        msg = (
            f"<b>Stats</b>\n<hr/>\n"
            f"Cofre global: <b>{self.db.count_all_cookies()}</b>\n"
            f"Seu cofre: <b>{self.db.count_user_cookies(uid)}</b>\n"
            f"Testadas: <b>{Utils.format_count(self.db.get_tested(uid))}</b>\n\n"
            f"<b>Ativação TV</b>\n"
            f"Tentativas: <b>{s['total_logins']}</b>\n"
            f"Sucessos: <b>{s['successful']}</b>\n"
            f"Falhas: <b>{s['failed']}</b>\n"
            f"Códigos rejeitados: <b>{s['codes_rejected']}</b>\n\n"
            f"Início: {s['started_at']}\n\n"
            f"<b>Pool</b>\n<code>{pool_stats}</code>"
        )
        await self._send(update.effective_chat.id, msg)