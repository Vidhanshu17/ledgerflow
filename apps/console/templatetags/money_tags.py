from django import template

from apps.common.money import cents_to_display

register = template.Library()


@register.filter
def cents(value, currency: str = "USD") -> str:
    try:
        return cents_to_display(int(value), currency)
    except (TypeError, ValueError):
        return "$0.00"
