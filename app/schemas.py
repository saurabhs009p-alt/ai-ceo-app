"""Pydantic schemas for products, unit economics, quotes, lifecycle, and owner approvals."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

BusinessModel = Literal["inventory_resale", "supplier_direct", "marketplace_affiliate"]
LifecycleStage = Literal["TESTING", "GROWING", "STABLE", "WEAK", "REMOVE_CANDIDATE"]
OwnerAction = Literal["APPROVED", "REJECTED", "REQUEST_OPTIMIZATION"]
SupplierType = Literal["manufacturer", "wholesaler", "reseller"]
OptimizationType = Literal[
    "price_test",
    "listing_update",
    "creative_refresh",
    "audience_adjust",
    "supplier_negotiation",
    "channel_switch",
    "other",
]
OptimizationResult = Literal["pending", "improved", "no_change", "worsened"]


class ProductCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    category: str = Field(default="General", max_length=80)
    sku: Optional[str] = Field(default=None, max_length=64)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    business_model: BusinessModel = "inventory_resale"
    cost: float = Field(..., ge=0, description="Supplier unit product cost")
    selling_price: float = Field(..., ge=0, description="Expected customer selling price")
    shipping_cost: float = Field(default=0, ge=0)
    customs_duty: float = Field(default=0, ge=0)
    taxes: float = Field(default=0, ge=0)
    platform_fee: float = Field(default=0, ge=0)
    payment_fee: float = Field(default=0, ge=0)
    ad_cost: float = Field(default=0, ge=0)
    return_rate_pct: float = Field(default=5.0, ge=0, le=100)
    other_cost: float = Field(default=0, ge=0)
    listings: int = Field(default=0, ge=0)
    reviews: int = Field(default=0, ge=0)
    demand_score: Optional[float] = Field(default=None, ge=0, le=100)
    demand_keyword: Optional[str] = Field(default=None, max_length=120)
    notes: str = Field(default="", max_length=1000)

    @field_validator("name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Product name cannot be empty")
        return cleaned

    @field_validator("currency")
    @classmethod
    def upper_currency(cls, v: str) -> str:
        return v.strip().upper()


class ProductUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    category: Optional[str] = Field(default=None, max_length=80)
    sku: Optional[str] = Field(default=None, max_length=64)
    currency: Optional[str] = Field(default=None, min_length=3, max_length=3)
    business_model: Optional[BusinessModel] = None
    cost: Optional[float] = Field(default=None, ge=0)
    selling_price: Optional[float] = Field(default=None, ge=0)
    shipping_cost: Optional[float] = Field(default=None, ge=0)
    customs_duty: Optional[float] = Field(default=None, ge=0)
    taxes: Optional[float] = Field(default=None, ge=0)
    platform_fee: Optional[float] = Field(default=None, ge=0)
    payment_fee: Optional[float] = Field(default=None, ge=0)
    ad_cost: Optional[float] = Field(default=None, ge=0)
    return_rate_pct: Optional[float] = Field(default=None, ge=0, le=100)
    other_cost: Optional[float] = Field(default=None, ge=0)
    listings: Optional[int] = Field(default=None, ge=0)
    reviews: Optional[int] = Field(default=None, ge=0)
    demand_score: Optional[float] = Field(default=None, ge=0, le=100)
    demand_keyword: Optional[str] = Field(default=None, max_length=120)
    notes: Optional[str] = Field(default=None, max_length=1000)


class SupplierQuoteCreate(BaseModel):
    supplier_name: str = Field(..., min_length=1, max_length=160)
    supplier_type: SupplierType = "wholesaler"
    country: str = Field(default="India", max_length=80)
    unit_cost: float = Field(..., ge=0)
    shipping_per_unit: float = Field(default=0, ge=0)
    customs_per_unit: float = Field(default=0, ge=0)
    moq: int = Field(default=1, ge=1)
    lead_time_days: int = Field(default=7, ge=0)
    reliability_score: float = Field(default=50, ge=0, le=100)
    payment_terms: str = Field(default="Advance", max_length=120)
    return_policy: str = Field(default="Defective only", max_length=200)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    verified: bool = False
    notes: str = Field(default="", max_length=500)


class EvaluateRequest(BaseModel):
    idempotency_key: Optional[str] = Field(default=None, max_length=128)
    fetch_live_demand: bool = False


class OwnerDecisionCreate(BaseModel):
    owner_action: OwnerAction
    approved_budget: float = Field(default=0, ge=0)
    note: str = Field(default="", max_length=1000)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)


class LifecycleTransitionRequest(BaseModel):
    target_stage: LifecycleStage
    reason: str = Field(default="", max_length=500)
    force: bool = False


class OptimizationLogCreate(BaseModel):
    action_type: OptimizationType
    hypothesis: str = Field(..., min_length=1, max_length=300)
    result: OptimizationResult = "pending"
    notes: str = Field(default="", max_length=1000)


class SettingsUpdate(BaseModel):
    default_currency: Optional[str] = Field(default=None, min_length=3, max_length=3)
    owner_spending_limit: Optional[float] = Field(default=None, ge=0)
    min_margin_pct: Optional[float] = Field(default=None, ge=0, le=90)
    auto_scan_enabled: Optional[bool] = None


class LegacyProductInput(BaseModel):
    """Backwards-compatible input schema for /analyze and /analyze-bulk."""

    name: str = Field(..., min_length=1, max_length=200)
    cost: float = Field(..., ge=0)
    selling_price: float = Field(..., ge=0)
    listings: int = Field(default=0, ge=0)
    reviews: int = Field(default=0, ge=0)
    demand: Optional[float] = Field(default=None, ge=0, le=100)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    shipping_cost: float = Field(default=0, ge=0)
    customs_duty: float = Field(default=0, ge=0)
    taxes: float = Field(default=0, ge=0)
    platform_fee: float = Field(default=0, ge=0)
    payment_fee: float = Field(default=0, ge=0)
    ad_cost: float = Field(default=0, ge=0)
    return_rate_pct: float = Field(default=5.0, ge=0, le=100)
    other_cost: float = Field(default=0, ge=0)


OrderChannel = Literal["direct_store", "marketplace", "whatsapp", "instagram", "offline", "other"]
OrderStatus = Literal["PLACED", "SHIPPED", "DELIVERED", "RETURNED", "REFUNDED", "CANCELLED"]
ExpenseCategory = Literal["ads", "inventory_purchase", "shipping", "software", "packaging", "refund", "tax", "other"]


class OrderCreate(BaseModel):
    order_ref: Optional[str] = Field(default=None, max_length=128)
    product_id: int = Field(..., ge=1)
    channel: OrderChannel = "direct_store"
    quantity: int = Field(default=1, ge=1)
    unit_price: float = Field(..., ge=0)
    unit_cost_total: float = Field(..., ge=0, description="Actual total COGS + shipping + customs + tax for the order")
    platform_fee: float = Field(default=0, ge=0)
    payment_fee: float = Field(default=0, ge=0)
    ad_spend: float = Field(default=0, ge=0)
    refund_amount: float = Field(default=0, ge=0)
    other_cost: float = Field(default=0, ge=0)
    status: OrderStatus = "PLACED"
    currency: Optional[str] = Field(default=None, min_length=3, max_length=3)
    notes: str = Field(default="", max_length=500)


class OrderStatusUpdate(BaseModel):
    status: OrderStatus
    refund_amount: Optional[float] = Field(default=None, ge=0)
    notes: Optional[str] = Field(default=None, max_length=500)


class ExpenseCreate(BaseModel):
    product_id: Optional[int] = Field(default=None, ge=1)
    category: ExpenseCategory = "other"
    amount: float = Field(..., gt=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    description: str = Field(..., min_length=1, max_length=300)
    incurred_at: Optional[str] = Field(default=None, max_length=40)

