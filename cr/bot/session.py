# language: Python 3 — estado por usuário
from collections import OrderedDict

from bot.helpers import DEFAULT_TOKEN_MODE, DEFAULT_TOKEN_TYPE


class UserSession:
    def __init__(self, uid):
        self.uid = uid
        self.mode = 'check'
        self.cookies = []
        self.stop = False
        self.busy = False
        self.command = 'start'
        self.file_hash = ''
        self.resume_from = 0
        self.live_hits = OrderedDict()
        self.final_hits = OrderedDict()
        self.result_text = None
        self.hits_tmp = None
        self.executor = None
        self.task = None
        self.grab_cookie_id = None
        self.grab_count = 1
        self.tok_count = 1
        self.tok_type = DEFAULT_TOKEN_TYPE
        self.token_mode = DEFAULT_TOKEN_MODE
        self.grab_panel = False
        self.me_filter = None
        self.me_page = 0
        self.me_country = None
        self.me_country_page = 0
        self.me_bulk_mode = None
        self.bulk_count = 1
        self.bulk_type = DEFAULT_TOKEN_TYPE
        self.recheck_busy = False
        self.recheck_cancel = False
        self.status_msg_id = None
        self.status_chat_id = None
        self.op_id = 0
        self._cancel_epoch = 0