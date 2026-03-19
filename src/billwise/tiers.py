"""Tier management and feature limit configuration."""

from __future__ import annotations

from billwise.models import Feature, Tier, TierConfig


class TierManager:
    """Manages subscription tiers and feature limits.

    Args:
        config: TierConfig with all tiers defined. If not provided,
                creates a minimal free tier.
    """

    def __init__(self, config: TierConfig | None = None):
        self.config = config or TierConfig(
            tiers={"free": Tier(name="free", display_name="Free", is_free=True)},
            default_tier="free",
        )

    @property
    def tiers(self) -> dict[str, Tier]:
        return self.config.tiers

    def get_tier(self, name: str) -> Tier:
        return self.config.get_tier(name)

    def get_limit(self, tier_name: str, feature_name: str) -> int:
        """Get limit for a feature in a tier."""
        return self.get_tier(tier_name).get_limit(feature_name)

    def is_unlimited(self, tier_name: str, feature_name: str) -> bool:
        """Check if a feature is unlimited in this tier."""
        return self.get_limit(tier_name, feature_name) == -1

    def tier_for_price(self, price_id: str) -> Tier | None:
        """Look up tier by Stripe price ID."""
        return self.config.tier_for_price(price_id)

    def compare_tiers(self, tier_a: str, tier_b: str) -> dict[str, dict]:
        """Compare feature limits between two tiers."""
        a = self.get_tier(tier_a)
        b = self.get_tier(tier_b)
        all_features = set(a.features.keys()) | set(b.features.keys())
        comparison = {}
        for feat in sorted(all_features):
            limit_a = a.get_limit(feat)
            limit_b = b.get_limit(feat)
            comparison[feat] = {
                tier_a: "unlimited" if limit_a == -1 else limit_a,
                tier_b: "unlimited" if limit_b == -1 else limit_b,
            }
        return comparison


def create_tier_config(tiers_dict: dict[str, dict], default_tier: str = "free") -> TierConfig:
    """Convenience factory for creating TierConfig from a simple dict.

    Example:
        config = create_tier_config({
            "free": {
                "display_name": "Free",
                "is_free": True,
                "features": {"messages": 50, "documents": 5},
            },
            "pro": {
                "display_name": "Pro",
                "price_id": "price_xxx",
                "features": {"messages": 500, "documents": 50},
            },
            "enterprise": {
                "display_name": "Enterprise",
                "price_id": "price_yyy",
                "features": {"messages": -1, "documents": -1},
            },
        })
    """
    tiers = {}
    for name, raw in tiers_dict.items():
        features = {}
        for feat_name, limit in raw.get("features", {}).items():
            features[feat_name] = Feature(name=feat_name, limit=limit)
        tiers[name] = Tier(
            name=name,
            display_name=raw.get("display_name", name.title()),
            features=features,
            price_id=raw.get("price_id"),
            is_free=raw.get("is_free", False),
            sort_order=raw.get("sort_order", 0),
        )
    return TierConfig(tiers=tiers, default_tier=default_tier)
