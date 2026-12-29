# -*- coding: utf-8 -*-
"""MultiVIP — Roteador híbrido Netflix + Crunchyroll + HBO Max"""
import os
import sys
import logging
import asyncio
import threading
from collections import defaultdict

_ROOT = os.path.dirname(os.path.abspath(__file__))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s [%(threadName)s] %(message)s",
)
log = logging.getLogger("Multi")

for _n in ("httpx", "httpcore", "telegram", "telegram.ext", "telegram.request",
           "telegram.bot", "telegram.updater", "apscheduler", "urllib3", "requests"):
    logging.getLogger(_n).setLevel(logging.WARNING)


# ============================================================
# IMPORT ISOLADO — 3 bots, cada um com seu próprio config/bot/core
# ============================================================
def _import_isolated(base_dir, module_names):
    if not os.path.isdir(base_dir):
        raise FileNotFoundError(f"_import_isolated: base_dir não existe: {base_dir}")
    if not os.path.isdir(os.path.join(base_dir, "bot")):
        raise FileNotFoundError(f"_import_isolated: {base_dir}/bot/ não existe")
    if not os.path.isdir(os.path.join(base_dir, "config")):
        raise FileNotFoundError(f"_import_isolated: {base_dir}/config/ não existe")

    saved_path = list(sys.path)
    saved_modules = {k: sys.modules.pop(k) for k in list(sys.modules)
                     if k.split(".")[0] in ("config", "bot", "core")}
    sys.path.insert(0, base_dir)
    result = {}
    try:
        import importlib
        for name in module_names:
            result[name] = importlib.import_module(name)
    finally:
        sys.path = saved_path
        for k in list(sys.modules):
            if k.split(".")[0] in ("config", "bot", "core"):
                del sys.modules[k]
        sys.modules.update(saved_modules)
    return result


log.info("Carregando Netflix...")
_nf_mods = _import_isolated(
    os.path.join(_ROOT, "nf"),
    ["config.settings", "bot.handlers", "core.engine.proxies", "core.engine.tv"],
)
NetflixBot = _nf_mods["bot.handlers"].SrhellBot

log.info("Carregando Crunchyroll...")
_cr_mods = _import_isolated(
    os.path.join(_ROOT, "cr"),
    ["config.settings", "bot.handlers"],
)
CrunchyBot = _cr_mods["bot.handlers"].CrunchyBot

log.info("Carregando HBO Max...")
_hbo_mods = _import_isolated(
    os.path.join(_ROOT, "hbo"),
    ["config.settings", "bot.handlers"],
)
HBOBot = _hbo_mods["bot.handlers"].HBOBot

sys.path.insert(0, _ROOT)
from config.settings import CommonConfig

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder, CommandHandler, CallbackQueryHandler,
    MessageHandler, TypeHandler, filters, ContextTypes,
    ApplicationHandlerStop,
)


# ============================================================
# PATCH DE UI — adiciona prefixo em callback_data de TODO teclado
# ============================================================
def _patch_ui(bot, prefix):
    original_send = bot.ui.send_rich_message
    original_edit = bot.ui.edit_rich_message

    def rewrite_markup(reply_markup):
        if not reply_markup or not isinstance(reply_markup, InlineKeyboardMarkup):
            return reply_markup
        new_keyboard = []
        for row in reply_markup.inline_keyboard:
            new_row = []
            for btn in row:
                cb = btn.callback_data
                if cb and not (cb.startswith("nf_") or cb.startswith("cr_")
                               or cb.startswith("hbo_") or cb.startswith("switch:")):
                    cb = f"{prefix}{cb}"
                if cb:
                    new_row.append(InlineKeyboardButton(btn.text, callback_data=cb))
                elif btn.url:
                    new_row.append(InlineKeyboardButton(btn.text, url=btn.url))
                else:
                    new_row.append(btn)
            new_keyboard.append(new_row)
        return InlineKeyboardMarkup(new_keyboard)

    def new_send(chat_id, text, reply_markup=None, *args, **kwargs):
        reply_markup = rewrite_markup(reply_markup)
        return original_send(chat_id, text, reply_markup=reply_markup, *args, **kwargs)

    async def new_edit(chat_id, msg_id, text, reply_markup=None, *args, **kwargs):
        reply_markup = rewrite_markup(reply_markup)
        return await original_edit(chat_id, msg_id, text, reply_markup=reply_markup, *args, **kwargs)

    bot.ui.send_rich_message = new_send
    bot.ui.edit_rich_message = new_edit


# ============================================================
# PATCH DO FALLBACK CLÁSSICO
# ============================================================
def _patch_ui_fallback(ui):
    import re as _re

    _RICH_RE = _re.compile(
        r'</?(hr|h[1-6]|table|thead|tbody|tr|td|th|details|summary|'
        r'blockquote|pre|div|ul|ol|li|p|br)\b',
        _re.IGNORECASE,
    )

    def _rich_to_classic_local(text):
        if not text:
            return ""
        out = text
        out = out.replace("<br/>", "\n").replace("<br />", "\n").replace("<br>", "\n")
        out = out.replace("<blockquote expandable>", "<blockquote>")
        out = _re.sub(r'<h[1-6]>(.*?)</h[1-6]>', r'<b>\1</b>\n', out, flags=_re.S)
        out = _re.sub(r'<p>(.*?)</p>', r'\1\n', out, flags=_re.S)
        out = _re.sub(r'<ul>(.*?)</ul>',
                      lambda m: "\n".join(
                          f"· {i.strip()}"
                          for i in _re.findall(r'<li>(.*?)</li>', m.group(1), flags=_re.S)
                          if i.strip()),
                      out, flags=_re.S)
        out = _re.sub(r'<ol>(.*?)</ol>',
                      lambda m: "\n".join(
                          f"{n}. {i.strip()}"
                          for n, i in enumerate(
                              _re.findall(r'<li>(.*?)</li>', m.group(1), flags=_re.S), 1)),
                      out, flags=_re.S)
        out = _re.sub(r'<table[^>]*>(.*?)</table>',
                      lambda m: _table_to_text(m.group(1)), out, flags=_re.S)
        out = _re.sub(r'<details[^>]*>(.*?)</details>',
                      lambda m: _re.sub(r'<summary[^>]*>(.*?)</summary>',
                                        r'\1\n', m.group(1), flags=_re.S),
                      out, flags=_re.S)
        out = _re.sub(r'<summary[^>]*>(.*?)</summary>', r'<b>\1</b>\n', out, flags=_re.S)
        out = out.replace('<hr/>', '━━━━━━━━━━━━━━━━━━━')
        out = out.replace('<hr />', '━━━━━━━━━━━━━━━━━━━')
        return out

    def _table_to_text(inner):
        rows = _re.findall(r'<tr>(.*?)</tr>', inner, flags=_re.S)
        lines = []
        for r in rows:
            cells = _re.findall(r'<t[dh][^>]*>(.*?)</t[dh]>', r, flags=_re.S)
            lines.append("  ".join(c.strip() for c in cells))
        return "\n".join(lines)

    original_edit_message = ui.edit_message

    async def new_edit_message(chat_id, msg_id, text, reply_markup=None, parse_mode='HTML'):
        if not msg_id or ui.app is None:
            return False
        if parse_mode == 'HTML' and text and _RICH_RE.search(text):
            text = _rich_to_classic_local(text)
        try:
            return await asyncio.wait_for(
                original_edit_message(chat_id, msg_id, text,
                                      reply_markup=reply_markup, parse_mode=parse_mode),
                timeout=15.0,
            )
        except asyncio.TimeoutError:
            log.warning(f"[edit_message] timeout 15s chat={chat_id} msg={msg_id}")
            return False

    ui.edit_message = new_edit_message


# ============================================================
# PATCH DO save_bom (race: PermissionError / FileNotFoundError)
# ============================================================
def _patch_target_pool_save(proxies_module):
    import time as _time

    _locks = {}
    _lock_guard = threading.Lock()

    def _get_lock(path):
        with _lock_guard:
            if path not in _locks:
                _locks[path] = threading.Lock()
            return _locks[path]

    def new_save(self):
        lock = _get_lock(self.bom_path)
        with lock:
            with self._bom_lock:
                snapshot = sorted(self.bom)
            tmp = self.bom_path + ".tmp"
            for attempt in range(3):
                try:
                    with open(tmp, "w", encoding="utf-8") as f:
                        f.write("\n".join(snapshot))
                    os.replace(tmp, self.bom_path)
                    return
                except PermissionError:
                    if attempt == 2:
                        log.debug(f"save_bom {self.name}: PermissionError (final)")
                        return
                    _time.sleep(0.05 * (attempt + 1))
                except FileNotFoundError:
                    if attempt == 2:
                        log.debug(f"save_bom {self.name}: FileNotFoundError (final)")
                        return
                    _time.sleep(0.05 * (attempt + 1))
                except Exception as e:
                    log.debug(f"save_bom {self.name}: {type(e).__name__}")
                    return

    proxies_module.TargetPool.save = new_save


# ============================================================
# PATCH DO KEEPER — cooldown de 30s no log "pool ocupado"
# ============================================================
def _patch_tv_keeper(tv_module):
    import time as _time

    TVLogin = tv_module.TVLogin

    def new_keeper_loop(self):
        last_busy_log = [0.0]
        first_cycle = True
        while not self._keeper_stop.is_set():
            triggered_by = "interval"
            cap = 90.0 if first_cycle else float(self._KEEPER_INTERVAL)
            first_cycle = False
            waited = 0.0
            while waited < cap:
                if self._keeper_stop.is_set():
                    return
                _time.sleep(self._KEEPER_TICK)
                waited += self._KEEPER_TICK
                with self._good_tv_proxies_lock:
                    low = len(self._good_tv_proxies) < self._KEEPER_LOW_WATER
                if low and (_time.time() - self._keeper_last_run) >= self._KEEPER_MIN_GAP:
                    triggered_by = "low_water"
                    break
            if self._keeper_stop.is_set():
                return
            try:
                pool = self._pool_ref
                if pool is not None and pool.user_active() and not pool.tv_proxy_active():
                    now = _time.time()
                    if now - last_busy_log[0] >= 30.0:
                        last_busy_log[0] = now
                        log.debug("[TV/keeper] pool ocupado por outra operação — adiando")
                    continue
                ran, added = self._refresh_pool_background()
                if ran:
                    with self._good_tv_proxies_lock:
                        qlen = len(self._good_tv_proxies)
                    log.warning(
                        f"[TV/keeper] rodada #{self._keeper_runs} "
                        f"({triggered_by}) — +{added} POST-capable · fila={qlen}")
            except Exception as e:
                log.warning(f"[TV/keeper] erro: {type(e).__name__}: {e}")
                _time.sleep(5.0)

    TVLogin._keeper_loop = new_keeper_loop


# ============================================================
# ROTEADOR
# ============================================================
class HybridRouter:
    def __init__(self):
        self.active = defaultdict(lambda: "cr")

    def get(self, uid):
        return self.active.get(uid, "cr")

    def set(self, uid, name):
        assert name in ("nf", "cr", "hbo"), f"invalid bot name: {name}"
        self.active[uid] = name

    def bot_for(self, context, uid):
        return context.bot_data[self.get(uid)]


router = HybridRouter()


# ============================================================
# START CHECK DIRETO (genérico para os 3 bots)
# ============================================================
async def _force_start_check(update, context, bot, prefix):
    q = update.callback_query
    uid = q.from_user.id
    s = bot.sess(uid)

    try:
        await bot.batcher.flush_now(uid)
    except Exception as e:
        log.error(f"flush_now: {e}")

    if not s.cookies:
        await bot._edit_status(
            q.message.chat_id, q.message.message_id,
            "<b>Sem cookies</b>\n<hr/>\nNada para verificar.", None)
        return

    if s.busy or getattr(s, "recheck_busy", False):
        await bot._edit_status(
            q.message.chat_id, q.message.message_id,
            "<b>Ocupado</b>\n<hr/>\nOutra operação em andamento.", None)
        return

    s.op_id = (s.op_id or 0) + 1
    s._cancel_epoch += 1
    s.stop = False
    s.busy = True
    if hasattr(s, "grab_panel"):
        s.grab_panel = False
    from collections import OrderedDict
    s.final_hits = OrderedDict()
    s.result_text = None
    s.live_hits = OrderedDict()
    s.status_msg_id = q.message.message_id
    s.status_chat_id = q.message.chat_id
    my_op_id = s.op_id

    s.task = context.application.create_task(
        bot._process_cookies(q.message.chat_id, s.cookies, uid, context,
                             s.mode, s.resume_from, s.file_hash,
                             status_msg_id=q.message.message_id,
                             my_op_id=my_op_id,
                             use_proxy=s.proxy_enabled))
    log.info(f"Verificação {prefix} iniciada para o user {uid}")


# ============================================================
# MAPA DE AÇÕES → MÉTODOS
# ============================================================
_ACTION_TO_METHOD = {
    "reset_check": "cb_reset_check",
    "nftoken": "cb_mode",
    "stop_check": "cb_stop",
    "refresh_proxy": "cb_refresh_proxy",
    "update_proxy": "cb_refresh_proxy",
    "check_proxy": "cb_check_proxy",
    "get_hits": "cb_get_hits",
    "grab_cookies": "cb_grab_cookies",
    "grab_tokens": "cb_grab_tokens",
    "result_txt": "cb_result_txt",
    "result_zip": "cb_result_zip",
    "scan_tokens": "cb_scan_tokens",
    "scan_tokens_back": "cb_scan_tokens_back",
    "token_select": "cb_token_select",
    "go_to_tv": "cb_go_to_tv",
    "back_main": "cb_back_main",
}

_ME_ACTION_TO_METHOD = {
    "me_pg": "cb_me_paginate",
    "me_cpg": "cb_me_country_paginate",
    "me_grp": "cb_me_group",
    "me_ck": "cb_me_cookie",
    "me_inc": "cb_me_inc",
    "me_dec": "cb_me_dec",
    "me_noop": "cb_me_noop",
    "me_confirm": "cb_me_confirm",
    "me_tokens": "cb_me_tokens",
    "me_recheck": "cb_me_recheck",
    "me_recheck_cancel": "cb_me_recheck_cancel",
    "me_dedup": "cb_me_dedup",
    "me_bulk_cookies": "cb_me_bulk_cookies",
    "me_bulk_tokens": "cb_me_bulk_tokens",
    "me_filter": "cb_me_filter",
    "me_refresh": "cb_me_refresh",
    "me_close": "cb_me_close",
    "me_back_ctx": "cb_me_back_ctx",
}


async def cb_dynamic_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()

    data = q.data or ""
    if data.startswith("nf_"):
        bot, prefix = context.bot_data["nf"], "nf_"
        router.set(q.from_user.id, "nf")
    elif data.startswith("cr_"):
        bot, prefix = context.bot_data["cr"], "cr_"
        router.set(q.from_user.id, "cr")
    elif data.startswith("hbo_"):
        bot, prefix = context.bot_data["hbo"], "hbo_"
        router.set(q.from_user.id, "hbo")
    else:
        return

    suffix = data[len(prefix):]
    action = suffix.split(":")[0]

    # 1) Verificar (botão <active>_check ou cb_start_check)
    if action in ("check", "start_check"):
        await _force_start_check(update, context, bot, prefix)
        return

    # 2) <active>_nftoken → mode_nftoken (abre o painel de extração)
    if action == "nftoken":
        suffix = "mode_nftoken"
        method_name = "cb_mode"
    elif action.startswith("mode_"):
        method_name = "cb_mode"
    elif action.startswith("tk_"):
        method_name = f"cb_{action}"
    elif action.startswith("me_bk_"):
        method_name = f"cb_{action}"
    elif action in _ME_ACTION_TO_METHOD:
        method_name = _ME_ACTION_TO_METHOD[action]
    elif action in _ACTION_TO_METHOD:
        method_name = _ACTION_TO_METHOD[action]
    elif action.startswith("help_") or action == "open_help":
        method_name = "help_cb"
    else:
        method_name = None

    method = getattr(bot, method_name, None) if method_name else None
    if method:
        # q.data é imutável no PTB — usa object.__setattr__ para forçar
        original_data = q.data
        try:
            object.__setattr__(q, 'data', suffix)
            await method(update, context)
        except Exception as e:
            log.error(f"Erro roteando {data} -> {method_name}: {e}")
        finally:
            try:
                object.__setattr__(q, 'data', original_data)
            except Exception:
                pass
    else:
        log.warning(f"Botão {data} clicado, mas {method_name} não existe em {prefix}")


# ============================================================
# COMANDOS HÍBRIDOS
# ============================================================
def _render_start_panel(nf, cr, hbo, user):
    uid = user.id
    try:
        uname_nf, tested_nf, _ = nf.user_start_info(user)
    except Exception:
        uname_nf, tested_nf = "?", 0
    try:
        uname_cr, tested_cr, _ = cr.user_start_info(user)
    except Exception:
        uname_cr, tested_cr = "?", 0
    try:
        uname_hbo, tested_hbo, _ = hbo.user_start_info(user)
    except Exception:
        uname_hbo, tested_hbo = "?", 0

    active = router.get(uid)
    active_lbl = {"nf": "Netflix", "cr": "Crunchyroll", "hbo": "HBO Max"}[active]

    text = (
        "<b>MultiVIP</b>\n"
        "<hr/>\n"
        f"<b>Netflix:</b> {uname_nf} · Testadas: {tested_nf}\n"
        f"<b>Crunchyroll:</b> {uname_cr} · Testadas: {tested_cr}\n"
        f"<b>HBO Max:</b> {uname_hbo} · Testadas: {tested_hbo}\n\n"
        f"<b>Bot ativo:</b> {active_lbl}\n\n"
        "Escolha um serviço:"
    )

    def sw(name, label):
        mark = "✅ " if active == name else ""
        return InlineKeyboardButton(mark + label, callback_data=f"switch:{name}")

    kb = [[sw("nf", "Netflix"), sw("cr", "Crunchyroll"), sw("hbo", "HBO Max")]]

    check_row = [InlineKeyboardButton(f"Verificar {active_lbl}", callback_data=f"{active}_check")]
    if active in ("nf", "cr"):
        check_row.append(InlineKeyboardButton(f"{active_lbl} Token", callback_data=f"{active}_nftoken"))
    kb.append(check_row)

    kb.append([
        InlineKeyboardButton(f"Cofre {active_lbl} (/me)", callback_data=f"{active}_me"),
        InlineKeyboardButton(f"Ajuda {active_lbl}", callback_data=f"{active}_help"),
    ])
    return text, InlineKeyboardMarkup(kb)


async def cmd_start(update, context):
    nf = context.bot_data["nf"]
    cr = context.bot_data["cr"]
    hbo = context.bot_data["hbo"]
    user = update.effective_user
    text, kb = _render_start_panel(nf, cr, hbo, user)

    active = router.get(user.id)
    bot = {"nf": nf, "cr": cr, "hbo": hbo}[active]
    try:
        await bot.ui.send_rich_message(update.effective_chat.id, text, reply_markup=kb)
    except Exception:
        await context.bot.send_message(update.effective_chat.id, text, reply_markup=kb)


async def cb_switch(update, context):
    q = update.callback_query
    await q.answer()
    which = q.data.split(":", 1)[1]
    router.set(q.from_user.id, which)
    nf = context.bot_data["nf"]
    cr = context.bot_data["cr"]
    hbo = context.bot_data["hbo"]
    text, kb = _render_start_panel(nf, cr, hbo, q.from_user)
    try:
        await q.edit_message_text(text, parse_mode="HTML", reply_markup=kb)
    except Exception:
        active = router.get(q.from_user.id)
        bot = {"nf": nf, "cr": cr, "hbo": hbo}[active]
        try:
            await bot.ui.send_rich_message(q.message.chat_id, text, reply_markup=kb)
        except Exception:
            pass


async def on_document(update, context):
    if not update.message or not update.message.document:
        return
    if update.effective_chat.type != "private":
        return
    bot = router.bot_for(context, update.effective_user.id)
    file_upload = getattr(bot, "file_upload", None)
    if file_upload:
        try:
            await file_upload(update, context)
        except Exception as e:
            log.error(f"on_document: {e}")


async def cmd_router(update, context):
    msg = update.effective_message
    if not msg or not msg.text:
        return
    cmd = msg.text[1:].split()[0].split("@")[0].lower()
    bot = router.bot_for(context, update.effective_user.id)
    active = router.get(update.effective_user.id)

    method_map = {
        "chk": "cmd_chk", "me": "cmd_me", "nft": "cmd_nft",
        "help": "cmd_help", "tv": "cmd_tv", "upload": "cmd_upload",
        "stats": "cmd_stats", "ad": "cmd_ad",
    }
    method_name = method_map.get(cmd)
    if not method_name:
        return
    method = getattr(bot, method_name, None)
    if method:
        try:
            await method(update, context)
        except Exception as e:
            await msg.reply_text(f"Erro: {e}")
    else:
        await msg.reply_text(
            f"<code>/{cmd}</code> não existe no bot {active.upper()}.",
            parse_mode="HTML")


async def auth_gate(update, context):
    user = update.effective_user
    if not user:
        raise ApplicationHandlerStop()
    bot = router.bot_for(context, user.id)
    try:
        authorized = bot.is_authorized(user.id)
    except Exception:
        authorized = False
    if not authorized:
        try:
            await bot.auth_middleware(update, context)
        except ApplicationHandlerStop:
            raise
        except Exception:
            pass
        if update.callback_query:
            try:
                await update.callback_query.answer("Sem acesso.", show_alert=True)
            except Exception:
                pass
        raise ApplicationHandlerStop()


# ============================================================
# MAIN
# ============================================================
def main():
    log.info("Instanciando bots...")
    nf = NetflixBot()
    cr = CrunchyBot()
    hbo = HBOBot()

    _patch_ui(nf, "nf_")
    _patch_ui(cr, "cr_")
    _patch_ui(hbo, "hbo_")

    _patch_ui_fallback(nf.ui)
    _patch_ui_fallback(cr.ui)
    _patch_ui_fallback(hbo.ui)

    try:
        _patch_target_pool_save(_nf_mods["core.engine.proxies"])
    except Exception as e:
        log.error(f"patch TargetPool.save: {e}")

    try:
        _patch_tv_keeper(_nf_mods["core.engine.tv"])
    except Exception as e:
        log.error(f"patch TVLogin._keeper_loop: {e}")

    app = ApplicationBuilder().token(CommonConfig.TOKEN).build()

    nf.ui.attach(app)
    cr.ui.attach(app)
    hbo.ui.attach(app)

    app.bot_data["nf"] = nf
    app.bot_data["cr"] = cr
    app.bot_data["hbo"] = hbo
    app.bot_data["router"] = router

    async def _global_post_init(application):
        loop = asyncio.get_running_loop()
        for _name in ("nf", "cr", "hbo"):
            _bot = application.bot_data.get(_name)
            if _bot is None:
                continue
            _bot._loop_ref = loop
            try:
                _orig = getattr(_bot, "_post_init", None)
                if _orig:
                    await _orig(application)
            except Exception as e:
                log.error(f"[Multi] post_init {_name}: {type(e).__name__}: {e}")
        log.warning(f"[Multi] loop capturado · id={id(loop)}")

    app.post_init = _global_post_init

    app.add_handler(TypeHandler(Update, auth_gate), group=-1)
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CallbackQueryHandler(cb_switch, pattern="^switch:(nf|cr|hbo)$"))
    app.add_handler(CallbackQueryHandler(cb_dynamic_router, pattern="^(nf_|cr_|hbo_)"))

    for cmd in ("chk", "me", "nft", "help", "tv", "upload", "stats", "ad"):
        app.add_handler(CommandHandler(cmd, cmd_router))

    app.add_handler(MessageHandler(filters.Document.ALL & ~filters.COMMAND, on_document))

    try:
        nf.proxies.start_reabastecedor()
        nf.tv.start_keeper(nf.proxies)
    except Exception as e:
        log.error(f"warmup NF: {e}")

    print("=" * 50)
    print("  MultiVIP — Netflix + Crunchyroll + HBO Max")
    print("=" * 50)
    app.run_polling(allowed_updates=None)


if __name__ == "__main__":
    main()