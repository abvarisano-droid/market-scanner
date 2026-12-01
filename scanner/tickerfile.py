"""Ticker to file name and back, so a ticker that is a Windows reserved device name (CON, PRN, AUX, NUL,
COM1 to COM9, LPT1 to LPT9) can be saved on a Windows checkout. Stdlib only. Same rule in site/tickerfile.js.

Windows treats a file name as reserved when the part before the first dot is reserved, any case.
  file_stem("CON") -> "CON_", file_stem("CON.HK") -> "CON_.HK", file_stem("ABBV") -> "ABBV"
Tickers never contain "_" (TICKER_RE in scripts/kronos_bands.py), so the way back is unambiguous.
"""
from __future__ import annotations

RESERVED = frozenset({"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)})


def file_stem(ticker: str) -> str:
    head, dot, rest = ticker.partition(".")
    return head + "_" + dot + rest if head.upper() in RESERVED else ticker


def ticker_from_stem(stem: str) -> str:
    head, dot, rest = stem.partition(".")
    return head[:-1] + dot + rest if head.endswith("_") and head[:-1].upper() in RESERVED else stem
