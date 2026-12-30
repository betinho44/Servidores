# language: Python 3 — config do bot Crunchyroll VIP
import os, json, logging
from datetime import datetime, timezone

log = logging.getLogger("CrunchyRoll")

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_DATA_DIR = os.environ.get("CR_DATA") or os.path.join(_BASE_DIR, "data")
os.makedirs(_DATA_DIR, exist_ok=True)


class Config:
    TOKEN = os.environ.get("CR_BOT_TOKEN", "9296776117:AAH_Fu3K8Ogf52mNhhGt4AE-pPZnjD4tMCo")
    OWNER_ID = os.environ.get("CR_OWNER_ID", "8763650225")
    ADMIN_IDS = [int(x) for x in os.environ.get("CR_ADMIN_IDS", "8763650225").split(",") if x.strip()] or [int(OWNER_ID)]
    WATERMARK = "Feito por Sr. Hell"

    DATA_DIR = _DATA_DIR
    ADMINS_FILE = os.path.join(DATA_DIR, "admins.json")
    DB_PATH = os.path.join(DATA_DIR, "vault.db")

    # pool de sessão
    MAX_WORKERS = 20
    BATCH_SIZE = 5
    MAX_LIVE_HITS = 30
    ME_PER_PAGE = 6
    MAX_CONCURRENT_UPDATES = 32
    FAIR_GENERAL_PARALLEL = 6
    FAIR_TV_PARALLEL = 2

    # rate limits
    RATE_TELEGRAM_PER_SEC = 25
    RATE_TELEGRAM_CAPACITY = 25
    RATE_DEFAULT_PER_SEC = 10
    RATE_DEFAULT_CAPACITY = 10

    # timeout de checagem
    CHECK_RELIABLE_SECONDS = 25
    CHECK_DIRECT_SECONDS = 10
    COOKIE_RELIABLE_SECONDS = 25

    # cofre
    VAULT_HOURS = 48
    VAULT_REVALIDATE_BATCH = 8

    # TV
    TV_MAX_CODE_ATTEMPTS = 10
    TV_REQUEST_TIMEOUT = 20
    TV_DEADLINE = 25
    TV_SECOND_DELAY = 1

    # debug
    TRACE_ENABLED = True
    DEBUG_FIRST_N = 15
    LOG_DEBUG = True

    # endpoints (fallback default, sobrescritos em crunchyroll.py)
    CR_AUTH_URL = "https://www.crunchyroll.com/auth/v1/token"
    CR_ME_URL = "https://www.crunchyroll.com/accounts/v1/me"
    CR_SUBS_V4 = "https://www.crunchyroll.com/subs/v4/accounts/{account_id}/subscriptions"
    CR_SUBS_V1 = "https://beta-api.crunchyroll.com/subs/v1/subscriptions/{external_id}/products"
    CR_BENEFITS = "https://beta-api.crunchyroll.com/subs/v1/subscriptions/{external_id}/benefits"
    CR_DEVICE = "https://www.crunchyroll.com/auth/v1/device"

    CR_BASIC_AUTH = "Basic bm9haWhkZXZtXzZpeWcwYThsMHE6"

    DEVICE_ID = "c894736e-5659-4129-b4ad-9fdbd8211a01"
    DEVICE_TYPE_WEB = "Chrome on Windows"
    DEVICE_TYPE_ANDROID = "Chrome on Android"

    USER_AGENT_WEB = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36")
    USER_AGENT_MOBILE = ("Mozilla/5.0 (Linux; Android 10; K) "
                         "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Mobile Safari/537.36")

    # planos reconhecidos
    PLAN_TIERS = {
        "1": "FAN",
        "4": "MEGA FAN",
        "6": "ULTIMATE FAN",
    }
    PLAN_LABELS = {
        "fan": "Fan",
        "mega": "Mega Fan",
        "ultimate": "Ultimate Fan",
        "free": "Free",
        "premium": "Premium",
    }

    REQUIRED_COOKIES = ("etp_rt",)
    OPTIONAL_COOKIES = ("etp_jwt", "ajs_anonymous_id", "ajs_user_id", "device_id")
    ALL_COOKIE_NAMES = set(REQUIRED_COOKIES + OPTIONAL_COOKIES)


# ---------------- ADMINS ----------------
def save_admins(s):
    tmp = Config.ADMINS_FILE + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(sorted(int(x) for x in s), f)
        os.replace(tmp, Config.ADMINS_FILE)
        return True
    except Exception as e:
        log.error(f"save_admins: {e}")
        try:
            os.unlink(tmp)
        except Exception:
            pass
        return False


def load_admins():
    if os.path.exists(Config.ADMINS_FILE):
        try:
            with open(Config.ADMINS_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, list):
                return {int(x) for x in d}
            log.warning("admins.json formato inválido — preservando arquivo")
            return {int(x) for x in Config.ADMIN_IDS}
        except Exception as e:
            log.error(f"load_admins: {e} — preservando arquivo")
            return {int(x) for x in Config.ADMIN_IDS}
    seed = {int(x) for x in Config.ADMIN_IDS}
    save_admins(seed)
    return seed


# ---------------- COUNTRY ----------------
class Country:
    NAMES = {
        'BR': 'Brasil', 'US': 'Estados Unidos', 'GB': 'Reino Unido', 'MX': 'México',
        'AR': 'Argentina', 'CL': 'Chile', 'CO': 'Colômbia', 'PE': 'Peru', 'PT': 'Portugal',
        'ES': 'Espanha', 'FR': 'França', 'DE': 'Alemanha', 'IT': 'Itália', 'JP': 'Japão',
        'KR': 'Coreia do Sul', 'IN': 'Índia', 'AU': 'Austrália', 'CA': 'Canadá',
        'NL': 'Holanda', 'BE': 'Bélgica', 'CH': 'Suíça', 'SE': 'Suécia', 'NO': 'Noruega',
        'DK': 'Dinamarca', 'FI': 'Finlândia', 'PL': 'Polônia', 'RU': 'Rússia',
        'TR': 'Turquia', 'ZA': 'África do Sul', 'EG': 'Egito', 'SA': 'Arábia Saudita',
        'AE': 'Emirados Árabes', 'ID': 'Indonésia', 'PH': 'Filipinas', 'TH': 'Tailândia',
        'VN': 'Vietnã', 'MY': 'Malásia', 'SG': 'Singapura', 'HK': 'Hong Kong',
        'TW': 'Taiwan', 'NZ': 'Nova Zelândia', 'IE': 'Irlanda', 'GR': 'Grécia',
    }

    @staticmethod
    def flag(c):
        if not c or len(c) != 2 or not c.isalpha():
            return "🏴"
        c = c.upper()
        return chr(0x1F1E6 + ord(c[0]) - 65) + chr(0x1F1E6 + ord(c[1]) - 65)

    @staticmethod
    def name(c):
        return Country.NAMES.get(c.upper(), c.upper()) if c else "Desconhecido"

    @staticmethod
    def display(c):
        return f"{Country.flag(c)} {Country.name(c)}" if c else "🏴 Desconhecido"


# ---------------- HELP ----------------
HELP_ITEMS = [
    ("/start", "Menu principal do bot.",
     "Inicia o bot e abre o painel com todos os modos disponíveis.\n\n"
     "<blockquote><b>› Quando usar</b>\n"
     "Primeira vez que abre o bot, ou quando quiser voltar ao menu.</blockquote>\n\n"
     "<blockquote><b>› Exemplo</b>\n"
     "<code>/start</code></blockquote>"),

    ("/chk", "Menu com botão de atualizar proxies.",
     "Igual ao <code>/start</code>, mas inclui o botão extra <b>Atualizar</b> "
     "para limpar caches e revalidar sessão.\n\n"
     "<blockquote><b>› Quando usar</b>\n"
     "Quando a checagem estiver retornando erros de transporte.</blockquote>\n\n"
     "<blockquote><b>› Exemplo</b>\n"
     "<code>/chk</code></blockquote>"),

    ("/me", "Cofre de cookies Crunchyroll (48h).",
     "Mostra os cookies salvos no banco, agrupados por país e plano.\n\n"
     "Permite filtrar por <b>Todos</b>, <b>Fan</b>, <b>Mega Fan</b> e <b>Ultimate Fan</b>, "
     "paginar entre países, extrair Cookies ou dados do plano, "
     "<b>Deduplicar</b> e <b>Re-checkar</b>.\n\n"
     "<blockquote><b>› Exemplo</b>\n"
     "<code>/me</code></blockquote>"),

    ("/tv", "Ativar TV Crunchyroll com cookies do cofre.",
     "Use o código de 8 dígitos (ou formato UUID curto) mostrado na TV.\n\n"
     "Por padrão tenta cookies <b>Ultimate</b> → <b>Mega</b> → <b>Fan</b>. "
     "Use <code>-f</code> para priorizar Fan.\n\n"
     "<blockquote><b>› Exemplos</b>\n"
     "<code>/tv AB12CD34</code>\n"
     "<code>/tv -f AB12CD34</code></blockquote>"),

    ("/nft", "Gera link de ativação TV a partir dos cookies.",
     "Pega cookies válidos do cofre e gera o link de ativação TV "
     "(<code>crunchyroll.com/activate</code>) pronto para copiar.\n\n"
     "<blockquote><b>› Exemplo</b>\n"
     "<code>/nft</code> — gera para todos os válidos\n"
     "<code>/nft 3</code> — limita aos 3 primeiros</blockquote>"),

    ("/upload", "Enviar cookies em massa (admin).",
     "Responda a um <code>.zip</code> com <code>/upload</code>. "
     "Cada <code>.txt</code>/<code>.json</code>/<code>.lce</code> dentro do zip é "
     "analisado, verificado, e os cookies vivos são salvos no seu cofre.\n\n"
     "<blockquote><b>› Exemplo</b>\n"
     "Responda um <code>.zip</code> com <code>/upload</code></blockquote>"),

    ("/stats", "Estatísticas do bot (admin).",
     "Mostra tentativas de TV, sucessos, falhas, códigos rejeitados, "
     "tamanho do cofre global e o total por plano.\n\n"
     "<blockquote><b>› Exemplo</b>\n"
     "<code>/stats</code></blockquote>"),

    ("/ad", "Gerenciar admins e acessos temporários (só dono).",
     "<b>Admins permanentes</b>\n"
     "<code>/ad +123456789</code>  — adiciona\n"
     "<code>/ad -r 123456789</code>  — remove\n"
     "<code>/ad</code>  — lista permanentes + temporários ativos\n\n"
     "<b>Acesso temporário</b>\n"
     "<code>/ad -t 123456789 2h</code>  — concede acesso por 2 horas\n"
     "<code>/ad -rv 123456789</code>  — revoga o acesso imediatamente\n\n"
     "<blockquote><b>› Formatos de tempo</b>\n"
     "<code>30s</code> · <code>15m</code> · <code>2h</code> · "
     "<code>1d</code> · <code>1h30m</code></blockquote>\n\n"
     "<blockquote><b>› Exemplos</b>\n"
     "<code>/ad -t 123456789 30m</code>\n"
     "<code>/ad -rv 123456789</code></blockquote>"),

    ("/help", "Ajuda paginada (essa tela).",
     "Abre esta ajuda. Use os botões <b>«</b> / <b>»</b> para navegar entre as "
     "páginas e clique em qualquer item para ver o detalhe.\n\n"
     "<blockquote><b>› Exemplo</b>\n"
     "<code>/help</code></blockquote>"),

    # ==================== Menu principal ====================
    ("Verificar Conta", "Modo Verificação de Conta.",
     "Envie um <code>.txt</code> / <code>.json</code> / <code>.lce</code> / <code>.zip</code> "
     "de cookies para checar quais estão vivos. Cookies válidos são salvos automaticamente "
     "no seu cofre.\n\n"
     "<b>Passo a passo</b>\n"
     "<b>1.</b> Clique em <b>Verificar Conta</b>\n"
     "<b>2.</b> Envie o arquivo de cookies\n"
     "<b>3.</b> Pressione <b>Iniciar</b>\n"
     "<b>4.</b> Acompanhe o painel ao vivo\n"
     "<b>5.</b> Ao terminar use os botões finais"),

    ("Obter Dados", "Modo Obter Dados do Plano.",
     "Extrai informações detalhadas dos cookies enviados: email, plano, país, "
     "status da assinatura, dias restantes até renovação.\n\n"
     "<b>Passo a passo</b>\n"
     "<b>1.</b> Clique em <b>Obter Dados</b>\n"
     "<b>2.</b> Envie o arquivo\n"
     "<b>3.</b> Pressione <b>Iniciar</b>"),

    ("Limpar Cookies", "Modo Limpeza de Cookies.",
     "Pega um arquivo bagunçado, extrai apenas cookies Crunchyroll válidos "
     "(<code>etp_rt</code> presente), remove duplicatas e devolve um "
     "<code>.zip</code> limpo — um <code>.txt</code> por cookie, no formato Netscape."),

    ("Login TV", "Modo Login TV.",
     "Abre o modo para ativar uma TV. Depois, envie o código "
     "com <code>/tv SEU_CODIGO</code>.\n\n"
     "Usa os cookies do seu <code>/me</code>.\n"
     "Use <code>/tv -f</code> para priorizar plano Fan.\n\n"
     "<blockquote><b>› Exemplo</b>\n"
     "Clique em <b>Login TV</b> → depois <code>/tv AB12CD34</code></blockquote>"),

    ("Atualizar", "Botão extra do menu <code>/chk</code>.",
     "Limpa caches locais e força revalidação da sessão atual."),

    # ==================== Painel ao vivo ====================
    ("Parar", "Interrompe a verificação em andamento.",
     "Aparece no painel enquanto um scan está rodando. Cancela o processamento "
     "imediatamente.\n\n"
     "Os hits já encontrados <b>permanecem</b> no cofre e podem ser baixados "
     "com os botões finais."),

    ("Pegue hits", "Baixa os hits da verificação em andamento.",
     "Aparece no painel durante a execução. Gera um arquivo <code>.txt</code> "
     "com todos os hits já encontrados até o momento, sem esperar o final."),

    ("Pegue Cookies", "Envio dos hits para o cofre.",
     "Aparece no painel durante a execução em modo <b>Verificação</b>. "
     "Move todos os hits encontrados até agora para o seu cofre."),

    # ==================== Painel de resultado ====================
    ("Arquivos (txt/zip)", "Baixa os resultados finais.",
     "<b>Arquivo .txt</b> — um único arquivo com todos os hits\n"
     "<b>Arquivo .zip</b> — um arquivo por hit, mais organizado"),

    ("Seus Cookies", "Escolhe o tipo de export.",
     "Aparece no painel de resultado em modo <b>Verificação</b>.\n\n"
     "Permite escolher:\n"
     "<b>Netscape</b> — formato padrão de cookies\n"
     "<b>JSON</b> — formato JSON estruturado\n"
     "<b>TV Link</b> — link <code>crunchyroll.com/activate</code>"),

    # ==================== Cofre (/me) ====================
    ("Filtros", "Filtros do painel <code>/me</code>.",
     "No topo do painel você filtra o cofre por tier:\n"
     "<b>Todos</b> · <b>Fan</b> · <b>Mega Fan</b> · <b>Ultimate Fan</b>\n\n"
     "O número entre parênteses é a quantidade em cada tier."),

    ("Navegação «/»", "Paginação do cofre entre países.",
     "Nos painéis do <code>/me</code>, use <b>«</b> e <b>»</b> para navegar "
     "entre páginas de países.\n\n"
     "O botão do meio mostra a página atual no formato <code>x/y</code>."),

    ("Deduplicar", "Remove cookies repetidos do cofre.",
     "Olha todos os cookies do seu cofre e remove os que têm o mesmo "
     "<code>etp_rt</code>, mantendo sempre o mais recente."),

    ("Re-checkar", "Revalida todos os cookies do cofre.",
     "Checa cada cookie, remove mortos e Free, reclassifica tier "
     "(<b>Fan</b>/<b>Mega Fan</b>/<b>Ultimate Fan</b>) e atualiza plano, país e e-mail."),

    ("Cookies em massa", "Envio de cookies em massa.",
     "Envia N cookies (do país selecionado ou do cofre inteiro) como mensagens "
     "prontas para copiar.\n\n"
     "Os cookies enviados <b>permanecem</b> no cofre."),

    ("Dados em massa", "Extração de dados em massa.",
     "Extrai N conjuntos de dados (email/plano/país/expiração) dos cookies "
     "do cofre (do país selecionado ou todos)."),

    # ==================== Painéis de seleção ====================
    ("Qtd (— / +)", "Ajusta a quantidade nos painéis.",
     "Os botões <b>—</b> e <b>+</b> aparecem em vários painéis para ajustar "
     "quantos cookies ou dados enviar."),

    ("Modo Netscape/JSON", "Formato das mensagens de export.",
     "Ao exportar você escolhe o formato da mensagem:\n\n"
     "<b>Netscape</b> — formato padrão de cookies\n"
     "<b>JSON</b> — formato estruturado\n"
     "<b>TV Link</b> — link pronto para ativar TV"),

    ("Tipo de export", "Netscape, JSON ou TV Link.",
     "Ao exportar um cookie você escolhe o formato de saída:\n\n"
     "<b>Netscape</b> — <code>dominio\\tTRUE\\t/\\tFALSE\\texp\\tnome\\tvalor</code>\n"
     "<b>JSON</b> — dicionário <code>{\"etp_rt\": \"...\"}</code>\n"
     "<b>TV Link</b> — link <code>https://www.crunchyroll.com/activate</code>"),

    ("Confirmar e Enviar", "Confirma a ação do painel.",
     "Aparece em todos os painéis de ajuste. Ao clicar, a ação é executada "
     "com a quantidade e o tipo escolhidos."),
]

HELP_PER_PAGE = 6
