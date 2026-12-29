# language: Python 3 — composition root
import asyncio
from collections import defaultdict

from telegram import Update
from telegram.ext import (
    ApplicationBuilder, CommandHandler, MessageHandler, CallbackQueryHandler,
    TypeHandler, filters,
)

from config.settings import Config, log, load_admins
from core.engine import (
    Database, HBOMaxClient, TVLogin, FairScheduler,
)
from bot.ui import TelegramUI
from bot.uploads import UploadBatcher

from bot.mixins.send import SendMixin
from bot.mixins.auth import AuthMixin
from bot.mixins.batch import BatchMixin
from bot.mixins.panels import PanelsMixin
from bot.mixins.commands import CommandsMixin
from bot.mixins.callbacks import CallbacksMixin
from bot.mixins.pipeline import PipelineMixin


class HBOBot(SendMixin, AuthMixin, BatchMixin, PanelsMixin,
             CommandsMixin, CallbacksMixin, PipelineMixin):
    """Composition root — cola os mixins e monta o app."""

    def __init__(self):
        self.db = Database(Config.DB_PATH)
        self.db.init()
        self.db.cleanup_periodic()
        self.netflix = HBOMaxClient()
        self.tv = TVLogin(self.netflix)
        self.sessions = {}
        self.locks = defaultdict(asyncio.Lock)
        self.admins = load_admins()
        self.ui = TelegramUI()
        self.pool = FairScheduler(general_parallel=8, tv_parallel=2)
        self._loop_ref = None
        self._expired_notified = {}
        self.batcher = UploadBatcher(
            self._close_batch,
            on_ack=self._batch_ack,
            get_mode=lambda uid: self.sess(uid).mode or 'check',
        )
        self._app_ref = None

        class _DummyPool:
            def refresh_raw(self):
                return 0
        self.proxies = _DummyPool()

    async def shutdown(self):
        try:
            self.pool.stop()
        except Exception:
            pass

    async def _post_init(self, app):
        try:
            self._loop_ref = asyncio.get_running_loop()
            log.warning(f"[bot] loop capturado no post_init · id={id(self._loop_ref)}")
        except Exception as e:
            log.error(f"[bot] post_init: {type(e).__name__}: {e}")

    async def _send_cookies_batch(self, bot, chat_id, uid, cookies, count=None):
        count = min(count or len(cookies), len(cookies))
        sent = 0
        removed = []
        from core.engine import Formatter
        for c in cookies[:count]:
            try:
                msg = Formatter.cookie_message(c)
                if not msg:
                    continue
                m = await self.pool.run(uid, self._send_rich_sync, chat_id, msg)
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

    def _send_rich_sync(self, chat_id, msg):
        import asyncio as _a
        loop = self._loop_ref
        if loop is None or loop.is_closed() or not loop.is_running():
            return None
        try:
            fut = _a.run_coroutine_threadsafe(
                self.ui.send_rich_message(chat_id, msg), loop)
            return fut.result(timeout=35)
        except Exception as e:
            log.warning(f"[send_rich] {type(e).__name__}: {e}")
            return None

    def build(self):
        app = (ApplicationBuilder()
               .token(Config.TOKEN)
               .concurrent_updates(32)
               .build())
        self.ui.attach(app)
        self._app_ref = app
        app.post_init = self._post_init

        app.add_handler(TypeHandler(Update, self.auth_middleware), group=-1)
        app.add_error_handler(self._error_handler)

        app.add_handler(CommandHandler("start", self.cmd_start))
        app.add_handler(CommandHandler("chk", self.cmd_chk))
        app.add_handler(CommandHandler("help", self.cmd_help))
        app.add_handler(CommandHandler("me", self.cmd_me))
        app.add_handler(CommandHandler("tv", self.cmd_tv))
        app.add_handler(CommandHandler("ad", self.cmd_ad))
        app.add_handler(CommandHandler("stats", self.cmd_stats))

        app.add_handler(CallbackQueryHandler(self.cb_mode, pattern="^mode_(check|clean|tvlogin)$"))
        app.add_handler(CallbackQueryHandler(self.cb_back_main, pattern="^back_main$"))
        app.add_handler(CallbackQueryHandler(self.cb_check_proxy, pattern="^check_proxy:(on|off)$"))
        app.add_handler(CallbackQueryHandler(self.cb_refresh_proxy, pattern="^refresh_proxy$"))
        app.add_handler(CallbackQueryHandler(self.cb_start_check, pattern="^start_check$"))
        app.add_handler(CallbackQueryHandler(self.cb_reset_check, pattern="^reset_check$"))
        app.add_handler(CallbackQueryHandler(self.cb_stop, pattern="^stop_check$"))
        app.add_handler(CallbackQueryHandler(self.cb_get_hits, pattern="^get_hits$"))
        app.add_handler(CallbackQueryHandler(self.cb_grab_cookies, pattern="^grab_cookies$"))
        
        # ---- NOVO HANDLER ADICIONADO AQUI ----
        app.add_handler(CallbackQueryHandler(self.cb_go_to_tv, pattern="^go_to_tv$"))
        # -------------------------------------

        app.add_handler(CallbackQueryHandler(self.cb_result_txt, pattern="^result_txt$"))
        app.add_handler(CallbackQueryHandler(self.cb_result_zip, pattern="^result_zip$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_filter, pattern="^me_filter:"))
        app.add_handler(CallbackQueryHandler(self.cb_me_paginate, pattern="^me_pg:(prev|next)$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_country_paginate, pattern="^me_cpg:(prev|next)$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_refresh, pattern="^me_refresh$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_back_ctx, pattern="^me_back_ctx$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_close, pattern="^me_close$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_group, pattern="^me_grp:"))
        app.add_handler(CallbackQueryHandler(self.cb_me_cookie, pattern="^me_ck:"))
        app.add_handler(CallbackQueryHandler(self.cb_me_inc, pattern="^me_inc$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_dec, pattern="^me_dec$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_noop, pattern="^me_noop$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_confirm, pattern="^me_confirm$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_bulk_cookies, pattern="^me_bulk_cookies$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_bk_inc, pattern="^me_bk_inc$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_bk_dec, pattern="^me_bk_dec$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_bk_confirm, pattern="^me_bk_confirm$"))
        app.add_handler(CallbackQueryHandler(self.help_cb, pattern="^(help_|open_help)"))

        app.add_handler(MessageHandler(filters.Document.ALL & ~filters.COMMAND, self.file_upload))
        return app