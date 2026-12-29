# language: Python 3 — SendMixin
import asyncio as _a
from config.settings import log


class SendMixin:
    async def _send(self, chat_id, text, reply_markup=None):
        return await self.ui.send_rich_message(chat_id, text,
                                               reply_markup=reply_markup)

    async def _edit_status(self, chat_id, msg_id, text, reply_markup=None):
        return await self.ui.edit_rich_message(chat_id, msg_id, text, reply_markup)

    async def _edit_rich(self, chat_id, msg_id, text, reply_markup=None):
        return await self.ui.edit_rich_message(chat_id, msg_id, text, reply_markup)

    async def _send_status(self, chat_id, text, reply_markup=None):
        m = await self.ui.send_rich_message(chat_id, text,
                                            reply_markup=reply_markup)
        return m.message_id if m else None

    async def safe_edit(self, query, text, markup=None, parse_mode='HTML'):
        chat_id = query.message.chat_id if query.message else None
        msg_id = query.message.message_id if query.message else None
        if chat_id and msg_id:
            await self._edit_rich(chat_id, msg_id, text, markup)
        else:
            try:
                await query.edit_message_text(text=text, parse_mode=parse_mode,
                                              reply_markup=markup)
            except Exception:
                pass

    async def safe_answer(self, q, text=None, **kw):
        return await self.ui.answer_callback(q, text, **kw)

    async def _animate(self, ctx, chat_id, msg_id, stop_event, base_text):
        await self.ui.animate(ctx.bot, chat_id, msg_id, stop_event, base_text)

    async def _error_handler(self, update, context):
        await self.ui.error_handler(update, context)

    async def _reassert_markup(self, bot, chat_id, msg_id, markup):
        if not msg_id or markup is None:
            return
        try:
            await bot.edit_message_reply_markup(
                chat_id=chat_id, message_id=msg_id, reply_markup=markup)
        except Exception:
            pass