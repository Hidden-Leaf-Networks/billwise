"""Core data models for billing, subscriptions, and usage tracking.

Framework-agnostic — uses Pydantic, not SQLAlchemy. Integrate with
any ORM or database by implementing the storage protocols.
"""

from __future__ import annotations

import sys
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

if sys.version_info >= (3, 11):
    from enum import StrEnum
else:
    from enum import Enum

    class StrEnum(str, Enum):
        pass


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class SubscriptionStatus(StrEnum):
    """Subscription lifecycle states."""

    ACTIVE = "active"
    TRIALING = "trialing"
    PAST_DUE = "past_due"
    CANCELED = "canceled"
    UNPAID = "unpaid"


# ---------------------------------------------------------------------------
# Tier configuration
# ---------------------------------------------------------------------------


class Feature(BaseModel):
    """A metered feature with a usage limit.

    Set limit to -1 for unlimited usage.
    """

    name: str
    limit: int = -1  # -1 = unlimited

    @property
    def is_unlimited(self) -> bool:
        return self.limit == -1


class Tier(BaseModel):
    """A subscription tier with feature limits."""

    name: str
    display_name: str = ""
    features: dict[str, Feature] = Field(default_factory=dict)
    price_id: str | None = None  # Stripe price ID
    is_free: bool = False
    sort_order: int = 0

    def get_limit(self, feature_name: str) -> int:
        """Get limit for a feature. Returns 0 if feature not configured."""
        feat = self.features.get(feature_name)
        return feat.limit if feat else 0


class TierConfig(BaseModel):
    """Complete tier configuration for a product."""

    tiers: dict[str, Tier] = Field(default_factory=dict)
    default_tier: str = "free"

    def get_tier(self, name: str) -> Tier:
        """Get tier by name, falling back to default."""
        return self.tiers.get(name, self.tiers.get(self.default_tier, Tier(name="free", is_free=True)))

    def tier_for_price(self, price_id: str) -> Tier | None:
        """Look up tier by Stripe price ID."""
        for tier in self.tiers.values():
            if tier.price_id == price_id:
                return tier
        return None


# ---------------------------------------------------------------------------
# Subscription
# ---------------------------------------------------------------------------


class Subscription(BaseModel):
    """A user's subscription state."""

    id: UUID = Field(default_factory=uuid4)
    user_id: str
    tier: str = "free"
    status: SubscriptionStatus = SubscriptionStatus.ACTIVE
    stripe_customer_id: str | None = None
    stripe_subscription_id: str | None = None
    current_period_start: datetime | None = None
    current_period_end: datetime | None = None
    cancel_at_period_end: bool = False
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def is_active(self) -> bool:
        return self.status in (SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING)

    @property
    def is_paid(self) -> bool:
        return self.tier != "free"


# ---------------------------------------------------------------------------
# Usage tracking
# ---------------------------------------------------------------------------


class UsagePeriod(BaseModel):
    """A billing period for usage tracking."""

    start: datetime
    end: datetime


class UsageRecord(BaseModel):
    """Usage counters for a single billing period."""

    id: UUID = Field(default_factory=uuid4)
    user_id: str
    period: UsagePeriod
    counters: dict[str, int] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=datetime.utcnow)

    def get_usage(self, feature: str) -> int:
        return self.counters.get(feature, 0)

    def increment(self, feature: str, amount: int = 1) -> int:
        current = self.counters.get(feature, 0)
        self.counters[feature] = current + amount
        return self.counters[feature]


class UsageSummary(BaseModel):
    """Complete usage summary for API responses."""

    user_id: str
    tier: str
    period_start: datetime | None = None
    period_end: datetime | None = None
    features: dict[str, dict[str, Any]] = Field(default_factory=dict)
