"""Servicio de presencia de usuarios y aviso de mantenimiento en vivo sobre Redis.

Todas las operaciones son *fail-open*: si Redis no está disponible, nunca
rompen la petición ni realizan consultas SQL a PostgreSQL.
"""

from __future__ import annotations

import logging
import math
import time
from typing import Iterable

from django.core.cache import cache

logger = logging.getLogger(__name__)

UMBRAL_CONECTADO_SEG = 300  # 5 minutos
UMBRAL_AUSENTE_SEG = 1200  # 20 minutos
TTL_PRESENCIA_SEG = UMBRAL_AUSENTE_SEG + 60  # 1260 s
THROTTLE_MIDDLEWARE_SEG = 60

_PREFIJO_PRESENCIA = 'polidoc:presencia:u:'
_CLAVE_MANTENIMIENTO = 'polidoc:mantenimiento:aviso'

NIVELES_MANTENIMIENTO = ('warning', 'danger', 'info')
MENSAJE_MANTENIMIENTO_DEFAULT = (
    'Actualización programada en breve. Guarda tus cambios y borradores.'
)
MAX_LEN_MENSAJE_MANTENIMIENTO = 240
MIN_DURACION_MANTENIMIENTO = 5
MAX_DURACION_MANTENIMIENTO = 240


def _clave_presencia(usuario_id: int) -> str:
    return f'{_PREFIJO_PRESENCIA}{int(usuario_id)}'


def _estado_desconectado() -> dict:
    return {
        'estado': 'desconectado',
        'etiqueta': 'Desconectado',
        'seccion': '',
        'hace_minutos': None,
        'en_edicion': False,
    }


def etiqueta_seccion(path: str) -> str:
    """Traduce una ruta a una etiqueta corta sin exponer IDs ni títulos."""
    p = (path or '').strip()
    if not p.startswith('/'):
        return 'En el sistema'

    if '/editar-borrador/' in p or '/modificar/' in p:
        return 'Editando DPR' if 'descripcion_procesos' in p else 'Editando documento'
    if '/documentos/nuevo/' in p or '/crear/' in p:
        return 'Creando documento'
    if '/editar/' in p and '/documentos/' in p:
        return 'Editando documento'
    if '/documentos/descripcion_procesos/' in p:
        return 'En DPR'
    if '/documentos/indicadores/' in p:
        return 'Indicadores'
    if '/documentos/contexto/' in p:
        return 'Contexto Anual'
    if '/documentos/lista-maestra/' in p:
        return 'Lista Maestra'
    if '/documentos/registros/' in p:
        return 'Formularios / Registros'
    if '/documentos/minutas/' in p:
        return 'Minutas'
    if '/documentos/' in p:
        return 'Documentos'
    if p.startswith('/inicio/'):
        return 'Panel principal'
    if p.startswith('/usuarios/'):
        return 'Gestión de usuarios'
    if p.startswith('/perfil/'):
        return 'Mi perfil'
    return 'En el sistema'


def registrar_presencia(
    usuario_id: int,
    *,
    path: str = '',
    idle_segundos: int | None = None,
    forzar: bool = False,
    ahora: float | None = None,
) -> None:
    """Actualiza la presencia del usuario en caché con *throttle* opcional."""
    try:
        uid = int(usuario_id)
    except (TypeError, ValueError):
        return
    if uid <= 0:
        return

    now = time.time() if ahora is None else float(ahora)
    key = _clave_presencia(uid)

    try:
        prev = cache.get(key)
        prev_seccion = prev.get('seccion') if isinstance(prev, dict) else 'En el sistema'
        seccion = etiqueta_seccion(path) if path else str(prev_seccion or 'En el sistema')

        if idle_segundos is None:
            if (
                not forzar
                and isinstance(prev, dict)
                and (now - float(prev.get('ts', 0))) < THROTTLE_MIDDLEWARE_SEG
                and prev.get('seccion') == seccion
                and (now - float(prev.get('actividad_ts', 0))) < THROTTLE_MIDDLEWARE_SEG
            ):
                return
            actividad_ts = now
        else:
            idle_clamped = max(0, min(int(idle_segundos), 86400))
            actividad_ts = now - idle_clamped

        cache.set(
            key,
            {
                'ts': now,
                'actividad_ts': actividad_ts,
                'seccion': seccion,
            },
            timeout=TTL_PRESENCIA_SEG,
        )
    except Exception:  # noqa: BLE001 - presencia nunca debe romper la petición
        logger.debug('No se pudo registrar presencia de usuario %s', uid, exc_info=True)


def limpiar_presencia(usuario_id: int) -> None:
    """Elimina la presencia del usuario (ej. al cerrar sesión)."""
    try:
        uid = int(usuario_id)
    except (TypeError, ValueError):
        return
    if uid <= 0:
        return

    try:
        cache.delete(_clave_presencia(uid))
    except Exception:  # noqa: BLE001
        logger.debug('No se pudo limpiar presencia de usuario %s', uid, exc_info=True)


def obtener_presencia_lote(
    user_ids: Iterable[int],
    *,
    ahora: float | None = None,
) -> dict[int, dict]:
    """Obtiene el estado de presencia de varios usuarios en 1 sola lectura de caché."""
    ids = []
    vistos = set()
    for raw_id in user_ids:
        try:
            uid = int(raw_id)
        except (TypeError, ValueError):
            continue
        if uid > 0 and uid not in vistos:
            vistos.add(uid)
            ids.append(uid)

    if not ids:
        return {}

    keys = [_clave_presencia(uid) for uid in ids]
    try:
        raw = cache.get_many(keys)
    except Exception:  # noqa: BLE001
        logger.debug('No se pudo leer presencia en lote', exc_info=True)
        raw = {}

    now = time.time() if ahora is None else float(ahora)
    resultado: dict[int, dict] = {}
    for uid, key in zip(ids, keys):
        data = raw.get(key)
        if not isinstance(data, dict):
            resultado[uid] = _estado_desconectado()
            continue

        try:
            ts = float(data.get('ts', 0))
            actividad_ts = float(data.get('actividad_ts', ts))
        except (TypeError, ValueError):
            resultado[uid] = _estado_desconectado()
            continue

        if (now - ts) > UMBRAL_AUSENTE_SEG:
            resultado[uid] = _estado_desconectado()
            continue

        delta_act = max(0.0, now - actividad_ts)
        seccion = str(data.get('seccion') or 'En el sistema')
        en_edicion = seccion.startswith(('Editando', 'Creando'))
        if delta_act <= UMBRAL_CONECTADO_SEG:
            estado = 'conectado'
            etiqueta = 'Conectado'
        else:
            estado = 'ausente'
            etiqueta = 'Ausente'

        resultado[uid] = {
            'estado': estado,
            'etiqueta': etiqueta,
            'seccion': seccion,
            'hace_minutos': int(delta_act // 60),
            'en_edicion': en_edicion,
        }

    return resultado


def resumen_presencia(
    user_ids: Iterable[int],
    *,
    ahora: float | None = None,
) -> dict:
    """Agrega conteos e IDs por estado de presencia en 1 sola lectura de caché."""
    lote = obtener_presencia_lote(user_ids, ahora=ahora)
    conectados: list[int] = []
    ausentes: list[int] = []
    desconectados = 0
    editando = 0

    for uid, info in lote.items():
        if info['estado'] == 'conectado':
            conectados.append(uid)
            if info['en_edicion']:
                editando += 1
        elif info['estado'] == 'ausente':
            ausentes.append(uid)
            if info['en_edicion']:
                editando += 1
        else:
            desconectados += 1

    return {
        'conectados': len(conectados),
        'ausentes': len(ausentes),
        'desconectados': desconectados,
        'editando': editando,
        'por_estado': {
            'conectado': conectados,
            'ausente': ausentes,
        },
    }


def obtener_aviso_mantenimiento(*, ahora: float | None = None) -> dict | None:
    """Devuelve el aviso de mantenimiento vigente o ``None`` si no existe/expiró."""
    try:
        data = cache.get(_CLAVE_MANTENIMIENTO)
    except Exception:  # noqa: BLE001
        logger.debug('No se pudo leer aviso de mantenimiento', exc_info=True)
        return None

    if not isinstance(data, dict) or not data.get('activo'):
        return None

    now = time.time() if ahora is None else float(ahora)
    expira_en = data.get('expira_en')
    minutos_restantes = None
    if expira_en is not None:
        try:
            exp_ts = float(expira_en)
        except (TypeError, ValueError):
            exp_ts = 0.0
        if now >= exp_ts:
            desactivar_aviso_mantenimiento()
            return None
        minutos_restantes = max(1, int((exp_ts - now + 59) // 60))

    cuenta_fin_en = data.get('cuenta_fin_en', expira_en)
    segundos_restantes = None
    if cuenta_fin_en is not None:
        try:
            cuenta_ts = float(cuenta_fin_en)
        except (TypeError, ValueError):
            cuenta_ts = 0.0
        segundos_restantes = max(0, int(math.ceil(cuenta_ts - now)))

    nivel = str(data.get('nivel') or 'warning')
    if nivel not in NIVELES_MANTENIMIENTO:
        nivel = 'warning'

    return {
        'activo': True,
        'mensaje': str(data.get('mensaje') or MENSAJE_MANTENIMIENTO_DEFAULT),
        'nivel': nivel,
        'activado_por': str(data.get('activado_por') or ''),
        'activado_en': data.get('activado_en'),
        'expira_en': expira_en,
        'cuenta_fin_en': cuenta_fin_en,
        'minutos_restantes': minutos_restantes,
        'segundos_restantes': segundos_restantes,
    }


def activar_aviso_mantenimiento(
    mensaje: str,
    *,
    minutos_duracion: int = 30,
    cuenta_regresiva_min: int | None = None,
    nivel: str = 'warning',
    activado_por: str = '',
    ahora: float | None = None,
) -> dict | None:
    """Activa o actualiza el banner global de mantenimiento en Redis."""
    mensaje_str = mensaje if isinstance(mensaje, str) else ''
    texto = ' '.join(mensaje_str.split())[:MAX_LEN_MENSAJE_MANTENIMIENTO]
    if not texto:
        texto = MENSAJE_MANTENIMIENTO_DEFAULT

    nivel_norm = nivel.strip().lower() if isinstance(nivel, str) else 'warning'
    if nivel_norm not in NIVELES_MANTENIMIENTO:
        nivel_norm = 'warning'

    if isinstance(minutos_duracion, bool):
        minutos = 30
    else:
        try:
            minutos = int(minutos_duracion)
        except (TypeError, ValueError, OverflowError):
            minutos = 30
    minutos = max(MIN_DURACION_MANTENIMIENTO, min(minutos, MAX_DURACION_MANTENIMIENTO))

    now = time.time() if ahora is None else float(ahora)
    ttl = minutos * 60
    cuenta_seg = ttl
    if cuenta_regresiva_min is not None and not isinstance(cuenta_regresiva_min, bool):
        try:
            cuenta_min = int(cuenta_regresiva_min)
        except (TypeError, ValueError, OverflowError):
            cuenta_min = None
        if cuenta_min is not None:
            cuenta_seg = max(0, min(cuenta_min, minutos)) * 60

    payload = {
        'activo': True,
        'mensaje': texto,
        'nivel': nivel_norm,
        'activado_por': str(activado_por or '')[:120],
        'activado_en': now,
        'expira_en': now + ttl,
        'cuenta_fin_en': now + cuenta_seg,
        'minutos_restantes': minutos,
        'segundos_restantes': cuenta_seg,
    }

    try:
        cache.set(_CLAVE_MANTENIMIENTO, payload, timeout=ttl)
    except Exception:  # noqa: BLE001
        logger.warning('No se pudo activar aviso de mantenimiento en caché', exc_info=True)
        return None
    return payload


def desactivar_aviso_mantenimiento() -> bool:
    """Desactiva el banner global de mantenimiento."""
    try:
        cache.delete(_CLAVE_MANTENIMIENTO)
        return True
    except Exception:  # noqa: BLE001
        logger.debug('No se pudo desactivar aviso de mantenimiento', exc_info=True)
        return False
