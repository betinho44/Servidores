# language: Python 3 — config unificado para multi-bot
import os, logging, json

log = logging.getLogger("Srhell")
_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_DATA_DIR = os.environ.get("SRHELL_DATA") or os.path.join(_BASE_DIR, "data")
os.makedirs(_DATA_DIR, exist_ok=True)

class CommonConfig:
    TOKEN = "9296776117:AAEoxBDHzgAISypG6i0LKX3ZRnPS09VaHIM"
    OWNER_ID = 8763650225
    ADMIN_IDS = [8763650225]
    WATERMARK = "Feito por Sr. Hell"
    
    DATA_DIR = _DATA_DIR
    ADMINS_FILE = os.path.join(_DATA_DIR, "admins.json")
    USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    
    # --- Configurações de Pool/Workers ---
    MAX_WORKERS = 20
    BATCH_SIZE = 10
    FAIR_TV_PARALLEL = 2
    COOKIE_RELIABLE_SECONDS = 25
    MIN_PROXIES_TO_START = 10
    WARMUP_TIMEOUT = 90
    CA_BUNDLE = None
    TRACE_ENABLED = True
    DEBUG_FIRST_N = 15

    # --- Configurações específicas da Ativação de TV ---
    TV_SECOND_DELAY = 1
    TV_DEADLINE = 18
    TV_MAX_CODE_ATTEMPTS = 15
    TV_REQUEST_TIMEOUT = 12
    TV_URL = "https://www.hbomax.com/tv"
    BOM_FILE_TV = os.path.join(_DATA_DIR, "proxy_tv.txt")

    # --- Configurações de Proxy/Validação ---
    PROXY_CONNECT_TIMEOUT = 5
    PROXY_READ_TIMEOUT = 10
    RACE_TIMEOUT = 12
    RACE_SIZE = 12
    VALIDATE_WORKERS = 50

class HBOConfig(CommonConfig):
    DB_PATH = os.path.join(_DATA_DIR, "hbo_vault.db")
    PROXY_FILE = os.path.join(_DATA_DIR, "hbo_proxy.txt")
    POOL_TV_WORKERS = 2

class NetflixConfig(CommonConfig):
    DB_PATH = os.path.join(_DATA_DIR, "netflix_vault.db")
    PROXY_FILE = os.path.join(_DATA_DIR, "netflix_proxy.txt")

class Config(HBOConfig):
    pass

def save_admins(s):
    try:
        with open(CommonConfig.ADMINS_FILE, "w") as f:
            json.dump(sorted(int(x) for x in s), f)
        return True
    except Exception as e:
        log.error(f"save_admins: {e}")
        return False

def load_admins():
    if os.path.exists(CommonConfig.ADMINS_FILE):
        try:
            with open(CommonConfig.ADMINS_FILE, "r") as f:
                return {int(x) for x in json.load(f)}
        except Exception:
            pass
    seed = {int(x) for x in CommonConfig.ADMIN_IDS}
    save_admins(seed)
    return seed

class Country:
    @staticmethod
    def flag(c):
        if not c or len(c) != 2 or not c.isalpha(): return "🏴"
        c = c.upper()
        return chr(0x1F1E6 + ord(c[0]) - 65) + chr(0x1F1E6 + ord(c[1]) - 65)
    @staticmethod
    def name(c):
        return c.upper() if c else "Desconhecido"
    @staticmethod
    def display(c):
        return f"{Country.flag(c)} {Country.name(c)}" if c else "🏴 Desconhecido"