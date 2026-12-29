# language: Python 3 — pipeline de upload (zip seguro + batcher assíncrono)
import os
import time
import asyncio
import zipfile
import tempfile
import shutil

from core.engine import Utils


class SafeZip:
    MAX_TOTAL_BYTES  = 200 * 1024 * 1024
    MAX_SINGLE_BYTES = 20 * 1024 * 1024
    MAX_FILES        = 6000
    ALLOWED_EXTS     = ('.txt', '.json', '.lce', '.cookie')

    @staticmethod
    def _decode(data):
        if not data:
            return None
        for enc in ('utf-8-sig', 'utf-8', 'latin-1', 'cp1252'):
            try:
                return data.decode(enc)
            except (UnicodeDecodeError, LookupError):
                continue
        try:
            return data.decode('utf-8', errors='ignore')
        except Exception:
            return None

    @classmethod
    def _open_zip(cls, zip_path):
        try:
            return zipfile.ZipFile(zip_path, 'r')
        except UnicodeDecodeError:
            pass
        except Exception:
            pass
        for enc in ('utf-8', 'cp437', 'latin-1'):
            try:
                return zipfile.ZipFile(zip_path, 'r', metadata_encoding=enc)
            except (TypeError, UnicodeDecodeError):
                continue
            except Exception:
                break
        return None

    @classmethod
    def extract_txt(cls, zip_path, dest_dir):
        info = {"error": None, "accepted": 0, "rejected": 0, "reasons": []}
        results = []
        try:
            z = cls._open_zip(zip_path)
        except (zipfile.BadZipFile, RuntimeError, OSError) as e:
            info["error"] = f"zip inválido: {e}"
            return [], info
        except Exception as e:
            info["error"] = f"zip erro: {type(e).__name__}: {e}"
            return [], info

        if z is None:
            info["error"] = "zip inválido: não foi possível abrir (unicode)"
            return [], info

        try:
            try:
                infos = z.infolist()
            except UnicodeDecodeError as e:
                info["error"] = f"zip com nome unicode inválido: {e}"
                return [], info
            except Exception as e:
                info["error"] = f"zip list error: {type(e).__name__}: {e}"
                return [], info

            if len(infos) > cls.MAX_FILES:
                info["error"] = f"zip com {len(infos)} (max {cls.MAX_FILES})"
                return [], info

            total = 0
            for entry in infos:
                try:
                    if entry.is_dir():
                        continue
                    name = entry.filename or ""
                    try:
                        name = str(name)
                    except Exception:
                        name = ""
                    if name.startswith(('__MACOSX', '.')) or '/.' in name:
                        continue
                    low = name.lower()
                    if not low.endswith(cls.ALLOWED_EXTS):
                        info["rejected"] += 1
                        continue
                    parts = [p for p in name.replace("\\", "/").split("/") if p]
                    if ".." in parts:
                        info["rejected"] += 1
                        info["reasons"].append((name, "path_traversal"))
                        continue
                    if entry.file_size > cls.MAX_SINGLE_BYTES:
                        info["rejected"] += 1
                        info["reasons"].append((name, "grande"))
                        continue
                    total += entry.file_size
                    if total > cls.MAX_TOTAL_BYTES:
                        info["rejected"] += 1
                        info["reasons"].append((name, "lote_estourou"))
                        break
                    try:
                        data = z.read(entry)
                    except Exception as e:
                        info["rejected"] += 1
                        info["reasons"].append((name, f"read:{type(e).__name__}"))
                        continue
                    if not data:
                        info["rejected"] += 1
                        continue
                    text = cls._decode(data)
                    if text is None:
                        info["rejected"] += 1
                        info["reasons"].append((name, "decode"))
                        continue
                    results.append((name, text))
                    info["accepted"] += 1
                except Exception as e:
                    info["rejected"] += 1
                    try:
                        info["reasons"].append(
                            (getattr(entry, 'filename', '?'),
                             f"exception:{type(e).__name__}"))
                    except Exception:
                        pass
                    continue
        except (zipfile.BadZipFile, RuntimeError, OSError) as e:
            info["error"] = f"zip inválido: {e}"
            return [], info
        except Exception as e:
            info["error"] = f"zip erro inesperado: {type(e).__name__}: {e}"
            return [], info
        finally:
            try:
                z.close()
            except Exception:
                pass
        return results, info


class UploadBatch:
    __slots__ = ('uid','chat_id','txts','zips','received','timer','tmp_dir',
                 'started_at','status_msg_id','mode','total_bytes','last_add')

    def __init__(self, uid, chat_id, tmp_dir, mode):
        self.uid = uid
        self.chat_id = chat_id
        self.txts = []
        self.zips = []
        self.received = []
        self.timer = None
        self.tmp_dir = tmp_dir
        self.started_at = time.time()
        self.status_msg_id = None
        self.mode = mode
        self.total_bytes = 0
        self.last_add = time.time()


class UploadBatcher:
    WINDOW = 4.0
    MAX_LOTE_BYTES = 300 * 1024 * 1024
    MAX_LOTE_SEGUNDOS = 120

    def __init__(self, on_close, on_ack=None, get_mode=None):
        self.on_close = on_close
        self.on_ack = on_ack
        self.get_mode = get_mode or (lambda uid: 'check')
        self.batches = {}
        self.lock = asyncio.Lock()

    async def add_txt(self, uid, chat_id, name, content):
        await self._add(uid, chat_id, name, 'txt', size=len(content or ""), content=content)

    async def add_zip(self, uid, chat_id, name, data):
        await self._add(uid, chat_id, name, 'zip', size=len(data or b""), raw=data)

    async def _add(self, uid, chat_id, name, kind, size=0, content=None, raw=None):
        overflow = False
        fire_ack = False
        b = None
        async with self.lock:
            if uid not in self.batches:
                tmp = tempfile.mkdtemp(prefix=f"up_{uid}_")
                mode = self.get_mode(uid)
                self.batches[uid] = UploadBatch(uid, chat_id, tmp, mode)
            b = self.batches[uid]
            b.last_add = time.time()
            if b.total_bytes + size > self.MAX_LOTE_BYTES:
                overflow = True
            elif time.time() - b.started_at > self.MAX_LOTE_SEGUNDOS:
                overflow = True
            else:
                b.total_bytes += size
                if kind == 'txt':
                    b.txts.append((name, content))
                elif kind == 'zip':
                    safe = Utils.safe_filename(name)
                    uniq = f"{len(b.zips):04d}_{safe}"
                    zp = os.path.join(b.tmp_dir, uniq)
                    with open(zp, 'wb') as f:
                        f.write(raw)
                    b.zips.append(zp)
                b.received.append((name, kind))
                if b.timer:
                    b.timer.cancel()
                loop = asyncio.get_event_loop()
                b.timer = loop.call_later(self.WINDOW, self._schedule_fire, uid)
                fire_ack = self.on_ack is not None
        if overflow and b is not None:
            try:
                await self.on_ack(b, overflow=True)
            except Exception:
                pass
            return
        if fire_ack and b is not None:
            try:
                await self.on_ack(b)
            except Exception:
                pass

    def _schedule_fire(self, uid):
        try:
            asyncio.get_event_loop().create_task(self._fire(uid))
        except Exception:
            pass

    async def _fire(self, uid):
        async with self.lock:
            b = self.batches.pop(uid, None)
        if not b:
            return
        try:
            await self.on_close(b)
        finally:
            shutil.rmtree(b.tmp_dir, ignore_errors=True)

    async def flush_now(self, uid):
        async with self.lock:
            b = self.batches.pop(uid, None)
        if b and b.timer:
            b.timer.cancel()
        if b:
            try:
                await self.on_close(b)
            finally:
                shutil.rmtree(b.tmp_dir, ignore_errors=True)