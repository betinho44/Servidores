# language: Python 3 — composition root do bot Crunchyroll
import asyncio

from telegram import Update
from telegram.ext import (
    ApplicationBuilder, CommandHandler, MessageHandler, CallbackQueryHandler,
    TypeHandler, filters,
)

from config.settings import Config, log, load_admins
from core.engine import (
    Database, CrunchyrollClient, TVLogin, FairScheduler,
)
from bot.ui import TelegramUI
from bot.uploads import UploadBatcher

# ---- mixins ----
from bot.mixins.send import SendMixin
from bot.mixins.auth import AuthMixin
from bot.mixins.batch import BatchMixin
from bot.mixins.tokens import TokensMixin
from bot.mixins.panels import PanelsMixin
from bot.mixins.commands import CommandsMixin
from bot.mixins.callbacks import CallbacksMixin
from bot.mixins.pipeline import PipelineMixin

# ---- re-exports (compat) ----
from bot.helpers import (   # noqa: F401
    BusyError, _tbl_row, _strip_rich_tags, _TABLE_SPACER,
    DEFAULT_TOKEN_MODE, DEFAULT_TOKEN_TYPE, PAID_TIERS,
    DEAD_COOKIE_REASONS, EXPORT_TYPE_ALIASES, EXPORT_DEFAULT_TYPE,
    EXPORT_DEFAULT_COUNT, EXPIRED_MSG,
)
from bot.session import UserSession          # noqa: F401
from bot.uploads import SafeZip, UploadBatch # noqa: F401


class CrunchyBot(SendMixin, AuthMixin, BatchMixin, TokensMixin,
                 PanelsMixin, CommandsMixin, CallbacksMixin, PipelineMixin):
    """Composition root — cola os mixins, guarda o estado compartilhado
    (db, crunchyroll, tv, sessions, pool, ui) e monta o app."""

    def __init__(self):
        self.db = Database(Config.DB_PATH)
        self.db.init()
        self.db.cleanup_expired()
        self.crunchyroll = CrunchyrollClient()
        self.tv = TVLogin()
        self.sessions = {}
        from collections import defaultdict
        self.locks = defaultdict(asyncio.Lock)
        self.admins = load_admins()
        self.ui = TelegramUI()
        self.pool = FairScheduler(
            general_parallel=int(getattr(Config, "FAIR_GENERAL_PARALLEL", 6)),
            tv_parallel=int(getattr(Config, "FAIR_TV_PARALLEL", 2)),
        )
        self._loop_ref = None
        self._expired_notified = {}

        self.batcher = UploadBatcher(
            self._close_batch,
            on_ack=self._batch_ack,
            get_mode=lambda uid: self.sess(uid).mode or 'check',
        )
        self._app_ref = None

    @property
    def scheduler(self):
        return self.pool

    async def shutdown(self):
        try:
            self.pool.stop()
        except Exception:
            pass

    async def _post_init(self, app):
        import asyncio as _a
        try:
            self._loop_ref = _a.get_running_loop()
            log.warning(f"[bot] loop capturado no post_init · id={id(self._loop_ref)}")
        except Exception as e:
            log.error(f"[bot] post_init: {type(e).__name__}: {e}")

    def build(self):
        app = (ApplicationBuilder()
               .token(Config.TOKEN)
               .concurrent_updates(getattr(Config, "MAX_CONCURRENT_UPDATES", 32))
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
        app.add_handler(CommandHandler("nft", self.cmd_nft))
        app.add_handler(CommandHandler("upload", self.cmd_upload))
        app.add_handler(CommandHandler("stats", self.cmd_stats))
        app.add_handler(CommandHandler("ad", self.cmd_ad))

        app.add_handler(CallbackQueryHandler(self.cb_mode, pattern="^mode_(check|nftoken|clean|tvlogin)$"))
        app.add_handler(CallbackQueryHandler(self.cb_back_main, pattern="^back_main$"))
        app.add_handler(CallbackQueryHandler(self.cb_check_proxy, pattern="^check_proxy:(on|off)$"))
        app.add_handler(CallbackQueryHandler(self.cb_refresh_proxy, pattern="^refresh_proxy$"))
        app.add_handler(CallbackQueryHandler(self.cb_start_check, pattern="^start_check$"))
        app.add_handler(CallbackQueryHandler(self.cb_reset_check, pattern="^reset_check$"))
        app.add_handler(CallbackQueryHandler(self.cb_stop, pattern="^stop_check$"))
        app.add_handler(CallbackQueryHandler(self.cb_get_hits, pattern="^get_hits$"))
        app.add_handler(CallbackQueryHandler(self.cb_grab_cookies, pattern="^grab_cookies$"))
        app.add_handler(CallbackQueryHandler(self.cb_grab_tokens, pattern="^grab_tokens$"))
        app.add_handler(CallbackQueryHandler(self.cb_result_txt, pattern="^result_txt$"))
        app.add_handler(CallbackQueryHandler(self.cb_result_zip, pattern="^result_zip$"))
        app.add_handler(CallbackQueryHandler(self.cb_scan_tokens, pattern="^scan_tokens$"))
        app.add_handler(CallbackQueryHandler(self.cb_scan_tokens_back, pattern="^scan_tokens_back$"))
        app.add_handler(CallbackQueryHandler(self.cb_tk_inc_h, pattern="^tk_inc_h$"))
        app.add_handler(CallbackQueryHandler(self.cb_tk_dec_h, pattern="^tk_dec_h$"))
        app.add_handler(CallbackQueryHandler(self.cb_tk_type_h, pattern="^tk_type_h:(netscape|json|tv|mixed)$"))
        app.add_handler(CallbackQueryHandler(self.cb_tk_mode_h, pattern="^tk_mode_h:(simple|full)$"))
        app.add_handler(CallbackQueryHandler(self.cb_tk_confirm_h, pattern="^tk_confirm_h$"))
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
        app.add_handler(CallbackQueryHandler(self.cb_me_tokens, pattern="^me_tokens$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_recheck, pattern="^me_recheck$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_recheck_cancel, pattern="^me_recheck_cancel$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_dedup, pattern="^me_dedup$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_bulk_cookies, pattern="^me_bulk_cookies$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_bulk_tokens, pattern="^me_bulk_tokens$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_bk_inc, pattern="^me_bk_inc$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_bk_dec, pattern="^me_bk_dec$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_bk_type, pattern="^me_bk_type:(netscape|json|tv|mixed)$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_bk_mode, pattern="^me_bk_mode:(simple|full)$"))
        app.add_handler(CallbackQueryHandler(self.cb_me_bk_confirm, pattern="^me_bk_confirm$"))
        app.add_handler(CallbackQueryHandler(self.cb_tk_inc, pattern="^tk_inc$"))
        app.add_handler(CallbackQueryHandler(self.cb_tk_dec, pattern="^tk_dec$"))
        app.add_handler(CallbackQueryHandler(self.cb_tk_type, pattern="^tk_type:(netscape|json|tv|mixed)$"))
        app.add_handler(CallbackQueryHandler(self.cb_tk_mode, pattern="^tk_mode:(simple|full)$"))
        app.add_handler(CallbackQueryHandler(self.cb_tk_noop, pattern="^tk_noop$"))
        app.add_handler(CallbackQueryHandler(self.cb_tk_confirm, pattern="^tk_confirm$"))
        app.add_handler(CallbackQueryHandler(self.cb_token_select, pattern="^token_select$"))
        app.add_handler(CallbackQueryHandler(self.cb_tk_inc_s, pattern="^tk_inc_s$"))
        app.add_handler(CallbackQueryHandler(self.cb_tk_dec_s, pattern="^tk_dec_s$"))
        app.add_handler(CallbackQueryHandler(self.cb_tk_type_s, pattern="^tk_type_s:(netscape|json|tv|mixed)$"))
        app.add_handler(CallbackQueryHandler(self.cb_tk_mode_s, pattern="^tk_mode_s:(simple|full)$"))
        app.add_handler(CallbackQueryHandler(self.cb_tk_confirm_s, pattern="^tk_confirm_s$"))
        app.add_handler(CallbackQueryHandler(self.help_cb, pattern="^(help_|open_help)"))
        app.add_handler(MessageHandler(filters.Document.ALL & ~filters.COMMAND, self.file_upload))
        return app