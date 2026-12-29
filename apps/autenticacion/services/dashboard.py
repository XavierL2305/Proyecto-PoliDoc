"""Servicio modular de métricas y contexto para el Panel Principal (/inicio/)."""
from __future__ import annotations

import math

from django.db.models import Avg, Count, Q
from django.urls import reverse
from django.utils import timezone

from auditoria.services import obtener_logs
from documentos.models import (
    AnalisisContextoAnual,
    AprobacionPlanilla,
    AsignacionDocumento,
    DistribucionDocumento,
    Documento,
    EvaluacionRiesgo,
    FactorContexto,
    Indicador,
    MedicionIndicador,
    PlanTratamientoContexto,
    SolicitudAprobacionDocumento,
    SolicitudDescarga,
    VersionDocumento,
)
from documentos.services.dpr import dpr_pendiente_riesgos_oportunidades
from documentos.services.vigencia import calcular_conteos_vigencia

from ..api import conteo_no_leidas
from .sidebar_nav import DASHBOARD_ESTILOS_VALIDOS

_DONUT_RADIO = 38.0
_DONUT_CIRCUNFERENCIA = 2.0 * math.pi * _DONUT_RADIO


def _resolver_dashboard_estilo(perfil) -> str:
    valor = getattr(perfil, 'dashboard_estilo', '') if perfil else ''
    return valor if valor in DASHBOARD_ESTILOS_VALIDOS else 'operaciones'


def _construir_estados_resumen(resumen_docs: dict) -> list[dict]:
    total = resumen_docs.get('total') or 0
    definiciones = (
        ('activo', 'Activos', resumen_docs.get('activos') or 0, '#10B981'),
        ('en_revision', 'En revisión', resumen_docs.get('en_revision') or 0, '#3B82F6'),
        ('borrador', 'Borradores', resumen_docs.get('borradores') or 0, '#F59E0B'),
        ('obsoleto', 'Obsoletos', resumen_docs.get('obsoletos') or 0, '#EF4444'),
    )
    acumulado = 0.0
    salida = []
    for clave, label, count, color in definiciones:
        pct = round((count / total) * 100) if total else 0
        dash_len = round((_DONUT_CIRCUNFERENCIA * count) / total, 2) if total else 0.0
        salida.append({
            'clave': clave,
            'label': label,
            'count': count,
            'pct': pct,
            'color': color,
            'dash_len': f'{dash_len:.2f}',
            'dash_offset': f'{-acumulado:.2f}',
        })
        acumulado += dash_len
    return salida


def _construir_pendientes_atencion(
    user,
    perfil,
    solicitudes_descarga_pend: int,
    *,
    seguimiento_indicadores: dict | None = None,
) -> list[dict]:
    items = []
    aprobs_doc = SolicitudAprobacionDocumento.objects.filter(
        aprobador=user, estado='pendiente',
    ).count()
    if aprobs_doc:
        items.append({
            'clave': 'aprobaciones_doc',
            'label': 'Aprobación de documentos',
            'count': aprobs_doc,
            'icono': 'fa-file-signature',
            'tono': 'primary',
            'url': reverse('documentos:bandeja_aprobaciones'),
        })

    aprobs_planilla = AprobacionPlanilla.objects.filter(
        aprobador=user, estado='pendiente',
    ).count()
    if aprobs_planilla:
        items.append({
            'clave': 'aprobaciones_planilla',
            'label': 'Planillas por aprobar',
            'count': aprobs_planilla,
            'icono': 'fa-code-branch',
            'tono': 'info',
            'url': reverse('documentos:bandeja_aprobaciones'),
        })

    if solicitudes_descarga_pend:
        items.append({
            'clave': 'descargas',
            'label': 'Solicitudes de descarga',
            'count': solicitudes_descarga_pend,
            'icono': 'fa-download',
            'tono': 'warning',
            'url': reverse('documentos:bandeja_aprobaciones'),
        })

    firmas_pend = DistribucionDocumento.objects.filter(
        usuario=user, estado_firma='pendiente',
    ).count()
    if firmas_pend:
        items.append({
            'clave': 'firmas',
            'label': 'Firmas de recepción pendientes',
            'count': firmas_pend,
            'icono': 'fa-pen-nib',
            'tono': 'warning',
            'url': reverse('documentos:mis_solicitudes'),
        })

    es_admin = bool(perfil and perfil.es_administrador)
    es_jefe = bool(perfil and perfil.ejerce_jefatura)
    if es_admin or es_jefe:
        dpr_qs = Documento.objects.filter(
            tipo_id='descripcion_procesos',
            estado__in=('activo', 'borrador'),
            datos_dpr__isnull=False,
        )
        if not es_admin and getattr(perfil, 'departamento_id', None):
            dpr_qs = dpr_qs.filter(departamento_id=perfil.departamento_id)
        dprs_sin_ro = sum(
            1 for datos in dpr_qs.values_list('datos_dpr', flat=True)
            if isinstance(datos, dict) and datos and dpr_pendiente_riesgos_oportunidades(datos)
        )
        if dprs_sin_ro:
            items.append({
                'clave': 'dprs_ro',
                'label': 'DPRs sin Riesgos/Oportunidades',
                'count': dprs_sin_ro,
                'icono': 'fa-triangle-exclamation',
                'tono': 'danger',
                'url': reverse('documentos:mis_documentos'),
            })
    if seguimiento_indicadores:
        if seguimiento_indicadores.get('en_racha_critica'):
            items.append({
                'clave': 'ind_racha_critica',
                'label': 'Indicadores en racha crítica (abrir NC)',
                'count': seguimiento_indicadores['en_racha_critica'],
                'icono': 'fa-triangle-exclamation',
                'tono': 'danger',
                'url': seguimiento_indicadores['url_racha_o_lista'],
            })
        if seguimiento_indicadores.get('pendientes_medir'):
            hay_atrasados = bool(seguimiento_indicadores.get('atrasados_carga'))
            items.append({
                'clave': 'ind_pendientes_medir',
                'label': (
                    'Indicadores con carga atrasada o pendiente'
                    if hay_atrasados
                    else 'Indicadores pendientes por cargar'
                ),
                'count': seguimiento_indicadores['pendientes_medir'],
                'icono': 'fa-calendar-xmark',
                'tono': 'danger' if hay_atrasados else 'warning',
                'url': (
                    seguimiento_indicadores.get('url_pendientes_carga')
                    or seguimiento_indicadores['url_lista']
                ),
            })
    return items


def _construir_pulso_contexto(perfil) -> dict | None:
    anio_actual = timezone.localdate().year
    analisis = None
    if perfil and getattr(perfil, 'departamento_id', None):
        analisis = AnalisisContextoAnual.objects.select_related('departamento').filter(
            anio=anio_actual,
            ambito='departamental',
            departamento_id=perfil.departamento_id,
        ).first()
    if analisis is None and perfil and perfil.es_administrador:
        analisis = AnalisisContextoAnual.objects.select_related('departamento').filter(
            anio=anio_actual,
            ambito='gerencia_consolidado',
        ).first()
    if analisis is None:
        return None

    factores_count = FactorContexto.objects.filter(analisis=analisis).count()
    riesgos_criticos = EvaluacionRiesgo.objects.filter(
        analisis=analisis, activo=True, severidad__in=('ALTO', 'EXTREMO'),
    ).count()
    planes_agg = PlanTratamientoContexto.objects.filter(
        analisis=analisis, activo=True,
    ).aggregate(total=Count('id'), avance=Avg('avance_promedio'))

    return {
        'anio': analisis.anio,
        'estado': analisis.estado,
        'estado_display': analisis.get_estado_display(),
        'departamento': analisis.departamento.codigo if analisis.departamento_id else 'GG',
        'ambito_display': analisis.get_ambito_display(),
        'factores_count': factores_count,
        'riesgos_criticos': riesgos_criticos,
        'planes_count': planes_agg['total'] or 0,
        'avance_promedio': round(planes_agg['avance'] or 0),
        'url': reverse('documentos:contexto_workspace', args=[analisis.uuid]),
    }


def _construir_pulso_indicadores(perfil) -> dict:
    ind_qs = Indicador.objects.filter(activo=True)
    if perfil and not perfil.es_administrador and getattr(perfil, 'departamento_id', None):
        ind_qs = ind_qs.filter(departamento_id=perfil.departamento_id)
    ids = list(ind_qs.values_list('id', flat=True))
    total = len(ids)
    if not total:
        return {
            'total': 0, 'cumplen': 0, 'alerta': 0, 'sin_medicion': 0,
            'pct_cumplimiento': 0, 'url': reverse('documentos:indicadores_lista'),
        }

    ultimas_por_ind: dict[int, tuple[str, bool | None]] = {}
    for ind_id, sem, cumple in (
        MedicionIndicador.objects
        .filter(indicador_id__in=ids)
        .order_by('-periodo_fin', '-id')
        .values_list('indicador_id', 'semaforo', 'cumple_meta')
    ):
        if ind_id not in ultimas_por_ind:
            ultimas_por_ind[ind_id] = (sem, cumple)

    verde = amarillo = rojo = 0
    for sem, cumple in ultimas_por_ind.values():
        if sem == 'verde' or (not sem and cumple is True):
            verde += 1
        elif sem == 'amarillo':
            amarillo += 1
        elif sem == 'rojo' or (not sem and cumple is False):
            rojo += 1
    medidos = verde + amarillo + rojo
    sin_medicion = max(0, total - medidos)
    pct_cumplimiento = round((verde / medidos) * 100) if medidos else 0
    return {
        'total': total,
        'verde': verde,
        'amarillo': amarillo,
        'rojo': rojo,
        'cumplen': verde,
        'alerta': amarillo + rojo,
        'sin_medicion': sin_medicion,
        'pct_cumplimiento': pct_cumplimiento,
        'url': reverse('documentos:indicadores_lista'),
    }


def _construir_accesos_rapidos(perfil, user=None) -> list[dict]:
    from documentos.services.configuracion_acceso import flags_modulos_para_usuario

    flags_mod = flags_modulos_para_usuario(user) if user is not None else {}
    mod_dpr = flags_mod.get('mod_dpr', True)
    mod_otros = flags_mod.get('mod_otros_documentos', True)
    mod_docs_base = bool(mod_dpr or mod_otros)
    mod_contexto = flags_mod.get('mod_contexto', True)
    mod_indicadores = flags_mod.get('mod_indicadores', True)
    mod_lista_maestra = flags_mod.get('mod_lista_maestra', True)
    mod_organigrama = flags_mod.get('mod_organigrama', True)

    accesos = []
    if mod_docs_base:
        if mod_dpr and not mod_otros:
            accesos.append({
                'titulo': 'Nuevo DPR',
                'subtitulo': 'Redactar SGC-FOR-017',
                'icono': 'fa-plus',
                'tono': 'primary',
                'url': reverse('documentos:crear_documento', args=['descripcion_procesos']),
            })
        else:
            accesos.append({
                'titulo': 'Nuevo Documento',
                'subtitulo': 'Subir o redactar DPR',
                'icono': 'fa-plus',
                'tono': 'primary',
                'url': reverse('documentos:seleccionar_tipo'),
            })
        accesos.append({
            'titulo': 'Mis Documentos',
            'subtitulo': 'Propios y asignados',
            'icono': 'fa-folder-open',
            'tono': 'info',
            'url': reverse('documentos:mis_documentos'),
        })
        if perfil and (perfil.puede_aprobar or perfil.ejerce_jefatura):
            accesos.append({
                'titulo': 'Aprobaciones',
                'subtitulo': 'Bandeja pendiente',
                'icono': 'fa-check-double',
                'tono': 'warning',
                'url': reverse('documentos:bandeja_aprobaciones'),
            })
        if perfil and perfil.ejerce_jefatura:
            accesos.append({
                'titulo': 'Mi Departamento',
                'subtitulo': 'Vigencia y control',
                'icono': 'fa-building',
                'tono': 'success',
                'url': reverse('documentos:documentos_departamento'),
            })
    if mod_contexto:
        accesos.append({
            'titulo': 'Contexto Anual',
            'subtitulo': 'FODA, Riesgos y PTR',
            'icono': 'fa-compass',
            'tono': 'info',
            'url': reverse('documentos:contexto_lista'),
        })
    if mod_indicadores:
        accesos.append({
            'titulo': 'Indicadores',
            'subtitulo': 'Metas y mediciones',
            'icono': 'fa-chart-line',
            'tono': 'success',
            'url': reverse('documentos:indicadores_lista'),
        })
    if mod_lista_maestra:
        accesos.append({
            'titulo': 'Lista Maestra',
            'subtitulo': 'Control SGC-FOR-006',
            'icono': 'fa-table-list',
            'tono': 'primary',
            'url': reverse('documentos:lista_maestra'),
        })
    if mod_organigrama:
        accesos.append({
            'titulo': 'Organigrama',
            'subtitulo': 'Estructura oficial',
            'icono': 'fa-sitemap',
            'tono': 'secondary',
            'url': reverse('documentos:organigrama_index'),
        })
    return accesos[:6]


def _construir_vigencia_pct(conteos_vigencia: dict | None) -> dict | None:
    if not conteos_vigencia:
        return None
    vigentes = conteos_vigencia.get('vigentes') or 0
    por_vencer = conteos_vigencia.get('por_vencer') or 0
    vencidos = conteos_vigencia.get('vencidos') or 0
    sin_fecha = conteos_vigencia.get('sin_fecha') or 0
    total = vigentes + por_vencer + vencidos + sin_fecha
    if total <= 0:
        return {'vigentes_pct': 0, 'por_vencer_pct': 0, 'vencidos_pct': 0, 'sin_fecha_pct': 0, 'total': 0}
    return {
        'total': total,
        'vigentes_pct': round((vigentes / total) * 100),
        'por_vencer_pct': round((por_vencer / total) * 100),
        'vencidos_pct': round((vencidos / total) * 100),
        'sin_fecha_pct': max(
            0,
            100 - round((vigentes / total) * 100) - round((por_vencer / total) * 100) - round((vencidos / total) * 100),
        ),
    }


def construir_contexto_dashboard(user, perfil, *, sin_cedula: bool = False) -> dict:
    """Construye el contexto completo y optimizado para `/inicio/`."""
    mis_documentos_qs = Documento.objects.filter(propietario=user)
    resumen_docs = mis_documentos_qs.aggregate(
        total=Count('id'),
        activos=Count('id', filter=Q(estado='activo')),
        en_revision=Count('id', filter=Q(estado='en_revision')),
        borradores=Count('id', filter=Q(estado='borrador')),
        obsoletos=Count('id', filter=Q(estado='obsoleto')),
    )
    total_mis_documentos = resumen_docs['total'] or 0
    total_activos = resumen_docs['activos'] or 0
    total_en_revision = resumen_docs['en_revision'] or 0
    total_borradores = resumen_docs['borradores'] or 0
    total_obsoletos = resumen_docs['obsoletos'] or 0

    solicitudes_pendientes = 0
    if perfil and (perfil.ejerce_jefatura or perfil.es_administrador) and perfil.departamento:
        solicitudes_pendientes = SolicitudDescarga.objects.filter(
            estado='pendiente',
            documento__departamento=perfil.departamento,
        ).count()

    notificaciones_no_leidas = conteo_no_leidas(user)

    conteos_vigencia = None
    if perfil and perfil.ejerce_jefatura and perfil.departamento:
        conteos_vigencia = calcular_conteos_vigencia([perfil.departamento], '', user)

    ultimos_documentos = list(
        mis_documentos_qs
        .select_related('departamento', 'tipo')
        .order_by('-fecha_modificacion')[:10]
    )
    documentos_en_curso = list(
        mis_documentos_qs
        .filter(estado__in=('borrador', 'en_revision'))
        .select_related('departamento', 'tipo')
        .order_by('-fecha_modificacion')[:10]
    )
    documentos_asignados = list(
        AsignacionDocumento.objects
        .filter(coordinador=user, activa=True, documento__isnull=False)
        .select_related('documento', 'documento__tipo', 'documento__propietario')
        .order_by('-fecha_asignacion')[:10]
    )
    ultimas_versiones = list(
        VersionDocumento.objects
        .filter(creado_por=user)
        .select_related('documento', 'documento__tipo')
        .defer('datos_organigrama', 'datos_dpr')[:6]
    )
    logs_recientes = obtener_logs(usuario=user.username, limite=6)

    tipos_qs = mis_documentos_qs
    if total_mis_documentos == 0 and perfil and getattr(perfil, 'departamento_id', None):
        tipos_qs = Documento.objects.filter(departamento_id=perfil.departamento_id)
    tipos_raw = list(
        tipos_qs.filter(tipo__isnull=False)
        .values('tipo__codigo', 'tipo__nombre')
        .annotate(total=Count('id'))
        .order_by('-total', 'tipo__nombre')[:5]
    )
    max_tipo = max((t['total'] for t in tipos_raw), default=1)
    distribucion_tipos = [
        {
            'codigo': t['tipo__codigo'] or 'DOC',
            'nombre': t['tipo__nombre'] or 'Sin tipo',
            'total': t['total'],
            'pct': round((t['total'] / max_tipo) * 100) if max_tipo else 0,
        }
        for t in tipos_raw
    ]

    from documentos.services.indicadores_resultados import (
        construir_seguimiento_indicadores_dashboard,
    )

    seguimiento_indicadores = construir_seguimiento_indicadores_dashboard(user, perfil)
    pulso_indicadores = (
        seguimiento_indicadores
        if seguimiento_indicadores is not None
        else {
            'total': 0, 'verde': 0, 'amarillo': 0, 'rojo': 0,
            'cumplen': 0, 'alerta': 0, 'sin_medicion': 0,
            'pct_cumplimiento': 0, 'url': reverse('documentos:indicadores_lista'),
        }
    )

    pendientes_items = _construir_pendientes_atencion(
        user,
        perfil,
        solicitudes_pendientes,
        seguimiento_indicadores=seguimiento_indicadores,
    )
    total_pendientes_atencion = sum(it['count'] for it in pendientes_items)

    return {
        'dashboard_estilo': _resolver_dashboard_estilo(perfil),
        'total_mis_documentos': total_mis_documentos,
        'total_activos': total_activos,
        'total_en_revision': total_en_revision,
        'total_borradores': total_borradores,
        'total_obsoletos': total_obsoletos,
        'estados_resumen': _construir_estados_resumen(resumen_docs),
        'distribucion_tipos': distribucion_tipos,
        'solicitudes_pendientes': solicitudes_pendientes,
        'pendientes_items': pendientes_items,
        'total_pendientes_atencion': total_pendientes_atencion,
        'notificaciones_no_leidas': notificaciones_no_leidas,
        'conteos_vigencia': conteos_vigencia,
        'vigencia_pct': _construir_vigencia_pct(conteos_vigencia),
        'ultimos_documentos': ultimos_documentos,
        'documentos_en_curso': documentos_en_curso,
        'documentos_asignados': documentos_asignados,
        'ultimas_versiones': ultimas_versiones,
        'logs_recientes': logs_recientes,
        'pulso_contexto': _construir_pulso_contexto(perfil),
        'pulso_indicadores': pulso_indicadores,
        'seguimiento_indicadores': seguimiento_indicadores,
        'accesos_rapidos': _construir_accesos_rapidos(perfil, user),
        'sin_cedula': sin_cedula,
    }
