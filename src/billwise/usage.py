"""Usage tracking and limit enforcement.

Framework-agnostic — stores usage in UsageRecord objects that you
persist however you want (SQL, Redis, in-memory for testing).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol

from billwise.models import (
    Subscription,
    Tier,
    UsagePeriod,
    UsageRecord,
    UsageSummary,
)
from billwise.tiers import TierManager


class UsageStore(Protocol):
    """Protocol for usage record persistence.

    Implement this to connect BillWise to your database.
    """

    def get_record(self, user_id: str, period_start: datetime) -> UsageRecord | None:
        """Get usage record for a user and period."""
        ...

    def save_record(self, record: UsageRecord) -> None:
        """Persist a usage record."""
        ...


class InMemoryUsageStore:
    """In-memory usage store for testing."""

    def __init__(self):
        self._records: dict[tuple[str, str], UsageRecord] = {}

    def get_record(self, user_id: str, period_start: datetime) -> UsageRecord | None:
        key = (user_id, period_start.isoformat())
        return self._records.get(key)

    def save_record(self, record: UsageRecord) -> None:
        key = (record.user_id, record.period.start.isoformat())
        self._records[key] = record


class UsageTracker:
    """Track and enforce usage limits per billing period.

    Args:
        tier_manager: TierManager with tier/feature configuration.
        store: UsageStore implementation for persistence.
    """

    def __init__(self, tier_manager: TierManager, store: UsageStore | None = None):
        self.tier_manager = tier_manager
        self.store = store or InMemoryUsageStore()

    def get_current_period(self, subscription: Subscription | None = None) -> UsagePeriod:
        """Get the current billing period.

        Uses subscription period if available, otherwise calendar month.
        """
        if subscription and subscription.current_period_start and subscription.current_period_end:
            return UsagePeriod(
                start=subscription.current_period_start,
                end=subscription.current_period_end,
            )

        now = datetime.utcnow()
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        if now.month == 12:
            end = start.replace(year=now.year + 1, month=1)
        else:
            end = start.replace(month=now.month + 1)
        return UsagePeriod(start=start, end=end)

    def get_or_create_record(
        self,
        user_id: str,
        subscription: Subscription | None = None,
    ) -> UsageRecord:
        """Get or create usage record for current period."""
        period = self.get_current_period(subscription)
        record = self.store.get_record(user_id, period.start)
        if record:
            return record

        record = UsageRecord(user_id=user_id, period=period)
        self.store.save_record(record)
        return record

    def check_limit(
        self,
        user_id: str,
        tier_name: str,
        feature: str,
        subscription: Subscription | None = None,
    ) -> dict[str, Any]:
        """Check if a user can use a feature.

        Returns:
            Dict with allowed, limit, used, remaining, unlimited keys.
        """
        limit = self.tier_manager.get_limit(tier_name, feature)

        if limit == -1:
            return {
                "allowed": True,
                "limit": -1,
                "used": 0,
                "remaining": -1,
                "unlimited": True,
            }

        record = self.get_or_create_record(user_id, subscription)
        used = record.get_usage(feature)
        allowed = used < limit
        remaining = max(0, limit - used)

        return {
            "allowed": allowed,
            "limit": limit,
            "used": used,
            "remaining": remaining,
            "unlimited": False,
        }

    def increment(
        self,
        user_id: str,
        tier_name: str,
        feature: str,
        amount: int = 1,
        enforce_limit: bool = True,
        subscription: Subscription | None = None,
    ) -> dict[str, Any]:
        """Increment usage counter.

        Args:
            user_id: User identifier.
            tier_name: Current subscription tier.
            feature: Feature to increment.
            amount: Amount to increment by.
            enforce_limit: If True, reject if limit would be exceeded.
            subscription: Optional subscription for period alignment.

        Returns:
            Dict with success, feature, previous, new_value, limit, remaining.
        """
        limit = self.tier_manager.get_limit(tier_name, feature)
        record = self.get_or_create_record(user_id, subscription)
        current = record.get_usage(feature)

        if enforce_limit and limit != -1 and current + amount > limit:
            return {
                "success": False,
                "error": "USAGE_LIMIT_EXCEEDED",
                "feature": feature,
                "limit": limit,
                "used": current,
                "attempted": amount,
            }

        new_value = record.increment(feature, amount)
        self.store.save_record(record)

        return {
            "success": True,
            "feature": feature,
            "previous": current,
            "new_value": new_value,
            "limit": limit,
            "remaining": max(0, limit - new_value) if limit != -1 else -1,
        }

    def get_summary(
        self,
        user_id: str,
        tier_name: str,
        subscription: Subscription | None = None,
    ) -> UsageSummary:
        """Get complete usage summary for a user."""
        tier = self.tier_manager.get_tier(tier_name)
        record = self.get_or_create_record(user_id, subscription)

        features: dict[str, dict[str, Any]] = {}
        for feat_name, feat in tier.features.items():
            used = record.get_usage(feat_name)
            if feat.is_unlimited:
                features[feat_name] = {
                    "used": used,
                    "limit": -1,
                    "remaining": -1,
                    "percentage": 0,
                    "unlimited": True,
                }
            else:
                percentage = round((used / feat.limit * 100) if feat.limit > 0 else 0, 1)
                features[feat_name] = {
                    "used": used,
                    "limit": feat.limit,
                    "remaining": max(0, feat.limit - used),
                    "percentage": percentage,
                    "unlimited": False,
                }

        return UsageSummary(
            user_id=user_id,
            tier=tier_name,
            period_start=record.period.start,
            period_end=record.period.end,
            features=features,
        )
