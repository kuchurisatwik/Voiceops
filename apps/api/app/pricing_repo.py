"""Resolve the effective PricingConfig for a tenant from provider_configs.

Resolution order (ADR-0005):
  1. The tenant's own effective override row (organization_id = org).
  2. The platform default effective row (organization_id IS NULL).
  3. The code default ``DEFAULT_PRICING`` (last-resort fallback).

"Effective" means ``effective_to`` is null or in the future. This keeps pricing
as data — rates change without a code deploy, and historical rows are retained.

The full rate set is stored as a single row with ``provider = 'pricing'`` whose
``pricing_json`` is the serialized ``PricingConfig`` bundle.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models import ProviderConfig
from app.pricing import DEFAULT_PRICING, PricingConfig

PRICING_PROVIDER_KEY = "pricing"


def _effective(query, now: datetime):
    return query.filter(
        or_(ProviderConfig.effective_to.is_(None), ProviderConfig.effective_to > now)
    )


def default_pricing() -> PricingConfig:
    """Built-in defaults with any APP_PRICING_* environment overrides applied."""
    from app.config import get_settings

    try:
        overrides = get_settings().pricing_overrides()
    except Exception:  # noqa: BLE001 - settings must never break pricing
        overrides = {}
    return DEFAULT_PRICING.with_overrides(**overrides) if overrides else DEFAULT_PRICING


def load_pricing(db: Session, organization_id: str | None, *, now: datetime | None = None) -> PricingConfig:
    """Return the effective PricingConfig for ``organization_id``.

    Falls back to the platform default row, then to ``DEFAULT_PRICING``.
    """
    now = now or datetime.now(UTC)

    if organization_id is not None:
        row = (
            _effective(
                db.query(ProviderConfig).filter(
                    ProviderConfig.provider == PRICING_PROVIDER_KEY,
                    ProviderConfig.organization_id == organization_id,
                ),
                now,
            )
            .order_by(ProviderConfig.effective_from.desc())
            .first()
        )
        if row is not None:
            return PricingConfig.from_dict(json.loads(row.pricing_json))

    default_row = (
        _effective(
            db.query(ProviderConfig).filter(
                ProviderConfig.provider == PRICING_PROVIDER_KEY,
                ProviderConfig.organization_id.is_(None),
            ),
            now,
        )
        .order_by(ProviderConfig.effective_from.desc())
        .first()
    )
    if default_row is not None:
        return PricingConfig.from_dict(json.loads(default_row.pricing_json))

    return default_pricing()


def save_pricing(
    db: Session,
    pricing: PricingConfig,
    *,
    organization_id: str | None = None,
    provider: str = PRICING_PROVIDER_KEY,
) -> ProviderConfig:
    """Persist a rate set (platform default when organization_id is None)."""
    row = ProviderConfig(
        organization_id=organization_id,
        provider=provider,
        pricing_json=json.dumps(pricing.to_dict()),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row
