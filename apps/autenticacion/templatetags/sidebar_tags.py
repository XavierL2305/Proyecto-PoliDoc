"""Template tags de apoyo para el renderizado de la barra lateral."""
from django import template

from autenticacion.services.sidebar_nav import (
    construir_sidebar,
    obtener_preferencias_usuario,
)

register = template.Library()


@register.simple_tag(takes_context=True)
def obtener_sidebar_nav(context):
    """Devuelve ``sidebar_nav`` del contexto o lo construye como respaldo."""
    nav = context.get('sidebar_nav')
    if isinstance(nav, dict) and 'grupos' in nav and 'fijos' in nav:
        return nav

    request = context.get('request')
    usuario = context.get('user') or (
        getattr(request, 'user', None) if request is not None else None
    )
    match = getattr(request, 'resolver_match', None) if request is not None else None
    url_name = (getattr(match, 'url_name', '') or '')
    estilo, acordeon = obtener_preferencias_usuario(usuario)
    return construir_sidebar(
        usuario,
        url_name,
        context,
        estilo=estilo,
        acordeon=acordeon,
    )
