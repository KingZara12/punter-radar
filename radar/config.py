"""Settings and multilingual keyword lists. Edit freely."""
import os

DB_PATH = os.environ.get("RADAR_DB", "data/radar.db")
SEEDS_CSV = "data/seeds.csv"
SITES_CSV = "data/sites.csv"
DOCS_DIR = "docs"

# Politeness: seconds between requests to the same host
REQUEST_DELAY = float(os.environ.get("RADAR_DELAY", "1.0"))
USER_AGENT = "Mozilla/5.0 (compatible; PunterRadar/1.0; personal research)"

# How many brand-new channels to try per run (discovery grows the list over days)
MAX_NEW_CHANNELS_PER_RUN = int(os.environ.get("RADAR_MAX_NEW", "300"))
# Pages (≈20 posts each) per channel per run. 1 is enough twice a day; first visit reads 2.
PAGES_PER_CHANNEL = int(os.environ.get("RADAR_PAGES", "1"))

# A channel needs this many settled picks before it counts as "proven"
MIN_SETTLED_FOR_PROVEN = 30

# Words that suggest a channel is about football/sports tips (any language)
BETTING_KEYWORDS = [
    # en
    "tip", "tips", "predict", "prediction", "odds", "bet", "betting", "punter", "acca",
    "accumulator", "btts", "over 2.5", "correct score", "booking code", "sportybet",
    "bet9ja", "1xbet", "betway", "betking", "msport", "football", "soccer", "slip",
    # fr
    "prono", "pronostic", "paris sportif", "cote", "montante", "coupon",
    # es / pt
    "pronóstico", "pronostico", "apuesta", "apuestas", "cuota", "picks", "parlay",
    "palpite", "apostas", "aposta", "dicas", "futebol", "fútbol", "futbol",
    # it
    "pronostici", "scommess", "schedina", "calcio", "multipla",
    # de
    "wett", "tipp", "quote",
    # tr
    "tahmin", "bahis", "iddaa", "kupon", "oran", "banko",
    # ru / uk
    "прогноз", "ставк", "экспресс", "кэф", "коэф", "футбол",
    # ar / fa
    "توقعات", "مراهنات", "رهان", "پیش بینی", "شرط",
    # id / vi / sw
    "prediksi", "taruhan", "dự đoán", "kèo", "ubashiri", "mkeka",
]

# Channels matching these are scam-risk (selling "fixed matches") — tracked but excluded
SCAM_KEYWORDS = [
    "fixed match", "fixed matches", "fixed odds", "fixed bet", "100% sure", "100 % sure",
    "guaranteed", "payment after win", "pay after win", "договорн", "arreglado",
    "partidos fijos", "amaños", "probabilidades fixas", "sicher gewinn", "garantili",
    "dark web", "darkweb", "manipulat",
]

# Channels matching these are casino/slots/crypto — skipped entirely
OFFTOPIC_KEYWORDS = [
    "casino", "slot", "slots", "казино", "слот", "aviator", "fortune tiger", "bac bo",
    "roulette", "roleta", "rummy", "lottery", "lotto", "crypto", "forex", "airdrop",
    "promo code", "промокод", "wingo", "colour prediction", "color prediction",
]
