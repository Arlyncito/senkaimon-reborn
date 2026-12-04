import json

from django import template
from django.utils.safestring import mark_safe


register = template.Library()

_JSON_LD_ESCAPES = {
    ord(">"): "\\u003E",
    ord("<"): "\\u003C",
    ord("&"): "\\u0026",
}


@register.filter(is_safe=True)
def json_ld(value):
    if not value:
        return ""
    serialized = json.dumps(value, ensure_ascii=False).translate(_JSON_LD_ESCAPES)
    return mark_safe(f'<script type="application/ld+json">{serialized}</script>')
