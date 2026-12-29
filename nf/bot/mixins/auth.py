# language: Python 3 — mixin: autenticação, sessão, preferências
# v2: user_start_info (nome/testadas/tempo) + aviso de tempo esgotado
# no middleware (rate-limited ~2min por uid).
import json
import time as _t

from telegram import Update
from telegram.ext import ContextTypes, ApplicationHandlerStop

from config.settings import Config, log
from bot.helpers import DEFAULT_TOKEN_MODE, DEFAULT_TOKEN_TYPE, EXPIRED_MSG
from bot.session import UserSession
from core.engine import Utils


class AuthMixin:

    SENSITIVE_COMMANDS = {"me", "upload", "stats"}
    SENSITIVE_CB_PREFIX = ("me_", "tk_", "result_", "get_hits",
                           "grab_", "token_select", "scan_tokens")

    def is_owner(self, uid):
        try:
            return int(uid) == int(Config.OWNER_ID)
        except Exception:
            return False

    def is_authorized(self, uid):
        try:
            u = int(uid)
        except Exception:
            return False
        if u == int(Config.OWNER_ID) or u in self.admins:
            return True
        try:
            return self.db.is_temp_user_active(u)
        except Exception:
            return False

    async def auth_middleware(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        if not user:
            raise ApplicationHandlerStop()
        if not self.is_authorized(user.id):
            # temp expirado? manda aviso (rate-limited)
            try:
                status, _exp = self.db.get_temp_user_status(user.id)
            except Exception:
                status = None
            if status == 'expired':
                try:
                    notified = self._expired_notified
                except AttributeError:
                    self._expired_notified = {}
                    notified = self._expired_notified
                now = _t.time()
                last = notified.get(user.id, 0.0)
                if now - last > 120.0:
                    notified[user.id] = now
                    chat_id = None
                    try:
                        if update.callback_query and update.callback_query.message:
                            chat_id = update.callback_query.message.chat_id
                        elif update.effective_chat:
                            chat_id = update.effective_chat.id
                    except Exception:
                        chat_id = None
                    if chat_id is not None:
                        try:
                            await self.ui.send_rich_message(chat_id, EXPIRED_MSG)
                        except Exception:
                            pass
            if update.callback_query:
                try:
                    await update.callback_query.answer()
                except Exception:
                    pass
            raise ApplicationHandlerStop()
        msg = update.effective_message
        if msg and msg.text and msg.text.startswith("/"):
            cmd = msg.text[1:].split()[0].split("@")[0].lower()
            if cmd in self.SENSITIVE_COMMANDS and update.effective_chat and update.effective_chat.type != "private":
                try:
                    await msg.reply_text("Este comando só funciona em chat privado.")
                except Exception:
                    pass
                raise ApplicationHandlerStop()
        if update.callback_query and update.effective_chat and update.effective_chat.type != "private":
            d = update.callback_query.data or ""
            if any(d.startswith(p) for p in self.SENSITIVE_CB_PREFIX):
                try:
                    await update.callback_query.answer(
                        "Ação restrita a chat privado.", show_alert=True)
                except Exception:
                    pass
                raise ApplicationHandlerStop()

    def user_start_info(self, tg_user):
        """Retorna (nome, testadas_int, segundos_restantes_ou_None).
        None em segundos = infinito (owner/admin)."""
        if tg_user is None:
            return "Usuário", 0, None
        uid = getattr(tg_user, 'id', None)
        if uid is None:
            return "Usuário", 0, None
        raw_name = (getattr(tg_user, 'first_name', None)
                    or getattr(tg_user, 'username', None)
                    or "Usuário")
        try:
            name = Utils.safe_html(raw_name)
            if name == "Desconhecido":
                name = "Usuário"
        except Exception:
            name = "Usuário"
        try:
            tested = self.db.get_tested(uid)
        except Exception:
            tested = 0
        if self.is_owner(uid) or int(uid) in self.admins:
            tleft = None
        else:
            try:
                tleft = self.db.get_temp_seconds_left(uid)
            except Exception:
                tleft = None
        return name, tested, tleft

    def sess(self, uid) -> UserSession:
        if uid not in self.sessions:
            s = UserSession(uid)
            try:
                m = self.db.get_user_setting(uid, 'token_mode', DEFAULT_TOKEN_MODE)
                t = self.db.get_user_setting(uid, 'tok_type', DEFAULT_TOKEN_TYPE)
                p = self.db.get_user_setting(uid, 'proxy_enabled', 'off')
                s.token_mode = m if m in ('simple', 'full') else DEFAULT_TOKEN_MODE
                s.tok_type   = t if t in ('mobile', 'desktop', 'tv', 'mixed') else DEFAULT_TOKEN_TYPE
                s.bulk_type  = s.tok_type
                s.proxy_enabled = (p == 'on')
            except Exception:
                pass
            if s.token_mode not in ('simple', 'full'):
                s.token_mode = DEFAULT_TOKEN_MODE
            if s.tok_type not in ('mobile', 'desktop', 'tv', 'mixed'):
                s.tok_type = DEFAULT_TOKEN_TYPE
            if s.bulk_type not in ('mobile', 'desktop', 'tv', 'mixed'):
                s.bulk_type = DEFAULT_TOKEN_TYPE
            self.sessions[uid] = s
        return self.sessions[uid]

    def _save_token_pref(self, uid, mode=None, typ=None):
        try:
            if mode in ('simple', 'full'):
                self.db.set_user_setting(uid, 'token_mode', mode)
            if typ in ('mobile', 'desktop', 'tv', 'mixed'):
                self.db.set_user_setting(uid, 'tok_type', typ)
        except Exception:
            pass

    def _save_proxy_pref(self, uid, enabled):
        try:
            self.db.set_user_setting(uid, 'proxy_enabled',
                                     'on' if enabled else 'off')
        except Exception:
            pass

    @staticmethod
    def _ck(c):
        ck = c.get('cookie') or {}
        if isinstance(ck, str):
            try:
                ck = json.loads(ck)
            except Exception:
                ck = {}
        return ck if isinstance(ck, dict) else {}