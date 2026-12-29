# language: Python 3 — mixin: pipeline principal de verificação
# v2: replenish_if_low a cada ~30s durante scan (só com proxy ON).
# v3: increment_tested por batch no DB (contador "Testadas" do /start).
import os
import json
import time
import asyncio
import tempfile

from collections import OrderedDict

from config.settings import Config, log
from bot.helpers import BusyError
from core.engine import Formatter, Tracer
from bot.ui import Keyboards


class PipelineMixin:

    async def _process_cookies(self, chat_id, cookies, uid, context, mode,
                               resume=0, file_hash="", status_msg_id=None,
                               my_op_id=None, use_proxy=True):
        s = self.sess(uid)
        my_epoch = s._cancel_epoch
        if my_op_id is None:
            my_op_id = s.op_id
        checked, fails, free, busy_skips = resume, 0, 0, 0
        premium_hits, standard_hits, basic = 0, 0, 0
        total = len(cookies)
        Tracer.reset()
        log.info(f"trace: primeiras {Config.DEBUG_FIRST_N} validações "
                 f"(total={total}, mode={mode})")

        target = "api" if mode == "nftoken" else "yc"
        stop_flag = lambda: s.stop or s._cancel_epoch != my_epoch
        was_stopped = False
        final_hits_ready = False
        tmp_path = None
        tick = 0
        last_replenish = 0.0
        last_tested_saved = resume

        initial_text = Formatter.live_panel(mode, 0, total, 0, 0, 0, 0, 0, tick=0)
        progress_id = status_msg_id
        if progress_id:
            ok = await self._edit_rich(chat_id, progress_id, initial_text,
                                       Keyboards.live(mode))
            if not ok:
                progress_id = None
        if not progress_id:
            m = await self.ui.send_rich_message(chat_id, initial_text,
                                                 reply_markup=Keyboards.live(mode))
            if not m:
                async with self.locks[uid]:
                    if s.op_id == my_op_id:
                        s.busy = False
                return
            progress_id = m.message_id

        if use_proxy and self.proxies.vivos(target) < Config.MIN_PROXIES_TO_START:
            wait_text = (f"<b>Preparando pool</b>\n"
                         f"<hr/>\n"
                         f"Alvo: <b>{target}</b>\n"
                         f"Vivos: <b>{self.proxies.vivos(target)}</b> / "
                         f"<b>{Config.MIN_PROXIES_TO_START}</b>\n\n"
                         f"<i>Construindo…</i>")
            await self._edit_status(chat_id, progress_id, wait_text, None)
            await asyncio.to_thread(
                self.proxies.ensure_ready, target,
                Config.MIN_PROXIES_TO_START, Config.WARMUP_TIMEOUT,
                stop_flag)
            tick += 1
            await self._edit_rich(chat_id, progress_id,
                                  Formatter.live_panel(mode, 0, total, 0, 0, 0, 0, 0,
                                                       tick=tick),
                                  Keyboards.live(mode))

        s.live_hits = OrderedDict()
        tf = tempfile.NamedTemporaryFile(prefix="nf_", delete=False)
        tmp_path = tf.name
        s.hits_tmp = tmp_path
        tf.close()

        def _process_result(r, source):
            nonlocal checked, premium_hits, standard_hits, basic, free, fails, busy_skips
            checked += 1
            if isinstance(r, Exception) or r is None:
                fails += 1
                return
            if mode == 'nftoken':
                td, err = r if isinstance(r, tuple) else (None, str(r))
                if td:
                    acc = td.get('account') or {}
                    tier = acc.get('tier') or 'premium'
                    if tier == 'premium':
                        premium_hits += 1
                        key = f"P_{premium_hits}"
                    elif tier == 'standard':
                        standard_hits += 1
                        key = f"S_{standard_hits}"
                    else:
                        basic += 1
                        key = f"B_{basic}"
                    s.live_hits[key] = {'token_info': td, 'source': source}
                    if len(s.live_hits) > Config.MAX_LIVE_HITS:
                        s.live_hits.popitem(last=False)
                    try:
                        self.db.save_user_cookie(uid, acc)
                    except Exception:
                        pass
                    ftmp.write(json.dumps({
                        'token': td['token'], 'expires': td['expires'],
                        'duration': td.get('duration'),
                        'duration_str': td.get('duration_str'),
                        'tier': tier,
                        'account': {
                            'name': acc.get('name'), 'country': acc.get('country'),
                            'plan': acc.get('plan'), 'email': acc.get('email'),
                            'tier': tier}}, default=str) + "\n")
                    ftmp.flush()
                else:
                    fails += 1
            else:
                if isinstance(r, dict) and r.get("ok"):
                    tier = r.get("tier") or ('premium' if r.get('premium') else 'free')
                    if tier == 'premium':
                        premium_hits += 1
                        s.live_hits[f"P_{premium_hits}"] = r
                    elif tier == 'standard':
                        standard_hits += 1
                        s.live_hits[f"S_{standard_hits}"] = r
                    elif tier == 'basic':
                        basic += 1
                        s.live_hits[f"B_{basic}"] = r
                    else:
                        free += 1
                        return
                    if len(s.live_hits) > Config.MAX_LIVE_HITS:
                        s.live_hits.popitem(last=False)
                    ftmp.write(json.dumps(r, default=str) + "\n")
                    ftmp.flush()
                    try:
                        self.db.save_user_cookie(uid, r)
                    except Exception:
                        pass
                else:
                    fails += 1

        self.proxies.enter_user()
        try:
            with open(tmp_path, "w", encoding='utf-8') as ftmp:
                for bs in range(resume, total, Config.BATCH_SIZE):
                    if stop_flag():
                        was_stopped = True
                        break

                    if use_proxy:
                        now_r = time.time()
                        if (now_r - last_replenish) > 30.0:
                            last_replenish = now_r
                            try:
                                await asyncio.to_thread(
                                    self.proxies.replenish_if_low, target,
                                    Config.MIN_PROXIES_TO_START)
                            except Exception:
                                pass

                    batch = cookies[bs:bs + Config.BATCH_SIZE]
                    task_map = {}
                    for i, (source, ck) in enumerate(batch):
                        ck2 = ck
                        if (bs + i) < Config.DEBUG_FIRST_N:
                            slot = Tracer.next_slot()
                            ck2 = dict(ck)
                            ck2['__dbg_slot'] = slot
                        if mode == 'nftoken':
                            fn = self.netflix.generate_nftoken_premium_reliable
                        else:
                            fn = self.netflix.check_cookie_reliable
                        t = asyncio.create_task(asyncio.wait_for(
                            self.pool.run(
                                uid, fn, ck2,
                                should_stop=stop_flag,
                                use_proxy=use_proxy),
                            timeout=Config.COOKIE_RELIABLE_SECONDS * 3 + 30))
                        task_map[t] = source

                    pending = set(task_map.keys())
                    while pending:
                        if stop_flag():
                            was_stopped = True
                            for t in pending:
                                t.cancel()
                            break
                        done, pending = await asyncio.wait(
                            pending, timeout=1.2,
                            return_when=asyncio.FIRST_COMPLETED)
                        for t in done:
                            source = task_map[t]
                            if t.cancelled():
                                continue
                            try:
                                r = t.result()
                            except BusyError:
                                busy_skips += 1
                                checked += 1
                                continue
                            except Exception:
                                r = None
                            _process_result(r, source)

                        if s.grab_panel:
                            was_stopped = True
                            break

                        tick += 1
                        _mk = (Keyboards.live_stopping(mode)
                               if s.stop else Keyboards.live(mode))
                        await self._edit_rich(
                            chat_id, progress_id,
                            Formatter.live_panel(mode, checked, total,
                                                 premium_hits, standard_hits, basic,
                                                 free, fails, tick=tick),
                            _mk)
                        if tick % 3 == 0:
                            await self._reassert_markup(
                                context.bot, chat_id, progress_id, _mk)

                    # persiste contador "Testadas" do uid (só se houve
                    # processamento novo desde o último batch e não foi stop)
                    if not stop_flag() and not s.grab_panel:
                        delta = checked - last_tested_saved
                        if delta > 0:
                            try:
                                self.db.increment_tested(uid, delta)
                                last_tested_saved = checked
                            except Exception:
                                pass

                    if was_stopped or s.grab_panel:
                        break

                    tick += 1
                    _mk = (Keyboards.live_stopping(mode)
                           if s.stop else Keyboards.live(mode))
                    await self._edit_rich(
                        chat_id, progress_id,
                        Formatter.live_panel(mode, checked, total,
                                             premium_hits, standard_hits, basic,
                                             free, fails, tick=tick),
                        _mk)
                    if tick % 3 == 0:
                        await self._reassert_markup(
                            context.bot, chat_id, progress_id, _mk)

                    if file_hash and not stop_flag():
                        try:
                            self.db.save_session(uid, file_hash, mode, cookies, checked)
                        except Exception:
                            pass
        except asyncio.CancelledError:
            was_stopped = True
        except Exception as e:
            log.warning(f"_process_cookies: {type(e).__name__}: {e}")
            was_stopped = True
        finally:
            try:
                self.proxies.exit_user()
            except Exception:
                pass
            # última descarga do contador — cobre stop/cancel logo após um batch
            try:
                tail = checked - last_tested_saved
                if tail > 0:
                    self.db.increment_tested(uid, tail)
            except Exception:
                pass
            async with self.locks[uid]:
                if s.op_id == my_op_id:
                    s.busy = False
                    s.task = None
                    s.executor = None
            if tmp_path and os.path.exists(tmp_path) and not (
                    premium_hits or standard_hits or basic):
                try:
                    os.unlink(tmp_path)
                except Exception:
                    tmp_path = None
            if premium_hits or standard_hits or basic:
                final_hits_ready = True

        if s.grab_panel:
            s.grab_panel = False
            return

        if was_stopped and not (premium_hits or standard_hits or basic):
            s.final_hits = OrderedDict(s.live_hits)
            txt = (f"<b>Cancelado</b>\n"
                   f"<hr/>\n"
                   f"Verificados: <b>{checked}</b>\n"
                   f"Hits: <b>0</b>\n"
                   f"Falhas: <b>{fails}</b>"
                   + (f"\nBusy: <b>{busy_skips}</b>" if busy_skips else ""))
            s.result_text = txt
            await self._edit_status(chat_id, progress_id, txt,
                                    Keyboards.result(mode))
            return

        if was_stopped and (premium_hits or standard_hits or basic):
            s.final_hits = OrderedDict(s.live_hits)
            txt = (f"<b>Cancelado</b>\n"
                   f"<hr/>\n"
                   f"Verificados: <b>{checked}</b>\n"
                   f"Hits: <b>{premium_hits + standard_hits + basic}</b>\n"
                   f"Falhas: <b>{fails}</b>"
                   + (f"\nBusy: <b>{busy_skips}</b>" if busy_skips else ""))
            s.result_text = txt
            await self._edit_status(chat_id, progress_id, txt, Keyboards.result(mode))
            return

        if final_hits_ready:
            s.final_hits = OrderedDict(s.live_hits)
            if file_hash:
                try:
                    self.db.clear_session(uid, file_hash, mode)
                except Exception:
                    pass
            if mode == 'nftoken':
                summary = (f"Premium+: <b>{premium_hits}</b>\n"
                           f"Standard: <b>{standard_hits}</b>\n"
                           f"Basic: <b>{basic}</b>\n"
                           f"Falhas: <b>{fails}</b>")
            else:
                summary = (f"Premium+: <b>{premium_hits}</b>\n"
                           f"Standard: <b>{standard_hits}</b>\n"
                           f"Basic: <b>{basic}</b>\n"
                           f"Free: <b>{free}</b>\n"
                           f"Falhas: <b>{fails}</b>")
            if busy_skips:
                summary += f"\nBusy: <b>{busy_skips}</b>"
            txt = (f"<b>Concluído</b>\n"
                   f"<hr/>\n"
                   f"Verificados: <b>{checked}</b>\n\n"
                   f"{summary}")
            s.result_text = txt
            await self._edit_status(chat_id, progress_id, txt, Keyboards.result(mode))
        else:
            tail = f"\nFalhas: <b>{fails}</b>"
            if busy_skips:
                tail += f"\nBusy: <b>{busy_skips}</b>"
            await self._edit_status(chat_id, progress_id,
                                    f"<b>Concluído</b>\n"
                                    f"<hr/>\n"
                                    f"Verificados: <b>{checked}</b>{tail}",
                                    None)