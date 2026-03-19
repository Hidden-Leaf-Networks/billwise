"""Stripe integration for subscription billing.

Handles checkout sessions, customer portal, and webhook processing.
Requires the `stripe` extra: `pip install billwise[stripe]`
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Callable, Protocol

from billwise.models import Subscription, SubscriptionStatus
from billwise.tiers import TierManager

logger = logging.getLogger(__name__)


class SubscriptionStore(Protocol):
    """Protocol for subscription persistence."""

    def get_by_user(self, user_id: str) -> Subscription | None: ...
    def get_by_stripe_customer(self, customer_id: str) -> Subscription | None: ...
    def get_by_stripe_subscription(self, subscription_id: str) -> Subscription | None: ...
    def save(self, subscription: Subscription) -> None: ...


class InMemorySubscriptionStore:
    """In-memory subscription store for testing."""

    def __init__(self):
        self._by_user: dict[str, Subscription] = {}

    def get_by_user(self, user_id: str) -> Subscription | None:
        return self._by_user.get(user_id)

    def get_by_stripe_customer(self, customer_id: str) -> Subscription | None:
        for sub in self._by_user.values():
            if sub.stripe_customer_id == customer_id:
                return sub
        return None

    def get_by_stripe_subscription(self, subscription_id: str) -> Subscription | None:
        for sub in self._by_user.values():
            if sub.stripe_subscription_id == subscription_id:
                return sub
        return None

    def save(self, subscription: Subscription) -> None:
        self._by_user[subscription.user_id] = subscription


class StripeBilling:
    """Stripe billing integration.

    Args:
        api_key: Stripe secret key.
        webhook_secret: Stripe webhook signing secret.
        tier_manager: TierManager for tier/price lookups.
        store: SubscriptionStore for persistence.
        success_url: Default checkout success redirect URL.
        cancel_url: Default checkout cancel redirect URL.
        portal_return_url: Default customer portal return URL.
    """

    def __init__(
        self,
        api_key: str,
        webhook_secret: str,
        tier_manager: TierManager,
        store: SubscriptionStore | None = None,
        success_url: str = "/billing/success?session_id={CHECKOUT_SESSION_ID}",
        cancel_url: str = "/billing/cancel",
        portal_return_url: str = "/billing",
    ):
        try:
            import stripe
        except ImportError:
            raise ImportError(
                "stripe is required for billing. Install with: pip install billwise[stripe]"
            )

        self._stripe = stripe
        self._stripe.api_key = api_key
        self.webhook_secret = webhook_secret
        self.tier_manager = tier_manager
        self.store = store or InMemorySubscriptionStore()
        self.success_url = success_url
        self.cancel_url = cancel_url
        self.portal_return_url = portal_return_url

        # Event handlers that can be overridden
        self._on_checkout: Callable | None = None
        self._on_subscription_updated: Callable | None = None
        self._on_subscription_canceled: Callable | None = None
        self._on_payment_failed: Callable | None = None

    def create_customer(
        self,
        user_id: str,
        email: str,
        name: str = "",
        metadata: dict[str, str] | None = None,
    ) -> str:
        """Create or retrieve a Stripe customer.

        Returns:
            Stripe customer ID.
        """
        sub = self.store.get_by_user(user_id)
        if sub and sub.stripe_customer_id:
            return sub.stripe_customer_id

        customer = self._stripe.Customer.create(
            email=email,
            name=name,
            metadata={"user_id": user_id, **(metadata or {})},
        )

        if not sub:
            sub = Subscription(user_id=user_id, stripe_customer_id=customer.id)
        else:
            sub.stripe_customer_id = customer.id

        self.store.save(sub)
        logger.info(f"Created Stripe customer {customer.id} for user {user_id}")
        return customer.id

    def create_checkout_session(
        self,
        user_id: str,
        tier_name: str,
        email: str,
        name: str = "",
        success_url: str | None = None,
        cancel_url: str | None = None,
    ) -> dict[str, str]:
        """Create a Stripe Checkout session.

        Returns:
            Dict with checkout_url and session_id.
        """
        tier = self.tier_manager.get_tier(tier_name)
        if not tier.price_id:
            raise ValueError(f"Tier '{tier_name}' has no price_id configured")

        customer_id = self.create_customer(user_id, email, name)

        session = self._stripe.checkout.Session.create(
            customer=customer_id,
            mode="subscription",
            line_items=[{"price": tier.price_id, "quantity": 1}],
            success_url=success_url or self.success_url,
            cancel_url=cancel_url or self.cancel_url,
            metadata={"user_id": user_id, "tier": tier_name},
            subscription_data={"metadata": {"user_id": user_id, "tier": tier_name}},
            allow_promotion_codes=True,
        )

        logger.info(f"Created checkout session {session.id} for user {user_id}, tier {tier_name}")
        return {"checkout_url": session.url, "session_id": session.id}

    def create_portal_session(
        self,
        user_id: str,
        return_url: str | None = None,
    ) -> dict[str, str]:
        """Create a Stripe Customer Portal session.

        Returns:
            Dict with portal_url.
        """
        sub = self.store.get_by_user(user_id)
        if not sub or not sub.stripe_customer_id:
            raise ValueError(f"No Stripe customer found for user {user_id}")

        session = self._stripe.billing_portal.Session.create(
            customer=sub.stripe_customer_id,
            return_url=return_url or self.portal_return_url,
        )

        return {"portal_url": session.url}

    def handle_webhook(self, payload: bytes, sig_header: str) -> dict[str, Any]:
        """Process a Stripe webhook event.

        Args:
            payload: Raw request body.
            sig_header: Stripe-Signature header value.

        Returns:
            Dict with handling result.
        """
        try:
            event = self._stripe.Webhook.construct_event(
                payload, sig_header, self.webhook_secret,
            )
        except ValueError:
            raise ValueError("Invalid webhook payload")
        except self._stripe.error.SignatureVerificationError:
            raise ValueError("Invalid webhook signature")

        event_type = event["type"]
        data = event["data"]["object"]

        handlers = {
            "checkout.session.completed": self._handle_checkout_completed,
            "customer.subscription.created": self._handle_subscription_updated,
            "customer.subscription.updated": self._handle_subscription_updated,
            "customer.subscription.deleted": self._handle_subscription_deleted,
            "invoice.payment_failed": self._handle_payment_failed,
            "invoice.paid": self._handle_invoice_paid,
        }

        handler = handlers.get(event_type)
        if handler:
            return handler(data)

        logger.info(f"Unhandled webhook event: {event_type}")
        return {"handled": False, "event": event_type}

    def _handle_checkout_completed(self, data: dict) -> dict:
        user_id = data.get("metadata", {}).get("user_id")
        tier = data.get("metadata", {}).get("tier")
        subscription_id = data.get("subscription")
        customer_id = data.get("customer")

        if not user_id:
            return {"handled": False, "error": "Missing user_id"}

        sub = self.store.get_by_user(user_id)
        if sub:
            sub.stripe_subscription_id = subscription_id
            sub.stripe_customer_id = customer_id
            sub.tier = tier or "pro"
            sub.status = SubscriptionStatus.ACTIVE
            sub.updated_at = datetime.utcnow()
        else:
            sub = Subscription(
                user_id=user_id,
                stripe_customer_id=customer_id,
                stripe_subscription_id=subscription_id,
                tier=tier or "pro",
                status=SubscriptionStatus.ACTIVE,
            )

        self.store.save(sub)

        if self._on_checkout:
            self._on_checkout(user_id, tier)

        return {"handled": True, "user_id": user_id, "tier": tier}

    def _handle_subscription_updated(self, data: dict) -> dict:
        subscription_id = data.get("id")
        customer_id = data.get("customer")
        status = data.get("status", "active")

        items = data.get("items", {}).get("data", [])
        price_id = items[0].get("price", {}).get("id") if items else None

        tier_obj = self.tier_manager.tier_for_price(price_id) if price_id else None
        tier = tier_obj.name if tier_obj else "pro"

        sub = self.store.get_by_stripe_subscription(subscription_id)
        if not sub:
            sub = self.store.get_by_stripe_customer(customer_id)
        if not sub:
            return {"handled": False, "error": "Subscription not found"}

        sub.tier = tier
        sub.status = SubscriptionStatus(status) if status in SubscriptionStatus.__members__.values() else SubscriptionStatus.ACTIVE
        sub.cancel_at_period_end = data.get("cancel_at_period_end", False)
        sub.updated_at = datetime.utcnow()

        period_start = data.get("current_period_start")
        period_end = data.get("current_period_end")
        if period_start:
            sub.current_period_start = datetime.fromtimestamp(period_start)
        if period_end:
            sub.current_period_end = datetime.fromtimestamp(period_end)

        self.store.save(sub)

        if self._on_subscription_updated:
            self._on_subscription_updated(sub.user_id, tier, status)

        return {"handled": True, "tier": tier, "status": status}

    def _handle_subscription_deleted(self, data: dict) -> dict:
        subscription_id = data.get("id")
        sub = self.store.get_by_stripe_subscription(subscription_id)

        if not sub:
            return {"handled": False, "error": "Subscription not found"}

        sub.tier = "free"
        sub.status = SubscriptionStatus.CANCELED
        sub.stripe_subscription_id = None
        sub.updated_at = datetime.utcnow()
        self.store.save(sub)

        if self._on_subscription_canceled:
            self._on_subscription_canceled(sub.user_id)

        return {"handled": True, "action": "downgraded_to_free"}

    def _handle_payment_failed(self, data: dict) -> dict:
        customer_id = data.get("customer")
        sub = self.store.get_by_stripe_customer(customer_id)

        if sub:
            sub.status = SubscriptionStatus.PAST_DUE
            sub.updated_at = datetime.utcnow()
            self.store.save(sub)

            if self._on_payment_failed:
                self._on_payment_failed(sub.user_id)

        return {"handled": True, "action": "marked_past_due"}

    def _handle_invoice_paid(self, data: dict) -> dict:
        customer_id = data.get("customer")
        sub = self.store.get_by_stripe_customer(customer_id)

        if sub and sub.status == SubscriptionStatus.PAST_DUE:
            sub.status = SubscriptionStatus.ACTIVE
            sub.updated_at = datetime.utcnow()
            self.store.save(sub)

        return {"handled": True, "action": "invoice_paid"}

    def on_checkout(self, fn: Callable) -> Callable:
        """Decorator to register checkout completion handler."""
        self._on_checkout = fn
        return fn

    def on_subscription_updated(self, fn: Callable) -> Callable:
        """Decorator to register subscription update handler."""
        self._on_subscription_updated = fn
        return fn

    def on_subscription_canceled(self, fn: Callable) -> Callable:
        """Decorator to register cancellation handler."""
        self._on_subscription_canceled = fn
        return fn

    def on_payment_failed(self, fn: Callable) -> Callable:
        """Decorator to register payment failure handler."""
        self._on_payment_failed = fn
        return fn

    def get_status(self, user_id: str) -> dict[str, Any]:
        """Get current subscription status."""
        sub = self.store.get_by_user(user_id)
        if not sub:
            return {
                "tier": "free",
                "status": "active",
                "is_paid": False,
                "current_period_end": None,
                "cancel_at_period_end": False,
            }
        return {
            "tier": sub.tier,
            "status": sub.status,
            "is_paid": sub.is_paid,
            "current_period_start": sub.current_period_start.isoformat() if sub.current_period_start else None,
            "current_period_end": sub.current_period_end.isoformat() if sub.current_period_end else None,
            "cancel_at_period_end": sub.cancel_at_period_end,
        }
