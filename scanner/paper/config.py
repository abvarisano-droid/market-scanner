"""Constants for the paper-trading book. No logic lives here."""
from pathlib import Path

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
SHORTLIST_SIZE = 30
MAX_PER_SECTOR = 3
RULES_TOP_N = 10
MIN_PRICE = 5.0
RULES_VERSION = "1.0"
PROMPT_PATH = "data/paper/prompts/v1.md"
RULES_PATH = "data/paper/rules/v1.0.json"
BOUNDS_PATH = "data/paper/bounds.json"
USAGE_PATH = "data/paper/ai_usage.json"
RAW_DIR = "data/paper/raw"
DRYRUN_DIR = "data/paper-dryrun"
ROOT = Path(__file__).resolve().parents[2]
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
