"""Constants for the paper-trading book. No logic lives here."""

SESSIONS = 60
MAX_NEW_PER_SESSION = 10
WEIGHT = 0.02
MAX_HOLD = 5
STOP_ATR = 1.5
TARGET_ATR = 3.0
START_EQUITY = 100000.0
GROSS_CAP = 1.0
COST_BPS_LIQUID = 5.0
COST_BPS_OTHER = 15.0
LIQUID_MIN_MARKET_CAP = 1e10
LIQUID_MIN_DOLLAR_ADV = 2e7
JOURNAL_PATH = "data/paper/journal.csv"
EVENTS = (
    "GENESIS",
    "DECISION",
    "SKIP",
    "FILL",
    "EXIT",
    "VOID",
    "VERSION",
    "LESSON",
    "INTERVENTION",
)
