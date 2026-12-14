"""Verified model pricing registry and decimal cost estimation for AI usage analytics.

Pricing verification notes (verified 2026-12-14):
- OpenRouter `meta-llama/llama-3.1-8b-instruct`: $0.02 / 1M input, $0.04 / 1M output (source: openrouter.ai).
- OpenRouter `:free` catalog variants explicitly verified as zero-cost tier (`meta-llama/llama-3.1-8b-instruct:free`,
  `openrouter/free`; source: openrouter.ai free models documentation). Note: `:free` suffix is NOT matched by wildcard
  for unknown models.
- Groq (`llama-3.3-70b-versatile`): current official Groq docs (`console.groq.com/docs/models`) list enterprise/custom
  pricing without a fixed self-serve rate card, so paid Groq models intentionally return `cost_status='unavailable'`
  rather than relying on unverified third-party rates.
- Deterministic test provider (`test`): explicitly marked `zero_free_tier` with `pricing_version='test-deterministic-v1'`
  and should remain distinct from production provider traffic.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from app.models.ai_usage_event import AICostStatus, AIUsageSource

ONE_MILLION = Decimal("1000000")
COST_QUANT = Decimal("0.00000001")


@dataclass(frozen=True)
class ModelPricingRule:
    provider: str
    model_name: str
    input_price_per_1m_tokens: Decimal
    output_price_per_1m_tokens: Decimal
    cost_status: str
    pricing_version: str
    pricing_effective_at: datetime
    source_note: str


@dataclass(frozen=True)
class CostCalculationResult:
    estimated_cost_usd: Decimal | None
    currency: str
    input_price_per_1m_tokens: Decimal | None
    output_price_per_1m_tokens: Decimal | None
    cost_status: str
    pricing_version: str | None
    pricing_effective_at: datetime | None


VERIFIED_EFFECTIVE_AT = datetime(2026, 12, 14, 0, 0, tzinfo=timezone.utc)

# Keyed strictly by (normalized_provider, normalized_model_name).
# Unknown models are intentionally absent so they resolve to cost_status='unavailable'.
MODEL_PRICING_SCHEDULE: dict[tuple[str, str], ModelPricingRule] = {
    ("openrouter", "meta-llama/llama-3.1-8b-instruct"): ModelPricingRule(
        provider="openrouter",
        model_name="meta-llama/llama-3.1-8b-instruct",
        input_price_per_1m_tokens=Decimal("0.020000"),
        output_price_per_1m_tokens=Decimal("0.040000"),
        cost_status=AICostStatus.ESTIMATED,
        pricing_version="openrouter-2026-12-14",
        pricing_effective_at=VERIFIED_EFFECTIVE_AT,
        source_note="Verified from openrouter.ai (2026-12-14)",
    ),
    ("openrouter", "meta-llama/llama-3.1-8b-instruct:free"): ModelPricingRule(
        provider="openrouter",
        model_name="meta-llama/llama-3.1-8b-instruct:free",
        input_price_per_1m_tokens=Decimal("0.000000"),
        output_price_per_1m_tokens=Decimal("0.000000"),
        cost_status=AICostStatus.ZERO_FREE_TIER,
        pricing_version="openrouter-free-2026-12-14",
        pricing_effective_at=VERIFIED_EFFECTIVE_AT,
        source_note="Verified OpenRouter free-tier catalog entry (2026-12-14)",
    ),
    ("openrouter", "openrouter/free"): ModelPricingRule(
        provider="openrouter",
        model_name="openrouter/free",
        input_price_per_1m_tokens=Decimal("0.000000"),
        output_price_per_1m_tokens=Decimal("0.000000"),
        cost_status=AICostStatus.ZERO_FREE_TIER,
        pricing_version="openrouter-free-2026-12-14",
        pricing_effective_at=VERIFIED_EFFECTIVE_AT,
        source_note="Verified OpenRouter free router (2026-12-14)",
    ),
}

TEST_PRICING_RULE = ModelPricingRule(
    provider="test",
    model_name="*",
    input_price_per_1m_tokens=Decimal("0.000000"),
    output_price_per_1m_tokens=Decimal("0.000000"),
    cost_status=AICostStatus.ZERO_FREE_TIER,
    pricing_version="test-deterministic-v1",
    pricing_effective_at=VERIFIED_EFFECTIVE_AT,
    source_note="Non-billable deterministic test provider",
)


def lookup_pricing_rule(provider: str, model_name: str) -> ModelPricingRule | None:
    """Resolve an exact verified pricing rule without guessing or wildcard-matching ':free'."""
    norm_provider = (provider or "").strip().lower()
    norm_model = (model_name or "").strip().lower()
    if norm_provider == "test":
        return TEST_PRICING_RULE
    return MODEL_PRICING_SCHEDULE.get((norm_provider, norm_model))


def calculate_estimated_cost(
    *,
    provider: str,
    model_name: str,
    input_tokens: int | None,
    output_tokens: int | None,
    usage_source: str,
) -> CostCalculationResult:
    """Compute decimal estimated cost only when pricing and required token counts are known."""
    rule = lookup_pricing_rule(provider, model_name)
    if rule is None:
        return CostCalculationResult(
            estimated_cost_usd=None,
            currency="USD",
            input_price_per_1m_tokens=None,
            output_price_per_1m_tokens=None,
            cost_status=AICostStatus.UNAVAILABLE,
            pricing_version=None,
            pricing_effective_at=None,
        )

    if usage_source != AIUsageSource.PROVIDER_REPORTED or input_tokens is None or output_tokens is None:
        return CostCalculationResult(
            estimated_cost_usd=None,
            currency="USD",
            input_price_per_1m_tokens=rule.input_price_per_1m_tokens,
            output_price_per_1m_tokens=rule.output_price_per_1m_tokens,
            cost_status=AICostStatus.UNAVAILABLE,
            pricing_version=rule.pricing_version,
            pricing_effective_at=rule.pricing_effective_at,
        )

    input_cost = (Decimal(input_tokens) / ONE_MILLION) * rule.input_price_per_1m_tokens
    output_cost = (Decimal(output_tokens) / ONE_MILLION) * rule.output_price_per_1m_tokens
    total_cost = (input_cost + output_cost).quantize(COST_QUANT, rounding=ROUND_HALF_UP)

    return CostCalculationResult(
        estimated_cost_usd=total_cost,
        currency="USD",
        input_price_per_1m_tokens=rule.input_price_per_1m_tokens,
        output_price_per_1m_tokens=rule.output_price_per_1m_tokens,
        cost_status=rule.cost_status,
        pricing_version=rule.pricing_version,
        pricing_effective_at=rule.pricing_effective_at,
    )
