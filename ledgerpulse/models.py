"""Pydantic v2 domain contracts for LedgerPulse 3-way financial reconciliation."""
from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field, ConfigDict


class OmsOrderInput(BaseModel):
    model_config = ConfigDict(extra="ignore")
    order_id: str = Field(min_length=1)
    customer_id: str = Field(min_length=1)
    oms_status: str
    payment_method: str
    gross_amount: str | int | float
    refund_amount: str | int | float = 0
    order_ts: str


class GatewayEventInput(BaseModel):
    model_config = ConfigDict(extra="ignore")
    event_id: str = Field(min_length=1)
    gateway_txn_id: str = Field(min_length=1)
    order_id: str = Field(min_length=1)
    event_type: Literal["capture", "refund"]
    status: str
    payment_method: str
    gross_amount: str | int | float
    fee_amount: str | int | float = 0
    tax_amount: str | int | float = 0
    net_amount: str | int | float
    event_ts: str


class BankSettlementInput(BaseModel):
    model_config = ConfigDict(extra="ignore")
    settlement_id: str = Field(min_length=1)
    utr: str = Field(min_length=1)
    gateway_txn_id: str = ""
    order_id: str = Field(min_length=1)
    settled_amount: str | int | float
    payout_leg_note: str = ""
    settled_ts: str


class ReconciliationBatchPayload(BaseModel):
    oms_orders: list[OmsOrderInput] = Field(default_factory=list)
    gateway_events: list[GatewayEventInput] = Field(default_factory=list)
    bank_settlements: list[BankSettlementInput] = Field(default_factory=list)


class ReconciliationException(BaseModel):
    category: str
    order_id: str
    gateway_txn_id: str = ""
    payment_method: str = ""
    event_date_utc: str = ""
    exposure_paise: int = 0
    exposure_inr: float = 0.0
    details: str = ""


class DriftAlert(BaseModel):
    metric_name: str
    payment_method: str = "all"
    changepoint_date_utc: str
    changepoint_day_index: int
    baseline_mean: float
    post_shift_mean: float
    cusum_peak: float
    modified_z_peak: float
    severity: Literal["HIGH", "CRITICAL"]
    summary: str


class BenchmarkReport(BaseModel):
    orders_processed: int
    gateway_events_processed: int
    bank_settlements_processed: int
    split_settlements_resolved: int
    fuzzy_cross_midnight_resolved: int
    quarantined_rows: int
    exceptions_detected: int
    exceptions_ground_truth: int
    precision: float
    recall: float
    f1_score: float
    total_leakage_inr: float
    fee_slippage_changepoint_day: Optional[int] = None
    sla_stall_changepoint_day: Optional[int] = None
    runtime_seconds: float
