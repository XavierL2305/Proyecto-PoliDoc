"""Contexto de navegación de la barra lateral.

Calcula las banderas de acceso por apartado (consolidadas y cacheadas por
usuario con respaldo fail-open en Redis), lee las preferencias de estilo y
acordeón del usuario, determina el grupo activo y construye ``sidebar_nav``
desde ``autenticacion.services.sidebar_nav`` (SOLID: una sola fuente).
"""

from .services.sidebar_nav import (
    URLS_CONFIGURACION,
    URLS_DOCUMENTACION,
    construir_sidebar,
    obtener_preferencias_usuario,
    resolver_grupo_activo,
)

__all__ = ['URLS_DOCUMENTACION', 'URLS_CONFIGURACION', 'navegacion']

_CODIGOS_MENU_EXCLUSIVOS = ('SGC-FOR-006', 'SGC-FOR-007', 'SGC-FOR-009')


def _calcular_flags_menu(usuario) -> tuple[dict, bool]:
    """Calcula banderas ``nav_*`` en un mínimo de consultas y retorna ``(flags, cacheable)``."""
    flags = {}
    cacheable = True

    try:
        from documentos.services import documentos_sin_codigo as svc

        flags.update(svc.context_menu(usuario))
    except Exception:  # noqa: BLE001 - el menú nunca debe romper la página
        cacheable = False
        flags.update({
            'nav_docs_personales': False,
            'nav_docs_sgc_sin_codigo': False,
            'nav_puede_crear_personal': False,
            'nav_puede_crear_sgc': False,
        })

    try:
        from documentos.services import acceso_formato

        visibles = acceso_formato.codigos_visibles(usuario, _CODIGOS_MENU_EXCLUSIVOS)
        flags['nav_lista_maestra'] = 'SGC-FOR-006' in visibles
        flags['nav_programa_revision'] = 'SGC-FOR-007' in visibles
        flags['nav_minutas'] = 'SGC-FOR-009' in visibles
    except Exception:  # noqa: BLE001
        cacheable = False
        flags['nav_lista_maestra'] = False
        flags['nav_programa_revision'] = False
        flags['nav_minutas'] = False

    try:
        from documentos.views_contexto import puede_acceder_contexto

        flags['nav_contexto_anual'] = puede_acceder_contexto(usuario)
    except Exception:  # noqa: BLE001
        cacheable = False
        flags['nav_contexto_anual'] = False

    try:
        from documentos.services import acceso_formato
        from documentos.services import organigrama as org_svc

        editables = acceso_formato.tipos_editables(
            usuario, (org_svc.TIPO_ORGANIGRAMA, org_svc.TIPO_MAPA_PROCESOS),
        )
        puede_editar_org = org_svc.TIPO_ORGANIGRAMA in editables
        puede_editar_map = org_svc.TIPO_MAPA_PROCESOS in editables
        if puede_editar_org:
            flags['nav_organigrama'] = True
        else:
            org_doc = org_svc.obtener_organigrama_vigente()
            flags['nav_organigrama'] = bool(
                org_doc and org_svc.puede_ver_organigrama(
                    usuario, org_doc, es_editor=False,
                )
            )
        if puede_editar_map:
            flags['nav_mapa_procesos'] = True
        else:
            mapas = org_svc.listar_mapas_procesos_vigentes()
            flags['nav_mapa_procesos'] = any(
                d is not None and org_svc.puede_ver_organigrama(
                    usuario, d, es_editor=False,
                )
                for d in mapas.values()
            )
    except Exception:  # noqa: BLE001
        cacheable = False
        flags['nav_organigrama'] = False
        flags['nav_mapa_procesos'] = False

    return flags, cacheable


def navegacion(request):
    """Contexto de la barra lateral.

    Agrega ``sidebar_grupo_activo``, ``sidebar_estilo``, ``sidebar_acordeon``,
    ``sidebar_nav`` y las banderas de acceso por módulo/apartado.
    """
    match = getattr(request, 'resolver_match', None)
    url_name = (getattr(match, 'url_name', '') or '')
    usuario = getattr(request, 'user', None)
    estilo, acordeon = obtener_preferencias_usuario(usuario)
    grupo = resolver_grupo_activo(url_name, estilo)

    contexto = {
        'sidebar_grupo_activo': grupo,
        'sidebar_estilo': estilo,
        'sidebar_acordeon': acordeon,
    }

    if usuario is not None and usuario.is_authenticated:
        from documentos.cache_utils import guardar_menu_usuario, obtener_menu_usuario

        flags = obtener_menu_usuario(usuario.id)
        if flags is None:
            flags, cacheable = _calcular_flags_menu(usuario)
            if cacheable:
                guardar_menu_usuario(usuario.id, flags)
        contexto.update(flags)
        try:
            from documentos.services.configuracion_acceso import flags_modulos_para_usuario

            contexto.update(flags_modulos_para_usuario(usuario))
        except Exception:  # noqa: BLE001 - el menú nunca debe romper la página
            pass
        contexto['sidebar_nav'] = construir_sidebar(
            usuario,
            url_name,
            contexto,
            estilo=estilo,
            acordeon=acordeon,
        )
        try:
            from documentos.services.asesor_iso import construir_contexto_navbar_asesor

            contexto['asesor_iso_nav'] = construir_contexto_navbar_asesor(usuario)
        except Exception:  # noqa: BLE001 - el navbar nunca debe romper la página
            contexto['asesor_iso_nav'] = {'visible': False}
        try:
            from .services.presencia import obtener_aviso_mantenimiento

            contexto['aviso_mantenimiento'] = obtener_aviso_mantenimiento()
        except Exception:  # noqa: BLE001
            contexto['aviso_mantenimiento'] = None
    else:
        contexto['asesor_iso_nav'] = {'visible': False}
        contexto['aviso_mantenimiento'] = None
        contexto['sidebar_nav'] = {
            'estilo': estilo,
            'acordeon': acordeon,
            'grupo_activo': grupo,
            'fijos': [],
            'grupos': [],
        }
    return contexto
