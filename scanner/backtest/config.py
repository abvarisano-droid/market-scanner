"""Constants for the backtester. No logic lives here."""
from scanner.paper import config as paper

START_EQUITY = paper.START_EQUITY
BENCHMARK = "SPY"
# Everything on or after this date is the final test period. It is fixed here, not worked out from
# --from and --to, so a change of dates can never slide locked days into the build period. GENESIS
# in the trial log records it and the log refuses to be used with another value.
FINAL_START = "2022-01-01"
WARMUP_DAYS = 800        # calendar days of bars before --from that a rule may look back on
MIN_PERIOD_SESSIONS = 252
MAX_MISSING_RUN = 5      # sessions in a row without a bar; one more and the data is refused
MIN_NOTIONAL = 1.0       # dollars; anything smaller is a rounding leftover, not a trade
YEAR = 252
RANDOM_COUNT = 2000      # random rules per period; enough to judge up to 0.05 * 2001 = 100 ideas
RANDOM_SEED = 20261224
MIN_ROUND_TRIPS = 30
ALPHA = 0.05
LOG_PATH = "data/backtest/trials.csv"
OUT_DIR = "data/cache/backtest/results"  # git-ignored: results list fill prices, which belong to the data source
ROOT = paper.ROOT
