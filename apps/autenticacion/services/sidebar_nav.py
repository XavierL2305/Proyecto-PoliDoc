"""Servicio data-driven de configuración y renderizado de la barra lateral.

Centraliza el catálogo único de ítems de navegación, las rutas asociadas a cada
grupo, las reglas de visibilidad por rol/permisos y la definición de los
estilos configurables desde ``Mi Perfil``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping

from django.urls import reverse

#: ``url_name`` de páginas asociadas históricamente al bloque documental/SGC.
URLS_DOCUMENTACION: frozenset[str] = frozenset({
    'catalogo',
    'mis_documentos',
    'registros_lista', 'registro_formato_lista', 'registro_crear', 'registro_editar',
    'registro_detalle', 'registro_enviar', 'registro_aprobar',
    'registro_rechazar', 'registro_xlsx', 'registro_pdf',
    'registro_descargar_archivo', 'formato_descargar_plantilla',
    'registro_distribuir', 'registro_subir_acuse',
    'registro_revocar_distribucion', 'registro_constancia',
    'bandeja_aprobaciones',
    'documentos_departamento',
    'documentos_personales', 'documentos_sgc_sin_codigo',
    'documento_sin_codigo_crear', 'documento_sin_codigo_detalle',
    'documento_sin_codigo_editar', 'documento_sin_codigo_eliminar',
    'documento_sin_codigo_descargar', 'documento_sin_codigo_aprobar',
    'documento_sin_codigo_rechazar',
    'lista_maestra', 'lista_maestra_agregar_fila',
    'lista_maestra_editar_fila', 'lista_maestra_eliminar_fila',
    'lista_maestra_sincronizar', 'lista_maestra_generar',
    'lista_maestra_descargar', 'lista_maestra_acceso',
    'lista_maestra_revocar',
    'programa_revision', 'programa_revision_crear',
    'programa_revision_guardar', 'programa_revision_copiar',
    'programa_revision_generar', 'programa_revision_descargar',
    'programa_revision_version', 'programa_revision_parametros',
    'programa_revision_acceso', 'programa_revision_revocar',
    'minutas_lista', 'minuta_crear', 'minuta_editar', 'minuta_detalle',
    'minuta_descargar', 'minuta_acceso', 'minuta_revocar',
    'organigrama_index', 'organigrama_accesos', 'organigrama_acceso_revocar',
    'organigrama_constructor', 'organigrama_visor',
    'mapa_procesos_index', 'mapa_procesos_accesos',
    'mapa_procesos_acceso_revocar', 'mapa_procesos_constructor',
    'mapa_procesos_visor',
    'indicadores_lista', 'indicador_crear', 'indicador_detalle', 'indicador_editar',
    'contexto_lista', 'contexto_iniciar', 'contexto_accesos', 'contexto_acceso_revocar',
    'contexto_workspace', 'contexto_cambiar_estado', 'contexto_descargar',
})

#: ``url_name`` de páginas pertenecientes al grupo "Configuración".
URLS_CONFIGURACION: frozenset[str] = frozenset({
    'configuracion',
    'tipos_documento_lista', 'tipo_documento_crear', 'tipo_documento_editar',
    'tipo_documento_eliminar', 'tipo_documento_reactivar',
    'periodos_lista', 'periodo_crear', 'periodo_editar', 'periodo_eliminar',
    'periodo_reactivar',
    'ciclo_vida',
    'delegaciones_jefatura', 'revocar_delegacion',
    'transferencia_masiva',
    'auditoria_lista', 'auditoria_detalle', 'auditoria_reporte_pdf',
    'auditoria_reportes_lista', 'auditoria_reporte_descarga',
    'departamentos_lista', 'departamento_crear', 'departamento_editar',
    'departamento_eliminar',
    'empresas_lista', 'empresa_crear', 'empresa_editar',
    'empresa_cambiar_estado', 'api_empresa_mover_departamento',
    'roles_permisos',
    'configuracion_acceso',
    'configuracion_ia', 'api_ia_probar_conexion', 'api_ia_actualizar_modelos',
    'formatos_lista', 'formato_crear', 'formato_editar', 'formato_eliminar',
    'formato_reactivar', 'formato_constructor', 'formato_publicar',
    'formato_preview', 'formato_regenerar_preview',
    'formato_accesos', 'formato_acceso_revocar',
    'seccion_crear', 'seccion_editar', 'seccion_eliminar',
    'campo_crear', 'campo_editar', 'campo_eliminar',
    'gestionar_usuarios', 'ver_usuario',
})


@dataclass(frozen=True)
class PermisosSidebar:
    """Banderas de rol calculadas una sola vez para el usuario actual."""

    es_administrador: bool = False
    es_jefe: bool = False
    ejerce_jefatura: bool = False


@dataclass(frozen=True)
class ItemSidebarDef:
    """Definición inmutable de un enlace individual de la barra lateral."""

    id: str
    titulo: str
    icono: str
    url_name: str
    visible: Callable[[PermisosSidebar, Mapping[str, Any]], bool]
    activo: Callable[[str], bool]
    aria_current: Callable[[str], bool]
    owned_url_names: frozenset[str]
    primario: bool = False


@dataclass(frozen=True)
class GrupoSidebarDef:
    """Definición declarativa de un grupo colapsable dentro de un estilo."""

    id: str
    titulo: str
    icono: str
    entradas: tuple[str | tuple[str, str], ...]
    default_open: bool = False
    divider_before: bool = False
    extra_url_names: frozenset[str] = frozenset()


@dataclass(frozen=True)
class EstiloSidebarDef:
    """Preset completo de organización del menú lateral."""

    id: str
    titulo: str
    badge: str
    descripcion: str
    fijos: tuple[str, ...]
    grupos: tuple[GrupoSidebarDef, ...]


def _siempre(_permisos: PermisosSidebar, _flags: Mapping[str, Any]) -> bool:
    return True


def _por_flag(flag: str) -> Callable[[PermisosSidebar, Mapping[str, Any]], bool]:
    return lambda _permisos, flags: bool(flags.get(flag))


def _mod(clave: str) -> Callable[[PermisosSidebar, Mapping[str, Any]], bool]:
    return lambda _permisos, flags: bool(flags.get(f'mod_{clave}', True))


def _por_flag_y_mod(flag: str, clave: str) -> Callable[[PermisosSidebar, Mapping[str, Any]], bool]:
    return lambda _permisos, flags: bool(flags.get(flag)) and bool(flags.get(f'mod_{clave}', True))


def _jefatura_o_admin(permisos: PermisosSidebar, _flags: Mapping[str, Any]) -> bool:
    return permisos.ejerce_jefatura or permisos.es_administrador


def _jefatura_o_admin_mod(clave: str) -> Callable[[PermisosSidebar, Mapping[str, Any]], bool]:
    return lambda permisos, flags: (
        (permisos.ejerce_jefatura or permisos.es_administrador)
        and bool(flags.get(f'mod_{clave}', True))
    )


def _jefe_o_admin(permisos: PermisosSidebar, _flags: Mapping[str, Any]) -> bool:
    return permisos.es_administrador or permisos.es_jefe


def _solo_admin(permisos: PermisosSidebar, _flags: Mapping[str, Any]) -> bool:
    return permisos.es_administrador


def _eq(nombre: str) -> Callable[[str], bool]:
    return lambda url_name: url_name == nombre


def _en(nombres: frozenset[str]) -> Callable[[str], bool]:
    return lambda url_name: url_name in nombres


def _contiene(subcadena: str) -> Callable[[str], bool]:
    return lambda url_name: subcadena in url_name


def _eq_o_contiene(nombre: str, subcadena: str) -> Callable[[str], bool]:
    return lambda url_name: url_name == nombre or subcadena in url_name


ITEMS_SIDEBAR: dict[str, ItemSidebarDef] = {
    'dashboard': ItemSidebarDef(
        id='dashboard',
        titulo='Inicio',
        icono='fa-solid fa-chart-pie',
        url_name='autenticacion:dashboard',
        primario=False,
        visible=_siempre,
        activo=_eq('dashboard'),
        aria_current=_eq('dashboard'),
        owned_url_names=frozenset({'dashboard'}),
    ),
    'nuevo_documento': ItemSidebarDef(
        id='nuevo_documento',
        titulo='Nuevo Documento',
        icono='fa-solid fa-plus-circle',
        url_name='documentos:seleccionar_tipo',
        primario=True,
        visible=lambda _p, flags: bool(flags.get('mod_dpr', True) or flags.get('mod_otros_documentos', True)),
        activo=_eq('seleccionar_tipo'),
        aria_current=_eq('seleccionar_tipo'),
        owned_url_names=frozenset({'seleccionar_tipo'}),
    ),
    'catalogo': ItemSidebarDef(
        id='catalogo',
        titulo='Plantillas',
        icono='fa-solid fa-file-circle-check',
        url_name='documentos:catalogo',
        visible=_mod('otros_documentos'),
        activo=_eq('catalogo'),
        aria_current=_eq('catalogo'),
        owned_url_names=frozenset({'catalogo'}),
    ),
    'mis_documentos': ItemSidebarDef(
        id='mis_documentos',
        titulo='Mis Documentos',
        icono='fa-solid fa-file-lines',
        url_name='documentos:mis_documentos',
        visible=lambda _p, flags: bool(flags.get('mod_dpr', True) or flags.get('mod_otros_documentos', True)),
        activo=_eq('mis_documentos'),
        aria_current=_eq('mis_documentos'),
        owned_url_names=frozenset({'mis_documentos'}),
    ),
    'documentos_personales': ItemSidebarDef(
        id='documentos_personales',
        titulo='Mis documentos personales',
        icono='fa-solid fa-user-lock',
        url_name='documentos:documentos_personales',
        visible=_por_flag_y_mod('nav_docs_personales', 'otros_documentos'),
        activo=_eq('documentos_personales'),
        aria_current=_eq('documentos_personales'),
        owned_url_names=frozenset({'documentos_personales'}),
    ),
    'documentos_sgc_sin_codigo': ItemSidebarDef(
        id='documentos_sgc_sin_codigo',
        titulo='Documentos sin código',
        icono='fa-solid fa-box-archive',
        url_name='documentos:documentos_sgc_sin_codigo',
        visible=_por_flag_y_mod('nav_docs_sgc_sin_codigo', 'otros_documentos'),
        activo=_eq('documentos_sgc_sin_codigo'),
        aria_current=_eq('documentos_sgc_sin_codigo'),
        owned_url_names=frozenset({
            'documentos_sgc_sin_codigo',
            'documento_sin_codigo_crear',
            'documento_sin_codigo_detalle',
            'documento_sin_codigo_editar',
            'documento_sin_codigo_eliminar',
            'documento_sin_codigo_descargar',
            'documento_sin_codigo_aprobar',
            'documento_sin_codigo_rechazar',
        }),
    ),
    'lista_maestra': ItemSidebarDef(
        id='lista_maestra',
        titulo='Lista Maestra',
        icono='fa-solid fa-list-check',
        url_name='documentos:lista_maestra',
        visible=_por_flag_y_mod('nav_lista_maestra', 'lista_maestra'),
        activo=_contiene('lista_maestra'),
        aria_current=_eq('lista_maestra'),
        owned_url_names=frozenset({
            'lista_maestra',
            'lista_maestra_agregar_fila',
            'lista_maestra_editar_fila',
            'lista_maestra_eliminar_fila',
            'lista_maestra_sincronizar',
            'lista_maestra_generar',
            'lista_maestra_descargar',
            'lista_maestra_acceso',
            'lista_maestra_revocar',
        }),
    ),
    'programa_revision': ItemSidebarDef(
        id='programa_revision',
        titulo='Programa de Revisión',
        icono='fa-solid fa-calendar-days',
        url_name='documentos:programa_revision',
        visible=_por_flag_y_mod('nav_programa_revision', 'programa_revision'),
        activo=_contiene('programa_revision'),
        aria_current=_eq('programa_revision'),
        owned_url_names=frozenset({
            'programa_revision',
            'programa_revision_crear',
            'programa_revision_guardar',
            'programa_revision_copiar',
            'programa_revision_generar',
            'programa_revision_descargar',
            'programa_revision_version',
            'programa_revision_parametros',
            'programa_revision_acceso',
            'programa_revision_revocar',
        }),
    ),
    'minutas': ItemSidebarDef(
        id='minutas',
        titulo='Minutas',
        icono='fa-solid fa-people-group',
        url_name='documentos:minutas_lista',
        visible=_por_flag_y_mod('nav_minutas', 'minutas'),
        activo=_contiene('minuta'),
        aria_current=_eq('minutas_lista'),
        owned_url_names=frozenset({
            'minutas_lista',
            'minuta_crear',
            'minuta_editar',
            'minuta_detalle',
            'minuta_descargar',
            'minuta_acceso',
            'minuta_revocar',
        }),
    ),
    'organigrama': ItemSidebarDef(
        id='organigrama',
        titulo='Organigrama',
        icono='fa-solid fa-sitemap',
        url_name='documentos:organigrama_index',
        visible=_por_flag_y_mod('nav_organigrama', 'organigrama'),
        activo=_contiene('organigrama'),
        aria_current=_contiene('organigrama'),
        owned_url_names=frozenset({
            'organigrama_index',
            'organigrama_accesos',
            'organigrama_acceso_revocar',
            'organigrama_constructor',
            'organigrama_visor',
        }),
    ),
    'mapa_procesos': ItemSidebarDef(
        id='mapa_procesos',
        titulo='Mapa de Procesos',
        icono='fa-solid fa-diagram-project',
        url_name='documentos:mapa_procesos_index',
        visible=_por_flag_y_mod('nav_mapa_procesos', 'mapa_procesos'),
        activo=_contiene('mapa_procesos'),
        aria_current=_contiene('mapa_procesos'),
        owned_url_names=frozenset({
            'mapa_procesos_index',
            'mapa_procesos_accesos',
            'mapa_procesos_acceso_revocar',
            'mapa_procesos_constructor',
            'mapa_procesos_visor',
        }),
    ),
    'registros': ItemSidebarDef(
        id='registros',
        titulo='Formularios y Registros',
        icono='fa-solid fa-clipboard-check',
        url_name='documentos:registros_lista',
        visible=_mod('formatos'),
        activo=lambda u: 'registro' in u or u == 'formato_descargar_plantilla',
        aria_current=lambda u: 'registro' in u or u == 'formato_descargar_plantilla',
        owned_url_names=frozenset({
            'registros_lista',
            'registro_formato_lista',
            'registro_crear',
            'registro_editar',
            'registro_detalle',
            'registro_enviar',
            'registro_aprobar',
            'registro_rechazar',
            'registro_xlsx',
            'registro_pdf',
            'registro_descargar_archivo',
            'formato_descargar_plantilla',
            'registro_distribuir',
            'registro_subir_acuse',
            'registro_revocar_distribucion',
            'registro_constancia',
        }),
    ),
    'contexto_anual': ItemSidebarDef(
        id='contexto_anual',
        titulo='Contexto Anual',
        icono='fa-solid fa-compass',
        url_name='documentos:contexto_lista',
        visible=_por_flag_y_mod('nav_contexto_anual', 'contexto'),
        activo=_contiene('contexto_'),
        aria_current=_contiene('contexto_'),
        owned_url_names=frozenset({
            'contexto_lista',
            'contexto_iniciar',
            'contexto_iniciar_consolidado',
            'contexto_accesos',
            'contexto_acceso_revocar',
            'contexto_workspace',
            'contexto_cambiar_estado',
            'contexto_descargar',
        }),
    ),
    'indicadores': ItemSidebarDef(
        id='indicadores',
        titulo='Indicadores',
        icono='fa-solid fa-chart-line',
        url_name='documentos:indicadores_lista',
        visible=_jefatura_o_admin_mod('indicadores'),
        activo=_contiene('indicador'),
        aria_current=_contiene('indicador'),
        owned_url_names=frozenset({
            'indicadores_lista',
            'indicador_crear',
            'indicador_detalle',
            'indicador_editar',
        }),
    ),
    'bandeja_aprobaciones': ItemSidebarDef(
        id='bandeja_aprobaciones',
        titulo='Bandeja de aprobaciones',
        icono='fa-solid fa-stamp',
        url_name='documentos:bandeja_aprobaciones',
        visible=lambda permisos, flags: (
            (permisos.ejerce_jefatura or permisos.es_administrador)
            and bool(flags.get('mod_dpr', True) or flags.get('mod_otros_documentos', True))
        ),
        activo=_eq('bandeja_aprobaciones'),
        aria_current=_eq('bandeja_aprobaciones'),
        owned_url_names=frozenset({'bandeja_aprobaciones'}),
    ),
    'departamento': ItemSidebarDef(
        id='departamento',
        titulo='Departamento',
        icono='fa-solid fa-building',
        url_name='documentos:documentos_departamento',
        visible=lambda permisos, flags: (
            (permisos.ejerce_jefatura or permisos.es_administrador)
            and bool(flags.get('mod_dpr', True) or flags.get('mod_otros_documentos', True))
        ),
        activo=_eq('documentos_departamento'),
        aria_current=_eq('documentos_departamento'),
        owned_url_names=frozenset({'documentos_departamento'}),
    ),
    'configuracion': ItemSidebarDef(
        id='configuracion',
        titulo='Panel',
        icono='fa-solid fa-gauge-high',
        url_name='documentos:configuracion',
        visible=_jefe_o_admin,
        activo=_eq('configuracion'),
        aria_current=_eq('configuracion'),
        owned_url_names=frozenset({'configuracion'}),
    ),
    'formatos': ItemSidebarDef(
        id='formatos',
        titulo='Formatos / Formularios',
        icono='fa-solid fa-file-circle-plus',
        url_name='documentos:formatos_lista',
        visible=_jefe_o_admin,
        activo=lambda u: (
            u in ('formatos_lista', 'formato_crear', 'formato_editar', 'formato_constructor', 'formato_preview')
            or 'seccion_' in u
            or 'campo_' in u
        ),
        aria_current=_eq('formatos_lista'),
        owned_url_names=frozenset({
            'formatos_lista',
            'formato_crear',
            'formato_editar',
            'formato_eliminar',
            'formato_reactivar',
            'formato_constructor',
            'formato_publicar',
            'formato_preview',
            'formato_regenerar_preview',
            'formato_accesos',
            'formato_acceso_revocar',
            'seccion_crear',
            'seccion_editar',
            'seccion_eliminar',
            'campo_crear',
            'campo_editar',
            'campo_eliminar',
        }),
    ),
    'tipos_documento': ItemSidebarDef(
        id='tipos_documento',
        titulo='Tipos de Documento',
        icono='fa-solid fa-tags',
        url_name='documentos:tipos_documento_lista',
        visible=_jefe_o_admin,
        activo=_eq_o_contiene('tipos_documento_lista', 'tipo_documento_'),
        aria_current=_eq('tipos_documento_lista'),
        owned_url_names=frozenset({
            'tipos_documento_lista',
            'tipo_documento_crear',
            'tipo_documento_editar',
            'tipo_documento_eliminar',
            'tipo_documento_reactivar',
        }),
    ),
    'periodos': ItemSidebarDef(
        id='periodos',
        titulo='Períodos',
        icono='fa-solid fa-clock',
        url_name='documentos:periodos_lista',
        visible=_jefe_o_admin,
        activo=_eq_o_contiene('periodos_lista', 'periodo_'),
        aria_current=_eq('periodos_lista'),
        owned_url_names=frozenset({
            'periodos_lista',
            'periodo_crear',
            'periodo_editar',
            'periodo_eliminar',
            'periodo_reactivar',
        }),
    ),
    'ciclo_vida': ItemSidebarDef(
        id='ciclo_vida',
        titulo='Ciclo de Vida',
        icono='fa-solid fa-arrows-spin',
        url_name='documentos:ciclo_vida',
        visible=_jefe_o_admin,
        activo=_eq('ciclo_vida'),
        aria_current=_eq('ciclo_vida'),
        owned_url_names=frozenset({'ciclo_vida'}),
    ),
    'delegaciones': ItemSidebarDef(
        id='delegaciones',
        titulo='Delegaciones de Jefatura',
        icono='fa-solid fa-user-shield',
        url_name='documentos:delegaciones_jefatura',
        visible=_jefe_o_admin,
        activo=_eq('delegaciones_jefatura'),
        aria_current=_eq('delegaciones_jefatura'),
        owned_url_names=frozenset({'delegaciones_jefatura', 'revocar_delegacion'}),
    ),
    'transferencia_masiva': ItemSidebarDef(
        id='transferencia_masiva',
        titulo='Transferencia Masiva',
        icono='fa-solid fa-plane-departure',
        url_name='documentos:transferencia_masiva',
        visible=_jefe_o_admin,
        activo=_eq('transferencia_masiva'),
        aria_current=_eq('transferencia_masiva'),
        owned_url_names=frozenset({'transferencia_masiva'}),
    ),
    'auditoria': ItemSidebarDef(
        id='auditoria',
        titulo='Auditoría',
        icono='fa-solid fa-clipboard-list',
        url_name='documentos:auditoria_lista',
        visible=_jefe_o_admin,
        activo=_en(frozenset({'auditoria_lista', 'auditoria_detalle'})),
        aria_current=_eq('auditoria_lista'),
        owned_url_names=frozenset({
            'auditoria_lista',
            'auditoria_detalle',
            'auditoria_reporte_pdf',
        }),
    ),
    'roles_permisos': ItemSidebarDef(
        id='roles_permisos',
        titulo='Roles y Permisos',
        icono='fa-solid fa-shield-halved',
        url_name='documentos:roles_permisos',
        visible=_jefe_o_admin,
        activo=_eq('roles_permisos'),
        aria_current=_eq('roles_permisos'),
        owned_url_names=frozenset({'roles_permisos'}),
    ),
    'empresas': ItemSidebarDef(
        id='empresas',
        titulo='Empresas',
        icono='fa-solid fa-sitemap',
        url_name='documentos:empresas_lista',
        visible=_solo_admin,
        activo=_eq_o_contiene('empresas_lista', 'empresa_'),
        aria_current=_eq('empresas_lista'),
        owned_url_names=frozenset({
            'empresas_lista',
            'empresa_crear',
            'empresa_editar',
            'empresa_cambiar_estado',
            'api_empresa_mover_departamento',
        }),
    ),
    'departamentos': ItemSidebarDef(
        id='departamentos',
        titulo='Departamentos',
        icono='fa-solid fa-building',
        url_name='documentos:departamentos_lista',
        visible=_solo_admin,
        activo=_eq_o_contiene('departamentos_lista', 'departamento_'),
        aria_current=_eq('departamentos_lista'),
        owned_url_names=frozenset({
            'departamentos_lista',
            'departamento_crear',
            'departamento_editar',
            'departamento_eliminar',
        }),
    ),
    'usuarios': ItemSidebarDef(
        id='usuarios',
        titulo='Usuarios',
        icono='fa-solid fa-users',
        url_name='autenticacion:gestionar_usuarios',
        visible=_solo_admin,
        activo=_en(frozenset({'gestionar_usuarios', 'ver_usuario'})),
        aria_current=_eq('gestionar_usuarios'),
        owned_url_names=frozenset({'gestionar_usuarios', 'ver_usuario'}),
    ),
    'auditoria_reportes': ItemSidebarDef(
        id='auditoria_reportes',
        titulo='Reportes de Auditoría',
        icono='fa-solid fa-file-pdf',
        url_name='documentos:auditoria_reportes_lista',
        visible=_solo_admin,
        activo=_en(frozenset({'auditoria_reportes_lista', 'auditoria_reporte_descarga'})),
        aria_current=_eq('auditoria_reportes_lista'),
        owned_url_names=frozenset({'auditoria_reportes_lista', 'auditoria_reporte_descarga'}),
    ),
    'configuracion_acceso': ItemSidebarDef(
        id='configuracion_acceso',
        titulo='Control de Acceso',
        icono='fa-solid fa-key',
        url_name='documentos:configuracion_acceso',
        visible=_solo_admin,
        activo=_eq('configuracion_acceso'),
        aria_current=_eq('configuracion_acceso'),
        owned_url_names=frozenset({'configuracion_acceso'}),
    ),
    'configuracion_ia': ItemSidebarDef(
        id='configuracion_ia',
        titulo='Inteligencia Artificial',
        icono='fa-solid fa-robot',
        url_name='documentos:configuracion_ia',
        visible=_solo_admin,
        activo=_en(frozenset({
            'configuracion_ia',
            'api_ia_probar_conexion',
            'api_ia_actualizar_modelos',
        })),
        aria_current=_eq('configuracion_ia'),
        owned_url_names=frozenset({
            'configuracion_ia',
            'api_ia_probar_conexion',
            'api_ia_actualizar_modelos',
        }),
    ),
}

_ENTRADAS_CONFIG_COMPLETA: tuple[str | tuple[str, str], ...] = (
    'configuracion',
    'formatos',
    'tipos_documento',
    'periodos',
    'ciclo_vida',
    'delegaciones',
    'transferencia_masiva',
    'auditoria',
    'roles_permisos',
    ('label', 'Administración'),
    'empresas',
    'departamentos',
    'usuarios',
    'auditoria_reportes',
    'configuracion_acceso',
    'configuracion_ia',
)

_ENTRADAS_CONFIG_ISO: tuple[str | tuple[str, str], ...] = (
    ('label', 'Catálogos y Flujos'),
    'configuracion',
    'formatos',
    'tipos_documento',
    'periodos',
    'ciclo_vida',
    'delegaciones',
    'transferencia_masiva',
    'auditoria',
    'roles_permisos',
    ('label', 'Administración'),
    'empresas',
    'departamentos',
    'usuarios',
    'auditoria_reportes',
    'configuracion_acceso',
    'configuracion_ia',
)

_ENTRADAS_CONFIG_COMPACTA: tuple[str | tuple[str, str], ...] = (
    ('override', 'configuracion:Panel de Configuración'),
    'formatos',
    'auditoria',
    'empresas',
    'departamentos',
    'usuarios',
    'configuracion_acceso',
    'configuracion_ia',
)

ESTILOS_SIDEBAR: tuple[EstiloSidebarDef, ...] = (
    EstiloSidebarDef(
        id='clasico',
        titulo='Clásico (actual)',
        badge='Original',
        descripcion='Inicio y Nuevo Documento fijos arriba; el resto en Documentación y Configuración.',
        fijos=('dashboard', 'nuevo_documento'),
        grupos=(
            GrupoSidebarDef(
                id='documentacion',
                titulo='Documentación',
                icono='fa-solid fa-folder-tree',
                default_open=True,
                entradas=(
                    'catalogo',
                    'mis_documentos',
                    'documentos_personales',
                    'documentos_sgc_sin_codigo',
                    'lista_maestra',
                    'programa_revision',
                    'minutas',
                    'organigrama',
                    'mapa_procesos',
                    'registros',
                    'contexto_anual',
                    'indicadores',
                    'bandeja_aprobaciones',
                    'departamento',
                ),
            ),
            GrupoSidebarDef(
                id='configuracion',
                titulo='Configuración',
                icono='fa-solid fa-gear',
                default_open=False,
                divider_before=True,
                entradas=_ENTRADAS_CONFIG_COMPLETA,
                extra_url_names=URLS_CONFIGURACION,
            ),
        ),
    ),
    EstiloSidebarDef(
        id='prioridad',
        titulo='Por prioridad diaria',
        badge='Recomendado',
        descripcion='Aprobaciones y Registros siempre a mano; separa Documentos de Gestión SGC.',
        fijos=('dashboard', 'nuevo_documento', 'bandeja_aprobaciones', 'registros'),
        grupos=(
            GrupoSidebarDef(
                id='documentos',
                titulo='Documentos',
                icono='fa-solid fa-folder-open',
                default_open=True,
                entradas=(
                    'mis_documentos',
                    'catalogo',
                    'departamento',
                    'documentos_personales',
                    'documentos_sgc_sin_codigo',
                ),
            ),
            GrupoSidebarDef(
                id='sgc',
                titulo='Gestión SGC',
                icono='fa-solid fa-compass',
                default_open=False,
                entradas=(
                    'lista_maestra',
                    'programa_revision',
                    'minutas',
                    'contexto_anual',
                    'indicadores',
                    'organigrama',
                    'mapa_procesos',
                ),
            ),
            GrupoSidebarDef(
                id='configuracion',
                titulo='Configuración',
                icono='fa-solid fa-gear',
                default_open=False,
                divider_before=True,
                entradas=_ENTRADAS_CONFIG_COMPLETA,
                extra_url_names=URLS_CONFIGURACION,
            ),
        ),
    ),
    EstiloSidebarDef(
        id='iso',
        titulo='Por tipo de módulo (ISO)',
        badge='Temático',
        descripcion='Cuatro bloques ordenados por naturaleza: Trabajo diario, Control SGC, Institucional y Configuración.',
        fijos=('dashboard', 'nuevo_documento'),
        grupos=(
            GrupoSidebarDef(
                id='operacion',
                titulo='Trabajo diario',
                icono='fa-solid fa-briefcase',
                default_open=True,
                entradas=(
                    'mis_documentos',
                    'registros',
                    'catalogo',
                    'bandeja_aprobaciones',
                    'departamento',
                    'documentos_personales',
                    'documentos_sgc_sin_codigo',
                ),
            ),
            GrupoSidebarDef(
                id='calidad',
                titulo='Control SGC',
                icono='fa-solid fa-award',
                default_open=False,
                entradas=(
                    'lista_maestra',
                    'programa_revision',
                    'minutas',
                    'contexto_anual',
                    'indicadores',
                ),
            ),
            GrupoSidebarDef(
                id='institucional',
                titulo='Institucional',
                icono='fa-solid fa-sitemap',
                default_open=False,
                entradas=(
                    'organigrama',
                    'mapa_procesos',
                ),
            ),
            GrupoSidebarDef(
                id='configuracion',
                titulo='Configuración',
                icono='fa-solid fa-gear',
                default_open=False,
                divider_before=True,
                entradas=_ENTRADAS_CONFIG_ISO,
                extra_url_names=URLS_CONFIGURACION,
            ),
        ),
    ),
    EstiloSidebarDef(
        id='compacto',
        titulo='Ultra-compacto',
        badge='Menos scroll',
        descripcion='Deja Aprobaciones fija y recorta Configuración a lo esencial (el resto vive en el Panel).',
        fijos=('dashboard', 'nuevo_documento', 'bandeja_aprobaciones'),
        grupos=(
            GrupoSidebarDef(
                id='documentos',
                titulo='Documentos y Registros',
                icono='fa-solid fa-folder-open',
                default_open=True,
                entradas=(
                    'mis_documentos',
                    'registros',
                    'catalogo',
                    'departamento',
                    'documentos_personales',
                    'documentos_sgc_sin_codigo',
                ),
            ),
            GrupoSidebarDef(
                id='sgc',
                titulo='SGC y Organización',
                icono='fa-solid fa-compass',
                default_open=False,
                entradas=(
                    'lista_maestra',
                    'programa_revision',
                    'minutas',
                    'contexto_anual',
                    'indicadores',
                    'organigrama',
                    'mapa_procesos',
                ),
            ),
            GrupoSidebarDef(
                id='configuracion',
                titulo='Configuración',
                icono='fa-solid fa-gear',
                default_open=False,
                divider_before=True,
                entradas=_ENTRADAS_CONFIG_COMPACTA,
                extra_url_names=URLS_CONFIGURACION,
            ),
        ),
    ),
    EstiloSidebarDef(
        id='hibrido',
        titulo='Híbrido (Prioridad + Compacto)',
        badge='Equilibrado',
        descripcion='Combina los 4 accesos fijos de Prioridad con SGC unificado y Configuración resumida.',
        fijos=('dashboard', 'nuevo_documento', 'bandeja_aprobaciones', 'registros'),
        grupos=(
            GrupoSidebarDef(
                id='documentos',
                titulo='Documentos',
                icono='fa-solid fa-folder-open',
                default_open=True,
                entradas=(
                    'mis_documentos',
                    'catalogo',
                    'departamento',
                    'documentos_personales',
                    'documentos_sgc_sin_codigo',
                ),
            ),
            GrupoSidebarDef(
                id='sgc',
                titulo='SGC e Institucional',
                icono='fa-solid fa-compass',
                default_open=False,
                entradas=(
                    'lista_maestra',
                    'programa_revision',
                    'minutas',
                    'contexto_anual',
                    'indicadores',
                    'organigrama',
                    'mapa_procesos',
                ),
            ),
            GrupoSidebarDef(
                id='configuracion',
                titulo='Configuración',
                icono='fa-solid fa-gear',
                default_open=False,
                divider_before=True,
                entradas=_ENTRADAS_CONFIG_COMPACTA,
                extra_url_names=URLS_CONFIGURACION,
            ),
        ),
    ),
)

_ESTILOS_POR_ID: dict[str, EstiloSidebarDef] = {e.id: e for e in ESTILOS_SIDEBAR}
ESTILOS_VALIDOS: frozenset[str] = frozenset(_ESTILOS_POR_ID.keys())
ACORDEONES_VALIDOS: frozenset[str] = frozenset({'independiente', 'exclusivo'})

OPCIONES_ACORDEON: tuple[dict[str, str], ...] = (
    {
        'id': 'independiente',
        'titulo': 'Independiente',
        'descripcion': 'Puedes mantener varios grupos abiertos al mismo tiempo.',
    },
    {
        'id': 'exclusivo',
        'titulo': 'Exclusivo (acordeón)',
        'descripcion': 'Al abrir un grupo, el anterior se cierra automáticamente para ahorrar espacio.',
    },
)

ESTILOS_PERFIL: tuple[dict[str, str], ...] = (
    {
        'id': 'hero_tabs',
        'titulo': 'Cabecera + Pestañas',
        'badge': 'Recomendado',
        'descripcion': 'Encabezado con foto y KPIs arriba + 4 pestañas limpias.',
    },
    {
        'id': 'settings',
        'titulo': 'Configuración lateral',
        'badge': 'Estilo SaaS',
        'descripcion': 'Menú vertical de secciones a la izquierda y panel enfocado a la derecha.',
    },
    {
        'id': 'bento',
        'titulo': 'Bento balanceado',
        'badge': 'Sin pestañas',
        'descripcion': 'Todo visible en un solo vistazo con tarjetas equilibradas.',
    },
    {
        'id': 'minimal',
        'titulo': 'Minimalista',
        'badge': '3 pestañas',
        'descripcion': 'Cabecera superior compacta y solo 3 secciones esenciales.',
    },
)

PERFIL_ESTILOS_VALIDOS: frozenset[str] = frozenset(e['id'] for e in ESTILOS_PERFIL)

ESTILOS_CONTEXTO: tuple[dict[str, str], ...] = (
    {
        'id': 'interactivo',
        'titulo': 'Interactivo (Espacio dinámico)',
        'badge': 'Recomendado',
        'descripcion': 'Pestañas reactivas, tarjetas FODA, trazabilidad rápida y filtros dinámicos.',
    },
    {
        'id': 'ejecutivo',
        'titulo': 'Clásico / Ejecutivo (Tablas de reunión)',
        'badge': 'Directorio',
        'descripcion': 'Vista continua en tablas formales orientada a revisión directiva y trazabilidad completa.',
    },
)

ESTILOS_DASHBOARD: tuple[dict[str, str], ...] = (
    {
        'id': 'operaciones',
        'titulo': 'Centro de Operaciones SGC',
        'badge': 'Recomendado',
        'descripcion': 'Pendientes por rol arriba, 4 KPIs clicables, pulso SGC, accesos rápidos y actividad.',
    },
    {
        'id': 'ejecutivo',
        'titulo': 'Ejecutivo Analítico ISO 9001',
        'badge': 'Analítico ISO',
        'descripcion': 'Gráfico de estados, barras por tipo, termómetro de vigencia y métricas directivas.',
    },
    {
        'id': 'bento',
        'titulo': 'Bento Moderno',
        'badge': 'Tarjetas Bento',
        'descripcion': 'Mosaico equilibrado sin huecos laterales, alineado visualmente con tu perfil.',
    },
)

DASHBOARD_ESTILOS_VALIDOS: frozenset[str] = frozenset(e['id'] for e in ESTILOS_DASHBOARD)


def obtener_estilo_sidebar(estilo: str | None) -> EstiloSidebarDef:
    """Devuelve la definición de estilo solicitada o ``clasico`` como respaldo."""
    if estilo and estilo in _ESTILOS_POR_ID:
        return _ESTILOS_POR_ID[estilo]
    return _ESTILOS_POR_ID['clasico']


def obtener_preferencias_usuario(usuario: Any) -> tuple[str, str]:
    """Lee las preferencias válidas de sidebar desde el perfil del usuario."""
    if usuario is None or not getattr(usuario, 'is_authenticated', False):
        return 'clasico', 'independiente'
    perfil = getattr(usuario, 'perfil', None)
    if perfil is None:
        return 'clasico', 'independiente'
    estilo = getattr(perfil, 'sidebar_estilo', 'clasico') or 'clasico'
    acordeon = getattr(perfil, 'sidebar_acordeon', 'independiente') or 'independiente'
    if estilo not in ESTILOS_VALIDOS:
        estilo = 'clasico'
    if acordeon not in ACORDEONES_VALIDOS:
        acordeon = 'independiente'
    return estilo, acordeon


def _permisos_usuario(usuario: Any) -> PermisosSidebar:
    if usuario is None or not getattr(usuario, 'is_authenticated', False):
        return PermisosSidebar()
    perfil = getattr(usuario, 'perfil', None)
    if perfil is None:
        return PermisosSidebar()
    return PermisosSidebar(
        es_administrador=bool(getattr(perfil, 'es_administrador', False)),
        es_jefe=bool(getattr(perfil, 'es_jefe', False)),
        ejerce_jefatura=bool(getattr(perfil, 'ejerce_jefatura', False)),
    )


def _item_match_url(item: ItemSidebarDef, url_name: str) -> bool:
    if not url_name:
        return False
    return url_name in item.owned_url_names or item.activo(url_name)


def resolver_grupo_activo(url_name: str, estilo: str = 'clasico') -> str:
    """Calcula el id del grupo colapsable que contiene ``url_name`` en el preset dado."""
    if not url_name:
        return ''
    estilo_def = obtener_estilo_sidebar(estilo)
    for item_id in estilo_def.fijos:
        item = ITEMS_SIDEBAR[item_id]
        if _item_match_url(item, url_name):
            return ''

    for grupo_def in estilo_def.grupos:
        if url_name in grupo_def.extra_url_names:
            return grupo_def.id
        for entrada in grupo_def.entradas:
            if isinstance(entrada, tuple):
                kind, spec = entrada
                if kind == 'label':
                    continue
                item_id = spec.split(':', 1)[0]
            else:
                item_id = entrada
            item = ITEMS_SIDEBAR[item_id]
            if _item_match_url(item, url_name):
                return grupo_def.id
    return ''


def _render_item(
    item: ItemSidebarDef,
    url_name: str,
    *,
    titulo_override: str | None = None,
) -> dict[str, Any]:
    return {
        'tipo': 'link',
        'id': item.id,
        'titulo': titulo_override or item.titulo,
        'icono': item.icono,
        'url': reverse(item.url_name),
        'primario': item.primario,
        'activo': bool(url_name and item.activo(url_name)),
        'aria_current': bool(url_name and item.aria_current(url_name)),
    }


def _filtrar_entradas_grupo(
    grupo_def: GrupoSidebarDef,
    permisos: PermisosSidebar,
    flags_nav: Mapping[str, Any],
    url_name: str,
) -> list[dict[str, Any]]:
    """Construye entradas visibles eliminando subetiquetas sin enlaces debajo."""
    bloques: list[tuple[str | None, list[dict[str, Any]]]] = []
    etiqueta_actual: str | None = None
    items_actuales: list[dict[str, Any]] = []

    for entrada in grupo_def.entradas:
        if isinstance(entrada, tuple):
            kind, spec = entrada
            if kind == 'label':
                if items_actuales:
                    bloques.append((etiqueta_actual, items_actuales))
                etiqueta_actual = spec
                items_actuales = []
                continue
            if kind == 'override':
                item_id, titulo_override = spec.split(':', 1)
            else:
                continue
        else:
            item_id = entrada
            titulo_override = None

        item = ITEMS_SIDEBAR[item_id]
        if item.visible(permisos, flags_nav):
            items_actuales.append(
                _render_item(item, url_name, titulo_override=titulo_override),
            )

    if items_actuales:
        bloques.append((etiqueta_actual, items_actuales))

    entradas: list[dict[str, Any]] = []
    for etiqueta, items in bloques:
        if etiqueta:
            entradas.append({'tipo': 'label', 'titulo': etiqueta})
        entradas.extend(items)
    return entradas


def construir_sidebar(
    usuario: Any,
    url_name: str,
    flags_nav: Mapping[str, Any],
    *,
    estilo: str = 'clasico',
    acordeon: str = 'independiente',
) -> dict[str, Any]:
    """Construye la estructura lista para pintar ``_sidebar_nav.html``."""
    url_name = url_name or ''
    estilo_def = obtener_estilo_sidebar(estilo)
    acordeon_norm = acordeon if acordeon in ACORDEONES_VALIDOS else 'independiente'
    permisos = _permisos_usuario(usuario)
    grupo_activo = resolver_grupo_activo(url_name, estilo_def.id)

    fijos: list[dict[str, Any]] = []
    for item_id in estilo_def.fijos:
        item = ITEMS_SIDEBAR[item_id]
        if item.visible(permisos, flags_nav):
            fijos.append(_render_item(item, url_name))

    grupos_brutos: list[dict[str, Any]] = []
    hay_grupo_activo = False
    for grupo_def in estilo_def.grupos:
        entradas = _filtrar_entradas_grupo(grupo_def, permisos, flags_nav, url_name)
        if not entradas:
            continue
        tiene_activo = grupo_def.id == grupo_activo
        if tiene_activo:
            hay_grupo_activo = True
        grupos_brutos.append({
            'id': grupo_def.id,
            'titulo': grupo_def.titulo,
            'icono': grupo_def.icono,
            'divider_before': grupo_def.divider_before,
            'tiene_activo': tiene_activo,
            'default_open': grupo_def.default_open,
            'entradas': entradas,
        })

    ya_abrio_en_exclusivo = False
    for grupo in grupos_brutos:
        if acordeon_norm == 'exclusivo':
            if hay_grupo_activo:
                abierto = grupo['tiene_activo']
            elif grupo['default_open'] and not ya_abrio_en_exclusivo:
                abierto = True
                ya_abrio_en_exclusivo = True
            else:
                abierto = False
        else:
            abierto = bool(grupo['default_open'] or grupo['tiene_activo'])
        grupo['abierto'] = abierto

    return {
        'estilo': estilo_def.id,
        'acordeon': acordeon_norm,
        'grupo_activo': grupo_activo if hay_grupo_activo else '',
        'fijos': fijos,
        'grupos': grupos_brutos,
    }
