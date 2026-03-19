"""Tests for billing data models."""

from datetime import datetime

from billwise.models import (
    Feature,
    Subscription,
    SubscriptionStatus,
    Tier,
    TierConfig,
    UsagePeriod,
    UsageRecord,
)


class TestFeature:
    def test_unlimited(self):
        f = Feature(name="messages", limit=-1)
        assert f.is_unlimited

    def test_limited(self):
        f = Feature(name="messages", limit=100)
        assert not f.is_unlimited


class TestTier:
    def test_get_limit(self):
        tier = Tier(
            name="pro",
            features={"messages": Feature(name="messages", limit=500)},
        )
        assert tier.get_limit("messages") == 500
        assert tier.get_limit("unknown") == 0

    def test_is_free(self):
        tier = Tier(name="free", is_free=True)
        assert tier.is_free


class TestTierConfig:
    def test_get_tier(self):
        config = TierConfig(
            tiers={
                "free": Tier(name="free", is_free=True),
                "pro": Tier(name="pro"),
            },
            default_tier="free",
        )
        assert config.get_tier("pro").name == "pro"
        assert config.get_tier("unknown").name == "free"

    def test_tier_for_price(self):
        config = TierConfig(
            tiers={
                "pro": Tier(name="pro", price_id="price_123"),
            },
        )
        assert config.tier_for_price("price_123").name == "pro"
        assert config.tier_for_price("price_999") is None


class TestSubscription:
    def test_active_statuses(self):
        sub = Subscription(user_id="u1", status=SubscriptionStatus.ACTIVE)
        assert sub.is_active
        sub.status = SubscriptionStatus.TRIALING
        assert sub.is_active
        sub.status = SubscriptionStatus.CANCELED
        assert not sub.is_active

    def test_is_paid(self):
        sub = Subscription(user_id="u1", tier="pro")
        assert sub.is_paid
        sub.tier = "free"
        assert not sub.is_paid


class TestUsageRecord:
    def test_get_usage(self):
        record = UsageRecord(
            user_id="u1",
            period=UsagePeriod(start=datetime(2026, 3, 1), end=datetime(2026, 4, 1)),
            counters={"messages": 10},
        )
        assert record.get_usage("messages") == 10
        assert record.get_usage("unknown") == 0

    def test_increment(self):
        record = UsageRecord(
            user_id="u1",
            period=UsagePeriod(start=datetime(2026, 3, 1), end=datetime(2026, 4, 1)),
        )
        assert record.increment("messages", 5) == 5
        assert record.increment("messages", 3) == 8
