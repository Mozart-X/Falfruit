from django import template

register = template.Library()


@register.filter(name="first_word")
def first_word(value):
    """Return the first whitespace-separated token of *value*.

    Handles the common case where users typed their full name into the
    first_name field. `'Avishek Chaulagain'|first_word` -> `'Avishek'`.
    """
    if value in (None, ""):
        return ""
    text = str(value).strip()
    if not text:
        return ""
    return text.split()[0]
