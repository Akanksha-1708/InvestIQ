from datetime import date, datetime
from typing import List, Optional
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.database.session import Base

class MarketDataset(Base):
    """Metadata and data-quality report for an ingested market price series."""
    __tablename__ = "market_datasets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False)  # yfinance | csv | synthetic
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    total_observations: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    missing_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    duplicate_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    invalid_records: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    validation_status: Mapped[str] = mapped_column(String(24), default="valid", nullable=False)
    quality_summary_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    prices: Mapped[List["MarketPrice"]] = relationship(
        "MarketPrice", back_populates="dataset", cascade="all, delete-orphan"
    )

class MarketPrice(Base):
    """Normalized historical OHLCV + Adjusted Close price observations."""
    __tablename__ = "market_prices"
    __table_args__ = (
        UniqueConstraint("dataset_id", "date", name="uq_market_price_dataset_date"),
        Index("ix_market_prices_symbol_date", "symbol", "date"),
        CheckConstraint("close > 0", name="ck_market_prices_close_positive"),
        CheckConstraint("adj_close > 0", name="ck_market_prices_adj_close_positive"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dataset_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("market_datasets.id", ondelete="CASCADE"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    open: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    high: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    low: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    close: Mapped[float] = mapped_column(Float, nullable=False)
    adj_close: Mapped[float] = mapped_column(Float, nullable=False)
    volume: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    is_imputed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    dataset: Mapped["MarketDataset"] = relationship("MarketDataset", back_populates="prices")

class Portfolio(Base):
    """Multi-asset portfolio configuration."""
    __tablename__ = "portfolios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    benchmark_symbol: Mapped[str] = mapped_column(String(32), default="^NSEI", nullable=False)
    initial_capital: Mapped[float] = mapped_column(Float, default=1_000_000.0, nullable=False)
    rebalancing_method: Mapped[str] = mapped_column(
        String(40), default="daily_constant_weight", nullable=False
    )
    risk_free_rate: Mapped[float] = mapped_column(Float, default=0.065, nullable=False)
    analysis_start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    analysis_end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    assets: Mapped[List["PortfolioAsset"]] = relationship(
        "PortfolioAsset", back_populates="portfolio", cascade="all, delete-orphan"
    )
    analyses: Mapped[List["AnalysisResult"]] = relationship(
        "AnalysisResult", back_populates="portfolio", cascade="all, delete-orphan"
    )
    scenarios: Mapped[List["ScenarioRun"]] = relationship(
        "ScenarioRun", back_populates="portfolio", cascade="all, delete-orphan"
    )
    reports: Mapped[List["GeneratedReport"]] = relationship(
        "GeneratedReport", back_populates="portfolio", cascade="all, delete-orphan"
    )

class PortfolioAsset(Base):
    """Asset allocation weight inside a portfolio."""
    __tablename__ = "portfolio_assets"
    __table_args__ = (
        UniqueConstraint("portfolio_id", "symbol", name="uq_portfolio_asset_symbol"),
        CheckConstraint("weight > 0 AND weight <= 1", name="ck_portfolio_asset_weight_range"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False, index=True
    )
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    asset_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    asset_class: Mapped[str] = mapped_column(String(40), default="Equity", nullable=False)
    weight: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    portfolio: Mapped["Portfolio"] = relationship("Portfolio", back_populates="assets")

class AnalysisResult(Base):
    """Persisted metadata and summary of quantitative analysis runs."""
    __tablename__ = "analysis_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    portfolio_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False, index=True
    )
    analysis_type: Mapped[str] = mapped_column(String(32), nullable=False)
    parameters_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    summary_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    portfolio: Mapped["Portfolio"] = relationship("Portfolio", back_populates="analyses")

class ScenarioRun(Base):
    """Persisted hypothetical stress test or sensitivity run."""
    __tablename__ = "scenarios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    portfolio_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    scenario_type: Mapped[str] = mapped_column(String(40), nullable=False)
    shocks_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    result_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    portfolio: Mapped["Portfolio"] = relationship("Portfolio", back_populates="scenarios")

class GeneratedReport(Base):
    """Audit trail of generated PDF and Excel investment reports."""
    __tablename__ = "generated_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    portfolio_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False, index=True
    )
    report_format: Mapped[str] = mapped_column(String(16), nullable=False)  # pdf | xlsx
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(String(512), nullable=False)
    parameters_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    portfolio: Mapped["Portfolio"] = relationship("Portfolio", back_populates="reports")