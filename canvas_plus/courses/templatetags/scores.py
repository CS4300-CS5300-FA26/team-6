"""Template filters for showing Canvas scores."""
from django import template

register = template.Library()


@register.filter
def score(value):
    """Show a score the way Canvas does: up to two decimals, no trailing zeros."""
    if value is None or value == "":
        return value
    try:
        text = f"{float(value):.2f}"
    except (TypeError, ValueError):
        return value
    return text.rstrip("0").rstrip(".")


@register.filter
def exact(value):
    """A number exactly as kept, like 10.6667, for a slider or box that sends it back.

    The score filter rounds for reading; a slider drawn at a rounded 10.67 would send back
    more than the 10.6667 the server allows, and every later click would be refused.
    """
    return repr(float(value)).removesuffix(".0")
