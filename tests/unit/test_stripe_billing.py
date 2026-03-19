"""Tests for Stripe billing (using in-memory stores, no Stripe API calls)."""

from datetime import datetime

from billwise.models import Subscription, SubscriptionStatus
from billwise.stripe_billing import InMemorySubscriptionStore
from billwise.tiers import TierManager, create_tier_config


def _store_with_sub():
    store = InMemorySubscriptionStore()
    sub = Subscription(
        user_id="u1",
        stripe_customer_id="cus_123",
        stripe_subscription_id="sub_456",
        tier="pro",
        status=SubscriptionStatus.ACTIVE,
    )
    store.save(sub)
    return store, sub


class TestInMemorySubscriptionStore:
    def test_save_and_get_by_user(self):
        store, sub = _store_with_sub()
        found = store.get_by_user("u1")
        assert found is not None
        assert found.tier == "pro"

    def test_get_by_stripe_customer(self):
        store, _ = _store_with_sub()
        found = store.get_by_stripe_customer("cus_123")
        assert found is not None
        assert found.user_id == "u1"

    def test_get_by_stripe_subscription(self):
        store, _ = _store_with_sub()
        found = store.get_by_stripe_subscription("sub_456")
        assert found is not None

    def test_returns_none_for_missing(self):
        store = InMemorySubscriptionStore()
        assert store.get_by_user("nobody") is None
        assert store.get_by_stripe_customer("cus_xxx") is None
        assert store.get_by_stripe_subscription("sub_xxx") is None

    def test_update_existing(self):
        store, sub = _store_with_sub()
        sub.tier = "enterprise"
        store.save(sub)
        found = store.get_by_user("u1")
        assert found.tier == "enterprise"


class TestSubscriptionModel:
    def test_active_states(self):
        sub = Subscription(user_id="u1", status=SubscriptionStatus.ACTIVE)
        assert sub.is_active
        sub.status = SubscriptionStatus.PAST_DUE
        assert not sub.is_active

    def test_paid_tiers(self):
        sub = Subscription(user_id="u1", tier="pro")
        assert sub.is_paid
        sub.tier = "free"
        assert not sub.is_paid
