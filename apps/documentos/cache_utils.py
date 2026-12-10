"""Caché de catálogos poco volátiles.

`TipoDocumento`, `Periodo` y `Departamento` se leen en casi todas las vistas
(listados, formularios, paneles). Tienen pocas filas y cambian muy rara vez,
así que se cachean con TTL y se invalidan en las señales de guardado/borrado.

Nota: se cachean listas de instancias (no querysets), por lo que solo son aptas
para renderizado/iteración, NO para asignarlas a `ModelChoiceField.queryset`.

Los resultados vacíos **no** se cachean: así una lectura transitoria sin datos
(contenedor arrancando, BD recién sembrada o reemplazada) no queda servida como
"catálogo vacío" hasta que expire el TTL.
"""

import logging

from django.core.cache import cache

logger = logging.getLogger(__name__)

TIPOS_KEY = 'catalog:tipos_activos'
PERIODOS_KEY = 'catalog:periodos_activos'
DEPARTAMENTOS_KEY = 'catalog:departamentos_activos'
EMPRESAS_KEY = 'catalog:empresas_activas'
TTL = 600  # 10 minutos

NAV_VERSION_KEY = 'nav:menu:ver'
NAV_MENU_TTL_DEFAULT = 120
NOTIF_UNREAD_TTL = 120


# Redis puede estar caído (fallo de red, reinicio, entorno sin Docker). Estas
# operaciones no deben tumbar el comando o la vista que las invoca: se degradan
# con gracia (fail-open), igual que el throttle de login en
# autenticacion/views.py. Si la lectura falla se consulta la BD sin caché; si la
# invalidación falla no hay nada que invalidar de verdad y el TTL de 600s purga
# las entradas obsoletas cuando Redis vuelva.
def _cache_get_seguro(key, por_defecto):
    try:
        return cache.get(key, por_defecto)
    except Exception as exc:
        logger.warning(
            "Caché de catálogos no disponible al leer %s (%s); "
            "se consulta la BD sin caché.", key, exc
        )
        return por_defecto


def _cache_set_seguro(key, valor, ttl):
    try:
        cache.set(key, valor, ttl)
    except Exception as exc:
        logger.warning(
            "Caché de catálogos no disponible al escribir %s (%s); "
            "el resultado no queda cacheado.", key, exc
        )


def _cache_delete_seguro(key):
    try:
        cache.delete(key)
    except Exception as exc:
        logger.warning(
            "Caché de catálogos no disponible al invalidar %s (%s); "
            "se ignora (el TTL la purgará).", key, exc
        )


def tipos_activos():
    data = _cache_get_seguro(TIPOS_KEY, None)
    if not data:
        from .models import TipoDocumento
        data = list(
            TipoDocumento.objects.filter(activo=True).exclude(key='').order_by('codigo')
        )
        if data:
            _cache_set_seguro(TIPOS_KEY, data, TTL)
    return data


def periodos_activos():
    data = _cache_get_seguro(PERIODOS_KEY, None)
    if not data:
        from .models import Periodo
        data = list(Periodo.objects.filter(activo=True))
        if data:
            _cache_set_seguro(PERIODOS_KEY, data, TTL)
    return data


def departamentos_activos():
    data = _cache_get_seguro(DEPARTAMENTOS_KEY, None)
    if not data:
        from .models import Departamento
        data = list(
            Departamento.objects.filter(activo=True)
            .select_related('empresa')
            .order_by('codigo')
        )
        if data:
            _cache_set_seguro(DEPARTAMENTOS_KEY, data, TTL)
    return data


def empresas_activas():
    data = _cache_get_seguro(EMPRESAS_KEY, None)
    if not data:
        from .models import Empresa
        data = list(Empresa.objects.filter(activo=True).order_by('orden', 'nombre'))
        if data:
            _cache_set_seguro(EMPRESAS_KEY, data, TTL)
    return data


def invalidar_tipos():
    _cache_delete_seguro(TIPOS_KEY)


def invalidar_periodos():
    _cache_delete_seguro(PERIODOS_KEY)


def invalidar_departamentos():
    _cache_delete_seguro(DEPARTAMENTOS_KEY)


def invalidar_empresas():
    _cache_delete_seguro(EMPRESAS_KEY)


# ---------------------------------------------------------------------------
# Caché versionado por usuario para las banderas de navegación lateral
# ---------------------------------------------------------------------------

def _nav_menu_ttl() -> int:
    from django.conf import settings

    try:
        return int(getattr(settings, 'NAV_MENU_CACHE_TTL', NAV_MENU_TTL_DEFAULT))
    except (TypeError, ValueError):
        return NAV_MENU_TTL_DEFAULT


def _nav_version() -> int:
    val = _cache_get_seguro(NAV_VERSION_KEY, 1)
    try:
        return int(val)
    except (TypeError, ValueError):
        return 1


def _nav_user_key(usuario_id) -> str:
    return f'nav:menu:v{_nav_version()}:u{usuario_id}'


def obtener_menu_usuario(usuario_id):
    if not usuario_id or _nav_menu_ttl() <= 0:
        return None
    data = _cache_get_seguro(_nav_user_key(usuario_id), None)
    return dict(data) if isinstance(data, dict) else None


def guardar_menu_usuario(usuario_id, flags: dict) -> None:
    ttl = _nav_menu_ttl()
    if not usuario_id or ttl <= 0:
        return
    _cache_set_seguro(_nav_user_key(usuario_id), dict(flags), ttl)


def invalidar_menu_usuario(usuario_id) -> None:
    if not usuario_id:
        return
    _cache_delete_seguro(_nav_user_key(usuario_id))


def invalidar_menu_global() -> None:
    try:
        cache.incr(NAV_VERSION_KEY)
    except ValueError:
        _cache_set_seguro(NAV_VERSION_KEY, _nav_version() + 1, None)
    except Exception as exc:
        logger.warning(
            'Caché de navegación no disponible al incrementar %s (%s); se ignora.',
            NAV_VERSION_KEY, exc,
        )


# ---------------------------------------------------------------------------
# Caché fail-open del contador de notificaciones no leídas (Lote 3)
# ---------------------------------------------------------------------------

def _notif_unread_key(usuario_id) -> str:
    return f'notif:unread:u{usuario_id}'


def obtener_conteo_notificaciones(usuario_id):
    if not usuario_id:
        return None
    valor = _cache_get_seguro(_notif_unread_key(usuario_id), None)
    if isinstance(valor, int) and not isinstance(valor, bool) and valor >= 0:
        return valor
    return None


def guardar_conteo_notificaciones(usuario_id, conteo: int) -> None:
    if not usuario_id:
        return
    _cache_set_seguro(_notif_unread_key(usuario_id), max(0, int(conteo)), NOTIF_UNREAD_TTL)


def invalidar_conteo_notificaciones(usuario_id) -> None:
    if not usuario_id:
        return
    _cache_delete_seguro(_notif_unread_key(usuario_id))
