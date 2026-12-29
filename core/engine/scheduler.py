# language: Python 3 — FairLane + FairScheduler: lanes general/tv, RR por uid
import asyncio
import concurrent.futures
from collections import OrderedDict


class FairLane:
    def __init__(self, parallel):
        self._parallel = max(1, int(parallel))
        self._running = 0
        self._queues = OrderedDict()
        self._rotation = []
        self._rr = 0
        self._lock = asyncio.Lock()
        self._wake = asyncio.Event()

    async def submit(self, uid, coro_fn):
        fut = asyncio.get_running_loop().create_future()
        async with self._lock:
            if uid not in self._queues:
                self._queues[uid] = []
                self._rotation.append(uid)
            self._queues[uid].append((fut, coro_fn))
            self._wake.set()
        try:
            return await fut
        except asyncio.CancelledError:
            fut.cancel()
            raise

    def _next_locked(self):
        n = len(self._rotation)
        if n == 0:
            return None
        for _ in range(n):
            uid = self._rotation[self._rr % n]
            self._rr += 1
            q = self._queues.get(uid)
            if q:
                return uid
        return None

    async def pump(self):
        while True:
            await self._wake.wait()
            self._wake.clear()
            async with self._lock:
                while self._running < self._parallel:
                    uid = self._next_locked()
                    if uid is None:
                        break
                    q = self._queues.get(uid)
                    if not q:
                        continue
                    fut, coro_fn = q.pop(0)
                    if not q:
                        self._queues.pop(uid, None)
                        try:
                            self._rotation.remove(uid)
                        except ValueError:
                            pass
                    self._running += 1
                    asyncio.create_task(self._run_one(fut, coro_fn))

    async def _run_one(self, fut, coro_fn):
        try:
            if fut.cancelled():
                return
            result = await coro_fn()
            if not fut.done():
                fut.set_result(result)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            if not fut.done():
                fut.set_exception(e)
        finally:
            async with self._lock:
                self._running -= 1
                self._wake.set()


class FairScheduler:
    def __init__(self, general_parallel=6, tv_parallel=2):
        self._general = FairLane(general_parallel)
        self._tv = FairLane(tv_parallel)
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=max(1, general_parallel + tv_parallel),
            thread_name_prefix="fair")
        self._started = False

    def _ensure_started(self):
        if self._started:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.create_task(self._general.pump())
        loop.create_task(self._tv.pump())
        self._started = True

    async def run(self, uid, fn, *args, lane="general", **kwargs):
        self._ensure_started()
        q = self._tv if lane == "tv" else self._general
        loop = asyncio.get_running_loop()

        async def _work():
            return await loop.run_in_executor(
                self._executor, lambda: fn(*args, **kwargs))

        return await q.submit(uid, _work)

    def summary(self) -> str:
        try:
            g = self._general
            t = self._tv
            g_q = sum(len(q) for q in g._queues.values())
            t_q = sum(len(q) for q in t._queues.values())
            total_exec = getattr(self._executor, "_max_workers", "?")
            return (f"general: run={g._running}/{g._parallel} "
                    f"uids={len(g._queues)} q={g_q} "
                    f"| tv: run={t._running}/{t._parallel} "
                    f"uids={len(t._queues)} q={t_q} "
                    f"| exec={total_exec}")
        except Exception as e:
            return f"summary-error: {type(e).__name__}"

    def stop(self):
        try:
            self._executor.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass