"""Tests for usage tracking."""

from datetime import datetime

from billwise.models import Subscription, SubscriptionStatus, UsagePeriod
from billwise.tiers import TierManager, create_tier_config
from billwise.usage import InMemoryUsageStore, UsageTracker


def _tracker():
    config = create_tier_config({
        "free": {
            "is_free": True,
            "features": {"messages": 5, "documents": 2},
        },
        "pro": {
            "features": {"messages": 100, "documents": -1},
        },
    })
    return UsageTracker(TierManager(config))


class TestUsageTracker:
    def test_check_limit_within(self):
        tracker = _tracker()
        result = tracker.check_limit("u1", "free", "messages")
        assert result["allowed"] is True
        assert result["remaining"] == 5

    def test_check_limit_unlimited(self):
        tracker = _tracker()
        result = tracker.check_limit("u1", "pro", "documents")
        assert result["allowed"] is True
        assert result["unlimited"] is True

    def test_increment_success(self):
        tracker = _tracker()
        result = tracker.increment("u1", "free", "messages", amount=3)
        assert result["success"] is True
        assert result["new_value"] == 3
        assert result["remaining"] == 2

    def test_increment_exceeds_limit(self):
        tracker = _tracker()
        tracker.increment("u1", "free", "messages", amount=5)
        result = tracker.increment("u1", "free", "messages", amount=1)
        assert result["success"] is False
        assert result["error"] == "USAGE_LIMIT_EXCEEDED"

    def test_increment_unlimited(self):
        tracker = _tracker()
        result = tracker.increment("u1", "pro", "documents", amount=999)
        assert result["success"] is True
        assert result["remaining"] == -1

    def test_increment_without_enforcement(self):
        tracker = _tracker()
        tracker.increment("u1", "free", "messages", amount=5)
        result = tracker.increment("u1", "free", "messages", amount=10, enforce_limit=False)
        assert result["success"] is True
        assert result["new_value"] == 15

    def test_get_summary(self):
        tracker = _tracker()
        tracker.increment("u1", "free", "messages", amount=3)
        summary = tracker.get_summary("u1", "free")
        assert summary.tier == "free"
        assert summary.features["messages"]["used"] == 3
        assert summary.features["messages"]["limit"] == 5
        assert summary.features["messages"]["percentage"] == 60.0

    def test_summary_unlimited_feature(self):
        tracker = _tracker()
        summary = tracker.get_summary("u1", "pro")
        assert summary.features["documents"]["unlimited"] is True

    def test_subscription_period(self):
        tracker = _tracker()
        sub = Subscription(
            user_id="u1",
            current_period_start=datetime(2026, 3, 15),
            current_period_end=datetime(2026, 4, 15),
        )
        period = tracker.get_current_period(sub)
        assert period.start == datetime(2026, 3, 15)
        assert period.end == datetime(2026, 4, 15)

    def test_calendar_month_period(self):
        tracker = _tracker()
        period = tracker.get_current_period()
        assert period.start.day == 1
        assert period.end.day == 1


class TestInMemoryStore:
    def test_save_and_retrieve(self):
        store = InMemoryUsageStore()
        from billwise.models import UsageRecord, UsagePeriod
        record = UsageRecord(
            user_id="u1",
            period=UsagePeriod(start=datetime(2026, 3, 1), end=datetime(2026, 4, 1)),
            counters={"messages": 10},
        )
        store.save_record(record)
        found = store.get_record("u1", datetime(2026, 3, 1))
        assert found is not None
        assert found.get_usage("messages") == 10

    def test_returns_none_for_missing(self):
        store = InMemoryUsageStore()
        assert store.get_record("u1", datetime(2026, 3, 1)) is None
