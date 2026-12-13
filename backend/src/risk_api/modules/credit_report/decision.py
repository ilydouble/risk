from decimal import Decimal


def suggest_credit_limit(
    demand: Decimal | int | None,
    debt_capacity: Decimal | int | None,
    policy_limit: Decimal | int | None,
    currency: str,
) -> dict:
    """Apply calculated loan caps in a common currency, preserving unavailable inputs."""
    limits = {
        "资金需求上限": demand,
        "偿债能力上限": debt_capacity,
        "贷款方政策上限": policy_limit,
    }
    missing = [key for key, value in limits.items() if value is None]
    if missing:
        return {"status": "资料不足", "creditLimit": None, "missing": missing}
    present = {key: Decimal(value) for key, value in limits.items() if value is not None}
    if any(not value.is_finite() or value < 0 for value in present.values()):
        raise ValueError("额度上限须为非负有限金额")
    limit = min(present.values())
    return {
        "status": "已测算",
        "creditLimit": {
            "amount": str(limit), "currency": currency,
            "constraint": "、".join(key for key, value in present.items() if value == limit),
        },
        "missing": [],
    }
