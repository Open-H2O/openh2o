# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Helpers for the page head: the title a shared link shows, and the image's full address.

``{% capture as name %}...{% endcapture %}`` renders what it wraps once and keeps the
result in the context, so a layout can print its title block in ``<title>`` and again in
the ``og:title`` tag (a block cannot be rendered twice). A ``{% block %}`` inside it is
still overridden by a child template, because the capture keeps its contents in
``nodelist``, which Django searches for blocks.

``{% absolute_static "img/social.png" %}`` gives a static file's full address on this
site (scheme and host from the request), which link previews need; without a request it
gives the plain static path.
"""
from django import template
from django.templatetags.static import static

register = template.Library()


class CaptureNode(template.Node):
    child_nodelists = ("nodelist",)

    def __init__(self, nodelist, name):
        self.nodelist = nodelist
        self.name = name

    def render(self, context):
        context[self.name] = self.nodelist.render(context).strip()
        return ""


@register.tag
def capture(parser, token):
    bits = token.split_contents()
    if len(bits) != 3 or bits[1] != "as":
        raise template.TemplateSyntaxError("Usage: {% capture as name %}...{% endcapture %}")
    nodelist = parser.parse(("endcapture",))
    parser.delete_first_token()
    return CaptureNode(nodelist, bits[2])


@register.simple_tag(takes_context=True)
def absolute_static(context, path):
    url = static(path)
    request = context.get("request")
    return request.build_absolute_uri(url) if request is not None else url
