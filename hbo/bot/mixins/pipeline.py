# language: Python 3 — PipelineMixin
import os
import json
import asyncio
import tempfile
from collections import OrderedDict

from config.settings import Config, log
from bot.helpers import BusyError
from core.engine import Formatter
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
        premium_hits = 0
        total = len(cookies)

        stop_flag = lambda: s.stop or s._cancel_epoch != my_epoch
        was_stopped = False
        final_hits_ready = False
        tmp_path = None
        tick = 0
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

        s.live_hits = OrderedDict()
        tf = tempfile.NamedTemporaryFile(prefix="hbo_", delete=False)
        tmp_path = tf.name
        s.hits_tmp = tmp_path
        tf.close()

        def _process_result(r, source):
            nonlocal checked, premium_hits, free, fails, busy_skips
            checked += 1
            if isinstance(r, Exception) or r is None:
                fails += 1
                return
            if isinstance(r, dict) and r.get("ok"):
                tier = r.get("tier") or ('premium' if r.get('premium') else 'free')
                if tier == 'premium':
                    premium_hits += 1
                    s.live_hits[f"P_{premium_hits}"] = r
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

        try:
            with open(tmp_path, "w", encoding='utf-8') as ftmp:
                for bs in range(resume, total, Config.BATCH_SIZE):
                    if stop_flag():
                        was_stopped = True
                        break
                    batch = cookies[bs:bs + Config.BATCH_SIZE]
                    task_map = {}
                    for i, (source, ck) in enumerate(batch):
                        t = asyncio.create_task(asyncio.wait_for(
                            self.pool.run(
                                uid, self.netflix.check_cookie, ck,
                                should_stop=stop_flag),
                            timeout=Config.REQUEST_TIMEOUT * 3))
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

                        tick += 1
                        _mk = (Keyboards.live_stopping(mode)
                               if s.stop else Keyboards.live(mode))
                        await self._edit_rich(
                            chat_id, progress_id,
                            Formatter.live_panel(mode, checked, total,
                                                 premium_hits, 0, 0,
                                                 free, fails, tick=tick),
                            _mk)
                        if tick % 3 == 0:
                            await self._reassert_markup(
                                context.bot, chat_id, progress_id, _mk)

                    if not stop_flag():
                        delta = checked - last_tested_saved
                        if delta > 0:
                            try:
                                self.db.increment_tested(uid, delta)
                                last_tested_saved = checked
                            except Exception:
                                pass
                    if was_stopped:
                        break
                    tick += 1
                    _mk = (Keyboards.live_stopping(mode)
                           if s.stop else Keyboards.live(mode))
                    await self._edit_rich(
                        chat_id, progress_id,
                        Formatter.live_panel(mode, checked, total,
                                             premium_hits, 0, 0,
                                             free, fails, tick=tick),
                        _mk)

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
                tail = checked - last_tested_saved
                if tail > 0:
                    self.db.increment_tested(uid, tail)
            except Exception:
                pass
            async with self.locks[uid]:
                if s.op_id == my_op_id:
                    s.busy = False
                    s.task = None
            if tmp_path and os.path.exists(tmp_path) and not premium_hits:
                try:
                    os.unlink(tmp_path)
                except Exception:
                    tmp_path = None
            if premium_hits:
                final_hits_ready = True

        if was_stopped and not premium_hits:
            s.final_hits = OrderedDict(s.live_hits)
            txt = (f"<b>Cancelado</b>\n<hr/>\n"
                   f"Verificados: <b>{checked}</b>\n"
                   f"Hits: <b>0</b>\n"
                   f"Falhas: <b>{fails}</b>")
            s.result_text = txt
            await self._edit_status(chat_id, progress_id, txt, Keyboards.result(mode))
            return

        if was_stopped and premium_hits:
            s.final_hits = OrderedDict(s.live_hits)
            txt = (f"<b>Cancelado</b>\n<hr/>\n"
                   f"Verificados: <b>{checked}</b>\n"
                   f"Hits: <b>{premium_hits}</b>\n"
                   f"Falhas: <b>{fails}</b>")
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
            txt = (f"<b>Concluído</b>\n<hr/>\n"
                   f"Verificados: <b>{checked}</b>\n\n"
                   f"Premium+: <b>{premium_hits}</b>\n"
                   f"Free: <b>{free}</b>\n"
                   f"Falhas: <b>{fails}</b>")
            s.result_text = txt
            await self._edit_status(chat_id, progress_id, txt, Keyboards.result(mode))
        else:
            await self._edit_status(chat_id, progress_id,
                                    f"<b>Concluído</b>\n<hr/>\n"
                                    f"Verificados: <b>{checked}</b>\n"
                                    f"Falhas: <b>{fails}</b>", None)