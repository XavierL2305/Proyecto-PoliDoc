"""Servicio de configuración, cuotas, privacidad y métricas de IA (Gemini)."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.core.cache import cache
from django.db import OperationalError, ProgrammingError
from django.db.models import Count, Q, Sum
from django.utils import timezone

logger = logging.getLogger(__name__)

CACHE_KEY_CONFIG_IA = 'polidoc:config_ia:v1'
CACHE_TTL_SECONDS = 300

ROLES_IA_OPCIONES: tuple[tuple[str, str], ...] = (
    ('administrador', 'Administrador'),
    ('jefe_departamento', 'Jefe de Departamento'),
    ('coordinador', 'Coordinador'),
    ('trabajador', 'Trabajador'),
)

MODELOS_RECOMENDADOS: tuple[dict[str, str], ...] = (
    {
        'id': 'gemini-4-hydrogen',
        'etiqueta': 'Gemini 4 Hydrogen (Recomendado · equilibrado)',
        'categoria': 'equilibrado',
        'descripcion': 'Balance óptimo de velocidad, costo y análisis ISO 9001.',
    },
    {
        'id': 'gemini-3.5-flash-lite',
        'etiqueta': 'Gemini 3.5 Flash-Lite (Más rápido y económico)',
        'categoria': 'economico',
        'descripcion': 'Ideal como respaldo o para consultas rápidas de alto volumen.',
    },
    {
        'id': 'gemini-4-neon',
        'etiqueta': 'Gemini 4 Neon (Alta capacidad / Briefing 9.3)',
        'categoria': 'avanzado',
        'descripcion': 'Mayor profundidad analítica para cruces ejecutivos y auditorías.',
    },
    {
        'id': 'gemini-4-carbon',
        'etiqueta': 'Gemini 4 Carbon (Razonamiento máximo)',
        'categoria': 'avanzado',
        'descripcion': 'Máxima capacidad de razonamiento complejo.',
    },
    {
        'id': 'gemini-3.1-flash-lite',
        'etiqueta': 'Gemini 3.1 Flash-Lite (Ligero)',
        'categoria': 'economico',
        'descripcion': 'Modelo compacto de baja latencia.',
    },
)

_PATRON_MODELO_ID = re.compile(r'^[a-zA-Z0-9._-]{3,100}$')
_PREFIJOS_MODELO_VALIDOS: tuple[str, ...] = ('gemini-', 'gemma-')
_SUBCADENAS_MODELO_BLOQUEADAS: tuple[str, ...] = (
    'embedding',
    'imagen',
    'image',
    'lyria',
    'tts',
    'transcribe',
    'veo',
    'genie',
    'aqa',
    'bison',
    'gecko',
    'nano-banana',
    'omni',
    'decision',
    'deep-research',
    'antigravity',
    'gemini-1.0',
    'gemini-1.5',
    'gemini-2.0',
    'gemini-2.5',
    'gemini-4-argon',
)

_CAMPOS_AUDITORIA_CONFIG: tuple[str, ...] = (
    'ia_habilitada',
    'resumen_habilitado',
    'asesor_dpr_habilitado',
    'asesor_contexto_habilitado',
    'briefing_direccion_habilitado',
    'chat_asesor_habilitado',
    'modelo_principal',
    'modelo_fallback',
    'modelo_avanzado',
    'temperatura',
    'max_tokens',
    'reintentos',
    'max_mb_archivo',
    'cuota_trabajador',
    'cuota_coordinador',
    'cuota_jefe',
    'cuota_estrategico',
    'cuota_administrador',
    'tope_global_diario',
    'roles_chat_permitidos',
    'permitir_confidencial',
    'contexto_institucional',
)


@dataclass(frozen=True)
class ConfigIAEfectiva:
    """Instantánea efectiva de la configuración IA (BD o settings)."""

    origen: str
    ia_habilitada: bool
    resumen_habilitado: bool
    asesor_dpr_habilitado: bool
    asesor_contexto_habilitado: bool
    briefing_direccion_habilitado: bool
    chat_asesor_habilitado: bool
    modelo_principal: str
    modelo_fallback: str
    modelo_avanzado: str
    temperatura: Decimal
    max_tokens: int
    reintentos: int
    max_mb_archivo: int
    cuota_trabajador: int
    cuota_coordinador: int
    cuota_jefe: int
    cuota_estrategico: int
    cuota_administrador: int
    tope_global_diario: int
    roles_chat_permitidos: tuple[str, ...]
    permitir_confidencial: bool
    contexto_institucional: str
    modelos_cacheados: tuple[str, ...]
    modelos_actualizados_en: datetime | None
    tiene_key: bool
    key_prefijo: str
    actualizado_en: datetime | None
    actualizado_por_nombre: str


def _clasificar_api_key(key: str) -> tuple[bool, str]:
    key_limpia = (key or '').strip()
    if not key_limpia:
        return False, 'vacía'
    if key_limpia.startswith('AQ.'):
        return True, 'AQ. (Auth key de AI Studio — formato nuevo, válido)'
    if key_limpia.startswith('AIza'):
        return True, 'AIza (Standard key — formato antiguo, en desuso)'
    return True, 'desconocido (verifica que sea una API key de AI Studio)'


def es_modelo_texto_compatible(model_id: str) -> bool:
    """True si ``model_id`` es un modelo de texto/multimodal válido para generación."""
    limpio = (model_id or '').strip()
    if not limpio or not _PATRON_MODELO_ID.match(limpio):
        return False
    lower = limpio.lower()
    if not lower.startswith(_PREFIJOS_MODELO_VALIDOS):
        return False
    return not any(bloqueada in lower for bloqueada in _SUBCADENAS_MODELO_BLOQUEADAS)


def validar_modelo_id(
    model_id: str,
    *,
    permitir_vacio: bool = False,
) -> tuple[bool, str]:
    """Valida un identificador de modelo Gemini/Gemma ingresado o seleccionado."""
    limpio = (model_id or '').strip()
    if not limpio:
        if permitir_vacio:
            return True, ''
        return False, 'Debes indicar un identificador de modelo válido.'
    if not _PATRON_MODELO_ID.match(limpio):
        return False, (
            'El ID de modelo solo puede contener letras, números, puntos, '
            'guiones y guiones bajos (3 a 100 caracteres).'
        )
    lower = limpio.lower()
    if not lower.startswith(_PREFIJOS_MODELO_VALIDOS):
        return False, 'Solo se permiten modelos Gemini o Gemma (prefijo gemini- o gemma-).'
    for bloqueada in _SUBCADENAS_MODELO_BLOQUEADAS:
        if bloqueada in lower:
            return False, (
                f'El modelo "{limpio}" no es compatible para generación de texto '
                f'o está obsoleto (coincide con "{bloqueada}").'
            )
    return True, ''


def invalidar_cache_configuracion_ia() -> None:
    """Elimina la caché de la configuración IA."""
    try:
        cache.delete(CACHE_KEY_CONFIG_IA)
    except Exception as exc:  # pragma: no cover - defensivo si cache cae
        logger.warning('No se pudo invalidar caché de ConfiguracionIA: %s', exc)


def _defaults_desde_settings() -> dict[str, Any]:
    """Valores por defecto leídos dinámicamente desde ``django.conf.settings``."""
    modelo_default = (getattr(settings, 'GEMINI_MODEL', '') or 'gemini-4-hydrogen').strip()
    fallback_default = (getattr(settings, 'GEMINI_MODEL_FALLBACK', '') or '').strip()
    limite_default = int(getattr(settings, 'IA_RESUMEN_LIMITE_DIARIO', 20) or 0)
    return {
        'ia_habilitada': bool(getattr(settings, 'IA_RESUMEN_HABILITADO', False)),
        'resumen_habilitado': True,
        'asesor_dpr_habilitado': False,
        'asesor_contexto_habilitado': False,
        'briefing_direccion_habilitado': False,
        'chat_asesor_habilitado': False,
        'modelo_principal': modelo_default,
        'modelo_fallback': fallback_default,
        'modelo_avanzado': 'gemini-4-neon',
        'temperatura': Decimal('0.20'),
        'max_tokens': int(getattr(settings, 'IA_RESUMEN_MAX_TOKENS', 4096) or 4096),
        'reintentos': int(getattr(settings, 'IA_RESUMEN_REINTENTOS', 4) or 4),
        'max_mb_archivo': int(getattr(settings, 'IA_RESUMEN_MAX_MB', 20) or 20),
        'cuota_trabajador': limite_default if limite_default >= 0 else 8,
        'cuota_coordinador': limite_default if limite_default >= 0 else 10,
        'cuota_jefe': limite_default if limite_default >= 0 else 25,
        'cuota_estrategico': 60,
        'cuota_administrador': 0,
        'tope_global_diario': 500,
        'roles_chat_permitidos': ['administrador', 'jefe_departamento'],
        'permitir_confidencial': False,
        'contexto_institucional': '',
        'modelos_cacheados': [],
        'modelos_actualizados_en': None,
    }


def _serializar_modelo_bd(obj) -> dict[str, Any]:
    actualizado_por = getattr(obj, 'actualizado_por', None)
    nombre_editor = ''
    if actualizado_por is not None:
        nombre_editor = actualizado_por.get_full_name() or actualizado_por.username
    return {
        'origen': 'bd',
        'ia_habilitada': bool(obj.ia_habilitada),
        'resumen_habilitado': bool(obj.resumen_habilitado),
        'asesor_dpr_habilitado': bool(obj.asesor_dpr_habilitado),
        'asesor_contexto_habilitado': bool(obj.asesor_contexto_habilitado),
        'briefing_direccion_habilitado': bool(obj.briefing_direccion_habilitado),
        'chat_asesor_habilitado': bool(obj.chat_asesor_habilitado),
        'modelo_principal': (obj.modelo_principal or '').strip() or 'gemini-4-hydrogen',
        'modelo_fallback': (obj.modelo_fallback or '').strip(),
        'modelo_avanzado': (obj.modelo_avanzado or '').strip(),
        'temperatura': Decimal(str(obj.temperatura)),
        'max_tokens': int(obj.max_tokens),
        'reintentos': int(obj.reintentos),
        'max_mb_archivo': int(obj.max_mb_archivo),
        'cuota_trabajador': int(obj.cuota_trabajador),
        'cuota_coordinador': int(obj.cuota_coordinador),
        'cuota_jefe': int(obj.cuota_jefe),
        'cuota_estrategico': int(obj.cuota_estrategico),
        'cuota_administrador': int(obj.cuota_administrador),
        'tope_global_diario': int(obj.tope_global_diario),
        'roles_chat_permitidos': tuple(obj.roles_chat_permitidos or ()),
        'permitir_confidencial': bool(obj.permitir_confidencial),
        'contexto_institucional': obj.contexto_institucional or '',
        'modelos_cacheados': tuple(obj.modelos_cacheados or ()),
        'modelos_actualizados_en': obj.modelos_actualizados_en,
        'actualizado_en': obj.actualizado_en,
        'actualizado_por_nombre': nombre_editor,
    }


def _construir_config_desde_payload(payload: dict[str, Any]) -> ConfigIAEfectiva:
    # La API key siempre se lee en vivo desde settings (.env), nunca desde BD ni caché.
    key = getattr(settings, 'GEMINI_API_KEY', '') or ''
    tiene_key, key_prefijo = _clasificar_api_key(key)
    return ConfigIAEfectiva(
        origen=payload['origen'],
        ia_habilitada=bool(payload['ia_habilitada']),
        resumen_habilitado=bool(payload['resumen_habilitado']),
        asesor_dpr_habilitado=bool(payload['asesor_dpr_habilitado']),
        asesor_contexto_habilitado=bool(payload['asesor_contexto_habilitado']),
        briefing_direccion_habilitado=bool(payload['briefing_direccion_habilitado']),
        chat_asesor_habilitado=bool(payload['chat_asesor_habilitado']),
        modelo_principal=payload['modelo_principal'],
        modelo_fallback=payload['modelo_fallback'],
        modelo_avanzado=payload['modelo_avanzado'],
        temperatura=Decimal(str(payload['temperatura'])),
        max_tokens=int(payload['max_tokens']),
        reintentos=int(payload['reintentos']),
        max_mb_archivo=int(payload['max_mb_archivo']),
        cuota_trabajador=int(payload['cuota_trabajador']),
        cuota_coordinador=int(payload['cuota_coordinador']),
        cuota_jefe=int(payload['cuota_jefe']),
        cuota_estrategico=int(payload['cuota_estrategico']),
        cuota_administrador=int(payload['cuota_administrador']),
        tope_global_diario=int(payload['tope_global_diario']),
        roles_chat_permitidos=tuple(payload.get('roles_chat_permitidos') or ()),
        permitir_confidencial=bool(payload['permitir_confidencial']),
        contexto_institucional=payload.get('contexto_institucional') or '',
        modelos_cacheados=tuple(payload.get('modelos_cacheados') or ()),
        modelos_actualizados_en=payload.get('modelos_actualizados_en'),
        tiene_key=tiene_key,
        key_prefijo=key_prefijo,
        actualizado_en=payload.get('actualizado_en'),
        actualizado_por_nombre=payload.get('actualizado_por_nombre') or '',
    )


def obtener_configuracion_ia(*, usar_cache: bool = True) -> ConfigIAEfectiva:
    """Retorna la configuración efectiva de IA.

    Si existe registro ``ConfiguracionIA(pk=1)`` en BD, lo usa (con caché Redis).
    Si aún no se configuró en BD, cae en vivo a ``settings`` sin cachear para
    preservar compatibilidad con variables de entorno y ``override_settings``.
    """
    payload = None
    if usar_cache:
        try:
            payload = cache.get(CACHE_KEY_CONFIG_IA)
        except Exception:  # pragma: no cover - defensivo
            payload = None

    if payload is None:
        from ..models import ConfiguracionIA

        try:
            obj = (
                ConfiguracionIA.objects
                .select_related('actualizado_por')
                .filter(pk=1)
                .first()
            )
        except (OperationalError, ProgrammingError):
            obj = None

        if obj is not None:
            payload = _serializar_modelo_bd(obj)
            if usar_cache:
                try:
                    cache.set(CACHE_KEY_CONFIG_IA, payload, CACHE_TTL_SECONDS)
                except Exception:  # pragma: no cover
                    pass
        else:
            defaults = _defaults_desde_settings()
            defaults.update({
                'origen': 'settings',
                'roles_chat_permitidos': tuple(defaults['roles_chat_permitidos']),
                'modelos_cacheados': (),
                'actualizado_en': None,
                'actualizado_por_nombre': '',
            })
            payload = defaults

    return _construir_config_desde_payload(payload)


def catalogo_modelos_disponibles(
    cfg: ConfigIAEfectiva | None = None,
) -> list[dict[str, Any]]:
    """Fusiona modelos recomendados, cacheados desde la API y los activos actuales."""
    cfg = cfg or obtener_configuracion_ia()
    catalogo: dict[str, dict[str, Any]] = {}

    for item in MODELOS_RECOMENDADOS:
        catalogo[item['id']] = {
            'id': item['id'],
            'etiqueta': item['etiqueta'],
            'categoria': item['categoria'],
            'descripcion': item['descripcion'],
            'origen': 'recomendado',
            'recomendado': True,
        }

    for model_id in cfg.modelos_cacheados:
        limpio = (model_id or '').strip()
        if not es_modelo_texto_compatible(limpio):
            continue
        if limpio in catalogo:
            catalogo[limpio]['en_api'] = True
        else:
            catalogo[limpio] = {
                'id': limpio,
                'etiqueta': f'{limpio} (Gemini API)',
                'categoria': 'api',
                'descripcion': 'Modelo disponible en tu cuenta de Google AI Studio.',
                'origen': 'api',
                'recomendado': False,
                'en_api': True,
            }

    for actual in (cfg.modelo_principal, cfg.modelo_fallback, cfg.modelo_avanzado):
        limpio = (actual or '').strip()
        if limpio and limpio not in catalogo:
            catalogo[limpio] = {
                'id': limpio,
                'etiqueta': f'{limpio} (Configurado)',
                'categoria': 'actual',
                'descripcion': 'Modelo configurado actualmente.',
                'origen': 'actual',
                'recomendado': False,
            }

    return list(catalogo.values())


def es_usuario_estrategico(usuario) -> bool:
    """True si pertenece a Gerencia General (jefatura), Auditoría Interna o SGC."""
    if not usuario or not getattr(usuario, 'is_authenticated', False):
        return False
    from .cambios_estado import es_jefe_gg, es_observador_contexto

    return bool(es_jefe_gg(usuario) or es_observador_contexto(usuario))


def rol_permitido_asesor_ia(
    usuario,
    cfg: ConfigIAEfectiva | None = None,
) -> bool:
    """True si el rol del usuario está autorizado en ``roles_chat_permitidos``."""
    if not usuario or not getattr(usuario, 'is_authenticated', False):
        return False
    cfg = cfg or obtener_configuracion_ia()
    permitidos = set(cfg.roles_chat_permitidos or ())
    if not permitidos:
        return False

    perfil = getattr(usuario, 'perfil', None)
    if perfil is None:
        return False
    rol_usuario = getattr(perfil, 'rol', '') or ''
    if rol_usuario in permitidos:
        return True
    if 'jefe_departamento' in permitidos:
        if getattr(perfil, 'ejerce_jefatura', False) or es_usuario_estrategico(usuario):
            return True
    return False


def limite_diario_para_usuario(
    usuario,
    cfg: ConfigIAEfectiva | None = None,
) -> int:
    """Retorna la cuota diaria de IA aplicable al usuario (0 = sin límite)."""
    cfg = cfg or obtener_configuracion_ia()
    if cfg.origen == 'settings':
        return int(getattr(settings, 'IA_RESUMEN_LIMITE_DIARIO', 20) or 0)

    perfil = getattr(usuario, 'perfil', None)
    if perfil is None:
        return cfg.cuota_trabajador
    if perfil.es_administrador:
        return cfg.cuota_administrador
    if es_usuario_estrategico(usuario):
        return cfg.cuota_estrategico
    if perfil.es_jefe or getattr(perfil, 'ejerce_jefatura', False):
        return cfg.cuota_jefe
    if getattr(perfil, 'rol', '') == 'coordinador':
        return cfg.cuota_coordinador
    return cfg.cuota_trabajador


def consumo_global_hoy() -> int:
    """Total de peticiones IA registradas hoy en toda la institución."""
    from ..models import ResumenIAUso, UsoIA

    hoy = timezone.localdate()
    try:
        total_uso_ia = UsoIA.objects.filter(fecha=hoy).count()
        total_resumen_uso = (
            ResumenIAUso.objects.filter(fecha=hoy).aggregate(total=Sum('contador')).get('total')
            or 0
        )
        return max(int(total_uso_ia), int(total_resumen_uso))
    except (OperationalError, ProgrammingError):
        return 0


def tope_global_alcanzado(cfg: ConfigIAEfectiva | None = None) -> bool:
    """True si el tope global diario institucional está configurado (>0) y se alcanzó."""
    cfg = cfg or obtener_configuracion_ia()
    if cfg.origen == 'settings' or cfg.tope_global_diario <= 0:
        return False
    return consumo_global_hoy() >= cfg.tope_global_diario


def registrar_uso_ia(
    usuario,
    operacion: str,
    *,
    modelo: str = '',
    exito: bool = True,
    tokens_entrada: int = 0,
    tokens_salida: int = 0,
    latencia_ms: int = 0,
) -> None:
    """Registra una llamada IA en ``UsoIA`` sin interrumpir el flujo en caso de error."""
    if usuario is None or not getattr(usuario, 'pk', None):
        return
    from ..models import UsoIA

    try:
        UsoIA.objects.create(
            usuario=usuario,
            fecha=timezone.localdate(),
            operacion=operacion,
            modelo=(modelo or '')[:100],
            exito=bool(exito),
            tokens_entrada=max(0, int(tokens_entrada or 0)),
            tokens_salida=max(0, int(tokens_salida or 0)),
            latencia_ms=max(0, int(latencia_ms or 0)),
        )
    except Exception as exc:  # pragma: no cover - defensivo
        logger.warning('No se pudo registrar métrica en UsoIA: %s', exc)


def clasificacion_permitida_ia(
    clasificacion: str,
    cfg: ConfigIAEfectiva | None = None,
) -> bool:
    """Evalúa si un documento puede enviarse a IA según su clasificación de seguridad.

    Los documentos ``restringido`` están bloqueados de forma permanente en servidor.
    """
    nivel = (clasificacion or 'interno').strip().lower()
    if nivel == 'restringido':
        return False
    if nivel == 'confidencial':
        cfg = cfg or obtener_configuracion_ia()
        return bool(cfg.permitir_confidencial)
    return True


def _valor_serializable_auditoria(valor: Any) -> Any:
    if isinstance(valor, Decimal):
        return str(valor)
    if isinstance(valor, tuple):
        return list(valor)
    return valor


def _obtener_o_inicializar_singleton():
    from ..models import ConfiguracionIA

    obj = ConfiguracionIA.objects.filter(pk=1).first()
    if obj is not None:
        return obj
    defaults = _defaults_desde_settings()
    return ConfiguracionIA(
        pk=1,
        ia_habilitada=defaults['ia_habilitada'],
        resumen_habilitado=defaults['resumen_habilitado'],
        asesor_dpr_habilitado=defaults['asesor_dpr_habilitado'],
        asesor_contexto_habilitado=defaults['asesor_contexto_habilitado'],
        briefing_direccion_habilitado=defaults['briefing_direccion_habilitado'],
        chat_asesor_habilitado=defaults['chat_asesor_habilitado'],
        modelo_principal=defaults['modelo_principal'],
        modelo_fallback=defaults['modelo_fallback'],
        modelo_avanzado=defaults['modelo_avanzado'],
        temperatura=defaults['temperatura'],
        max_tokens=defaults['max_tokens'],
        reintentos=defaults['reintentos'],
        max_mb_archivo=defaults['max_mb_archivo'],
        cuota_trabajador=defaults['cuota_trabajador'],
        cuota_coordinador=defaults['cuota_coordinador'],
        cuota_jefe=defaults['cuota_jefe'],
        cuota_estrategico=defaults['cuota_estrategico'],
        cuota_administrador=defaults['cuota_administrador'],
        tope_global_diario=defaults['tope_global_diario'],
        roles_chat_permitidos=list(defaults['roles_chat_permitidos']),
        permitir_confidencial=defaults['permitir_confidencial'],
        contexto_institucional=defaults['contexto_institucional'],
    )


def guardar_configuracion_ia(
    datos: dict[str, Any],
    usuario,
) -> tuple[Any, dict[str, dict[str, Any]]]:
    """Persiste los cambios de ``ConfiguracionIA`` y retorna ``(obj, diff)``."""
    obj = _obtener_o_inicializar_singleton()
    existente = obj.pk is not None and obj.__class__.objects.filter(pk=1).exists()
    diff: dict[str, dict[str, Any]] = {}

    for campo in _CAMPOS_AUDITORIA_CONFIG:
        if campo not in datos:
            continue
        nuevo = datos[campo]
        if campo == 'roles_chat_permitidos':
            nuevo = list(nuevo or [])
        anterior = getattr(obj, campo)
        if _valor_serializable_auditoria(anterior) != _valor_serializable_auditoria(nuevo) or not existente:
            diff[campo] = {
                'antes': _valor_serializable_auditoria(anterior) if existente else None,
                'despues': _valor_serializable_auditoria(nuevo),
            }
            setattr(obj, campo, nuevo)

    obj.actualizado_por = usuario if getattr(usuario, 'is_authenticated', False) else None
    obj.save()
    invalidar_cache_configuracion_ia()
    return obj, diff


def refrescar_catalogo_modelos(usuario=None) -> dict[str, Any]:
    """Consulta los modelos disponibles en Gemini, filtra compatibles y los cachea en BD."""
    from .. import ai

    respuesta = ai.listar_modelos()
    if not respuesta.get('ok'):
        return {
            'ok': False,
            'error': respuesta.get('error', 'No se pudo consultar el catálogo de Gemini.'),
        }

    todos = respuesta.get('modelos') or []
    compatibles = sorted(m for m in todos if es_modelo_texto_compatible(m))

    obj = _obtener_o_inicializar_singleton()
    obj.modelos_cacheados = compatibles
    obj.modelos_actualizados_en = timezone.now()
    if usuario is not None and getattr(usuario, 'is_authenticated', False):
        obj.actualizado_por = usuario
    obj.save()
    invalidar_cache_configuracion_ia()

    return {
        'ok': True,
        'modelos': compatibles,
        'total_api': len(todos),
        'total_descartados': max(0, len(todos) - len(compatibles)),
        'actualizado_en': obj.modelos_actualizados_en.strftime('%d/%m/%Y %H:%M'),
    }


def obtener_metricas_uso_ia(cfg: ConfigIAEfectiva | None = None) -> dict[str, Any]:
    """Calcula métricas resumidas de consumo para el panel de administración IA."""
    from ..models import UsoIA

    cfg = cfg or obtener_configuracion_ia()
    hoy = timezone.localdate()
    hace_30 = hoy - timedelta(days=30)

    peticiones_hoy = consumo_global_hoy()
    tope = cfg.tope_global_diario
    pct_tope = min(100, int((peticiones_hoy * 100) / tope)) if tope > 0 else 0

    try:
        qs_30 = UsoIA.objects.filter(fecha__gte=hace_30)
        agregados = qs_30.aggregate(
            total=Count('id'),
            exitosas=Count('id', filter=Q(exito=True)),
            errores=Count('id', filter=Q(exito=False)),
        )
        total_30 = int(agregados.get('total') or 0)
        exitosas_30 = int(agregados.get('exitosas') or 0)
        errores_30 = int(agregados.get('errores') or 0)
        tasa_exito = round((exitosas_30 * 100) / total_30, 1) if total_30 else 100.0

        etiquetas_op = dict(UsoIA.OPERACION_CHOICES)
        por_operacion = [
            {
                'operacion': row['operacion'],
                'etiqueta': etiquetas_op.get(row['operacion'], row['operacion']),
                'total': row['total'],
                'exitosas': row['exitosas'],
            }
            for row in (
                qs_30.values('operacion')
                .annotate(
                    total=Count('id'),
                    exitosas=Count('id', filter=Q(exito=True)),
                )
                .order_by('-total')
            )
        ]

        top_usuarios = list(
            qs_30.values(
                'usuario__username',
                'usuario__first_name',
                'usuario__last_name',
                'usuario__perfil__rol',
                'usuario__perfil__departamento__codigo',
            )
            .annotate(total=Count('id'))
            .order_by('-total')[:5]
        )
    except (OperationalError, ProgrammingError):
        total_30 = 0
        exitosas_30 = 0
        errores_30 = 0
        tasa_exito = 100.0
        por_operacion = []
        top_usuarios = []

    return {
        'peticiones_hoy': peticiones_hoy,
        'tope_global_diario': tope,
        'pct_tope': pct_tope,
        'total_30d': total_30,
        'exitosas_30d': exitosas_30,
        'errores_30d': errores_30,
        'tasa_exito': tasa_exito,
        'por_operacion': por_operacion,
        'top_usuarios': top_usuarios,
    }
