"""Analysis at a declared fact grain, independently of the displayed join grain."""

from decimal import Decimal, InvalidOperation

from app.domain.entity_registry.relations import record_key


def sum_at_fact_grain(payload, *, grain_fields, value_field, unit_field=None, unit_code=None):
    """Unit comes from governed rows or the admitted capability's metric contract."""
    if not grain_fields or len(set(grain_fields)) != len(grain_fields):
        raise ValueError("MEASURE_FACT_GRAIN_REQUIRED")
    if bool(unit_field) == bool(unit_code):
        raise ValueError("MEASURE_UNIT_AMBIGUOUS")
    facts, units = {}, set()
    for row in payload.records:
        key = record_key(row.values, grain_fields)
        value = row.values.get(value_field)
        unit = row.values.get(unit_field) if unit_field else unit_code
        if (
            not isinstance(value, (int, float, Decimal, str))
            or isinstance(value, bool)
            or not isinstance(unit, str)
            or not unit.strip()
        ):
            raise ValueError("MEASURE_VALUE_OR_UNIT_UNKNOWN")
        try:
            quantity = Decimal(str(value))
        except InvalidOperation:
            raise ValueError("MEASURE_VALUE_OR_UNIT_UNKNOWN") from None
        if not quantity.is_finite():
            raise ValueError("MEASURE_VALUE_OR_UNIT_UNKNOWN")
        fact = (quantity, unit)
        if key in facts and facts[key] != fact:
            raise ValueError("MEASURE_FACT_CONFLICT")
        facts[key] = fact
        units.add(unit)
    if len(units) != 1:
        raise ValueError("MEASURE_UNIT_AMBIGUOUS")
    return sum((value for value, _ in facts.values()), Decimal(0)), next(iter(units))
