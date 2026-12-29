"""Vistas HTML y APIs JSON del Catálogo Escalable de Indicadores de Gestión."""
import json
import logging
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from auditoria.middleware import get_client_ip, resolver_ip_cliente
from auditoria.services import registrar_log_iso

from .cache_utils import departamentos_activos, empresas_activas
from .jefatura import departamentos_jefados
from .models import (
    Departamento,
    Empresa,
    FilaMatrizObjetivos,
    Indicador,
    IndicadorDPR,
    MatrizObjetivosCalidad,
    MedicionIndicador,
)
from .services.cambios_estado import es_jefe_gg
from .services.dpr import serializar_indicador
from .services.empresas import agrupar_indicadores_por_empresa_y_depto

logger = logging.getLogger(__name__)


def _es_admin(usuario):
    perfil = getattr(usuario, 'perfil', None)
    return bool(perfil and perfil.es_administrador)


def _es_jefe_gg(usuario):
    """Solo el jefe natural de Gerencia General (no delegados temporales)."""
    return bool(usuario and getattr(usuario, 'is_authenticated', False) and es_jefe_gg(usuario))


def departamentos_visibles_indicadores(usuario):
    """``None`` para administradores y jefe natural de ``GG``; set de IDs para el resto."""
    if not usuario or not getattr(usuario, 'is_authenticated', False):
        return set()
    if _es_admin(usuario) or _es_jefe_gg(usuario):
        return None
    return departamentos_jefados(usuario)


def departamentos_editables_indicadores(usuario):
    """``None`` solo para administradores; set de IDs jefados (``GG`` solo edita ``GG``)."""
    if not usuario or not getattr(usuario, 'is_authenticated', False):
        return set()
    if _es_admin(usuario):
        return None
    return departamentos_jefados(usuario)


def departamentos_permitidos_indicadores(usuario):
    """Alias de compatibilidad: alcance de lectura para ``usuario``."""
    return departamentos_visibles_indicadores(usuario)


def puede_acceder_indicadores(usuario):
    """Solo administradores, jefe de ``GG`` y jefes efectivos de su departamento."""
    permitidos = departamentos_visibles_indicadores(usuario)
    return permitidos is None or bool(permitidos)


def puede_gestionar_indicadores(usuario):
    """Solo administradores y jefes efectivos (en su departamento) crean/editan indicadores."""
    editables = departamentos_editables_indicadores(usuario)
    return editables is None or bool(editables)


def _qs_indicadores_visibles(usuario):
    permitidos = departamentos_visibles_indicadores(usuario)
    if permitidos is None:
        return Indicador.objects.all()
    if not permitidos:
        return Indicador.objects.none()
    return Indicador.objects.filter(
        Q(departamento_id__in=permitidos)
        | Q(usos_dpr__documento__departamento_id__in=permitidos)
    ).distinct()


def puede_ver_indicador(usuario, indicador):
    if indicador is None:
        return False
    permitidos = departamentos_visibles_indicadores(usuario)
    if permitidos is None:
        return True
    if not permitidos:
        return False
    if indicador.departamento_id in permitidos:
        return True
    return IndicadorDPR.objects.filter(
        indicador=indicador, documento__departamento_id__in=permitidos,
    ).exists()


def puede_editar_indicador(usuario, indicador):
    if indicador is None:
        return False
    editables = departamentos_editables_indicadores(usuario)
    if editables is None:
        return True
    if not editables:
        return False
    return indicador.departamento_id in editables


def _departamentos_selector_usuario(usuario):
    """Departamentos asignables en alta/edición (respeta edición acotada)."""
    editables = departamentos_editables_indicadores(usuario)
    if editables is None:
        return list(departamentos_activos())
    if not editables:
        return []
    return list(
        Departamento.objects.filter(id__in=editables, activo=True)
        .select_related('empresa')
        .order_by('nombre')
    )


def _departamentos_selector_filtro(usuario):
    """Departamentos visibles para filtros del catálogo."""
    visibles = departamentos_visibles_indicadores(usuario)
    if visibles is None:
        return list(departamentos_activos())
    if not visibles:
        return []
    return list(
        Departamento.objects.filter(id__in=visibles, activo=True)
        .select_related('empresa')
        .order_by('nombre')
    )


def _resolver_departamento_permitido(usuario, raw_depto_id, *, instancia=None):
    """Resuelve el departamento asignable respetando aislamiento por jefatura."""
    permitidos = departamentos_editables_indicadores(usuario)
    if permitidos is None:
        if raw_depto_id in (None, ''):
            return None, None
        try:
            depto_id_int = int(raw_depto_id)
        except (TypeError, ValueError):
            return None, 'Departamento inválido.'
        depto = Departamento.objects.filter(pk=depto_id_int).first()
        if depto is None:
            return None, 'Departamento no encontrado.'
        if not depto.activo and (instancia is None or instancia.departamento_id != depto.id):
            return None, 'Departamento inactivo.'
        return depto, None

    if not permitidos:
        return None, 'No tienes permisos para asignar indicadores a un departamento.'

    if raw_depto_id not in (None, ''):
        try:
            depto_id_int = int(raw_depto_id)
        except (TypeError, ValueError):
            return None, 'Departamento inválido.'
        if depto_id_int not in permitidos:
            return None, 'Solo puedes asignar indicadores a tu propio departamento.'
        depto = Departamento.objects.filter(pk=depto_id_int, activo=True).first()
        if depto is None:
            return None, 'Departamento no encontrado o inactivo.'
        return depto, None

    # Sin valor explícito (ej. alta inline en modal DPR o selector único): asignar propio departamento
    if instancia is not None and instancia.departamento_id in permitidos:
        return instancia.departamento, None
    perfil = getattr(usuario, 'perfil', None)
    if perfil and perfil.departamento_id in permitidos:
        depto_perfil = Departamento.objects.filter(pk=perfil.departamento_id, activo=True).first()
        if depto_perfil is not None:
            return depto_perfil, None
    depto_fallback = (
        Departamento.objects.filter(id__in=permitidos, activo=True).order_by('nombre').first()
    )
    if depto_fallback is None:
        return None, 'No tienes un departamento activo asignado.'
    return depto_fallback, None


def _auditar_indicador(request, ind, accion, detalles=None):
    try:
        ip = get_client_ip() or resolver_ip_cliente(request)
        registrar_log_iso(
            usuario=request.user,
            accion_tipo=accion,
            accion_categoria='documento',
            recurso_tipo='indicador',
            recurso_id=str(ind.uuid),
            recurso_codigo='',
            recurso_nombre=ind.nombre,
            detalles=detalles or {},
            resultado_exitoso=True,
            resultado_mensaje=accion,
            ip_address=ip,
            user_agent=request.META.get('HTTP_USER_AGENT', ''),
        )
    except Exception as exc:  # noqa: BLE001
        logger.error('Auditoría indicador %s (%s): %s', accion, ind.nombre, exc)


def _parse_decimal_opt_err(raw, etiqueta):
    if raw in (None, ''):
        return None, None
    try:
        dec = Decimal(str(raw).strip().replace(',', '.'))
        if not dec.is_finite() or abs(dec) >= Decimal('10000000000'):
            return None, f'{etiqueta} debe ser un número finito válido.'
        return dec, None
    except (InvalidOperation, ValueError, TypeError):
        return None, f'{etiqueta} debe ser numérico.'


def _validar_config_meta_y_umbrales(
    meta_op,
    meta_val,
    meta_val_max,
    umbral_am,
    umbral_am_max,
    *,
    prefijo='',
):
    errores = []
    if meta_op == 'between':
        if meta_val is None or meta_val_max is None:
            errores.append(f'{prefijo}Para meta de rango debes indicar mínimo y máximo.')
        elif meta_val >= meta_val_max:
            errores.append(f'{prefijo}El mínimo del rango debe ser menor que el máximo.')
        if umbral_am is not None and meta_val is not None and umbral_am >= meta_val:
            errores.append(f'{prefijo}El umbral amarillo inferior debe ser menor que el mínimo del rango.')
        if umbral_am_max is not None and meta_val_max is not None and umbral_am_max <= meta_val_max:
            errores.append(f'{prefijo}El umbral amarillo superior debe ser mayor que el máximo del rango.')
    elif meta_op in ('gte', 'gt'):
        if meta_val is None:
            errores.append(f'{prefijo}Debes indicar el valor de la meta para el criterio seleccionado.')
        elif umbral_am is not None and umbral_am >= meta_val:
            op_lbl = '≥' if meta_op == 'gte' else '>'
            errores.append(f'{prefijo}Para metas "{op_lbl}", el umbral amarillo debe ser menor que la meta.')
    elif meta_op in ('lte', 'lt'):
        if meta_val is None:
            errores.append(f'{prefijo}Debes indicar el valor de la meta para el criterio seleccionado.')
        elif umbral_am is not None and umbral_am <= meta_val:
            op_lbl = '≤' if meta_op == 'lte' else '<'
            errores.append(f'{prefijo}Para metas "{op_lbl}", el umbral amarillo debe ser mayor que la meta.')
    elif meta_op == 'eq':
        if meta_val is None:
            errores.append(f'{prefijo}Debes indicar el valor de la meta para el criterio seleccionado.')
        elif umbral_am is not None and umbral_am < 0:
            errores.append(f'{prefijo}Para metas "igual (=)", la tolerancia amarilla debe ser mayor o igual a 0.')
    return errores


def _validar_y_extraer_areas_medicion(raw_areas):
    """Parsea y valida ``areas_medicion`` (JSON string o lista)."""
    errores = []
    if raw_areas in (None, ''):
        return [], []
    if isinstance(raw_areas, str):
        raw_strip = raw_areas.strip()
        if not raw_strip:
            return [], []
        try:
            raw_list = json.loads(raw_strip)
        except (TypeError, ValueError):
            return [], ['Las áreas de medición no tienen un formato JSON válido.']
    elif isinstance(raw_areas, list):
        raw_list = raw_areas
    else:
        return [], ['Las áreas de medición deben ser una lista.']

    if not isinstance(raw_list, list):
        return [], ['Las áreas de medición deben ser una lista.']

    ops_validos = {c[0] for c in Indicador.META_OPERADOR_CHOICES}
    # Validar errores numéricos y coherencia por área antes de normalizar
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        nombre = str(item.get('nombre') or '').strip()[:120]
        if not nombre:
            continue
        meta_op = str(item.get('meta_operador') or '').strip().lower()
        if meta_op in ('', 'inherit', 'none'):
            continue
        if meta_op not in ops_validos:
            errores.append(f'Área "{nombre}": criterio de meta no válido.')
            continue
        mv, e1 = _parse_decimal_opt_err(item.get('meta_valor'), f'Área "{nombre}": meta')
        mvx, e2 = _parse_decimal_opt_err(item.get('meta_valor_max'), f'Área "{nombre}": meta máxima')
        ua, e3 = _parse_decimal_opt_err(item.get('umbral_amarillo'), f'Área "{nombre}": umbral amarillo')
        uax, e4 = _parse_decimal_opt_err(item.get('umbral_amarillo_max'), f'Área "{nombre}": umbral amarillo superior')
        for e in (e1, e2, e3, e4):
            if e:
                errores.append(e)
        if not (e1 or e2 or e3 or e4):
            errores.extend(
                _validar_config_meta_y_umbrales(
                    meta_op, mv, mvx, ua, uax, prefijo=f'Área "{nombre}": ',
                )
            )
    if errores:
        return [], errores
    return Indicador.normalizar_areas_medicion(raw_list), []


def _validar_y_extraer_indicador(data, *, instancia=None, usuario=None):
    errores = []
    nombre = str(data.get('nombre') or '').strip()[:255]
    objetivo = str(data.get('objetivo') or '').strip()
    tipo_calc = str(data.get('tipo_calculo') or 'porcentaje').strip()
    tipos_ok = {c[0] for c in Indicador.TIPO_CALCULO_CHOICES}
    if tipo_calc not in tipos_ok:
        tipo_calc = 'porcentaje'

    num = str(data.get('etiqueta_numerador') or '').strip()[:300]
    den = str(data.get('etiqueta_denominador') or '').strip()[:300]
    formula_txt = str(data.get('formula_texto') or '').strip()
    unidad = str(data.get('unidad') or ('%' if tipo_calc == 'porcentaje' else '')).strip()[:30]

    meta_op = str(data.get('meta_operador') or 'none').strip()
    if meta_op not in {c[0] for c in Indicador.META_OPERADOR_CHOICES}:
        meta_op = 'none'

    meta_val, err_mv = _parse_decimal_opt_err(data.get('meta_valor'), 'El valor meta')
    if err_mv:
        errores.append(err_mv)
    meta_val_max, err_mvx = _parse_decimal_opt_err(data.get('meta_valor_max'), 'El valor meta máximo')
    if err_mvx:
        errores.append(err_mvx)

    tiene_umb = 'umbral_amarillo' in data
    tiene_umb_max = 'umbral_amarillo_max' in data
    if tiene_umb:
        umbral_am, err_ua = _parse_decimal_opt_err(data.get('umbral_amarillo'), 'El umbral amarillo')
        if err_ua:
            errores.append(err_ua)
    else:
        umbral_am = instancia.umbral_amarillo if instancia is not None else None
    if tiene_umb_max:
        umbral_am_max, err_uax = _parse_decimal_opt_err(data.get('umbral_amarillo_max'), 'El umbral amarillo superior')
        if err_uax:
            errores.append(err_uax)
    else:
        umbral_am_max = instancia.umbral_amarillo_max if instancia is not None else None

    if meta_op != 'none' and not (err_mv or err_mvx):
        errores.extend(
            _validar_config_meta_y_umbrales(
                meta_op, meta_val, meta_val_max, umbral_am, umbral_am_max,
            )
        )

    if 'areas_medicion' in data:
        areas_limpias, err_areas = _validar_y_extraer_areas_medicion(data.get('areas_medicion'))
        errores.extend(err_areas)
    else:
        areas_limpias = Indicador.normalizar_areas_medicion(instancia.areas_medicion) if instancia is not None else []

    frecuencia = str(data.get('frecuencia') or 'mensual').strip().lower()
    if frecuencia not in {c[0] for c in Indicador.FRECUENCIA_CHOICES}:
        frecuencia = 'mensual'

    responsable_cargo = str(data.get('responsable_cargo') or '').strip()[:200]

    depto_id = data.get('departamento_id') or data.get('departamento')
    if usuario is not None:
        departamento, err_depto = _resolver_departamento_permitido(
            usuario, depto_id, instancia=instancia,
        )
        if err_depto:
            errores.append(err_depto)
    else:
        departamento = None
        if depto_id not in (None, ''):
            try:
                departamento = Departamento.objects.filter(pk=int(depto_id)).first()
            except (TypeError, ValueError):
                departamento = None

    raw_cfg = data.get('config_formula')
    if isinstance(raw_cfg, str):
        raw_cfg_strip = raw_cfg.strip()
        if raw_cfg_strip:
            try:
                raw_cfg = json.loads(raw_cfg_strip)
            except (TypeError, ValueError):
                raw_cfg = None
                errores.append('La configuración de fórmula multivariable no es un JSON válido.')
        else:
            raw_cfg = {}
    from .services.indicadores_formulas import validar_config_formula
    config_limpia, err_cfg = validar_config_formula(raw_cfg)
    errores.extend(err_cfg)

    if not nombre:
        errores.append('El nombre del indicador es obligatorio.')
    if not objetivo:
        errores.append('El objetivo del indicador es obligatorio.')
    if not config_limpia:
        if tipo_calc in ('porcentaje', 'ratio') and not (num and den) and not formula_txt:
            errores.append(
                'Indica el Numerador y Denominador (o la fórmula libre) para este indicador.'
            )
        if tipo_calc == 'formula_libre' and not formula_txt:
            errores.append('Debes escribir la fórmula del indicador.')

    if nombre:
        qs_dup = Indicador.objects.filter(nombre__iexact=nombre)
        if departamento is not None:
            qs_dup = qs_dup.filter(departamento=departamento)
        else:
            qs_dup = qs_dup.filter(departamento__isnull=True)
        if instancia is not None:
            qs_dup = qs_dup.exclude(pk=instancia.pk)
        formula_hash = Indicador.calcular_formula_hash(
            tipo_calc, num, den, formula_txt, config_formula=config_limpia,
        )
        if qs_dup.filter(formula_hash=formula_hash).exists():
            errores.append(
                f'Ya existe otro indicador con el nombre "{nombre}" y la misma fórmula. Reutilízalo desde el catálogo.'
            )

    limpios = {
        'nombre': nombre,
        'objetivo': objetivo,
        'tipo_calculo': tipo_calc,
        'etiqueta_numerador': num,
        'etiqueta_denominador': den,
        'formula_texto': formula_txt,
        'config_formula': config_limpia,
        'unidad': unidad,
        'meta_operador': meta_op,
        'meta_valor': meta_val if meta_op != 'none' else None,
        'meta_valor_max': meta_val_max if meta_op == 'between' else None,
        'umbral_amarillo': umbral_am if meta_op != 'none' else None,
        'umbral_amarillo_max': umbral_am_max if meta_op == 'between' else None,
        'areas_medicion': areas_limpias,
        'frecuencia': frecuencia,
        'responsable_cargo': responsable_cargo,
        'departamento': departamento,
    }
    return limpios, errores


def _recalcular_mediciones_indicador(ind):
    """Recalcula resultado, cumplimiento y semáforo de mediciones existentes."""
    meds_upd = []
    for m in MedicionIndicador.objects.filter(indicador=ind):
        calc, cumple = ind.evaluar(
            m.valor_numerador,
            m.valor_denominador,
            valores_variables=m.valores_variables,
            area_medicion=m.area_medicion,
        )
        nuevo_sem = ind.evaluar_semaforo(calc, area_medicion=m.area_medicion)
        if m.valor_calculado != calc or m.cumple_meta != cumple or m.semaforo != nuevo_sem:
            m.valor_calculado = calc
            m.cumple_meta = cumple
            m.semaforo = nuevo_sem
            meds_upd.append(m)
    if meds_upd:
        MedicionIndicador.objects.bulk_update(meds_upd, ['valor_calculado', 'cumple_meta', 'semaforo'])


def _marcar_permisos_edicion(indicadores, editables):
    from .services.indicadores_resultados import (
        EMPRESAS_VALIDAS,
        evaluar_completitud_ficha_018,
        evaluar_estado_carga_indicador,
        evaluar_racha_rojos,
    )

    ids = [ind.id for ind in indicadores]
    ultimas_por_ind = {}
    meds_por_ind = {}
    if ids:
        for med in (
            MedicionIndicador.objects
            .filter(indicador_id__in=ids)
            .order_by('indicador_id', 'periodo_fin', 'id')
        ):
            meds_por_ind.setdefault(med.indicador_id, []).append(med)
            ultimas_por_ind[med.indicador_id] = med

    deptos_ids = {ind.departamento_id for ind in indicadores if ind.departamento_id is not None}
    tiene_global = any(ind.departamento_id is None for ind in indicadores)
    grupos_miembros = {}
    if deptos_ids or tiene_global:
        q_grp = Q()
        if deptos_ids:
            q_grp |= Q(departamento_id__in=deptos_ids)
        if tiene_global:
            q_grp |= Q(departamento__isnull=True)
        for gid, g_depto_id, g_nombre in (
            Indicador.objects.filter(activo=True).filter(q_grp)
            .values_list('id', 'departamento_id', 'nombre')
            .order_by('id')
        ):
            clave = (g_depto_id, (g_nombre or '').strip().lower())
            grupos_miembros.setdefault(clave, []).append(gid)

    for ind in indicadores:
        usos_ind = list(ind.usos_dpr.all())
        ind.tiene_dprs_vinculados = bool(usos_ind)
        ind.tiene_dpr_aprobado = any(
            getattr(u, 'documento', None) is not None and u.documento.estado == 'activo'
            for u in usos_ind
        )
        ind.puede_editar_usuario = (
            editables is None or ind.departamento_id in editables
        )
        clave_grp = (ind.departamento_id, (ind.nombre or '').strip().lower())
        miembros = grupos_miembros.get(clave_grp, [])
        if ind.id in miembros:
            ind.grupo_total_formulas = len(miembros)
            ind.grupo_indice_formula = miembros.index(ind.id) + 1
        else:
            ind.grupo_total_formulas = max(1, len(miembros))
            ind.grupo_indice_formula = 1
        ind.ficha_018_info = evaluar_completitud_ficha_018(ind)
        ult = ultimas_por_ind.get(ind.id)
        ind.ultima_medicion = ult
        ind.ultimo_semaforo = ult.semaforo if ult else ''
        if ind.tiene_dpr_aprobado:
            depto = getattr(ind, 'departamento', None)
            emp_cod = ''
            if depto is not None and getattr(depto, 'empresa_id', None) and getattr(depto, 'empresa', None):
                cod = (depto.empresa.codigo or '').strip().upper()
                if cod in EMPRESAS_VALIDAS:
                    emp_cod = cod
            meds_ind = meds_por_ind.get(ind.id, [])
            meds_eff = (
                [m for m in meds_ind if (m.empresa or '').upper() in (emp_cod, '')]
                if emp_cod else meds_ind
            )
            ind.estado_carga = evaluar_estado_carga_indicador(ind, meds_eff)
        else:
            ind.estado_carga = None
        if ind.tiene_dpr_aprobado and ult and (ult.semaforo == 'rojo' or (not ult.semaforo and ult.cumple_meta is False)):
            racha_info = evaluar_racha_rojos(ind)
            ind.en_alerta_3_rojos = racha_info['en_alerta']
            ind.racha_rojos = racha_info['racha_rojos']
        else:
            ind.en_alerta_3_rojos = False
            ind.racha_rojos = 0


@login_required(login_url='/login/')
def indicadores_lista(request):
    """Catálogo de Indicadores agrupado ``Empresa -> Departamento`` (seguimiento global para GG)."""
    from .services.indicadores_resultados import (
        q_ficha_018_incompleta,
        q_indicador_con_dpr_aprobado,
    )

    if not puede_acceder_indicadores(request.user):
        messages.error(
            request,
            'Solo los jefes de departamento pueden acceder a los Indicadores de Gestión.',
        )
        return redirect('documentos:mis_documentos')

    es_admin = _es_admin(request.user)
    ve_todos_deptos = es_admin or _es_jefe_gg(request.user)
    deptos_visibles = _departamentos_selector_filtro(request.user)
    empresas_list = list(empresas_activas()) if ve_todos_deptos else []
    empresas_por_codigo = {
        e.codigo.upper(): e for e in Empresa.objects.all()
    }

    q = (request.GET.get('q') or '').strip()
    frecuencia_f = (request.GET.get('frecuencia') or '').strip()
    tipo_f = (request.GET.get('tipo_calculo') or '').strip()
    estado_f = (request.GET.get('estado') or 'activos').strip()
    ficha_f = (request.GET.get('ficha') or '').strip().lower()
    if ficha_f not in ('incompleta', 'completa'):
        ficha_f = ''
    carga_f = (request.GET.get('carga') or '').strip().lower()
    if carga_f not in ('pendiente', 'por_vencer', 'atrasado', 'al_dia'):
        carga_f = ''
    empresa_f = (request.GET.get('empresa') or '').strip() if ve_todos_deptos else ''
    depto_f = (request.GET.get('departamento') or '').strip() if ve_todos_deptos else ''
    vista = (request.GET.get('vista') or 'agrupado').strip().lower()
    if vista not in ('agrupado', 'tabla'):
        vista = 'agrupado'

    base_qs = _qs_indicadores_visibles(request.user)
    total_fichas_incompletas = (
        base_qs.filter(activo=True)
        .filter(q_indicador_con_dpr_aprobado())
        .filter(q_ficha_018_incompleta())
        .distinct()
        .count()
    )
    qs = base_qs.select_related(
        'departamento', 'departamento__empresa', 'creado_por',
    ).prefetch_related(
        'usos_dpr__documento',
    ).annotate(
        usos_count=Count('usos_dpr', distinct=True),
    )
    if estado_f == 'activos':
        qs = qs.filter(activo=True)
    elif estado_f == 'inactivos':
        qs = qs.filter(activo=False)
    if ficha_f == 'incompleta':
        qs = qs.filter(q_ficha_018_incompleta())
    elif ficha_f == 'completa':
        qs = qs.exclude(q_ficha_018_incompleta())

    if q:
        qs = qs.filter(
            Q(nombre__icontains=q)
            | Q(objetivo__icontains=q)
            | Q(responsable_cargo__icontains=q)
            | Q(etiqueta_numerador__icontains=q)
            | Q(etiqueta_denominador__icontains=q)
            | Q(formula_texto__icontains=q)
            | Q(usos_dpr__documento__codigo__icontains=q)
            | Q(departamento__codigo__icontains=q)
            | Q(departamento__nombre__icontains=q)
            | Q(departamento__empresa__codigo__icontains=q)
            | Q(departamento__empresa__nombre__icontains=q)
        ).distinct()
    if frecuencia_f:
        qs = qs.filter(frecuencia=frecuencia_f)
    if tipo_f:
        qs = qs.filter(tipo_calculo=tipo_f)

    if ve_todos_deptos and empresa_f:
        if empresa_f == 'sin_empresa':
            qs = qs.filter(
                Q(departamento__isnull=True) | Q(departamento__empresa__isnull=True)
            )
        elif empresa_f.isdigit():
            emp_id_int = int(empresa_f)
            emp_obj = next((e for e in empresas_list if e.id == emp_id_int), None)
            if emp_obj is not None:
                qs = qs.filter(
                    Q(departamento__empresa_id=emp_id_int)
                    | (
                        Q(departamento__isnull=True)
                        & Q(usos_dpr__documento__empresa=emp_obj.codigo)
                    )
                ).distinct()
            else:
                qs = qs.filter(departamento__empresa_id=emp_id_int)

    if ve_todos_deptos and depto_f.isdigit():
        depto_id_int = int(depto_f)
        qs = qs.filter(
            Q(departamento_id=depto_id_int)
            | Q(usos_dpr__documento__departamento_id=depto_id_int)
        ).distinct()

    editables = departamentos_editables_indicadores(request.user)
    hay_filtros = bool(
        q or frecuencia_f or tipo_f or empresa_f or depto_f or ficha_f or carga_f or estado_f != 'activos'
    )

    def _cumple_filtro_carga(ind):
        est = getattr(ind, 'estado_carga', None)
        if not est:
            return False
        if carga_f == 'pendiente':
            return bool(est.get('pendiente'))
        if carga_f == 'por_vencer':
            return est.get('estado') in ('por_vencer', 'vence_hoy')
        if carga_f == 'atrasado':
            return est.get('estado') == 'atrasado'
        if carga_f == 'al_dia':
            return est.get('estado') == 'al_dia'
        return True

    if vista == 'tabla':
        qs = qs.order_by('-usos_count', 'nombre')
        if carga_f:
            todos = list(qs)
            _marcar_permisos_edicion(todos, editables)
            filtrados = [ind for ind in todos if _cumple_filtro_carga(ind)]
            paginator = Paginator(filtrados, 20)
            page_obj = paginator.get_page(request.GET.get('page'))
            indicadores = list(page_obj.object_list)
        else:
            paginator = Paginator(qs, 20)
            page_obj = paginator.get_page(request.GET.get('page'))
            indicadores = list(page_obj.object_list)
            _marcar_permisos_edicion(indicadores, editables)
        grupos_empresas = []
        auto_expandir = False
        total_resultados = page_obj.paginator.count
    else:
        qs = qs.order_by(
            'departamento__empresa__orden',
            'departamento__nombre',
            '-usos_count',
            'nombre',
        )
        indicadores = list(qs)
        _marcar_permisos_edicion(indicadores, editables)
        if carga_f:
            indicadores = [ind for ind in indicadores if _cumple_filtro_carga(ind)]
        grupos_empresas = agrupar_indicadores_por_empresa_y_depto(
            indicadores, empresas_por_codigo,
        )
        page_obj = None
        auto_expandir = bool(hay_filtros or not ve_todos_deptos)
        total_resultados = len(indicadores)

    return render(request, 'documentos/indicadores/lista.html', {
        'page_obj': page_obj,
        'indicadores': indicadores,
        'grupos_empresas': grupos_empresas,
        'auto_expandir': auto_expandir,
        'vista': vista,
        'total_resultados': total_resultados,
        'hay_filtros': hay_filtros,
        'q': q,
        'frecuencia_filter': frecuencia_f,
        'tipo_filter': tipo_f,
        'estado_filter': estado_f,
        'ficha_filter': ficha_f,
        'carga_filter': carga_f,
        'total_fichas_incompletas': total_fichas_incompletas,
        'empresa_filter': empresa_f,
        'depto_filter': depto_f,
        'es_admin': es_admin,
        've_todos_deptos': ve_todos_deptos,
        'empresas_disponibles': empresas_list,
        'departamentos_visibles': deptos_visibles,
        'frecuencias': Indicador.FRECUENCIA_CHOICES,
        'tipos_calculo': Indicador.TIPO_CALCULO_CHOICES,
        'puede_gestionar': puede_gestionar_indicadores(request.user),
        'total_activos': base_qs.filter(activo=True).count(),
    })


@login_required(login_url='/login/')
def indicador_crear(request):
    """Alta de un indicador en el catálogo del departamento del jefe."""
    if not puede_gestionar_indicadores(request.user):
        messages.error(request, 'Solo los jefes de departamento pueden crear indicadores.')
        return redirect('documentos:mis_documentos')

    es_admin = _es_admin(request.user)
    deptos_sel = _departamentos_selector_usuario(request.user)
    depto_inicial = (
        '' if es_admin else (str(deptos_sel[0].id) if len(deptos_sel) == 1 else '')
    )

    valores = {
        'tipo_calculo': 'porcentaje',
        'unidad': '%',
        'meta_operador': 'none',
        'frecuencia': 'mensual',
        'departamento': depto_inicial,
        'activo': True,
    }
    if request.method == 'POST':
        valores = request.POST.dict()
        limpios, errores = _validar_y_extraer_indicador(request.POST, usuario=request.user)
        if errores:
            for err in errores:
                messages.error(request, err)
        else:
            try:
                ind = Indicador.objects.create(
                    **limpios,
                    activo=request.POST.get('activo', 'on') in ('on', 'true', '1', True),
                    creado_por=request.user,
                )
            except IntegrityError:
                messages.error(
                    request,
                    f'Ya existe un indicador con el nombre "{limpios["nombre"]}" y la misma fórmula.',
                )
            else:
                _auditar_indicador(request, ind, 'indicador_creado')
                messages.success(request, f'Indicador "{ind.nombre}" creado correctamente.')
                return redirect('documentos:indicador_detalle', indicador_uuid=ind.uuid)

    return render(request, 'documentos/indicadores/formulario.html', {
        'modo': 'crear',
        'valores': valores,
        'config_formula_json': valores.get('config_formula') or '{}',
        'areas_medicion_json': valores.get('areas_medicion') or '[]',
        'es_admin': es_admin,
        'departamentos': deptos_sel,
        'tipos_calculo': Indicador.TIPO_CALCULO_CHOICES,
        'frecuencias': Indicador.FRECUENCIA_CHOICES,
        'operadores_meta': Indicador.META_OPERADOR_CHOICES,
    })


@login_required(login_url='/login/')
def indicador_editar(request, indicador_uuid):
    """Edición de un indicador perteneciente al departamento del jefe (o admin)."""
    if not puede_gestionar_indicadores(request.user):
        messages.error(request, 'Solo los jefes de departamento pueden editar indicadores.')
        return redirect('documentos:mis_documentos')

    ind = get_object_or_404(Indicador, uuid=indicador_uuid)
    if not puede_editar_indicador(request.user, ind):
        messages.error(request, 'Solo puedes editar indicadores de tu departamento.')
        return redirect('documentos:indicadores_lista')

    es_admin = _es_admin(request.user)
    deptos_sel = _departamentos_selector_usuario(request.user)
    if request.method == 'POST':
        valores = request.POST.dict()
        limpios, errores = _validar_y_extraer_indicador(
            request.POST, instancia=ind, usuario=request.user,
        )
        if errores:
            for err in errores:
                messages.error(request, err)
        else:
            for k, v in limpios.items():
                setattr(ind, k, v)
            ind.activo = request.POST.get('activo', '') in ('on', 'true', '1', True)
            try:
                ind.save()
            except IntegrityError:
                messages.error(
                    request,
                    f'Ya existe otro indicador con el nombre "{limpios["nombre"]}" y la misma fórmula.',
                )
            else:
                _recalcular_mediciones_indicador(ind)
                _auditar_indicador(request, ind, 'indicador_editado')
                messages.success(request, f'Indicador "{ind.nombre}" actualizado.')
                return redirect('documentos:indicador_detalle', indicador_uuid=ind.uuid)
    else:
        valores = {
            'nombre': ind.nombre,
            'objetivo': ind.objetivo,
            'tipo_calculo': ind.tipo_calculo,
            'etiqueta_numerador': ind.etiqueta_numerador,
            'etiqueta_denominador': ind.etiqueta_denominador,
            'formula_texto': ind.formula_texto,
            'unidad': ind.unidad,
            'meta_operador': ind.meta_operador,
            'meta_valor': str(ind.meta_valor) if ind.meta_valor is not None else '',
            'meta_valor_max': str(ind.meta_valor_max) if ind.meta_valor_max is not None else '',
            'frecuencia': ind.frecuencia,
            'responsable_cargo': ind.responsable_cargo,
            'departamento': str(ind.departamento_id or ''),
            'activo': ind.activo,
            'config_formula': json.dumps(ind.config_formula or {}, ensure_ascii=False),
            'areas_medicion': json.dumps(ind.normalizar_areas_medicion(ind.areas_medicion), ensure_ascii=False),
        }

    return render(request, 'documentos/indicadores/formulario.html', {
        'modo': 'editar',
        'indicador': ind,
        'valores': valores,
        'config_formula_json': valores.get('config_formula') or json.dumps(ind.config_formula or {}, ensure_ascii=False),
        'areas_medicion_json': valores.get('areas_medicion') or json.dumps(ind.normalizar_areas_medicion(ind.areas_medicion), ensure_ascii=False),
        'es_admin': es_admin,
        'departamentos': deptos_sel,
        'tipos_calculo': Indicador.TIPO_CALCULO_CHOICES,
        'frecuencias': Indicador.FRECUENCIA_CHOICES,
        'operadores_meta': Indicador.META_OPERADOR_CHOICES,
    })


@login_required(login_url='/login/')
def indicador_detalle(request, indicador_uuid):
    """Ficha del indicador: captura periódica, semáforo, SGC-FOR-018 y enlace a SGC-FOR-010."""
    from .services.indicadores_resultados import (
        Indicador_fmt_num,
        _empresa_por_defecto_indicador,
        evaluar_completitud_ficha_018,
        evaluar_estado_carga_indicador,
        evaluar_racha_rojos,
        indicador_tiene_dpr_aprobado,
        motivo_bloqueo_indicador_dpr,
        periodos_frecuencia,
    )

    if not puede_acceder_indicadores(request.user):
        messages.error(
            request,
            'Solo los jefes de departamento pueden consultar Indicadores de Gestión.',
        )
        return redirect('documentos:mis_documentos')

    ind = get_object_or_404(
        Indicador.objects.select_related('departamento', 'departamento__empresa', 'creado_por'),
        uuid=indicador_uuid,
    )
    if not puede_ver_indicador(request.user, ind):
        messages.error(request, 'Solo puedes consultar indicadores de tu departamento.')
        return redirect('documentos:indicadores_lista')

    anio_actual = timezone.localdate().year
    raw_anio = (request.GET.get('anio') or '').strip()
    try:
        anio_sel = int(raw_anio) if raw_anio else anio_actual
        if anio_sel < 2020 or anio_sel > 2100:
            anio_sel = anio_actual
    except (TypeError, ValueError):
        anio_sel = anio_actual

    anios_meds = set(
        MedicionIndicador.objects.filter(indicador=ind)
        .values_list('periodo_fin__year', flat=True)
    )
    anios_disponibles = sorted(anios_meds | {anio_actual - 1, anio_actual, anio_actual + 1, anio_sel})

    permitidos = departamentos_visibles_indicadores(request.user)
    es_propietario_depto = (permitidos is None) or (ind.departamento_id in permitidos)
    usos_qs = IndicadorDPR.objects.filter(indicador=ind).select_related(
        'documento', 'documento__departamento',
    )
    mediciones_qs = MedicionIndicador.objects.filter(indicador=ind).select_related(
        'documento_dpr', 'registrado_por',
    )
    if permitidos is not None:
        usos_qs = usos_qs.filter(documento__departamento_id__in=permitidos)
        if es_propietario_depto:
            mediciones_qs = mediciones_qs.filter(
                Q(documento_dpr__departamento_id__in=permitidos)
                | Q(documento_dpr__isnull=True)
            )
        else:
            mediciones_qs = mediciones_qs.filter(documento_dpr__departamento_id__in=permitidos)

    from urllib.parse import quote

    areas_norm = ind.normalizar_areas_medicion(ind.areas_medicion)
    areas_nombres = [a['nombre'] for a in areas_norm]
    raw_area = (request.GET.get('area') or '').strip()
    area_activa = ''
    if areas_nombres:
        if raw_area:
            match = next((n for n in areas_nombres if n.lower() == raw_area.lower()), None)
            area_activa = match or areas_nombres[0]
        else:
            area_activa = areas_nombres[0]

    empresa_default = _empresa_por_defecto_indicador(ind)
    mediciones_area_qs = mediciones_qs
    if area_activa:
        mediciones_area_qs = mediciones_area_qs.filter(area_medicion__iexact=area_activa)
    else:
        mediciones_area_qs = mediciones_area_qs.filter(area_medicion='')
    mediciones_anio_qs = mediciones_area_qs.filter(
        Q(anio=anio_sel) | Q(anio__isnull=True, periodo_fin__year=anio_sel)
    )
    if empresa_default:
        mediciones_anio_qs = mediciones_anio_qs.filter(Q(empresa=empresa_default) | Q(empresa=''))
    mediciones_anio = list(mediciones_anio_qs.order_by('periodo_fin', 'id'))
    med_por_periodo = {}
    for m in mediciones_anio:
        if m.numero_periodo:
            med_por_periodo[m.numero_periodo] = m
        else:
            med_por_periodo[m.periodo_fin.month] = m

    from django.urls import reverse
    from .services.indicadores_formulas import variables_efectivas_indicador

    variables_medicion = variables_efectivas_indicador(ind)
    es_formula_compuesta = ind.tiene_formula_compuesta

    periodos_grid = []
    serie_grafico = []
    for p in periodos_frecuencia(ind.frecuencia, anio_sel):
        med = med_por_periodo.get(p['numero'])
        celdas_vars = []
        for v in variables_medicion:
            c_key = v['clave']
            if med is None:
                val_celda = ''
            elif es_formula_compuesta:
                raw_v = (med.valores_variables or {}).get(c_key)
                val_celda = '' if raw_v is None else str(raw_v)
            else:
                if c_key == 'A':
                    val_celda = '' if med.valor_numerador is None else str(med.valor_numerador)
                elif c_key == 'B':
                    val_celda = '' if med.valor_denominador is None else str(med.valor_denominador)
                else:
                    val_celda = ''
            celdas_vars.append({'clave': c_key, 'etiqueta': v['etiqueta'], 'valor': val_celda})
        periodos_grid.append({
            **p,
            'medicion': med,
            'celdas_vars': celdas_vars,
            'valor_fmt': Indicador_fmt_num(med.valor_calculado) if med else '',
        })
        serie_grafico.append({
            'numero': p['numero'],
            'etiqueta': p['etiqueta_corta'],
            'valor': float(med.valor_calculado) if (med and med.valor_calculado is not None) else None,
            'semaforo': med.semaforo if med else '',
        })

    racha_info = evaluar_racha_rojos(ind, empresa=empresa_default, area_medicion=area_activa)
    if permitidos is not None and not es_propietario_depto:
        from .services.registros import registros_visibles

        visibles_ids = set(
            registros_visibles(request.user).values_list('id', flat=True)
        )
        racha_info['ncs_historial'] = [
            nc for nc in racha_info['ncs_historial'] if nc.id in visibles_ids
        ]
        if racha_info['nc_activa'] and racha_info['nc_activa'].id not in visibles_ids:
            racha_info['nc_activa'] = None
    ultima_med = mediciones_area_qs.first()

    # Pestañas por área de medición (con último semáforo y meta propia)
    areas_tabs = []
    if areas_nombres:
        ult_por_area = {}
        qs_ult_areas = mediciones_qs
        if empresa_default:
            qs_ult_areas = qs_ult_areas.filter(Q(empresa=empresa_default) | Q(empresa=''))
        for ma in qs_ult_areas.order_by('-periodo_fin', '-id'):
            k_a = (ma.area_medicion or '').strip().lower()
            if k_a and k_a not in ult_por_area:
                ult_por_area[k_a] = ma
        base_det_url = reverse('documentos:indicador_detalle', args=[ind.uuid])
        for a_nom in areas_nombres:
            u_a = ult_por_area.get(a_nom.lower())
            sem_a = u_a.semaforo if u_a else ''
            areas_tabs.append({
                'nombre': a_nom,
                'es_actual': a_nom.lower() == area_activa.lower(),
                'meta_display': ind.meta_display(area_medicion=a_nom),
                'semaforo': sem_a,
                'url': f'{base_det_url}?anio={anio_sel}&area={quote(a_nom)}',
            })

    config_meta_activa = ind.resolver_config_meta(area_medicion=area_activa)
    meta_display_activa = ind.meta_display(area_medicion=area_activa)
    rango_display_activo = ind.rango_display(area_medicion=area_activa)
    alertas_estrategicas = ind.alertas_estrategicas(area_medicion=area_activa)

    grupo_inds = list(
        _qs_indicadores_visibles(request.user)
        .filter(
            nombre__iexact=ind.nombre,
            departamento_id=ind.departamento_id,
        )
        .filter(Q(activo=True) | Q(pk=ind.pk))
        .order_by('id')
    )
    ultimas_grupo = {}
    for gm in (
        MedicionIndicador.objects
        .filter(indicador_id__in=[g.id for g in grupo_inds])
        .order_by('indicador_id', '-periodo_fin', '-id')
    ):
        ultimas_grupo.setdefault(gm.indicador_id, gm)

    formulas_grupo = []
    for idx_g, g in enumerate(grupo_inds, start=1):
        u_g = ultimas_grupo.get(g.id)
        if u_g:
            sem_g = u_g.semaforo or (
                'verde' if u_g.cumple_meta is True else ('rojo' if u_g.cumple_meta is False else '')
            )
            val_g = (
                f'{Indicador_fmt_num(u_g.valor_calculado)}{(" " + g.unidad) if g.unidad else ""}'
                if u_g.valor_calculado is not None else 'Sin medición'
            )
        else:
            sem_g = ''
            val_g = 'Sin medición'
        formulas_grupo.append({
            'numero': idx_g,
            'indicador': g,
            'es_actual': g.id == ind.id,
            'formula_legible': g.formula_legible(),
            'meta_display': g.meta_display(),
            'semaforo': sem_g,
            'ultimo_valor_fmt': val_g,
            'url': f"{reverse('documentos:indicador_detalle', args=[g.uuid])}?anio={anio_sel}",
        })
    hermanos_mismo_nombre = [f['indicador'] for f in formulas_grupo if not f['es_actual']]

    tiene_dpr_aprobado = indicador_tiene_dpr_aprobado(ind)
    motivo_bloqueo_dpr = motivo_bloqueo_indicador_dpr(ind)
    puede_gestionar_ind = puede_editar_indicador(request.user, ind)
    estado_carga = None
    if tiene_dpr_aprobado:
        meds_carga_qs = mediciones_qs
        if empresa_default:
            meds_carga_qs = meds_carga_qs.filter(Q(empresa=empresa_default) | Q(empresa=''))
        estado_carga = evaluar_estado_carga_indicador(
            ind, list(meds_carga_qs.order_by('periodo_fin', 'id')),
        )
    if not tiene_dpr_aprobado:
        racha_info['en_alerta'] = False
        racha_info['requiere_nc'] = False

    return render(request, 'documentos/indicadores/detalle.html', {
        'indicador': ind,
        'area_activa': area_activa,
        'areas_tabs': areas_tabs,
        'areas_medicion_data': areas_norm,
        'config_meta_activa': config_meta_activa,
        'meta_display_activa': meta_display_activa,
        'rango_display_activo': rango_display_activo,
        'operadores_meta': Indicador.META_OPERADOR_CHOICES,
        'formulas_grupo': formulas_grupo,
        'hermanos_mismo_nombre': hermanos_mismo_nombre,
        'variables_medicion': variables_medicion,
        'es_formula_compuesta': es_formula_compuesta,
        'usos': usos_qs.order_by('documento__codigo'),
        'mediciones': mediciones_area_qs[:25],
        'anio_sel': anio_sel,
        'anios_disponibles': anios_disponibles,
        'periodos_grid': periodos_grid,
        'serie_grafico': serie_grafico,
        'alertas_estrategicas': alertas_estrategicas,
        'racha_info': racha_info,
        'ultima_medicion': ultima_med,
        'empresa_default': empresa_default,
        'requiere_denominador': ind.tipo_calculo in ('porcentaje', 'ratio'),
        'puede_gestionar': puede_gestionar_ind,
        'tiene_dpr_aprobado': tiene_dpr_aprobado,
        'motivo_bloqueo_dpr': motivo_bloqueo_dpr,
        'puede_medir': bool(puede_gestionar_ind and tiene_dpr_aprobado),
        'estado_carga': estado_carga,
        'ficha_018_info': evaluar_completitud_ficha_018(ind),
    })


def _parsear_payload_indicador(request):
    """Parsea JSON o POST de formulario para las APIs inline de indicadores."""
    ctype = (request.content_type or '').lower()
    if 'application/json' in ctype:
        try:
            payload = json.loads((request.body or b'{}').decode('utf-8'))
            if not isinstance(payload, dict):
                raise ValueError('JSON inválido')
            return payload, None
        except (ValueError, UnicodeDecodeError):
            return None, 'Cuerpo JSON inválido.'
    return request.POST.dict(), None


@login_required(login_url='/login/')
@require_GET
def api_indicadores_buscar(request):
    """Autocompletado JSON para jefes efectivos (su departamento), GG y admins."""
    if not puede_acceder_indicadores(request.user):
        return JsonResponse(
            {'error': 'Solo los jefes de departamento pueden consultar indicadores.'},
            status=403,
        )

    q = (request.GET.get('q') or '').strip()
    qs = _qs_indicadores_visibles(request.user).filter(activo=True).select_related(
        'departamento',
    ).prefetch_related(
        'usos_dpr__documento',
    ).annotate(
        usos_count=Count('usos_dpr', distinct=True),
    )
    if q:
        qs = qs.filter(
            Q(nombre__icontains=q)
            | Q(objetivo__icontains=q)
            | Q(responsable_cargo__icontains=q)
            | Q(etiqueta_numerador__icontains=q)
            | Q(etiqueta_denominador__icontains=q)
            | Q(formula_texto__icontains=q)
            | Q(usos_dpr__documento__codigo__icontains=q)
            | Q(departamento__codigo__icontains=q)
            | Q(departamento__nombre__icontains=q)
        ).distinct().order_by('-usos_count', 'nombre')
    else:
        qs = qs.order_by('-usos_count', '-fecha_creacion', 'nombre')

    editables = departamentos_editables_indicadores(request.user)
    items = [
        serializar_indicador(
            ind,
            puede_editar=(editables is None or ind.departamento_id in editables),
        )
        for ind in qs[:25]
    ]
    return JsonResponse({'indicadores': items})


@login_required(login_url='/login/')
@require_POST
def api_indicador_crear(request):
    """Crea un indicador inline desde el constructor/formulario DPR."""
    if not puede_gestionar_indicadores(request.user):
        return JsonResponse(
            {'error': 'Solo los jefes de departamento pueden crear indicadores.'},
            status=403,
        )

    payload, err_parse = _parsear_payload_indicador(request)
    if err_parse:
        return JsonResponse({'error': err_parse}, status=400)

    limpios, errores = _validar_y_extraer_indicador(payload, usuario=request.user)
    if errores:
        return JsonResponse({'error': errores[0], 'errores': errores}, status=400)

    try:
        ind = Indicador.objects.create(**limpios, activo=True, creado_por=request.user)
    except IntegrityError:
        return JsonResponse(
            {'error': 'Ya existe un indicador con ese nombre y la misma fórmula. Búscalo para reutilizarlo.'},
            status=409,
        )

    _auditar_indicador(request, ind, 'indicador_creado_inline')
    return JsonResponse(
        {'ok': True, 'indicador': serializar_indicador(ind, puede_editar=True)},
        status=201,
    )


@login_required(login_url='/login/')
@require_POST
def api_indicador_editar(request, indicador_uuid):
    """Edita un indicador inline desde el formulario DPR."""
    if not puede_gestionar_indicadores(request.user):
        return JsonResponse(
            {'error': 'Solo los jefes de departamento pueden editar indicadores.'},
            status=403,
        )

    ind = get_object_or_404(
        Indicador.objects.prefetch_related('usos_dpr__documento'),
        uuid=indicador_uuid,
    )
    if not puede_editar_indicador(request.user, ind):
        return JsonResponse(
            {'error': 'Solo puedes editar indicadores de tu departamento.'},
            status=403,
        )

    payload, err_parse = _parsear_payload_indicador(request)
    if err_parse:
        return JsonResponse({'error': err_parse}, status=400)

    payload_eff = dict(payload)
    if 'departamento_id' not in payload_eff and 'departamento' not in payload_eff:
        payload_eff['departamento_id'] = ind.departamento_id

    limpios, errores = _validar_y_extraer_indicador(
        payload_eff, instancia=ind, usuario=request.user,
    )
    if errores:
        return JsonResponse({'error': errores[0], 'errores': errores}, status=400)

    cambios = {}
    for k, v in limpios.items():
        anterior = getattr(ind, k)
        if anterior != v:
            cambios[k] = {'antes': str(anterior or ''), 'despues': str(v or '')}
            setattr(ind, k, v)

    try:
        ind.save()
    except IntegrityError:
        return JsonResponse(
            {'error': f'Ya existe otro indicador con el nombre "{limpios["nombre"]}" y la misma fórmula.'},
            status=409,
        )

    _recalcular_mediciones_indicador(ind)
    _auditar_indicador(request, ind, 'indicador_editado_inline', detalles={'cambios': cambios})
    return JsonResponse(
        {'ok': True, 'indicador': serializar_indicador(ind, puede_editar=True)},
        status=200,
    )


def _serializar_racha_info(racha_info):
    nc = racha_info.get('nc_activa')
    return {
        'racha_rojos': racha_info['racha_rojos'],
        'en_alerta': racha_info['en_alerta'],
        'requiere_nc': racha_info['requiere_nc'],
        'nc_activa_uuid': str(nc.uuid) if nc else None,
        'nc_activa_codigo': (nc.respuestas or {}).get('nc_numero', nc.codigo) if nc else None,
    }


@login_required(login_url='/login/')
@require_POST
def api_indicador_medicion_guardar(request, indicador_uuid):
    """Registra o actualiza una medición periódica del indicador."""
    from .services.indicadores_resultados import Indicador_fmt_num, registrar_medicion_periodo

    if not puede_gestionar_indicadores(request.user):
        return JsonResponse({'ok': False, 'error': 'Solo los jefes de departamento pueden registrar mediciones.'}, status=403)

    ind = get_object_or_404(Indicador.objects.select_related('departamento', 'departamento__empresa'), uuid=indicador_uuid)
    if not puede_editar_indicador(request.user, ind):
        return JsonResponse({'ok': False, 'error': 'Solo puedes registrar mediciones en indicadores de tu departamento.'}, status=403)

    payload, err_parse = _parsear_payload_indicador(request)
    if err_parse:
        return JsonResponse({'ok': False, 'error': err_parse}, status=400)

    try:
        med, racha_info = registrar_medicion_periodo(
            ind,
            usuario=request.user,
            anio=payload.get('anio'),
            numero_periodo=payload.get('numero_periodo'),
            valor_numerador=payload.get('valor_numerador'),
            valor_denominador=payload.get('valor_denominador'),
            valor_directo=payload.get('valor_directo'),
            valores_variables=payload.get('valores_variables'),
            empresa=payload.get('empresa') or '',
            area_medicion=payload.get('area_medicion') or '',
            observaciones=payload.get('observaciones') or '',
        )
    except ValueError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)

    _auditar_indicador(
        request, ind, 'indicador_medicion_registrada',
        detalles={
            'medicion_id': med.id,
            'anio': med.anio,
            'numero_periodo': med.numero_periodo,
            'area_medicion': med.area_medicion,
            'valor_calculado': str(med.valor_calculado),
            'semaforo': med.semaforo,
        },
    )
    return JsonResponse({
        'ok': True,
        'medicion': {
            'id': med.id,
            'anio': med.anio,
            'numero_periodo': med.numero_periodo,
            'area_medicion': med.area_medicion,
            'valor_numerador': str(med.valor_numerador) if med.valor_numerador is not None else '',
            'valor_denominador': str(med.valor_denominador) if med.valor_denominador is not None else '',
            'valores_variables': med.valores_variables or {},
            'valor_calculado': float(med.valor_calculado) if med.valor_calculado is not None else None,
            'valor_fmt': Indicador_fmt_num(med.valor_calculado),
            'cumple_meta': med.cumple_meta,
            'semaforo': med.semaforo,
            'observaciones': med.observaciones,
        },
        'racha': _serializar_racha_info(racha_info),
    })


@login_required(login_url='/login/')
@require_POST
def api_indicador_medicion_eliminar(request, indicador_uuid, medicion_id):
    """Elimina una medición registrada del indicador."""
    from .services.indicadores_resultados import (
        evaluar_racha_rojos,
        indicador_tiene_dpr_aprobado,
        motivo_bloqueo_indicador_dpr,
    )

    if not puede_gestionar_indicadores(request.user):
        return JsonResponse({'ok': False, 'error': 'Sin permisos.'}, status=403)

    ind = get_object_or_404(Indicador, uuid=indicador_uuid)
    if not puede_editar_indicador(request.user, ind):
        return JsonResponse({'ok': False, 'error': 'Solo puedes modificar indicadores de tu departamento.'}, status=403)

    if not indicador_tiene_dpr_aprobado(ind):
        return JsonResponse({'ok': False, 'error': motivo_bloqueo_indicador_dpr(ind)}, status=400)

    med = get_object_or_404(MedicionIndicador, pk=medicion_id, indicador=ind)
    area_med = med.area_medicion
    emp_med = med.empresa
    detalles = {
        'medicion_id': med.id,
        'anio': med.anio,
        'numero_periodo': med.numero_periodo,
        'area_medicion': area_med,
    }
    med.delete()
    _auditar_indicador(request, ind, 'indicador_medicion_eliminada', detalles=detalles)
    return JsonResponse({
        'ok': True,
        'racha': _serializar_racha_info(
            evaluar_racha_rojos(ind, empresa=emp_med, area_medicion=area_med)
        ),
    })


@login_required(login_url='/login/')
@require_POST
def api_indicador_ficha_018_guardar(request, indicador_uuid):
    """Actualiza metadatos técnicos SGC-FOR-018, metas/rango, áreas y semáforo."""
    from django.db import transaction

    if not puede_gestionar_indicadores(request.user):
        return JsonResponse({'ok': False, 'error': 'Sin permisos.'}, status=403)

    ind = get_object_or_404(Indicador, uuid=indicador_uuid)
    if not puede_editar_indicador(request.user, ind):
        return JsonResponse({'ok': False, 'error': 'Solo puedes editar indicadores de tu departamento.'}, status=403)

    payload, err_parse = _parsear_payload_indicador(request)
    if err_parse:
        return JsonResponse({'ok': False, 'error': err_parse}, status=400)

    ops_validos = {c[0] for c in Indicador.META_OPERADOR_CHOICES}
    if 'meta_operador' in payload:
        meta_op = str(payload.get('meta_operador') or 'none').strip().lower()
        if meta_op not in ops_validos:
            return JsonResponse({'ok': False, 'error': 'Criterio de meta no válido.'}, status=400)
    else:
        meta_op = ind.meta_operador

    if 'meta_valor' in payload:
        meta_val, err_mv = _parse_decimal_opt_err(payload.get('meta_valor'), 'El valor meta')
        if err_mv:
            return JsonResponse({'ok': False, 'error': err_mv}, status=400)
    else:
        meta_val = ind.meta_valor

    if 'meta_valor_max' in payload:
        meta_val_max, err_mvx = _parse_decimal_opt_err(payload.get('meta_valor_max'), 'El valor meta máximo')
        if err_mvx:
            return JsonResponse({'ok': False, 'error': err_mvx}, status=400)
    else:
        meta_val_max = ind.meta_valor_max

    if 'umbral_amarillo' in payload:
        umbral_dec, err_ua = _parse_decimal_opt_err(payload.get('umbral_amarillo'), 'El umbral amarillo')
        if err_ua:
            return JsonResponse({'ok': False, 'error': err_ua}, status=400)
    else:
        umbral_dec = ind.umbral_amarillo

    if 'umbral_amarillo_max' in payload:
        umbral_max_dec, err_uax = _parse_decimal_opt_err(payload.get('umbral_amarillo_max'), 'El umbral amarillo superior')
        if err_uax:
            return JsonResponse({'ok': False, 'error': err_uax}, status=400)
    else:
        umbral_max_dec = ind.umbral_amarillo_max

    errores_meta = _validar_config_meta_y_umbrales(
        meta_op, meta_val, meta_val_max, umbral_dec, umbral_max_dec,
    )
    if errores_meta:
        return JsonResponse({'ok': False, 'error': errores_meta[0]}, status=400)

    areas_actualizadas = None
    if 'areas_medicion' in payload:
        areas_actualizadas, err_areas = _validar_y_extraer_areas_medicion(payload.get('areas_medicion'))
        if err_areas:
            return JsonResponse({'ok': False, 'error': err_areas[0]}, status=400)

    renombres = payload.get('renombres_areas') if isinstance(payload.get('renombres_areas'), dict) else {}

    from .services.indicadores_resultados import (
        _empresa_por_defecto_indicador,
        _normalizar_area_para_indicador,
        evaluar_completitud_ficha_018,
        evaluar_racha_rojos,
    )

    with transaction.atomic():
        ind.meta_operador = meta_op
        ind.meta_valor = meta_val if meta_op != 'none' else None
        ind.meta_valor_max = meta_val_max if meta_op == 'between' else None
        ind.umbral_amarillo = umbral_dec if meta_op != 'none' else None
        ind.umbral_amarillo_max = umbral_max_dec if meta_op == 'between' else None
        if areas_actualizadas is not None:
            ind.areas_medicion = areas_actualizadas
            nombres_nuevos = {a['nombre'].lower(): a['nombre'] for a in areas_actualizadas}
            for viejo_raw, nuevo_raw in renombres.items():
                viejo = str(viejo_raw or '').strip()
                nuevo = str(nuevo_raw or '').strip()
                if not viejo or not nuevo or viejo.lower() == nuevo.lower():
                    continue
                canon = nombres_nuevos.get(nuevo.lower())
                if not canon:
                    continue
                if MedicionIndicador.objects.filter(indicador=ind, area_medicion__iexact=canon).exists():
                    continue
                MedicionIndicador.objects.filter(
                    indicador=ind, area_medicion__iexact=viejo,
                ).update(area_medicion=canon)

        ind.objetivo_que = str(payload.get('objetivo_que') or '').strip()[:2000]
        ind.objetivo_como = str(payload.get('objetivo_como') or '').strip()[:2000]
        ind.objetivo_para_que = str(payload.get('objetivo_para_que') or '').strip()[:2000]
        ind.glosario = str(payload.get('glosario') or '').strip()[:3000]
        ind.fuente_datos = str(payload.get('fuente_datos') or '').strip()[:300]
        ind.impacto_resultado = str(payload.get('impacto_resultado') or '').strip()[:2000]
        ind.tendencia_esperada = str(payload.get('tendencia_esperada') or '').strip()[:250]
        ind.responsable_planes_accion = str(payload.get('responsable_planes_accion') or '').strip()[:200]
        ind.save()

        _recalcular_mediciones_indicador(ind)

    emp_eff = str(payload.get('empresa') or '').strip().upper() or _empresa_por_defecto_indicador(ind)
    area_eff = _normalizar_area_para_indicador(ind, payload.get('area_medicion') or '')
    try:
        anio_req = int(payload.get('anio') or timezone.localdate().year)
    except (TypeError, ValueError):
        anio_req = timezone.localdate().year
    meds_sem_qs = MedicionIndicador.objects.filter(
        indicador=ind,
    ).filter(Q(anio=anio_req) | Q(anio__isnull=True, periodo_fin__year=anio_req))
    if emp_eff:
        meds_sem_qs = meds_sem_qs.filter(Q(empresa=emp_eff) | Q(empresa=''))
    if area_eff:
        meds_sem_qs = meds_sem_qs.filter(area_medicion__iexact=area_eff)
    else:
        meds_sem_qs = meds_sem_qs.filter(area_medicion='')
    mediciones_semaforo = {
        str(m.numero_periodo or m.periodo_fin.month): m.semaforo
        for m in meds_sem_qs
    }

    _auditar_indicador(request, ind, 'indicador_ficha_018_actualizada')
    return JsonResponse({
        'ok': True,
        'meta_display': ind.meta_display(area_medicion=area_eff),
        'rango_display': ind.rango_display(area_medicion=area_eff),
        'alertas': ind.alertas_estrategicas(area_medicion=area_eff),
        'mediciones_semaforo': mediciones_semaforo,
        'areas_medicion': ind.normalizar_areas_medicion(ind.areas_medicion),
        'area_activa': area_eff,
        'racha': _serializar_racha_info(
            evaluar_racha_rojos(ind, empresa=emp_eff, area_medicion=area_eff)
        ),
        'ficha_018': evaluar_completitud_ficha_018(ind),
    })


@login_required(login_url='/login/')
@require_GET
def indicador_descargar_for_018(request, indicador_uuid, formato):
    """Genera y descarga la ficha oficial SGC-FOR-018 en XLSX o PDF."""
    import re
    from .services.indicadores_export import generar_sgc_for_018_pdf, generar_sgc_for_018_xlsx

    if not puede_acceder_indicadores(request.user):
        messages.error(request, 'Solo los jefes de departamento pueden acceder a SGC-FOR-018.')
        return redirect('documentos:mis_documentos')

    ind = get_object_or_404(Indicador.objects.select_related('departamento', 'departamento__empresa'), uuid=indicador_uuid)
    if not puede_ver_indicador(request.user, ind):
        messages.error(request, 'No tienes acceso a este indicador.')
        return redirect('documentos:indicadores_lista')

    fmt = (formato or '').strip().lower()
    if fmt not in ('xlsx', 'pdf'):
        messages.error(request, 'Formato no válido. Usa xlsx o pdf.')
        return redirect('documentos:indicador_detalle', indicador_uuid=ind.uuid)

    try:
        anio = int(request.GET.get('anio') or timezone.localdate().year)
    except (TypeError, ValueError):
        anio = timezone.localdate().year

    from .services.indicadores_resultados import (
        _empresa_por_defecto_indicador,
        _normalizar_area_para_indicador,
        indicador_tiene_dpr_aprobado,
        motivo_bloqueo_indicador_dpr,
    )

    if not indicador_tiene_dpr_aprobado(ind):
        messages.warning(request, motivo_bloqueo_indicador_dpr(ind))
        return redirect('documentos:indicador_detalle', indicador_uuid=ind.uuid)

    emp_eff = _empresa_por_defecto_indicador(ind)
    todas_areas = request.GET.get('todas_areas') in ('1', 'true', 'si')
    area_req = (request.GET.get('area') or '').strip()
    area_eff = '' if todas_areas else _normalizar_area_para_indicador(ind, area_req)
    try:
        if fmt == 'xlsx':
            contenido = generar_sgc_for_018_xlsx(
                ind, anio, empresa=emp_eff, area_medicion=area_eff, todas_las_areas=todas_areas,
            )
            ctype = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        else:
            contenido = generar_sgc_for_018_pdf(
                ind, anio, empresa=emp_eff, area_medicion=area_eff,
            )
            ctype = 'application/pdf'
    except Exception as exc:  # noqa: BLE001
        logger.error('Error exportando SGC-FOR-018 (%s) de %s: %s', fmt, ind.uuid, exc)
        messages.error(request, f'No se pudo generar SGC-FOR-018 en {fmt.upper()}.')
        return redirect('documentos:indicador_detalle', indicador_uuid=ind.uuid)

    _auditar_indicador(
        request, ind, f'indicador_export_for_018_{fmt}',
        detalles={'anio': anio, 'area': area_eff, 'todas_areas': todas_areas},
    )
    if todas_areas and fmt == 'xlsx':
        fname = f'SGC-FOR-018_{ind.uuid}_{anio}_todas_areas.xlsx'
    elif area_eff:
        slug_area = re.sub(r'[^A-Za-z0-9_-]+', '_', area_eff).strip('_')[:30]
        fname = f'SGC-FOR-018_{ind.uuid}_{slug_area}_{anio}.{fmt}'
    else:
        fname = f'SGC-FOR-018_{ind.uuid}_{anio}.{fmt}'
    resp = HttpResponse(contenido, content_type=ctype)
    resp['Content-Disposition'] = f'attachment; filename="{fname}"'
    return resp


@login_required(login_url='/login/')
@require_GET
def indicadores_descargar_for_018_consolidado(request):
    """Exporta en un solo XLSX todas las fichas SGC-FOR-018 visibles (con sus áreas)."""
    from .services.indicadores_export import generar_sgc_for_018_consolidado_xlsx
    from .services.indicadores_resultados import (
        q_ficha_018_incompleta,
        q_indicador_con_dpr_aprobado,
    )

    if not puede_acceder_indicadores(request.user):
        messages.error(request, 'Solo los jefes de departamento pueden acceder a SGC-FOR-018.')
        return redirect('documentos:mis_documentos')

    ve_todos_deptos = _es_admin(request.user) or _es_jefe_gg(request.user)
    empresas_list = list(empresas_activas()) if ve_todos_deptos else []
    q = (request.GET.get('q') or '').strip()
    frecuencia_f = (request.GET.get('frecuencia') or '').strip()
    tipo_f = (request.GET.get('tipo_calculo') or '').strip()
    estado_f = (request.GET.get('estado') or 'activos').strip()
    ficha_f = (request.GET.get('ficha') or '').strip().lower()
    empresa_f = (request.GET.get('empresa') or '').strip() if ve_todos_deptos else ''
    depto_f = (request.GET.get('departamento') or '').strip() if ve_todos_deptos else ''

    try:
        anio = int(request.GET.get('anio') or timezone.localdate().year)
        if anio < 2020 or anio > 2100:
            anio = timezone.localdate().year
    except (TypeError, ValueError):
        anio = timezone.localdate().year

    qs = (
        _qs_indicadores_visibles(request.user)
        .filter(q_indicador_con_dpr_aprobado())
        .distinct()
        .select_related('departamento', 'departamento__empresa')
        .prefetch_related('usos_dpr__documento')
    )
    if estado_f == 'activos':
        qs = qs.filter(activo=True)
    elif estado_f == 'inactivos':
        qs = qs.filter(activo=False)
    if ficha_f == 'incompleta':
        qs = qs.filter(q_ficha_018_incompleta())
    elif ficha_f == 'completa':
        qs = qs.exclude(q_ficha_018_incompleta())
    if q:
        qs = qs.filter(
            Q(nombre__icontains=q)
            | Q(objetivo__icontains=q)
            | Q(responsable_cargo__icontains=q)
            | Q(etiqueta_numerador__icontains=q)
            | Q(etiqueta_denominador__icontains=q)
            | Q(formula_texto__icontains=q)
            | Q(usos_dpr__documento__codigo__icontains=q)
            | Q(departamento__codigo__icontains=q)
            | Q(departamento__nombre__icontains=q)
            | Q(departamento__empresa__codigo__icontains=q)
            | Q(departamento__empresa__nombre__icontains=q)
        ).distinct()
    if frecuencia_f:
        qs = qs.filter(frecuencia=frecuencia_f)
    if tipo_f:
        qs = qs.filter(tipo_calculo=tipo_f)
    if ve_todos_deptos and empresa_f:
        if empresa_f == 'sin_empresa':
            qs = qs.filter(
                Q(departamento__isnull=True) | Q(departamento__empresa__isnull=True)
            )
        elif empresa_f.isdigit():
            emp_id_int = int(empresa_f)
            emp_obj = next((e for e in empresas_list if e.id == emp_id_int), None)
            if emp_obj is not None:
                qs = qs.filter(
                    Q(departamento__empresa_id=emp_id_int)
                    | (
                        Q(departamento__isnull=True)
                        & Q(usos_dpr__documento__empresa=emp_obj.codigo)
                    )
                ).distinct()
            else:
                qs = qs.filter(departamento__empresa_id=emp_id_int)
    if ve_todos_deptos and depto_f.isdigit():
        depto_id_int = int(depto_f)
        qs = qs.filter(
            Q(departamento_id=depto_id_int)
            | Q(usos_dpr__documento__departamento_id=depto_id_int)
        ).distinct()

    indicadores = list(qs.order_by('departamento__empresa__orden', 'departamento__nombre', 'nombre', 'id'))
    if not indicadores:
        messages.warning(
            request,
            'No hay indicadores con DPR aprobado por Gerencia General para exportar con los filtros seleccionados.',
        )
        return redirect('documentos:indicadores_lista')

    try:
        contenido = generar_sgc_for_018_consolidado_xlsx(indicadores, anio)
    except Exception as exc:  # noqa: BLE001
        logger.error('Error exportando SGC-FOR-018 consolidado: %s', exc)
        messages.error(request, 'No se pudo generar el archivo consolidado SGC-FOR-018.')
        return redirect('documentos:indicadores_lista')

    resp = HttpResponse(
        contenido,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    resp['Content-Disposition'] = f'attachment; filename="SGC-FOR-018_consolidado_{anio}.xlsx"'
    return resp


@login_required(login_url='/login/')
@require_POST
def indicador_abrir_nc(request, indicador_uuid):
    """Abre un borrador SGC-FOR-010 prellenado desde el indicador y redirige a editarlo."""
    from .services.indicadores_resultados import (
        _empresa_por_defecto_indicador,
        crear_nc_sgc_for_010_desde_indicador,
    )

    if not puede_gestionar_indicadores(request.user):
        messages.error(request, 'Solo los jefes de departamento pueden abrir No Conformidades.')
        return redirect('documentos:mis_documentos')

    ind = get_object_or_404(Indicador.objects.select_related('departamento', 'departamento__empresa'), uuid=indicador_uuid)
    if not puede_editar_indicador(request.user, ind):
        messages.error(request, 'Solo puedes abrir No Conformidades para indicadores de tu departamento.')
        return redirect('documentos:indicadores_lista')

    area_req = (request.POST.get('area_medicion') or request.GET.get('area') or '').strip()
    try:
        registro = crear_nc_sgc_for_010_desde_indicador(
            ind,
            request.user,
            empresa=_empresa_por_defecto_indicador(ind),
            area_medicion=area_req,
        )
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect('documentos:indicador_detalle', indicador_uuid=ind.uuid)

    _auditar_indicador(
        request, ind, 'indicador_nc_abierta',
        detalles={
            'registro_uuid': str(registro.uuid),
            'nc_numero': (registro.respuestas or {}).get('nc_numero', ''),
            'area_medicion': (registro.respuestas or {}).get('area_medicion', ''),
        },
    )
    messages.success(
        request,
        f'Plan de Acción ante No Conformidad ({(registro.respuestas or {}).get("nc_numero", "SGC-FOR-010")}) creado y prellenado.',
    )
    return redirect('documentos:registro_editar', registro_uuid=registro.uuid)


def _resolver_alcance_matriz(request):
    from .services.indicadores_resultados import EMPRESAS_VALIDAS

    ve_todos = _es_admin(request.user) or _es_jefe_gg(request.user)
    deptos_visibles = _departamentos_selector_filtro(request.user)
    empresas_disp = list(empresas_activas())

    anio_actual = timezone.localdate().year
    raw_anio = (request.POST.get('anio') or request.GET.get('anio') or '').strip()
    try:
        anio = int(raw_anio) if raw_anio else anio_actual
        if anio < 2020 or anio > 2100:
            anio = anio_actual
    except (TypeError, ValueError):
        anio = anio_actual

    raw_depto = (request.POST.get('departamento') or request.GET.get('departamento') or '').strip()
    depto_sel = None
    if ve_todos:
        if raw_depto.isdigit():
            depto_sel = Departamento.objects.select_related('empresa').filter(pk=int(raw_depto), activo=True).first()
    else:
        if raw_depto.isdigit():
            depto_sel = next((d for d in deptos_visibles if d.id == int(raw_depto)), None)
        if depto_sel is None and deptos_visibles:
            depto_sel = deptos_visibles[0]

    if depto_sel and depto_sel.empresa_id and depto_sel.empresa:
        raw_emp = depto_sel.empresa.codigo.upper()
    else:
        raw_emp = (request.POST.get('empresa') or request.GET.get('empresa') or '').strip().upper()
    if raw_emp not in EMPRESAS_VALIDAS:
        raw_emp = 'PTCA'

    return anio, raw_emp, depto_sel, ve_todos, deptos_visibles, empresas_disp


@login_required(login_url='/login/')
def indicadores_matriz_objetivos(request):
    """Vista consolidada Matriz 6.2 (PTH-FOR-010 para PTCA/PTH/FP; FS-FOR-007 para FS)."""
    from .services.indicadores_resultados import obtener_datos_matriz_objetivos

    if not puede_acceder_indicadores(request.user):
        messages.error(request, 'Solo los jefes de departamento pueden acceder a la Matriz de Objetivos.')
        return redirect('documentos:mis_documentos')

    anio, emp, depto_sel, ve_todos, deptos_visibles, empresas_disp = _resolver_alcance_matriz(request)
    editables = departamentos_editables_indicadores(request.user)
    puede_editar_matriz = (
        editables is None
        or (depto_sel is not None and depto_sel.id in editables)
    )

    if request.method == 'POST':
        if not puede_editar_matriz:
            messages.error(request, 'No tienes permisos para editar esta matriz.')
            return redirect('documentos:indicadores_matriz_objetivos')

        matriz, _ = MatrizObjetivosCalidad.objects.get_or_create(
            anio=anio,
            empresa=emp,
            departamento=depto_sel,
            defaults={'actualizado_por': request.user},
        )
        matriz.politica_calidad = (request.POST.get('politica_calidad') or '').strip()[:4000]
        matriz.actualizado_por = request.user
        update_fields = ['politica_calidad', 'actualizado_por', 'actualizado']
        if _es_admin(request.user) and 'mes_inicio' in request.POST:
            raw_mi = (request.POST.get('mes_inicio') or '').strip()
            try:
                mi_int = int(raw_mi)
                if 1 <= mi_int <= 12:
                    matriz.mes_inicio = mi_int
                    update_fields.append('mes_inicio')
            except (TypeError, ValueError):
                pass
        matriz.save(update_fields=update_fields)

        datos_alcance = obtener_datos_matriz_objetivos(anio, emp, departamento=depto_sel)
        ids_permitidos = {f['indicador_id'] for f in datos_alcance['filas']}

        for key, val in request.POST.items():
            if not key.startswith('obj_gen_'):
                continue
            ind_id_txt = key.replace('obj_gen_', '', 1)
            if not ind_id_txt.isdigit():
                continue
            ind_id_int = int(ind_id_txt)
            if ind_id_int not in ids_permitidos:
                continue
            FilaMatrizObjetivos.objects.update_or_create(
                matriz=matriz,
                indicador_id=ind_id_int,
                defaults={
                    'objetivo_general': (val or '').strip()[:1500],
                    'objetivo_especifico': (request.POST.get(f'obj_esp_{ind_id_int}') or '').strip()[:1500],
                },
            )
        messages.success(request, f'Matriz {matriz.codigo_formato} ({anio}) guardada correctamente.')
        url_redir = f"{request.path}?anio={anio}&empresa={emp}" + (f"&departamento={depto_sel.id}" if depto_sel else '')
        return redirect(url_redir)

    datos = obtener_datos_matriz_objetivos(anio, emp, departamento=depto_sel)
    anio_actual = timezone.localdate().year
    anios_disp = sorted({anio_actual - 1, anio_actual, anio_actual + 1, anio})

    return render(request, 'documentos/indicadores/matriz_objetivos.html', {
        'datos': datos,
        'anio_sel': anio,
        'anios_disponibles': anios_disp,
        'empresa_sel': emp,
        'depto_sel': depto_sel,
        'es_admin': _es_admin(request.user),
        've_todos_deptos': ve_todos,
        'empresas_disponibles': empresas_disp,
        'departamentos_visibles': deptos_visibles,
        'puede_editar_matriz': puede_editar_matriz,
    })


@login_required(login_url='/login/')
@require_GET
def indicadores_matriz_descargar(request, formato):
    """Exporta PTH-FOR-010 o FS-FOR-007 en XLSX o PDF."""
    from .services.indicadores_export import generar_matriz_objetivos_pdf, generar_matriz_objetivos_xlsx
    from .services.indicadores_resultados import obtener_datos_matriz_objetivos

    if not puede_acceder_indicadores(request.user):
        messages.error(request, 'Sin permisos.')
        return redirect('documentos:mis_documentos')

    fmt = (formato or '').strip().lower()
    if fmt not in ('xlsx', 'pdf'):
        messages.error(request, 'Formato no válido.')
        return redirect('documentos:indicadores_matriz_objetivos')

    anio, emp, depto_sel, _, _, _ = _resolver_alcance_matriz(request)
    datos = obtener_datos_matriz_objetivos(anio, emp, departamento=depto_sel)
    codigo = datos['codigo_formato']

    try:
        if fmt == 'xlsx':
            contenido = generar_matriz_objetivos_xlsx(datos)
            ctype = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        else:
            contenido = generar_matriz_objetivos_pdf(datos)
            ctype = 'application/pdf'
    except Exception as exc:  # noqa: BLE001
        logger.error('Error exportando matriz %s (%s): %s', codigo, fmt, exc)
        messages.error(request, f'No se pudo generar {codigo} en {fmt.upper()}.')
        return redirect('documentos:indicadores_matriz_objetivos')

    suf_depto = f'_{depto_sel.codigo}' if depto_sel else '_CONSOLIDADO'
    resp = HttpResponse(contenido, content_type=ctype)
    resp['Content-Disposition'] = f'attachment; filename="{codigo}_{emp}{suf_depto}_{anio}.{fmt}"'
    return resp
