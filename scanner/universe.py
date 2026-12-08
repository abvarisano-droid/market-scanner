"""Index definitions and constituent universes (US + global)."""
from __future__ import annotations

import csv
import io
import logging
import re
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)

# Index level tickers (Yahoo Finance symbols) shown on the dashboard
INDEXES = {
    "S&P 500": "^GSPC",
    "Nasdaq 100": "^NDX",
    "Dow Jones": "^DJI",
    "Russell 2000": "^RUT",
    "FTSE 100 (UK)": "^FTSE",
    "DAX (Germany)": "^GDAXI",
    "CAC 40 (France)": "^FCHI",
    "Euro Stoxx 50": "^STOXX50E",
    "Nikkei 225 (Japan)": "^N225",
    "Hang Seng (HK)": "^HSI",
    "Shanghai Composite": "000001.SS",
    "Sensex (India)": "^BSESN",
    "ASX 200 (Australia)": "^AXJO",
    "TSX (Canada)": "^GSPTSE",
    "Bovespa (Brazil)": "^BVSP",
    "KOSPI (Korea)": "^KS11",
}

BENCHMARK = "SPY"

# Fallback constituents: largest names per index. US lists are pulled live
# from Wikipedia when possible, global lists use these mega-cap baskets.
FALLBACK = {
    "S&P 500": ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "BRK-B", "AVGO", "TSLA", "JPM",
                "LLY", "V", "UNH", "XOM", "MA", "JNJ", "PG", "HD", "COST", "ABBV", "WMT", "NFLX",
                "BAC", "CRM", "KO", "CVX", "MRK", "AMD", "PEP", "ORCL", "TMO", "ADBE", "LIN", "MCD",
                "CSCO", "ACN", "ABT", "WFC", "DIS", "INTU", "PFE", "CAT", "QCOM", "IBM", "GS"],
    "Nasdaq 100": ["AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL", "AVGO", "TSLA", "COST", "NFLX",
                   "AMD", "PEP", "ADBE", "CSCO", "TMUS", "INTU", "QCOM", "AMAT", "TXN", "ISRG",
                   "BKNG", "HON", "VRTX", "PANW", "MU", "LRCX", "ADI", "SBUX", "GILD", "MELI"],
    "Dow Jones": ["AAPL", "MSFT", "UNH", "GS", "HD", "CAT", "AMGN", "MCD", "V", "CRM", "TRV", "AXP",
                  "JPM", "IBM", "HON", "AMZN", "PG", "JNJ", "BA", "CVX", "MRK", "WMT", "DIS",
                  "NKE", "KO", "CSCO", "MMM", "VZ", "SHW", "NVDA"],
    "FTSE 100 (UK)": ["AZN.L", "SHEL.L", "HSBA.L", "ULVR.L", "BP.L", "RIO.L", "GSK.L", "REL.L",
                      "DGE.L", "BATS.L", "LSEG.L", "GLEN.L", "BARC.L", "LLOY.L", "RR.L"],
    "DAX (Germany)": ["SAP.DE", "SIE.DE", "ALV.DE", "DTE.DE", "AIR.DE", "MBG.DE", "BMW.DE",
                      "BAS.DE", "MUV2.DE", "IFX.DE", "DBK.DE", "VOW3.DE", "ADS.DE", "BAYN.DE"],
    "CAC 40 (France)": ["MC.PA", "OR.PA", "RMS.PA", "TTE.PA", "SAN.PA", "AIR.PA", "SU.PA",
                        "BNP.PA", "AI.PA", "EL.PA", "KER.PA", "CS.PA", "DG.PA", "SAF.PA"],
    "Euro Stoxx 50": ["ASML.AS", "INGA.AS", "ADYEN.AS", "ITX.MC", "SAN.MC", "IBE.MC", "ENEL.MI",
                      "ISP.MI", "UCG.MI", "NOKIA.HE"],
    "Nikkei 225 (Japan)": ["7203.T", "6758.T", "9984.T", "8306.T", "6861.T", "9432.T", "8035.T",
                           "6501.T", "7974.T", "4063.T", "9983.T", "6098.T", "8058.T", "7267.T"],
    "Hang Seng (HK)": ["0700.HK", "9988.HK", "0005.HK", "1299.HK", "0941.HK", "3690.HK",
                       "1810.HK", "0388.HK", "2318.HK", "0883.HK", "9618.HK", "1211.HK"],
    "Shanghai Composite": ["600519.SS", "601398.SS", "600036.SS", "601318.SS", "600900.SS",
                           "601288.SS", "600276.SS", "601012.SS"],
    "Sensex (India)": ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ICICIBANK.NS",
                       "HINDUNILVR.NS", "ITC.NS", "SBIN.NS", "BHARTIARTL.NS", "LT.NS"],
    "ASX 200 (Australia)": ["BHP.AX", "CBA.AX", "CSL.AX", "NAB.AX", "WBC.AX", "ANZ.AX",
                            "WES.AX", "MQG.AX", "FMG.AX", "WOW.AX", "TLS.AX", "RIO.AX"],
    "TSX (Canada)": ["RY.TO", "TD.TO", "SHOP.TO", "ENB.TO", "CNQ.TO", "CP.TO", "CNR.TO",
                     "BMO.TO", "BN.TO", "ATD.TO", "SU.TO", "TRI.TO"],
    "Bovespa (Brazil)": ["VALE3.SA", "PETR4.SA", "ITUB4.SA", "BBDC4.SA", "B3SA3.SA",
                         "ABEV3.SA", "WEGE3.SA", "BBAS3.SA"],
    "KOSPI (Korea)": ["005930.KS", "000660.KS", "373220.KS", "207940.KS", "005380.KS",
                      "035420.KS", "051910.KS", "000270.KS"],
}

# Pages tried in order; the first one with a table that fits the index wins. Wikipedia moved the Nasdaq 100 and
# Dow tables off the index articles onto list pages in late 2026, so the list page comes first and the old
# article stays as a backup in case they move back.
_W = "https://en.wikipedia.org/wiki/"
WIKI = {
    "S&P 500": ((_W + "List_of_S%26P_500_companies",), "Symbol"),
    "Nasdaq 100": ((_W + "List_of_NASDAQ-100_companies", _W + "Nasdaq-100"), "Ticker"),
    "Dow Jones": ((_W + "List_of_Dow_Jones_Industrial_Average_companies", _W + "Dow_Jones_Industrial_Average"), "Symbol"),
}

# A live list outside these bounds is the wrong table or a broken page, not the index.
LIVE_RANGE = {"S&P 500": (450, 520), "Nasdaq 100": (90, 110), "Dow Jones": (28, 32)}
# Header names Wikipedia has used for the ticker column (matched after footnotes and case are stripped).
TICKER_COLUMNS = ("ticker", "symbol", "ticker symbol", "trading symbol")
_WIKI_TICKER = re.compile(r"^[A-Z][A-Z0-9]{0,5}(-[A-Z]{1,2})?$")
UNIVERSE_DIR = Path(__file__).resolve().parent.parent / "data" / "universe"
LIST_CACHE = {"S&P 500": "sp500.csv", "Nasdaq 100": "nasdaq100.csv", "Dow Jones": "dow.csv"}

# Index lists that did not come from their live source in the current universe build:
# {index name: {"source": "cache" or "builtin", "count", "asof", "reason"}}. Reset by universe_tags().
FALLBACKS: dict[str, dict] = {}


def _norm_col(col) -> str:
    if isinstance(col, tuple):  # a two-row header comes back as a MultiIndex
        col = " ".join(str(c) for c in col if not str(c).startswith("Unnamed"))
    col = re.sub(r"\[[^\]]*\]", "", str(col))  # footnote markers like "Ticker[14]"
    return re.sub(r"\s+", " ", col).strip().lower()


def _clean_ticker(raw) -> str:
    t = re.sub(r"\[[^\]]*\]", "", str(raw)).strip().upper()
    t = t.split(":")[-1].strip()  # "NYSE: MMM" -> "MMM"
    return t.replace(".", "-")


def tickers_from_tables(tables, name: str, prefer: str = "") -> list[str]:
    """The ticker list for an index from the tables of its Wikipedia page.

    Matches the ticker column by name after stripping footnotes, case and spacing, and only accepts a table whose
    count of valid tickers fits the index (LIVE_RANGE), so a renamed column or an extra table fails loudly
    instead of returning the wrong list. Raises ValueError when no table fits.
    """
    lo, hi = LIVE_RANGE.get(name, (25, 100000))
    wanted = ([prefer.lower()] if prefer else []) + [c for c in TICKER_COLUMNS if c != prefer.lower()]
    seen_sizes = []
    for table in tables:
        cols = {_norm_col(c): c for c in table.columns}
        col = next((cols[k] for k in wanted if k in cols), None)
        if col is None:
            continue
        out, seen = [], set()
        for raw in table[col].dropna():
            t = _clean_ticker(raw)
            if _WIKI_TICKER.match(t) and t not in seen:
                seen.add(t)
                out.append(t)
        if lo <= len(out) <= hi:
            return out
        seen_sizes.append(len(out))
    raise ValueError(f"no table with a ticker column holding {lo} to {hi} names"
                     + (f" (ticker tables found with {seen_sizes} names)" if seen_sizes else " (no ticker column found)"))


def _wiki_constituents(name: str) -> list[str]:
    import requests

    urls, col = WIKI[name]
    errors = []
    for url in urls:
        page = url.rsplit("/", 1)[-1]
        try:
            resp = requests.get(url, headers={"User-Agent": "market-scanner/1.0 (+https://github.com/abvarisano-droid/market-scanner)"},
                                timeout=20)
            if getattr(resp, "status_code", 200) != 200:
                raise ValueError(f"Wikipedia returned HTTP {resp.status_code}")
            return tickers_from_tables(pd.read_html(io.StringIO(resp.text)), name, prefer=col)
        except Exception as e:  # try the next page; report every page's failure if none works
            errors.append(f"{page}: {e}")
    raise ValueError("; ".join(errors))


def _list_cache_path(name: str) -> Path:
    return UNIVERSE_DIR / LIST_CACHE[name]


def read_list_cache(name: str) -> tuple[str, list[str]]:
    """(as-of date, tickers) of the last good live list for a Wikipedia index, or ("", []) when there is none."""
    path = _list_cache_path(name)
    if not path.exists():
        return "", []
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    return (df["asof"].iloc[0] if len(df) else ""), df["ticker"].tolist()


def write_list_cache(name: str, tickers: list[str], asof: str | None = None) -> bool:
    """Save a good live list. Rewrites the file only when the tickers changed, so the nightly commit stays quiet."""
    path = _list_cache_path(name)
    if read_list_cache(name)[1] == list(tickers):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    asof = asof or pd.Timestamp.now(tz="UTC").date().isoformat()
    pd.DataFrame({"ticker": list(tickers)}).assign(asof=asof).to_csv(path, index=False)
    return True


def _fallback(name: str, source: str, tickers: list[str], asof: str, reason: str) -> list[str]:
    """Record and log, loudly, that an index list came from a backup source this run."""
    FALLBACKS[name] = {"source": source, "count": len(tickers), "asof": asof, "reason": reason}
    what = (f"the cached list from {asof or 'an unknown date'}" if source == "cache"
            else "the built-in backup basket of its largest names, NOT the full index")
    log.warning("UNIVERSE FALLBACK: %s is using %s (%d names). Reason: %s", name, what, len(tickers), reason)
    return tickers


# ---- Russell 2000 (iShares IWM holdings) ------------------------------------
RUSSELL = "Russell 2000"
RUSSELL_CACHE = Path(__file__).resolve().parent.parent / "data" / "universe" / "russell2000.csv"
IWM_PAGE = "https://www.ishares.com/us/products/239710/ishares-russell-2000-etf"
IWM_URL = IWM_PAGE + "/1467271812596.ajax?fileType=csv&fileName=IWM_holdings&dataType=fund"
IWM_HEADERS = {
    "User-Agent": "market-scanner/1.0 (+https://github.com/abvarisano-droid/market-scanner)",
    "Accept": "text/csv,application/csv,application/vnd.ms-excel,text/plain;q=0.9,*/*;q=0.5",
    "Referer": IWM_PAGE,  # the holdings link lives on the fund page
}
FETCH_TIMEOUT = 30
RUSSELL_STALE_DAYS = 45  # a cached list older than this is flagged as stale (Russell now reconstitutes twice a year)
MIN_RUSSELL = 1000  # a real pull has ~1,900+ US equities; anything far below is a bad file
_TICKER = re.compile(r"^[A-Z]{1,5}(\.[A-Z])?$")


def looks_like_html(text: str, headers=None) -> bool:
    """True when a response is a web page, not a CSV (content type says html, or the body starts like markup)."""
    ctype = ""
    try:
        ctype = str((headers or {}).get("Content-Type", "")).lower()
    except Exception:
        pass
    head = text.lstrip("\ufeff \t\r\n")[:200].lower()
    return "html" in ctype or head.startswith(("<!doctype", "<html", "<head", "<body", "<?xml")) or "<html" in head


# Baskets that could not be loaded in the current universe build: {index name: reason}. Reset by universe_tags().
DROPPED: dict[str, str] = {}


def parse_ishares_holdings(text: str) -> tuple[str, list[dict]]:
    """Parse an iShares holdings CSV into (as-of date ISO, equity rows).

    Keeps US-listed USD equities only; drops cash, futures, money market and non-US lines.
    Tickers are mapped to Yahoo format (BRK.B -> BRK-B). Tolerates a byte order mark, non-breaking spaces,
    Windows line ends, header names in any case and the legal text iShares appends after the holdings.
    Raises ValueError if it is not a holdings CSV.
    """
    lines = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    asof = ""
    start = None
    for i, line in enumerate(lines):
        row = [c.replace("\xa0", " ").strip().lstrip("\ufeff") for c in next(csv.reader([line]), [])]
        if row and row[0].lower().startswith("fund holdings as of") and len(row) > 1:
            when = pd.to_datetime(row[1], errors="coerce")
            asof = "" if pd.isna(when) else when.date().isoformat()
        low = [c.lower() for c in row]
        if row and low[0] == "ticker" and "asset class" in low:
            start = i
            break
    if start is None:
        raise ValueError("not an iShares holdings CSV (no Ticker / Asset Class header row)")
    header = [c.replace("\xa0", " ").strip().lstrip("\ufeff") for c in next(csv.reader([lines[start]]))]
    canon = {h.lower(): h for h in ("Ticker", "Name", "Sector", "Asset Class", "Weight (%)", "Location", "Currency")}
    header = [canon.get(h.lower(), h) for h in header]
    rows = []
    for r in csv.DictReader(lines[start + 1:], fieldnames=header):
        r = {k: (v or "").replace("\xa0", " ").strip() if isinstance(v, str) else "" for k, v in r.items() if k}
        if r.get("Asset Class") != "Equity":
            continue
        if r.get("Location", "") not in ("United States", ""):
            continue
        if (r.get("Currency") or "USD") not in ("USD", ""):
            continue
        raw = r.get("Ticker", "").upper()
        if not _TICKER.match(raw):
            continue
        t = raw.replace(".", "-")
        rows.append({"ticker": t, "name": r.get("Name", ""), "sector": r.get("Sector", ""),
                     "weight": r.get("Weight (%)", "")})
    seen, out = set(), []
    for r in rows:
        if r["ticker"] not in seen:
            seen.add(r["ticker"])
            out.append(r)
    return asof, out


def write_russell_cache(asof: str, rows: list[dict], path: Path | None = None) -> Path:
    path = path or RUSSELL_CACHE
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=["ticker", "name", "sector", "weight"]).assign(asof=asof).to_csv(path, index=False)
    return path


def read_russell_cache(path: Path | None = None) -> tuple[str, list[str]]:
    path = path or RUSSELL_CACHE
    if not path.exists():
        return "", []
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    return (df["asof"].iloc[0] if len(df) else ""), df["ticker"].tolist()


def _body(resp) -> str:
    """Response text decoded as UTF-8 (iShares often sends no charset, and requests would then guess Latin-1)."""
    raw = getattr(resp, "content", None)
    if isinstance(raw, (bytes, bytearray)):
        return bytes(raw).decode("utf-8-sig", errors="replace")
    return resp.text


def _describe(resp) -> str:
    ctype = ""
    try:
        ctype = str((getattr(resp, "headers", None) or {}).get("Content-Type", ""))
    except Exception:
        pass
    url = getattr(resp, "url", "") or ""
    return f"HTTP {getattr(resp, 'status_code', '?')}, content type {ctype or 'not given'}" + (f", final URL {url}" if url else "")


def _iwm_get(url: str, cookies=None):
    import requests

    return requests.get(url, headers=IWM_HEADERS, timeout=FETCH_TIMEOUT, cookies=cookies)


def fetch_russell(path: Path | None = None) -> tuple[str, list[str]]:
    """Download IWM holdings and refresh the cache. Raises on any problem; the old cache stays untouched.

    If the holdings link answers with a web page, the fund page is opened once (as a browser does before the
    download link is clicked, which sets the site's session cookies) and the file is asked for one more time.
    """
    resp = _iwm_get(IWM_URL)
    text = _body(resp)
    if getattr(resp, "status_code", None) == 200 and looks_like_html(text, getattr(resp, "headers", None)):
        log.info("iShares holdings link returned a web page (%s); opening the fund page and retrying once", _describe(resp))
        page = _iwm_get(IWM_PAGE)
        resp = _iwm_get(IWM_URL, cookies=getattr(page, "cookies", None))
        text = _body(resp)
    if getattr(resp, "status_code", None) != 200:
        raise ValueError(f"iShares returned {_describe(resp)}, refusing to parse")
    if looks_like_html(text, getattr(resp, "headers", None)):
        raise ValueError(f"iShares returned an HTML page instead of a CSV (no holdings file; {_describe(resp)}), "
                         "treating the pull as failed")
    asof, rows = parse_ishares_holdings(text)
    if len(rows) < MIN_RUSSELL:
        raise ValueError(f"only {len(rows)} equities parsed, refusing to overwrite the cache")
    write_russell_cache(asof, rows, path)
    return asof, [r["ticker"] for r in rows]


def cache_age_days(asof: str, today=None) -> int | None:
    when = pd.to_datetime(asof, errors="coerce")
    if pd.isna(when):
        return None
    today = pd.Timestamp(today) if today is not None else pd.Timestamp.now(tz="UTC").tz_localize(None)
    return int((today.normalize() - when.normalize()).days)


def russell_constituents(live: bool = True) -> list[str]:
    reason = ""
    if live:
        try:
            return fetch_russell()[1]
        except Exception as exc:
            reason = f"live iShares IWM holdings pull failed: {exc}"
            log.warning("live Russell 2000 holdings failed (%s), using cached list", exc)
    asof, tickers = read_russell_cache()
    if not tickers:
        log.warning("no cached Russell 2000 list at %s: Russell 2000 stocks are skipped this run", RUSSELL_CACHE)
        DROPPED[RUSSELL] = "live pull failed and no cached list exists" if live else "no cached list exists"
        return tickers
    if live:
        age = cache_age_days(asof)
        if age is not None and age > RUSSELL_STALE_DAYS:
            reason += f"; the cached list is {age} days old (as of {asof}), refresh it with scripts/refresh_russell.py"
        _fallback(RUSSELL, "cache", tickers, asof, reason)
        if age is not None:
            FALLBACKS[RUSSELL]["age_days"] = age
            FALLBACKS[RUSSELL]["stale"] = age > RUSSELL_STALE_DAYS
    return tickers


def constituents(name: str, live: bool = True) -> list[str]:
    if name == RUSSELL:
        return russell_constituents(live)
    if live and name in WIKI:
        try:
            got = _wiki_constituents(name)
        except Exception as exc:  # network or layout change: use the last good list, never quietly
            reason = f"live Wikipedia list failed: {exc}"
            asof, cached = read_list_cache(name)
            if cached:
                return _fallback(name, "cache", cached, asof, reason)
            return _fallback(name, "builtin", list(FALLBACK.get(name, [])), "", reason)
        try:
            write_list_cache(name, got)
        except Exception as exc:  # a read-only checkout must not cost the scan its live list
            log.warning("could not save the %s list cache (%s)", name, exc)
        return got
    return list(FALLBACK.get(name, []))


DEFAULT_INDEXES = list(FALLBACK) + [RUSSELL]


def universe_tags(indexes: list[str] | None = None, live: bool = True) -> dict[str, list[str]]:
    """Return {ticker: [index names]} in index order. A stock in two indexes keeps both tags."""
    out: dict[str, list[str]] = {}
    DROPPED.clear()
    FALLBACKS.clear()
    for name in indexes or DEFAULT_INDEXES:
        got = constituents(name, live=live)
        if not got:
            DROPPED.setdefault(name, "list unavailable")
        for t in got:
            tags = out.setdefault(t, [])
            if name not in tags:
                tags.append(name)
    return out


def full_universe(indexes: list[str] | None = None, live: bool = True) -> dict[str, str]:
    """Return {ticker: primary index_name}. First index listed wins for the primary tag."""
    return {t: tags[0] for t, tags in universe_tags(indexes, live).items()}
