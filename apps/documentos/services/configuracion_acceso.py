"""Servicio de Control de Acceso y Módulos por etapa de lanzamiento."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.core.cache import cache
from django.db import OperationalError, ProgrammingError

logger = logging.getLogger(__name__)

CACHE_KEY_CONFIG_ACCESO = 'polidoc:config_acceso:v1'
CACHE_TTL_SECONDS = 300

ROLES_ACCESO_OPCIONES: tuple[tuple[str, str], ...] = (
    ('administrador', 'Administrador'),
    ('jefe_departamento', 'Jefe de Departamento'),
    ('coordinador', 'Coordinador'),
    ('trabajador', 'Trabajador'),
)
ROLES_VALIDOS_SET: frozenset[str] = frozenset(r for r, _ in ROLES_ACCESO_OPCIONES)
ROLES_TODOS_DEFAULT: tuple[str, ...] = tuple(r for r, _ in ROLES_ACCESO_OPCIONES)

MENSAJE_DEFAULT_ACCESO = (
    'PoliDoc está actualmente en etapa de lanzamiento controlada para Jefaturas '
    'y Dirección. Próximamente se habilitará el acceso general.'
)

MODULOS_SISTEMA: tuple[dict[str, str], ...] = (
    {
        'clave': 'dpr',
        'campo': 'modulo_dpr',
        'titulo': 'Descripciones de Procesos (DPR · SGC-FOR-017)',
        'descripcion': 'Creación, edición digital, modificación, flujo de aprobación y consulta de DPR.',
        'grupo': 'piloto',
    },
    {
        'clave': 'indicadores',
        'campo': 'modulo_indicadores',
        'titulo': 'Indicadores de Gestión',
        'descripcion': 'Catálogo de indicadores, metas, mediciones periódicas y vinculación con DPR.',
        'grupo': 'piloto',
    },
    {
        'clave': 'contexto',
        'campo': 'modulo_contexto',
        'titulo': 'Contexto Anual (Porter, PESTEL, FODA, PTR/PAO)',
        'descripcion': 'Análisis estratégico departamental y consolidado de Gerencia General.',
        'grupo': 'piloto',
    },
    {
        'clave': 'otros_documentos',
        'campo': 'modulo_otros_documentos',
        'titulo': 'Otros documentos SGC',
        'descripcion': 'Procedimientos, manuales, políticas, instructivos, plantillas y documentos sin código.',
        'grupo': 'complementario',
    },
    {
        'clave': 'formatos',
        'campo': 'modulo_formatos',
        'titulo': 'Formularios y Registros (Hub operativo)',
        'descripcion': 'Diligenciamiento de formatos dinámicos, firmas y distribución de registros.',
        'grupo': 'complementario',
    },
    {
        'clave': 'lista_maestra',
        'campo': 'modulo_lista_maestra',
        'titulo': 'Lista Maestra de Documentos (SGC-FOR-006)',
        'descripcion': 'Control maestro oficial de documentos vigentes y generación XLSX/PDF.',
        'grupo': 'sgc',
    },
    {
        'clave': 'programa_revision',
        'campo': 'modulo_programa_revision',
        'titulo': 'Programa de Revisión por la Dirección (SGC-FOR-007)',
        'descripcion': 'Planificación anual de revisiones por la Dirección y seguimiento de cumplimiento.',
        'grupo': 'sgc',
    },
    {
        'clave': 'minutas',
        'campo': 'modulo_minutas',
        'titulo': 'Minutas de Reunión (SGC-FOR-009)',
        'descripcion': 'Registro de acuerdos, compromisos y actas de reunión del SGC.',
        'grupo': 'sgc',
    },
    {
        'clave': 'organigrama',
        'campo': 'modulo_organigrama',
        'titulo': 'Organigrama Interactivo',
        'descripcion': 'Constructor visual y visor oficial de la estructura organizativa.',
        'grupo': 'institucional',
    },
    {
        'clave': 'mapa_procesos',
        'campo': 'modulo_mapa_procesos',
        'titulo': 'Mapa de Procesos Interactivo',
        'descripcion': 'Constructor y visor interactivo de macroprocesos institucionales.',
        'grupo': 'institucional',
    },
)

CLAVES_MODULOS: tuple[str, ...] = tuple(m['clave'] for m in MODULOS_SISTEMA)

PRESET_PILOTO_JEFATURAS: dict[str, Any] = {
    'roles_acceso_permitidos': ['administrador', 'jefe_departamento'],
    'permitir_estrategicos_y_delegados': True,
    'mensaje_acceso_restringido': MENSAJE_DEFAULT_ACCESO,
    'modulo_dpr': True,
    'modulo_indicadores': True,
    'modulo_contexto': True,
    'modulo_otros_documentos': False,
    'modulo_formatos': False,
    'modulo_lista_maestra': False,
    'modulo_programa_revision': False,
    'modulo_minutas': False,
    'modulo_organigrama': False,
    'modulo_mapa_procesos': False,
    'aplicar_modulos_a_admin': False,
}

PRESET_PRODUCCION_COMPLETA: dict[str, Any] = {
    'roles_acceso_permitidos': list(ROLES_TODOS_DEFAULT),
    'permitir_estrategicos_y_delegados': True,
    'mensaje_acceso_restringido': MENSAJE_DEFAULT_ACCESO,
    'modulo_dpr': True,
    'modulo_indicadores': True,
    'modulo_contexto': True,
    'modulo_otros_documentos': True,
    'modulo_formatos': True,
    'modulo_lista_maestra': True,
    'modulo_programa_revision': True,
    'modulo_minutas': True,
    'modulo_organigrama': True,
    'modulo_mapa_procesos': True,
    'aplicar_modulos_a_admin': False,
}

_URLS_INDICADORES: frozenset[str] = frozenset({
    'indicadores_lista', 'indicador_crear', 'indicador_detalle', 'indicador_editar',
    'indicadores_matriz_objetivos', 'indicadores_matriz_descargar',
    'api_indicador_medicion_guardar', 'api_indicador_medicion_eliminar',
    'api_indicador_ficha_018_guardar', 'indicador_descargar_for_018',
    'indicadores_for_018_consolidado_xlsx', 'indicador_abrir_nc',
})
_URLS_REGISTRO_NC_INDICADOR: frozenset[str] = frozenset({
    'registro_detalle', 'registro_editar', 'registro_enviar',
    'registro_aprobar', 'registro_rechazar', 'registro_xlsx', 'registro_pdf',
    'registro_distribuir', 'registro_subir_acuse', 'registro_revocar_distribucion',
    'registro_constancia', 'registro_descargar_archivo',
})
_URLS_INDICADORES_API_DPR: frozenset[str] = frozenset({
    'api_indicadores_buscar', 'api_indicador_crear', 'api_indicador_editar',
})
_URLS_CONTEXTO: frozenset[str] = frozenset({
    'contexto_lista', 'contexto_iniciar', 'contexto_iniciar_consolidado',
    'contexto_accesos', 'contexto_acceso_revocar', 'contexto_workspace',
    'contexto_cambiar_estado', 'contexto_descargar', 'api_contexto_estilo',
    'api_contexto_guardar_factores', 'api_contexto_guardar_riesgos',
    'api_contexto_guardar_planes', 'api_contexto_guardar_meta',
    'api_contexto_decidir_aporte', 'api_contexto_sincronizar_dprs',
    'api_asesor_contexto', 'api_asesor_briefing_9_3',
})
_URLS_FORMATOS: frozenset[str] = frozenset({
    'registros_lista', 'registro_formato_lista', 'registro_crear', 'registro_editar',
    'registro_detalle', 'registro_enviar', 'registro_aprobar', 'registro_rechazar',
    'registro_xlsx', 'registro_pdf', 'registro_descargar_archivo',
    'registro_distribuir', 'registro_subir_acuse', 'registro_revocar_distribucion',
    'registro_constancia', 'formato_descargar_plantilla',
})
_URLS_LISTA_MAESTRA: frozenset[str] = frozenset({
    'lista_maestra', 'lista_maestra_agregar_fila', 'lista_maestra_editar_fila',
    'lista_maestra_eliminar_fila', 'lista_maestra_sincronizar', 'lista_maestra_generar',
    'lista_maestra_descargar', 'lista_maestra_acceso', 'lista_maestra_revocar',
})
_URLS_PROGRAMA_REVISION: frozenset[str] = frozenset({
    'programa_revision', 'programa_revision_crear', 'programa_revision_guardar',
    'programa_revision_copiar', 'programa_revision_generar', 'programa_revision_descargar',
    'programa_revision_version', 'programa_revision_parametros',
    'programa_revision_acceso', 'programa_revision_revocar',
})
_URLS_MINUTAS: frozenset[str] = frozenset({
    'minutas_lista', 'minuta_crear', 'minuta_editar', 'minuta_detalle',
    'minuta_descargar', 'minuta_acceso', 'minuta_revocar',
})
_URLS_ORGANIGRAMA: frozenset[str] = frozenset({
    'organigrama_index', 'organigrama_accesos', 'organigrama_acceso_revocar',
    'organigrama_constructor', 'organigrama_visor', 'organigrama_datos_api',
    'organigrama_guardar_api', 'organigrama_exportar_api',
})
_URLS_MAPA_PROCESOS: frozenset[str] = frozenset({
    'mapa_procesos_index', 'mapa_procesos_accesos', 'mapa_procesos_acceso_revocar',
    'mapa_procesos_constructor', 'mapa_procesos_visor',
})
_URLS_OTROS_DOCUMENTOS: frozenset[str] = frozenset({
    'catalogo', 'documentos_personales', 'documentos_sgc_sin_codigo',
    'documento_sin_codigo_crear', 'documento_sin_codigo_detalle',
    'documento_sin_codigo_editar', 'documento_sin_codigo_eliminar',
    'documento_sin_codigo_descargar', 'documento_sin_codigo_aprobar',
    'documento_sin_codigo_rechazar', 'crear_plantilla', 'preview_plantilla',
})
_URLS_DPR_EXCLUSIVAS: frozenset[str] = frozenset({
    'dpr_modificar', 'dpr_adecuar_riesgos_oportunidades', 'dpr_regenerar_pdf', 'api_asesor_dpr',
})
_URLS_DOCUMENTOS_GENERICAS: frozenset[str] = frozenset({
    'crear_documento', 'detalle', 'enviar_documento', 'editar_borrador', 'editar',
    'eliminar', 'descargar_archivo', 'documento_for_003',
    'crear_acta_desincorporacion', 'acta_desincorporacion',
    'firmar_acta_desincorporacion', 'invitar_acta_desincorporacion',
    'anular_acta_desincorporacion', 'descarga_acta_desincorporacion',
    'ver_archivo', 'estado_conversion', 'resumen_ia',
    'solicitar_descarga', 'historial_versiones', 'eliminar_version',
    'renovar_vencimiento', 'establecer_vigencia', 'quitar_vigencia',
    'asignar_documento', 'distribuir_documento', 'historial_distribucion',
    'revocar_distribucion', 'subir_acuse_distribucion', 'firmar_distribucion',
    'alternar_retiro_version', 'descargar_planilla_lote',
    'transferir_propiedad', 'destruir_documento',
    'api_documento_detalle', 'api_cambiar_estado', 'api_transferir',
    'api_aprobar_creacion', 'api_rechazar_creacion',
})
_URLS_DOCUMENTOS_BASE: frozenset[str] = frozenset({
    'mis_documentos', 'documentos_departamento', 'bandeja_aprobaciones',
    'mis_solicitudes', 'seleccionar_tipo', 'buscar', 'gestionar_asignaciones',
    'crear_planilla', 'detalle_planilla', 'aprobar_planilla',
    'enviar_planilla', 'planilla_for_003',
    'api_planillas_pendientes', 'api_aprobar_planilla', 'api_rechazar_planilla',
})


@dataclass(frozen=True)
class ConfigAccesoEfectiva:
    """Instantánea inmutable del control de acceso y módulos habilitados."""

    origen: str
    roles_acceso_permitidos: tuple[str, ...]
    permitir_estrategicos_y_delegados: bool
    mensaje_acceso_restringido: str
    modulo_dpr: bool
    modulo_indicadores: bool
    modulo_contexto: bool
    modulo_otros_documentos: bool
    modulo_formatos: bool
    modulo_lista_maestra: bool
    modulo_programa_revision: bool
    modulo_minutas: bool
    modulo_organigrama: bool
    modulo_mapa_procesos: bool
    aplicar_modulos_a_admin: bool
    actualizado_en: datetime | None
    actualizado_por_nombre: str

    @property
    def es_piloto_restringido(self) -> bool:
        todos = set(ROLES_TODOS_DEFAULT)
        return (
            set(self.roles_acceso_permitidos) != todos
            or not all(getattr(self, f'modulo_{c}') for c in CLAVES_MODULOS)
        )


def _normalizar_roles(roles: Any) -> tuple[str, ...]:
    limpios = [str(r).strip() for r in (roles or ()) if str(r).strip() in ROLES_VALIDOS_SET]
    if 'administrador' not in limpios:
        limpios.insert(0, 'administrador')
    orden = [r for r, _ in ROLES_ACCESO_OPCIONES if r in limpios]
    return tuple(orden)


def _defaults_payload() -> dict[str, Any]:
    return {
        'origen': 'default',
        **PRESET_PRODUCCION_COMPLETA,
        'roles_acceso_permitidos': ROLES_TODOS_DEFAULT,
        'actualizado_en': None,
        'actualizado_por_nombre': '',
    }


def _serializar_modelo_bd(obj) -> dict[str, Any]:
    editor = getattr(obj, 'actualizado_por', None)
    nombre_editor = ''
    if editor is not None:
        nombre_editor = editor.get_full_name() or editor.username
    return {
        'origen': 'bd',
        'roles_acceso_permitidos': _normalizar_roles(obj.roles_acceso_permitidos),
        'permitir_estrategicos_y_delegados': bool(obj.permitir_estrategicos_y_delegados),
        'mensaje_acceso_restringido': (obj.mensaje_acceso_restringido or '').strip() or MENSAJE_DEFAULT_ACCESO,
        'modulo_dpr': bool(obj.modulo_dpr),
        'modulo_indicadores': bool(obj.modulo_indicadores),
        'modulo_contexto': bool(obj.modulo_contexto),
        'modulo_otros_documentos': bool(obj.modulo_otros_documentos),
        'modulo_formatos': bool(obj.modulo_formatos),
        'modulo_lista_maestra': bool(obj.modulo_lista_maestra),
        'modulo_programa_revision': bool(obj.modulo_programa_revision),
        'modulo_minutas': bool(obj.modulo_minutas),
        'modulo_organigrama': bool(obj.modulo_organigrama),
        'modulo_mapa_procesos': bool(obj.modulo_mapa_procesos),
        'aplicar_modulos_a_admin': bool(obj.aplicar_modulos_a_admin),
        'actualizado_en': obj.actualizado_en,
        'actualizado_por_nombre': nombre_editor,
    }


def _construir_desde_payload(payload: dict[str, Any]) -> ConfigAccesoEfectiva:
    return ConfigAccesoEfectiva(
        origen=payload.get('origen', 'default'),
        roles_acceso_permitidos=_normalizar_roles(payload.get('roles_acceso_permitidos')),
        permitir_estrategicos_y_delegados=bool(payload.get('permitir_estrategicos_y_delegados', True)),
        mensaje_acceso_restringido=(payload.get('mensaje_acceso_restringido') or '').strip() or MENSAJE_DEFAULT_ACCESO,
        modulo_dpr=bool(payload.get('modulo_dpr', True)),
        modulo_indicadores=bool(payload.get('modulo_indicadores', True)),
        modulo_contexto=bool(payload.get('modulo_contexto', True)),
        modulo_otros_documentos=bool(payload.get('modulo_otros_documentos', True)),
        modulo_formatos=bool(payload.get('modulo_formatos', True)),
        modulo_lista_maestra=bool(payload.get('modulo_lista_maestra', True)),
        modulo_programa_revision=bool(payload.get('modulo_programa_revision', True)),
        modulo_minutas=bool(payload.get('modulo_minutas', True)),
        modulo_organigrama=bool(payload.get('modulo_organigrama', True)),
        modulo_mapa_procesos=bool(payload.get('modulo_mapa_procesos', True)),
        aplicar_modulos_a_admin=bool(payload.get('aplicar_modulos_a_admin', False)),
        actualizado_en=payload.get('actualizado_en'),
        actualizado_por_nombre=payload.get('actualizado_por_nombre') or '',
    )


def invalidar_cache_configuracion_acceso() -> None:
    """Invalida la caché Redis de ``ConfiguracionAcceso`` y el caché del menú lateral."""
    try:
        cache.delete(CACHE_KEY_CONFIG_ACCESO)
    except Exception as exc:  # pragma: no cover - defensivo si Redis no está disponible
        logger.warning('No se pudo invalidar caché de ConfiguracionAcceso: %s', exc)
    try:
        from ..cache_utils import invalidar_menu_global

        invalidar_menu_global()
    except Exception:  # pragma: no cover - defensivo
        pass


def obtener_configuracion_acceso(*, usar_cache: bool = True) -> ConfigAccesoEfectiva:
    """Retorna la configuración efectiva de acceso por rol y módulos habilitados."""
    payload = None
    if usar_cache:
        try:
            payload = cache.get(CACHE_KEY_CONFIG_ACCESO)
        except Exception:  # pragma: no cover
            payload = None

    if payload is None:
        from ..models import ConfiguracionAcceso

        try:
            obj = (
                ConfiguracionAcceso.objects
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
                    cache.set(CACHE_KEY_CONFIG_ACCESO, payload, CACHE_TTL_SECONDS)
                except Exception:  # pragma: no cover
                    pass
        else:
            payload = _defaults_payload()

    return _construir_desde_payload(payload)


def _es_admin_o_superusuario(usuario) -> bool:
    if not usuario or not getattr(usuario, 'is_authenticated', False):
        return False
    if getattr(usuario, 'is_superuser', False):
        return True
    perfil = getattr(usuario, 'perfil', None)
    return bool(perfil and getattr(perfil, 'es_administrador', False))


def usuario_tiene_acceso_sistema(
    usuario,
    cfg: ConfigAccesoEfectiva | None = None,
) -> bool:
    """True si ``usuario`` pertenece a un rol autorizado en la etapa actual."""
    if not usuario or not getattr(usuario, 'is_authenticated', False):
        return False
    if _es_admin_o_superusuario(usuario):
        return True

    cfg = cfg or obtener_configuracion_acceso()
    perfil = getattr(usuario, 'perfil', None)
    if perfil is None:
        return set(cfg.roles_acceso_permitidos) == set(ROLES_TODOS_DEFAULT)

    rol_usuario = getattr(perfil, 'rol', '') or ''
    if rol_usuario in cfg.roles_acceso_permitidos:
        return True

    if cfg.permitir_estrategicos_y_delegados:
        if getattr(perfil, 'ejerce_jefatura', False):
            return True
        from .configuracion_ia import es_usuario_estrategico

        if es_usuario_estrategico(usuario):
            return True

    return False


def modulo_habilitado_para_usuario(
    usuario,
    modulo: str,
    cfg: ConfigAccesoEfectiva | None = None,
) -> bool:
    """True si ``modulo`` está habilitado para ``usuario`` según la etapa actual."""
    cfg = cfg or obtener_configuracion_acceso()
    if _es_admin_o_superusuario(usuario) and not cfg.aplicar_modulos_a_admin:
        return True
    if modulo == 'documentos_base':
        return bool(cfg.modulo_dpr or cfg.modulo_otros_documentos)
    if modulo == 'indicadores_dpr_api':
        return bool(cfg.modulo_dpr or cfg.modulo_indicadores)
    if modulo not in CLAVES_MODULOS:
        return True
    return bool(getattr(cfg, f'modulo_{modulo}', True))


def flags_modulos_para_usuario(
    usuario,
    cfg: ConfigAccesoEfectiva | None = None,
) -> dict[str, bool]:
    """Diccionario ``mod_<clave>: bool`` para templates, sidebar y dashboard."""
    cfg = cfg or obtener_configuracion_acceso()
    flags = {
        f'mod_{clave}': modulo_habilitado_para_usuario(usuario, clave, cfg)
        for clave in CLAVES_MODULOS
    }
    flags['mod_documentos_base'] = bool(
        flags['mod_dpr'] or flags['mod_otros_documentos']
    )
    flags['acceso_es_piloto'] = cfg.es_piloto_restringido
    return flags


def modulo_de_peticion(url_name: str, kwargs: dict[str, Any] | None = None) -> str | None:
    """Mapea un ``url_name`` y sus ``kwargs`` al módulo funcional protegido (o ``None``)."""
    nombre = (url_name or '').strip()
    if not nombre:
        return None
    if nombre in _URLS_INDICADORES_API_DPR:
        return 'indicadores_dpr_api'
    if nombre in _URLS_INDICADORES:
        return 'indicadores'
    if nombre in _URLS_CONTEXTO:
        return 'contexto'
    if nombre in _URLS_REGISTRO_NC_INDICADOR:
        reg_uuid = (kwargs or {}).get('registro_uuid')
        if reg_uuid:
            try:
                from ..models import RegistroFormato

                if RegistroFormato.objects.filter(
                    uuid=reg_uuid,
                    formato_codigo='SGC-FOR-010',
                    contexto_tipo='indicador',
                ).exists():
                    return 'indicadores'
            except Exception:  # pragma: no cover - defensivo
                pass
        return 'formatos'
    if nombre in _URLS_FORMATOS:
        return 'formatos'
    if nombre in _URLS_LISTA_MAESTRA:
        return 'lista_maestra'
    if nombre in _URLS_PROGRAMA_REVISION:
        return 'programa_revision'
    if nombre in _URLS_MINUTAS:
        return 'minutas'
    if nombre in _URLS_ORGANIGRAMA:
        return 'organigrama'
    if nombre in _URLS_MAPA_PROCESOS:
        return 'mapa_procesos'
    if nombre in _URLS_OTROS_DOCUMENTOS:
        return 'otros_documentos'
    if nombre in _URLS_DPR_EXCLUSIVAS:
        return 'dpr'
    if nombre in _URLS_DOCUMENTOS_GENERICAS:
        tipo = str((kwargs or {}).get('tipo') or '').strip()
        if tipo == 'descripcion_procesos':
            return 'dpr'
        if tipo:
            return 'otros_documentos'
        return None
    if nombre in _URLS_DOCUMENTOS_BASE:
        return 'documentos_base'
    return None


def guardar_configuracion_acceso(
    datos: dict[str, Any],
    usuario=None,
) -> tuple[Any, dict[str, dict[str, Any]]]:
    """Persiste los cambios en ``ConfiguracionAcceso`` y retorna ``(obj, diff)``."""
    from ..models import ConfiguracionAcceso

    obj = ConfiguracionAcceso.objects.filter(pk=1).first()
    if obj is None:
        obj = ConfiguracionAcceso(pk=1)
        for k, v in _defaults_payload().items():
            if hasattr(obj, k):
                setattr(obj, k, list(v) if k == 'roles_acceso_permitidos' else v)

    roles_nuevos = list(_normalizar_roles(datos.get('roles_acceso_permitidos')))
    mensaje_nuevo = (
        str(datos.get('mensaje_acceso_restringido') or '').strip()
        or MENSAJE_DEFAULT_ACCESO
    )[:300]

    valores_nuevos: dict[str, Any] = {
        'roles_acceso_permitidos': roles_nuevos,
        'permitir_estrategicos_y_delegados': bool(
            datos.get('permitir_estrategicos_y_delegados', True)
        ),
        'mensaje_acceso_restringido': mensaje_nuevo,
        'aplicar_modulos_a_admin': bool(datos.get('aplicar_modulos_a_admin', False)),
    }
    for m in MODULOS_SISTEMA:
        campo = m['campo']
        valores_nuevos[campo] = bool(datos.get(campo, True))

    diff: dict[str, dict[str, Any]] = {}
    for campo, nuevo in valores_nuevos.items():
        anterior = getattr(obj, campo)
        if campo == 'roles_acceso_permitidos':
            anterior = list(_normalizar_roles(anterior))
        if anterior != nuevo:
            diff[campo] = {'antes': anterior, 'despues': nuevo}
            setattr(obj, campo, nuevo)

    if usuario is not None and getattr(usuario, 'is_authenticated', False):
        obj.actualizado_por = usuario
    obj.save()
    invalidar_cache_configuracion_acceso()
    return obj, diff
