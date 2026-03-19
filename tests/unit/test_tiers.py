"""Tests for tier management."""

from billwise.models import Feature, Tier, TierConfig
from billwise.tiers import TierManager, create_tier_config


def _sample_config():
    return create_tier_config({
        "free": {
            "display_name": "Free",
            "is_free": True,
            "features": {"messages": 50, "documents": 5, "tokens": 50000},
        },
        "pro": {
            "display_name": "Pro",
            "price_id": "price_pro",
            "features": {"messages": 500, "documents": 50, "tokens": 500000},
        },
        "enterprise": {
            "display_name": "Enterprise",
            "price_id": "price_ent",
            "features": {"messages": -1, "documents": -1, "tokens": -1},
        },
    })


class TestTierManager:
    def test_get_tier(self):
        mgr = TierManager(_sample_config())
        assert mgr.get_tier("pro").display_name == "Pro"

    def test_get_limit(self):
        mgr = TierManager(_sample_config())
        assert mgr.get_limit("free", "messages") == 50
        assert mgr.get_limit("pro", "documents") == 50
        assert mgr.get_limit("enterprise", "tokens") == -1

    def test_is_unlimited(self):
        mgr = TierManager(_sample_config())
        assert not mgr.is_unlimited("free", "messages")
        assert mgr.is_unlimited("enterprise", "messages")

    def test_tier_for_price(self):
        mgr = TierManager(_sample_config())
        assert mgr.tier_for_price("price_pro").name == "pro"
        assert mgr.tier_for_price("price_ent").name == "enterprise"
        assert mgr.tier_for_price("price_xxx") is None

    def test_compare_tiers(self):
        mgr = TierManager(_sample_config())
        comparison = mgr.compare_tiers("free", "pro")
        assert comparison["messages"]["free"] == 50
        assert comparison["messages"]["pro"] == 500

    def test_default_tier_manager(self):
        mgr = TierManager()
        tier = mgr.get_tier("free")
        assert tier.is_free


class TestCreateTierConfig:
    def test_creates_valid_config(self):
        config = _sample_config()
        assert "free" in config.tiers
        assert "pro" in config.tiers
        assert config.tiers["pro"].price_id == "price_pro"
        assert config.tiers["free"].features["messages"].limit == 50
