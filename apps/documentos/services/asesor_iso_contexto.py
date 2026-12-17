"""Capa de permisos y recolección de contexto SGC (grounding) para el Asesor ISO 9001."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from django.db.models import Avg, Count, Prefetch, Q
from django.utils import timezone

from .configuracion_ia import (
    ConfigIAEfectiva,
    clasificacion_permitida_ia,
    es_usuario_estrategico,
)


class AsesorISOError(Exception):
    """Error base del motor de Asesor IA ISO."""


class PermisoAsesorISOError(AsesorISOError, PermissionError):
    """El usuario no tiene permisos para consultar el recurso o módulo en el Asesor ISO."""


@dataclass(frozen=True)
class AlcanceUsuarioISO:
    """Alcance efectivo del usuario sobre los datos del SGC en PoliDoc."""

    nivel: str  # 'transversal' | 'departamental' | 'operativo'
    departamentos_ids: frozenset[int] | None  # None => todos los departamentos
    puede_briefing_9_3: bool
    etiqueta_rol: str


def _truncar(texto: Any, max_len: int = 320) -> str:
    if texto is None:
        return ''
    limpio = ' '.join(str(texto).split())
    if len(limpio) <= max_len:
        return limpio
    return limpio[: max_len - 1].rstrip() + '…'


def resolver_alcance_usuario(usuario) -> AlcanceUsuarioISO:
    """Determina el alcance jerárquico real del usuario en PoliDoc."""
    if not usuario or not getattr(usuario, 'is_authenticated', False):
        raise PermisoAsesorISOError('Debes iniciar sesión para usar el Asesor ISO.')

    from ..jefatura import departamentos_jefados

    perfil = getattr(usuario, 'perfil', None)
    if perfil is None:
        return AlcanceUsuarioISO(
            nivel='operativo',
            departamentos_ids=frozenset(),
            puede_briefing_9_3=False,
            etiqueta_rol='Usuario',
        )

    if perfil.es_administrador or es_usuario_estrategico(usuario):
        return AlcanceUsuarioISO(
            nivel='transversal',
            departamentos_ids=None,
            puede_briefing_9_3=True,
            etiqueta_rol=perfil.get_rol_display() if hasattr(perfil, 'get_rol_display') else 'Estratégico',
        )

    if perfil.es_jefe or getattr(perfil, 'ejerce_jefatura', False):
        deptos = set(departamentos_jefados(usuario) or ())
        if getattr(perfil, 'departamento_id', None):
            deptos.add(perfil.departamento_id)
        return AlcanceUsuarioISO(
            nivel='departamental',
            departamentos_ids=frozenset(deptos),
            puede_briefing_9_3=False,
            etiqueta_rol=perfil.get_rol_display() if hasattr(perfil, 'get_rol_display') else 'Jefatura',
        )

    deptos_op = (
        frozenset({perfil.departamento_id})
        if getattr(perfil, 'departamento_id', None)
        else frozenset()
    )
    return AlcanceUsuarioISO(
        nivel='operativo',
        departamentos_ids=deptos_op,
        puede_briefing_9_3=False,
        etiqueta_rol=perfil.get_rol_display() if hasattr(perfil, 'get_rol_display') else 'Operativo',
    )


def _q_clasificacion_permitida(cfg: ConfigIAEfectiva) -> Q:
    """Filtro duro de privacidad: nunca incluye 'restringido' ni 'confidencial' deshabilitado."""
    q = ~Q(clasificacion='restringido')
    if not cfg.permitir_confidencial:
        q &= ~Q(clasificacion='confidencial')
    return q


def _url_documento(doc) -> str:
    if getattr(doc, 'tipo_id', None) and getattr(doc, 'uuid', None):
        return f'/documentos/{doc.tipo_id}/{doc.uuid}/'
    return ''


def _extraer_objetivo_resumen(doc) -> str:
    resumen = getattr(doc, 'resumen_ia', None)
    if isinstance(resumen, dict):
        obj = resumen.get('objetivo') or ''
        if obj and str(obj).strip().lower() != 'no especificado':
            return _truncar(obj, 280)
    return _truncar(getattr(doc, 'descripcion', '') or '', 280)


def recolectar_documentos_autorizados(
    usuario,
    cfg: ConfigIAEfectiva,
    *,
    consulta: str = '',
    departamento_id: int | None = None,
    limite: int = 25,
) -> list[dict[str, Any]]:
    """Lista compacta de documentos visibles para ``usuario`` permitidos para IA."""
    from ..models import Documento
    from ..permissions import q_documentos_visibles

    alcance = resolver_alcance_usuario(usuario)
    qs = (
        Documento.objects
        .filter(q_documentos_visibles(usuario))
        .filter(_q_clasificacion_permitida(cfg))
        .select_related('tipo', 'departamento')
    )

    if departamento_id is not None:
        if alcance.departamentos_ids is not None and departamento_id not in alcance.departamentos_ids:
            raise PermisoAsesorISOError('No tienes permiso para consultar ese departamento.')
        qs = qs.filter(departamento_id=departamento_id)

    terminos = [t for t in (consulta or '').strip().split() if len(t) >= 3][:6]
    if terminos:
        q_busqueda = Q()
        for term in terminos:
            q_busqueda |= (
                Q(codigo__icontains=term)
                | Q(nombre__icontains=term)
                | Q(descripcion__icontains=term)
            )
        filtrados = qs.filter(q_busqueda)
        if filtrados.exists():
            qs = filtrados

    hoy = timezone.localdate()
    resultados: list[dict[str, Any]] = []
    for doc in qs.order_by('-fecha_modificacion')[:limite]:
        venc = doc.fecha_vencimiento
        resultados.append({
            'codigo': doc.codigo,
            'nombre': _truncar(doc.nombre, 140),
            'tipo': doc.tipo.nombre if doc.tipo_id else '',
            'estado': doc.estado,
            'clasificacion': doc.clasificacion,
            'departamento': doc.departamento.codigo if doc.departamento_id else '',
            'version': doc.version_actual,
            'fecha_vencimiento': venc.isoformat() if venc else None,
            'vencido': bool(venc and venc < hoy),
            'resumen_objetivo': _extraer_objetivo_resumen(doc),
            'url': _url_documento(doc),
        })
    return resultados


def _resumir_flujograma(flujograma: Any) -> list[str]:
    if not isinstance(flujograma, dict):
        return []
    nodos = flujograma.get('nodes') or []
    etiquetas: list[str] = []
    for nodo in nodos[:30]:
        if isinstance(nodo, dict):
            texto = _truncar(nodo.get('label') or nodo.get('texto') or '', 90)
            if texto:
                etiquetas.append(texto)
    return etiquetas


def _ultima_medicion_por_indicador(indicadores_ids: list[int]) -> dict[int, Any]:
    """Obtiene en una consulta la medición más reciente por cada indicador."""
    if not indicadores_ids:
        return {}
    from ..models import MedicionIndicador

    recientes: dict[int, MedicionIndicador] = {}
    qs = MedicionIndicador.objects.filter(
        indicador_id__in=indicadores_ids,
    ).order_by('indicador_id', '-periodo_fin', '-id')
    for med in qs:
        if med.indicador_id not in recientes:
            recientes[med.indicador_id] = med
    return recientes


def _formatear_meta_indicador(ind, meta_override=None) -> str:
    operador_map = {'gte': '≥', 'lte': '≤', 'eq': '=', 'none': ''}
    op = operador_map.get(ind.meta_operador, '')
    valor = meta_override if meta_override is not None else ind.meta_valor
    if not op or valor is None:
        return 'Sin meta'
    return f'{op} {valor} {ind.unidad}'.strip()


def recolectar_contexto_dpr(
    usuario,
    documento,
    cfg: ConfigIAEfectiva,
) -> dict[str, Any]:
    """Extrae información estructurada de un DPR (SGC-FOR-017) validando permisos y privacidad."""
    from ..models import IndicadorDPR, ReferenciaDocumento
    from ..permissions import puede_ver_documento

    resolver_alcance_usuario(usuario)
    if not puede_ver_documento(usuario, documento):
        raise PermisoAsesorISOError('No tienes permisos para consultar este DPR.')
    if not clasificacion_permitida_ia(getattr(documento, 'clasificacion', 'interno'), cfg):
        raise PermisoAsesorISOError(
            'Este documento tiene una clasificación de seguridad excluida del Asesor IA.',
        )

    datos = documento.datos_dpr if isinstance(documento.datos_dpr, dict) else {}
    entradas = [
        {
            'fuente': _truncar(item.get('fuente', ''), 120),
            'entrada': _truncar(item.get('entrada', ''), 180),
        }
        for item in (datos.get('entradas_sipoc') or [])[:15]
        if isinstance(item, dict) and (item.get('fuente') or item.get('entrada'))
    ]
    riesgos = [
        {
            'descripcion': _truncar(r.get('descripcion') or r.get('riesgo') or '', 220),
            'nivel': r.get('nivel') or r.get('severidad') or '',
        }
        for r in (datos.get('riesgos') or [])[:20]
        if isinstance(r, dict)
    ]
    oportunidades = [
        {
            'descripcion': _truncar(o.get('descripcion') or o.get('oportunidad') or '', 220),
        }
        for o in (datos.get('oportunidades') or [])[:20]
        if isinstance(o, dict)
    ]

    vinculos_ind = list(
        IndicadorDPR.objects
        .filter(documento=documento)
        .select_related('indicador')
        .order_by('orden', 'id')
    )
    ultimas_med = _ultima_medicion_por_indicador([v.indicador_id for v in vinculos_ind])
    indicadores = []
    for vinc in vinculos_ind:
        ind = vinc.indicador
        med = ultimas_med.get(ind.id)
        indicadores.append({
            'nombre': ind.nombre,
            'objetivo': _truncar(ind.objetivo, 220),
            'meta': _formatear_meta_indicador(ind, vinc.meta_valor_override),
            'frecuencia': vinc.frecuencia_override or ind.frecuencia,
            'responsable': vinc.responsable_override or ind.responsable_cargo,
            'ultimo_valor': str(med.valor_calculado) if med and med.valor_calculado is not None else None,
            'cumple_meta': med.cumple_meta if med else None,
        })

    referencias = [
        {
            'codigo': ref.codigo_destino,
            'resuelto': bool(ref.documento_destino_id),
        }
        for ref in ReferenciaDocumento.objects.filter(documento=documento).order_by('codigo_destino')[:25]
    ]

    return {
        'documento': {
            'codigo': documento.codigo,
            'nombre': documento.nombre,
            'estado': documento.estado,
            'clasificacion': documento.clasificacion,
            'departamento': documento.departamento.codigo if documento.departamento_id else '',
            'version': documento.version_actual,
            'url': _url_documento(documento),
        },
        'dpr': {
            'dueno_proceso': _truncar(datos.get('dueno_proceso', ''), 120),
            'cliente': _truncar(datos.get('cliente', ''), 140),
            'objetivo_general': _truncar(datos.get('objetivo_general', ''), 600),
            'alcance': _truncar(datos.get('alcance', ''), 500),
            'entradas_sipoc': entradas,
            'pasos_flujograma': _resumir_flujograma(datos.get('flujograma')),
            'salidas_proceso': _truncar(datos.get('salidas_proceso', ''), 400),
            'receptores_proceso': _truncar(datos.get('receptores_proceso', ''), 300),
            'recursos': _truncar(datos.get('recursos', ''), 300),
            'cargos_afectados': list(datos.get('cargos_afectados') or [])[:25],
            'interaccion_procesos': _truncar(datos.get('interaccion_procesos', ''), 300),
            'riesgos': riesgos,
            'oportunidades': oportunidades,
            'normativa_externa': [
                _truncar(x, 200) for x in (datos.get('informacion_documentada_extra') or [])[:15]
            ],
        },
        'indicadores': indicadores,
        'referencias_sgc': referencias,
    }


def recolectar_contexto_anual(
    usuario,
    analisis,
    cfg: ConfigIAEfectiva,
) -> dict[str, Any]:
    """Extrae FODA, riesgos, PTR/PAO y brechas de un ``AnalisisContextoAnual`` autorizado."""
    from ..models import EvaluacionRiesgo, FactorContexto, PlanTratamientoContexto

    alcance = resolver_alcance_usuario(usuario)
    if analisis.ambito == 'gerencia_consolidado':
        if alcance.nivel != 'transversal':
            raise PermisoAsesorISOError('No tienes permiso para acceder al Consolidado de Gerencia.')
    elif alcance.nivel != 'transversal':
        if alcance.nivel != 'departamental' or analisis.departamento_id not in (alcance.departamentos_ids or ()):
            raise PermisoAsesorISOError('No tienes permiso para consultar el contexto de este departamento.')

    factores = list(FactorContexto.objects.filter(analisis=analisis).order_by('orden', 'id'))
    riesgos = list(
        EvaluacionRiesgo.objects
        .filter(analisis=analisis, activo=True)
        .select_related('factor')
        .order_by('id')
    )
    planes = list(
        PlanTratamientoContexto.objects
        .filter(analisis=analisis, activo=True)
        .select_related('factor')
        .order_by('tipo', 'numero', 'id')
    )

    factores_ptr = {p.factor_id for p in planes if p.tipo == 'PTR'}
    factores_pao = {p.factor_id for p in planes if p.tipo == 'PAO'}

    riesgos_criticos_sin_ptr = [
        (r.factor.codigo_foda or _truncar(r.factor.descripcion, 60))
        for r in riesgos
        if r.requiere_ptr and r.factor_id not in factores_ptr
    ]
    oportunidades_sin_pao = [
        (f.codigo_foda or _truncar(f.descripcion, 60))
        for f in factores
        if f.clasificacion == 'O' and f.id not in factores_pao
    ]
    factores_sin_clasificar = sum(1 for f in factores if not f.clasificacion)

    return {
        'analisis': {
            'departamento': analisis.departamento.nombre if analisis.departamento_id else '',
            'departamento_codigo': analisis.departamento.codigo if analisis.departamento_id else '',
            'anio': analisis.anio,
            'ambito': analisis.ambito,
            'estado': analisis.estado,
            'codigo_contexto': analisis.codigo_contexto,
            'notas_contexto': _truncar(analisis.notas_contexto, 400),
        },
        'factores_foda': [
            {
                'codigo': f.codigo_foda,
                'clasificacion': f.clasificacion or 'Sin clasificar',
                'herramienta': f.herramienta,
                'dimension': f.dimension,
                'descripcion': _truncar(f.descripcion, 220),
                'decision_gerencia': f.decision_gerencia,
            }
            for f in factores[:60]
        ],
        'riesgos': [
            {
                'codigo_foda': r.factor.codigo_foda,
                'origen': r.origen,
                'severidad': r.severidad or 'Pendiente',
                'nivel': r.nivel_severidad,
                'requiere_ptr': r.requiere_ptr,
                'opcion_tratamiento': r.opcion_tratamiento,
                'accion_abordar': _truncar(r.accion_abordar, 200),
                'tiene_ptr': r.factor_id in factores_ptr,
            }
            for r in riesgos[:40]
        ],
        'planes': [
            {
                'codigo': p.codigo_plan,
                'tipo': p.tipo,
                'factor': p.factor.codigo_foda,
                'cruce': p.tipo_cruce,
                'estrategia': _truncar(p.estrategia, 220),
                'responsables': _truncar(p.responsables, 120),
                'avance_promedio': p.avance_promedio,
            }
            for p in planes[:40]
        ],
        'brechas_detectadas': {
            'riesgos_criticos_sin_ptr': riesgos_criticos_sin_ptr,
            'oportunidades_sin_pao': oportunidades_sin_pao,
            'factores_sin_clasificar': factores_sin_clasificar,
        },
    }


def recolectar_indicadores_autorizados(
    usuario,
    cfg: ConfigIAEfectiva,
    *,
    departamento_id: int | None = None,
    limite: int = 30,
) -> list[dict[str, Any]]:
    """Lista indicadores visibles según el alcance real del usuario con su última medición."""
    from ..models import Indicador

    alcance = resolver_alcance_usuario(usuario)
    qs = Indicador.objects.filter(activo=True).select_related('departamento')

    if alcance.nivel == 'transversal':
        if departamento_id is not None:
            qs = qs.filter(departamento_id=departamento_id)
    elif alcance.nivel == 'departamental':
        if departamento_id is not None:
            if departamento_id not in (alcance.departamentos_ids or ()):
                raise PermisoAsesorISOError('No tienes permiso para ver indicadores de ese departamento.')
            qs = qs.filter(departamento_id=departamento_id)
        else:
            qs = qs.filter(departamento_id__in=alcance.departamentos_ids)
    else:
        qs = qs.filter(responsable_usuario=usuario)

    indicadores = list(qs.order_by('departamento__codigo', 'nombre')[:limite])
    ultimas = _ultima_medicion_por_indicador([ind.id for ind in indicadores])

    salida: list[dict[str, Any]] = []
    for ind in indicadores:
        med = ultimas.get(ind.id)
        salida.append({
            'nombre': ind.nombre,
            'departamento': ind.departamento.codigo if ind.departamento_id else 'Global',
            'meta': _formatear_meta_indicador(ind),
            'frecuencia': ind.frecuencia,
            'ultimo_valor': str(med.valor_calculado) if med and med.valor_calculado is not None else None,
            'cumple_meta': med.cumple_meta if med else None,
            'periodo_fin': med.periodo_fin.isoformat() if med else None,
        })
    return salida


def recolectar_briefing_direccion(
    usuario,
    cfg: ConfigIAEfectiva,
    *,
    anio: int | None = None,
) -> dict[str, Any]:
    """Consolida métricas globales del SGC para Revisión por la Dirección (ISO 9.3)."""
    from ..models import (
        AnalisisContextoAnual,
        Departamento,
        Documento,
        EvaluacionRiesgo,
        PlanTratamientoContexto,
    )

    alcance = resolver_alcance_usuario(usuario)
    if not alcance.puede_briefing_9_3:
        raise PermisoAsesorISOError(
            'El Briefing de Revisión por la Dirección (ISO 9.3) está reservado para '
            'Gerencia General, Sistema de Gestión de la Calidad, Auditoría Interna y Administración.',
        )

    hoy = timezone.localdate()
    en_30_dias = hoy + timedelta(days=30)
    anio_obj = int(anio or hoy.year)

    docs_base = Documento.objects.filter(_q_clasificacion_permitida(cfg))
    estados_doc = {
        row['estado']: row['total']
        for row in docs_base.values('estado').annotate(total=Count('id'))
    }
    docs_vencidos = docs_base.filter(
        estado='activo', fecha_vencimiento__lt=hoy,
    ).count()
    docs_por_vencer = docs_base.filter(
        estado='activo', fecha_vencimiento__gte=hoy, fecha_vencimiento__lte=en_30_dias,
    ).count()
    dprs_pendientes = list(
        docs_base
        .filter(tipo_id='descripcion_procesos', estado__in=('borrador', 'en_revision'))
        .select_related('departamento')
        .values('codigo', 'nombre', 'estado', 'departamento__codigo')[:15]
    )

    deptos_activos = list(Departamento.objects.filter(activo=True).order_by('codigo'))
    analisis_anio = list(
        AnalisisContextoAnual.objects
        .filter(anio=anio_obj, ambito='departamental')
        .select_related('departamento')
    )
    deptos_con_analisis = {a.departamento_id for a in analisis_anio}
    deptos_sin_contexto = [
        {'codigo': d.codigo, 'nombre': d.nombre}
        for d in deptos_activos
        if d.id not in deptos_con_analisis
    ]

    analisis_ids = [a.id for a in analisis_anio]
    riesgos_criticos = list(
        EvaluacionRiesgo.objects
        .filter(analisis_id__in=analisis_ids, activo=True, severidad__in=('ALTO', 'EXTREMO'))
        .select_related('analisis__departamento', 'factor')
    )
    planes_ptr_factores = set(
        PlanTratamientoContexto.objects
        .filter(analisis_id__in=analisis_ids, activo=True, tipo='PTR')
        .values_list('factor_id', flat=True)
    )
    riesgos_sin_ptr = [
        {
            'departamento': r.analisis.departamento.codigo if r.analisis.departamento_id else '',
            'codigo_foda': r.factor.codigo_foda,
            'severidad': r.severidad,
            'descripcion': _truncar(r.factor.descripcion, 140),
        }
        for r in riesgos_criticos
        if r.factor_id not in planes_ptr_factores
    ]
    avance_ptr = (
        PlanTratamientoContexto.objects
        .filter(analisis_id__in=analisis_ids, activo=True)
        .aggregate(promedio=Avg('avance_promedio'))
        .get('promedio')
    )

    indicadores = recolectar_indicadores_autorizados(usuario, cfg, limite=100)
    en_meta = sum(1 for i in indicadores if i['cumple_meta'] is True)
    en_alerta = [i for i in indicadores if i['cumple_meta'] is False]
    sin_medicion = sum(1 for i in indicadores if i['cumple_meta'] is None)

    return {
        'anio': anio_obj,
        'fecha_corte': hoy.isoformat(),
        'portafolio_documental': {
            'por_estado': estados_doc,
            'activos_vencidos': docs_vencidos,
            'activos_por_vencer_30d': docs_por_vencer,
            'dprs_en_borrador_o_revision': dprs_pendientes,
        },
        'contexto_anual': {
            'total_departamentos_activos': len(deptos_activos),
            'departamentos_con_analisis': len(analisis_anio),
            'departamentos_sin_contexto': deptos_sin_contexto[:20],
            'riesgos_criticos_totales': len(riesgos_criticos),
            'riesgos_criticos_sin_ptr': riesgos_sin_ptr[:20],
            'avance_promedio_planes_pct': round(float(avance_ptr), 1) if avance_ptr is not None else None,
        },
        'indicadores_gestion': {
            'total_activos': len(indicadores),
            'en_meta': en_meta,
            'en_alerta': len(en_alerta),
            'sin_medicion': sin_medicion,
            'principales_alertas': en_alerta[:10],
        },
    }
