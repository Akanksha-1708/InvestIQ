# It converts raw stock market data into clean, validated data that the rest of InvestIQ can safely use

from __future__ import annotations
import io
import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
import numpy as np
import pandas as pd
import yfinance as yf

from app.core.logging import logger

STANDARD_COLUMNS = ["Date", "Symbol", "Open", "High", "Low", "Close", "Adjusted Close", "Volume"]

@dataclass
class DataQualityReport:
    """Structured data-quality summary for an ingested market dataset."""

    symbol: str
    source: str
    is_synthetic: bool
    total_observations: int
    raw_rows: int
    missing_pct: float
    duplicate_rows: int
    invalid_records: int
    suspicious_jumps: int
    imputed_records: int
    start_date: Optional[str]
    end_date: Optional[str]
    data_freshness_days: Optional[int]
    validation_status: str  # valid | warning | failed
    price_series_used: str  # adj_close | close
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "symbol": self.symbol,
            "source": self.source,
            "is_synthetic": self.is_synthetic,
            "total_observations": self.total_observations,
            "raw_rows": self.raw_rows,
            "missing_pct": round(self.missing_pct, 4),
            "duplicate_rows": self.duplicate_rows,
            "invalid_records": self.invalid_records,
            "suspicious_jumps": self.suspicious_jumps,
            "imputed_records": self.imputed_records,
            "start_date": self.start_date,
            "end_date": self.end_date,
            "data_freshness_days": self.data_freshness_days,
            "validation_status": self.validation_status,
            "price_series_used": self.price_series_used,
            "warnings": self.warnings,
        }


def _normalize_columns(df: pd.DataFrame, default_symbol: Optional[str] = None) -> pd.DataFrame:
    """Normalize diverse OHLCV column names into canonical schema."""
    rename_map: Dict[str, str] = {}
    for col in df.columns:
        key = str(col).strip().lower().replace("_", " ")
        if key in {"date", "timestamp", "datetime", "time"}:
            rename_map[col] = "date"
        elif key in {"symbol", "ticker", "asset"}:
            rename_map[col] = "symbol"
        elif key == "open":
            rename_map[col] = "open"
        elif key == "high":
            rename_map[col] = "high"
        elif key == "low":
            rename_map[col] = "low"
        elif key == "close":
            rename_map[col] = "close"
        elif key in {"adj close", "adjusted close", "adjclose", "adjusted_close"}:
            rename_map[col] = "adj_close"
        elif key == "volume":
            rename_map[col] = "volume"

    out = df.rename(columns=rename_map).copy()
    if "symbol" not in out.columns:
        out["symbol"] = default_symbol or "UNKNOWN"
    else:
        out["symbol"] = out["symbol"].fillna(default_symbol or "UNKNOWN").astype(str).str.strip().str.upper()

    for optional_col in ["open", "high", "low", "volume"]:
        if optional_col not in out.columns:
            out[optional_col] = np.nan

    return out


def clean_and_validate_market_data(
    raw_df: pd.DataFrame,
    symbol: str,
    source: str,
    is_synthetic: bool = False,
    jump_threshold: float = 0.25,
) -> Tuple[pd.DataFrame, DataQualityReport]:
    """
    Validate, clean, and audit a raw OHLCV DataFrame.

    - Parses inconsistent date formats
    - Detects and removes duplicate timestamps (keeping last)
    - Detects non-positive or non-numeric Close/Adj Close values
    - Handles interior missing values with documented forward-fill (never mixing adj_close and close)
    - Flags suspicious single-day price jumps (> 25% by default)
    - Sorts chronologically
    """
    symbol_clean = symbol.strip().upper()
    warnings: List[str] = []

    if raw_df is None or raw_df.empty:
        report = DataQualityReport(
            symbol=symbol_clean,
            source=source,
            is_synthetic=is_synthetic,
            total_observations=0,
            raw_rows=0,
            missing_pct=100.0,
            duplicate_rows=0,
            invalid_records=0,
            suspicious_jumps=0,
            imputed_records=0,
            start_date=None,
            end_date=None,
            data_freshness_days=None,
            validation_status="failed",
            price_series_used="adj_close",
            warnings=["Dataset is empty; no observations available."],
        )
        return pd.DataFrame(), report

    df = _normalize_columns(raw_df, default_symbol=symbol_clean)
    raw_rows = len(df)

    if "date" not in df.columns or ("close" not in df.columns and "adj_close" not in df.columns):
        raise ValueError("Dataset must contain at least 'Date' and 'Close' (or 'Adjusted Close') columns.")

    # Parse inconsistent date formats
    df["date"] = pd.to_datetime(df["date"], format="mixed", errors="coerce").dt.date
    invalid_dates = int(df["date"].isna().sum())
    if invalid_dates > 0:
        warnings.append(f"Dropped {invalid_dates} row(s) with unparseable dates.")
        df = df.dropna(subset=["date"])

    # Determine price series consistently: prefer adj_close if present with valid values
    has_adj_close = "adj_close" in df.columns and df["adj_close"].notna().any()
    if "close" not in df.columns:
        df["close"] = df["adj_close"]
    if not has_adj_close:
        df["adj_close"] = df["close"]
        price_series_used = "close"
        warnings.append("Adjusted Close not provided; using unadjusted Close consistently for all return calculations.")
    else:
        price_series_used = "adj_close"

    # Coerce numeric columns
    for col in ["open", "high", "low", "close", "adj_close", "volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    # Calculate missing value percentage across core price columns before cleaning
    core_cols = ["date", "close", "adj_close"]
    total_cells = max(len(df) * len(core_cols), 1)
    missing_cells = int(df[core_cols].isna().sum().sum())
    missing_pct = (missing_cells / total_cells) * 100.0

    # Detect duplicate timestamps
    df = df.sort_values("date", kind="mergesort")
    duplicate_mask = df.duplicated(subset=["date"], keep="last")
    duplicate_rows = int(duplicate_mask.sum())
    if duplicate_rows > 0:
        warnings.append(f"Detected and deduplicated {duplicate_rows} duplicate date row(s) (kept latest record).")
        df = df[~duplicate_mask].copy()

    # Detect invalid / non-positive prices
    invalid_price_mask = (
        df["close"].isna()
        | df["adj_close"].isna()
        | (df["close"] <= 0)
        | (df["adj_close"] <= 0)
    )
    invalid_records = int(invalid_price_mask.sum()) + invalid_dates

    df["is_imputed"] = False
    # For interior missing prices (NaN only, not negative prices), allow limited forward-fill (max 3 days)
    nan_only_mask = df["adj_close"].isna() & ~((df["adj_close"] <= 0) | (df["close"] <= 0))
    if nan_only_mask.any():
        df["close"] = df["close"].ffill(limit=3)
        df["adj_close"] = df["adj_close"].ffill(limit=3)
        still_valid_after_ffill = df["adj_close"].notna() & (df["adj_close"] > 0)
        imputed_mask = nan_only_mask & still_valid_after_ffill
        imputed_records = int(imputed_mask.sum())
        df.loc[imputed_mask, "is_imputed"] = True
        if imputed_records > 0:
            warnings.append(f"Forward-filled {imputed_records} interior missing price observation(s) (limit=3 trading days).")
    else:
        imputed_records = 0

    # Drop remaining invalid/non-positive rows
    final_invalid_mask = (
        df["close"].isna()
        | df["adj_close"].isna()
        | (df["close"] <= 0)
        | (df["adj_close"] <= 0)
    )
    if final_invalid_mask.any():
        dropped = int(final_invalid_mask.sum())
        warnings.append(f"Excluded {dropped} record(s) with missing or non-positive prices.")
        df = df[~final_invalid_mask].copy()

    df = df.sort_values("date", kind="mergesort").reset_index(drop=True)

    # Detect suspicious single-day price jumps
    suspicious_jumps = 0
    if len(df) >= 2:
        pct_change = df[price_series_used].pct_change().abs()
        jump_mask = pct_change > jump_threshold
        suspicious_jumps = int(jump_mask.sum())
        if suspicious_jumps > 0:
            jump_dates = [str(d) for d in df.loc[jump_mask, "date"].head(3).tolist()]
            warnings.append(
                f"Detected {suspicious_jumps} suspicious single-day price move(s) > {int(jump_threshold * 100)}% "
                f"(e.g., {', '.join(jump_dates)}). Verify corporate actions or data accuracy."
            )

    if is_synthetic:
        warnings.append("SYNTHETIC DATA: Generated for offline/fallback demonstration; not live market prices.")

    start_dt = df["date"].min() if not df.empty else None
    end_dt = df["date"].max() if not df.empty else None
    freshness_days = (date.today() - end_dt).days if end_dt else None

    if df.empty:
        status = "failed"
    elif warnings:
        status = "warning"
    else:
        status = "valid"

    report = DataQualityReport(
        symbol=symbol_clean,
        source=source,
        is_synthetic=is_synthetic,
        total_observations=len(df),
        raw_rows=raw_rows,
        missing_pct=missing_pct,
        duplicate_rows=duplicate_rows,
        invalid_records=invalid_records,
        suspicious_jumps=suspicious_jumps,
        imputed_records=imputed_records,
        start_date=start_dt.isoformat() if start_dt else None,
        end_date=end_dt.isoformat() if end_dt else None,
        data_freshness_days=freshness_days,
        validation_status=status,
        price_series_used=price_series_used,
        warnings=warnings,
    )
    return df, report


def generate_synthetic_market_data(
    symbol: str,
    start_date: date,
    end_date: date,
    seed: Optional[int] = None,
) -> pd.DataFrame:
    """
    Generate deterministic, clearly labeled synthetic OHLCV market data
    using geometric Brownian motion when external market feeds are unavailable.
    """
    symbol_upper = symbol.strip().upper()
    if seed is None:
        seed = sum(ord(ch) for ch in symbol_upper) + 42

    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start=start_date, end=end_date)
    if len(dates) == 0:
        dates = pd.bdate_range(end=end_date, periods=252)

    profile_map = {
        "RELIANCE.NS": (2400.0, 0.14, 0.22),
        "TCS.NS": (3800.0, 0.13, 0.19),
        "INFY.NS": (1550.0, 0.12, 0.23),
        "HDFCBANK.NS": (1650.0, 0.11, 0.20),
        "^NSEI": (22000.0, 0.12, 0.15),
        "SPY": (510.0, 0.11, 0.16),
        "QQQ": (440.0, 0.15, 0.21),
    }
    base_price, mu, sigma = profile_map.get(symbol_upper, (1000.0, 0.10, 0.20))

    dt = 1.0 / 252.0
    shocks = rng.normal((mu - 0.5 * sigma**2) * dt, sigma * np.sqrt(dt), size=len(dates))
    log_prices = np.log(base_price) + np.cumsum(shocks)
    close_prices = np.exp(log_prices)

    intraday_spread = rng.uniform(0.004, 0.018, size=len(dates))
    high_prices = close_prices * (1.0 + intraday_spread)
    low_prices = close_prices * (1.0 - intraday_spread)
    open_prices = close_prices * (1.0 + rng.normal(0.0, 0.005, size=len(dates)))
    volumes = rng.integers(500_000, 8_000_000, size=len(dates)).astype(float)

    return pd.DataFrame(
        {
            "Date": dates.date,
            "Symbol": symbol_upper,
            "Open": np.round(open_prices, 2),
            "High": np.round(high_prices, 2),
            "Low": np.round(low_prices, 2),
            "Close": np.round(close_prices, 2),
            "Adjusted Close": np.round(close_prices, 2),
            "Volume": volumes,
        }
    )


def fetch_market_data(
    symbol: str,
    start_date: date,
    end_date: date,
    allow_synthetic_fallback: bool = True,
) -> Tuple[pd.DataFrame, DataQualityReport]:
    """
    Fetch historical market data via yfinance, with graceful fallback to
    clearly labeled synthetic data if external API fails or returns empty.
    """
    symbol_upper = symbol.strip().upper()
    try:
        ticker = yf.Ticker(symbol_upper)
        hist = ticker.history(
            start=start_date.isoformat(),
            end=(end_date + timedelta(days=1)).isoformat(),
            auto_adjust=False,
        )
        if hist is not None and not hist.empty:
            hist = hist.reset_index()
            hist["Symbol"] = symbol_upper
            return clean_and_validate_market_data(
                hist, symbol=symbol_upper, source="yfinance", is_synthetic=False
            )
        logger.warning("yfinance returned empty dataset for %s", symbol_upper)
    except Exception as exc:
        logger.warning("yfinance fetch failed for %s: %s", symbol_upper, exc)

    if not allow_synthetic_fallback:
        raise RuntimeError(f"Unable to fetch live market data for {symbol_upper}.")

    synthetic_df = generate_synthetic_market_data(symbol_upper, start_date, end_date)
    return clean_and_validate_market_data(
        synthetic_df, symbol=symbol_upper, source="synthetic", is_synthetic=True
    )


def parse_csv_market_data(
    csv_bytes: bytes,
    symbol: Optional[str] = None,
) -> Tuple[pd.DataFrame, DataQualityReport]:
    """Parse uploaded CSV bytes and run full validation/cleaning pipeline."""
    raw_df = pd.read_csv(io.BytesIO(csv_bytes))
    inferred_symbol = symbol
    if not inferred_symbol:
        for col in raw_df.columns:
            if str(col).strip().lower() in {"symbol", "ticker", "asset"} and not raw_df[col].dropna().empty:
                inferred_symbol = str(raw_df[col].dropna().iloc[0]).strip().upper()
                break
    resolved_symbol = (inferred_symbol or "CUSTOM").strip().upper()
    return clean_and_validate_market_data(
        raw_df, symbol=resolved_symbol, source="csv", is_synthetic=False
    )


def quality_report_from_json(raw_json: str) -> Dict[str, Any]:
    try:
        return json.loads(raw_json)
    except Exception:
        return {}