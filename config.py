"""Configuração local de implantação do bot.

Preencha as credenciais diretamente neste arquivo na instalação local. Não
inclua este arquivo com os valores reais em repositórios ou pacotes.
"""

# Telegram — preencha localmente; este arquivo fica fora do ZIP distribuído.
BOT_TOKEN = "9194492709:AAEvK8YjuPKuyEk2joY87K4sd2PeK2d_0UE"
OWNER_ID = 8763650225
GROUP_IDS = []

# Persistência e política geral.
DB_PATH = "activator_bot.db"
MAX_COOKIES_PER_ATTEMPT = 10
ACTIVATION_TIMEOUT = 25
# Quotas gratuitas e início do dia comercial. O corte é calculado no fuso
# configurado, independentemente do relógio/fuso da VPS.
DAILY_FREE_ACTIVATIONS = 10
DAILY_BASIC_ACTIVATIONS = 2
DAILY_PREMIUM_ACTIVATIONS = 1
DAILY_COMMON_ACTIVATIONS = 3
DAILY_RESET_HOUR = 1
DAILY_RESET_TIMEZONE = "America/Sao_Paulo"
# Frases reconhecidas como relato de erro durante o follow-up.
ACTIVATION_ERROR_EXPRESSIONS = (
    "erro", "ativação com erro", "ativacao com erro", "pendência", "pendente",
    "problema", "não consigo entrar", "não consigo acessar", "não consigo logar",
    "não consigo usar", "não dá para usar", "não da para usar",
    "qual é a senha", "qual a senha", "senha?", "problema no pagamento",
    "pagamento não funcionou", "deu erro", "não ativou", "nao ativou",
)
# Leitura de código em imagem: só ocorre após filtro da legenda. O limite
# evita que fotos/documentos enormes consumam memória da VPS.
IMAGE_CODE_EXTRACTION_ENABLED = True
# Quando ativado, permite um probe OCR leve em imagens sem legenda para
# reconhecer telas que exibem "Prime Video", "Netflix" ou "HBO Max".
IMAGE_CODE_UNCAPTIONED_ENABLED = True
# Variantes leves para telas de TV escuras com código amarelo/branco.
IMAGE_CODE_OCR_COLOR_VARIANTS_ENABLED = True
IMAGE_CODE_OCR_UPSCALE = 1.5
# 0 = não rejeitar imagens de usuários por tamanho. A imagem é reduzida em
# memória somente depois de recebida, para não perder códigos em fotos grandes.
IMAGE_CODE_MAX_BYTES = 0
IMAGE_CODE_MAX_DIMENSION = 1280
# Ativação Netflix: algumas TVs/versões precisam de um GET + POST GraphQL e,
# quando o contexto expira, um replay GET + POST. O orçamento é separado do
# timeout global e nunca confirma sucesso sem resposta positiva da Netflix.
NETFLIX_ACTIVATION_TIMEOUT = 45
NETFLIX_ACTIVATION_REPLAY_ENABLED = True
NETFLIX_ACTIVATION_MAX_REPLAYS = 1

# Referer/deep-link. Se vazio, o app deriva a assinatura do BOT_TOKEN sem
# gravar outro segredo no código. O formato público é user_id:hash16.
REFERRAL_SECRET = ""
REFERRAL_REWARD_PER_SERVICE = True

# TMDB — opcional. Pode ser preenchido aqui ou por variável de ambiente.
# TMDB_API_KEY usa a chave v3 na query string; TMDB_READ_ACCESS_TOKEN (ou
# TMDB_BEARER_TOKEN) usa o Read Access Token no header Authorization: Bearer.
# O ambiente é usado como fallback quando os campos abaixo estiverem vazios.
TMDB_API_KEY = "86ab91679dd1f97d7d80203d63ca391e"
TMDB_READ_ACCESS_TOKEN = "eyJhbGciOiJIUzI1NiJ9.eyJhdWQiOiI4NmFiOTE2NzlkZDFmOTdkN2Q4MDIwM2Q2M2NhMzkxZSIsIm5iZiI6MTY4MTM2NzQxOC4zOTMsInN1YiI6IjY0MzdhMTdhNGE1MmY4MDExMzhjNjZkZiIsInNjb3BlcyI6WyJhcGlfcmVhZCJdLCJ2ZXJzaW9uIjoxfQ.AntlvW2D4vOy62UUuA71XLN06FVMtg6I88wLV0HDETY"
TMDB_BEARER_TOKEN = "eyJhbGciOiJIUzI1NiJ9.eyJhdWQiOiI4NmFiOTE2NzlkZDFmOTdkN2Q4MDIwM2Q2M2NhMzkxZSIsIm5iZiI6MTY4MTM2NzQxOC4zOTMsInN1YiI6IjY0MzdhMTdhNGE1MmY4MDExMzhjNjZkZiIsInNjb3BlcyI6WyJhcGlfcmVhZCJdLCJ2ZXJzaW9uIjoxfQ.AntlvW2D4vOy62UUuA71XLN06FVMtg6I88wLV0HDETY"
TMDB_REGION = "BR"
TMDB_LANGUAGE = "pt-BR"
TMDB_TIMEOUT = 10
TMDB_PROVIDER_CACHE_SECONDS = 21600
TMDB_CACHE_CAPACITY = 10
TMDB_CROP_TOP = 0.210
TMDB_CROP_HEIGHT = 0.48
TMDB_CROP_EXTRA_BOTTOM_PIXELS = 6
# Container fixo da logo, ancorado na parte inferior esquerda do recorte.
TMDB_LOGO_WIDTH = 578
TMDB_LOGO_HEIGHT = 222
TMDB_LOGO_MARGIN = 24
# JPEG progressivo é aceito diretamente pelo Telegram como foto; WebP/WebM
# não é usado aqui porque pode mudar o tratamento para documento/sticker.
TMDB_JPEG_QUALITY = 88

# Pausa global somente do Scan Netflix. Após esse número de verificações,
# aguarda o tempo configurado antes de liberar a próxima janela Netflix.
NETFLIX_SCAN_COOLDOWN_AFTER = 200
NETFLIX_SCAN_COOLDOWN_SECONDS = 120
# Flag única do pool proxy dos checkers Netflix e Crunchyroll.
NETFLIX_SCAN_PROXY_ENABLED = False
# Crunchyroll usa proxy desde a primeira verificação/ativação, em pool
# separado do Netflix.
CR_PROXY_ENABLED = True
# Modos independentes de proteção do Scan Netflix.
NETFLIX_SCAN_COUNTDOWN_ENABLED = False
NETFLIX_SCAN_SAFE_SLEEP_ENABLED = True
NETFLIX_SCAN_SAFE_SLEEP_EVERY = 10
NETFLIX_SCAN_SAFE_SLEEP_SECONDS = 0.2
# O atraso é usado somente entre tentativas após falhas, como na referência.
NETFLIX_SCAN_RETRY_ENABLED = False
NETFLIX_SCAN_RETRY_ATTEMPTS = 2
NETFLIX_SCAN_RETRY_TRANSPORT_SECONDS = 0.2
NETFLIX_SCAN_RETRY_TRANSIENT_SECONDS = 0.15
# Fluxo do script original: uma sessão por cookie e espaçamento entre
# verificações, sem countdown, sem lote artificial e sem proxy.
NETFLIX_SCAN_INTER_REQUEST_DELAY_ENABLED = True
NETFLIX_SCAN_INTER_REQUEST_DELAY_MIN = 1.5
NETFLIX_SCAN_INTER_REQUEST_DELAY_MAX = 2.5
# Concorrência assíncrona global do Scan Netflix. Cada slot usa uma sessão
# isolada por cookie; o semáforo impede rajadas ilimitadas entre usuários.
NETFLIX_SCAN_CONCURRENCY = 10
NETFLIX_SCAN_ADAPTIVE_COOLDOWN_ENABLED = True
NETFLIX_SCAN_ADAPTIVE_ERROR_THRESHOLD = 10
NETFLIX_SCAN_ADAPTIVE_EVERY = 100
NETFLIX_SCAN_ADAPTIVE_SECONDS = 60
# Após o cooldown inicial por erros, não há novo countdown a cada 100.
# As duas requisições seguintes recebem apenas um atraso silencioso.
NETFLIX_SCAN_SILENT_SLOWDOWN_ENABLED = True
NETFLIX_SCAN_SILENT_SLOWDOWN_REQUESTS = 2
NETFLIX_SCAN_SILENT_SLOWDOWN_MIN = 4.0
NETFLIX_SCAN_SILENT_SLOWDOWN_MAX = 6.0
NETFLIX_SCAN_JITTER_ENABLED = True
NETFLIX_SCAN_JITTER_MIN = 0.03
NETFLIX_SCAN_JITTER_MAX = 0.25
NETFLIX_SCAN_COOKIE_PENALTY_SECONDS = 90

# HBO Max — pool próprio, sem compartilhar proxies ou estado com Netflix/CR.
# O proxy é validado no endpoint de API da HBO antes de ser usado.
HBO_PROXY_ENABLED = True
HBO_RETRY_ENABLED = True
HBO_RETRY_ATTEMPTS = 3
HBO_RETRY_TRANSPORT_SECONDS = 0.2
HBO_RETRY_TRANSIENT_SECONDS = 0.35
HBO_PROXY_RETRY_SECONDS = 60
# Proteções de ritmo do Scan HBO, equivalentes às do Netflix, mas com estado
# e contadores próprios para não compartilhar limitação entre serviços.
HBO_SCAN_COOLDOWN_AFTER = 200
HBO_SCAN_COOLDOWN_SECONDS = 120
HBO_SCAN_COUNTDOWN_ENABLED = False
HBO_SCAN_SAFE_SLEEP_ENABLED = True
HBO_SCAN_SAFE_SLEEP_EVERY = 10
HBO_SCAN_SAFE_SLEEP_SECONDS = 0.2
HBO_SCAN_INTER_REQUEST_DELAY_ENABLED = True
HBO_SCAN_INTER_REQUEST_DELAY_MIN = 1.5
HBO_SCAN_INTER_REQUEST_DELAY_MAX = 2.5
HBO_SCAN_CONCURRENCY = 10
HBO_SCAN_ADAPTIVE_COOLDOWN_ENABLED = True
HBO_SCAN_ADAPTIVE_ERROR_THRESHOLD = 10
HBO_SCAN_ADAPTIVE_EVERY = 100
HBO_SCAN_ADAPTIVE_SECONDS = 60
HBO_SCAN_SILENT_SLOWDOWN_ENABLED = True
HBO_SCAN_SILENT_SLOWDOWN_REQUESTS = 2
HBO_SCAN_SILENT_SLOWDOWN_MIN = 4.0
HBO_SCAN_SILENT_SLOWDOWN_MAX = 6.0
HBO_SCAN_JITTER_ENABLED = True
HBO_SCAN_JITTER_MIN = 0.03
HBO_SCAN_JITTER_MAX = 0.25
HBO_SCAN_COOKIE_PENALTY_SECONDS = 90

# Núcleo Crunchyroll — valores preservados do engine original.
CR_VERIFY_TLS = True
CR_CHECK_RELIABLE_SECONDS = 15
CR_CHECK_MAX_ATTEMPTS = 2
CR_CHECK_CONNECT_TIMEOUT = 5
CR_CHECK_READ_TIMEOUT = 10
CR_PROXY_RETRY_SECONDS = 60
CR_TV_MAX_CODE_ATTEMPTS = 10
CR_TV_REQUEST_TIMEOUT = 20
CR_DEVICE_ID = "c894736e-5659-4129-b4ad-9fdbd8211a01"
CR_DEVICE_TYPE_WEB = "Chrome on Windows"
CR_DEVICE_TYPE_ANDROID = "Chrome on Android"
CR_USER_AGENT_WEB = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/137.0.0.0 Safari/537.36"
)
CR_USER_AGENT_MOBILE = (
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/137.0.0.0 Mobile Safari/537.36"
)
CR_AUTH_URL = "https://www.crunchyroll.com/auth/v1/token"
CR_ME_URL = "https://www.crunchyroll.com/accounts/v1/me"
CR_SUBS_V4 = "https://www.crunchyroll.com/subs/v4/accounts/{account_id}/subscriptions"
CR_DEVICE = "https://www.crunchyroll.com/auth/v1/device"
CR_BASIC_AUTH = "Basic bm9haWhkZXZtXzZpeWcwYThsMHE6"
