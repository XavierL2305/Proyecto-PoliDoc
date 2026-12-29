"""Servicios de dominio para resultados de indicadores, alerta de 3 rojos y Matriz 6.2.

Cubre el ciclo ISO 9001:2015:
- 9.1.1: Medición periódica según frecuencia del indicador + semáforo 3 colores.
- 6.2: Consolidación anual de Objetivos de la Calidad (PTH-FOR-010 / FS-FOR-007).
- 10.2: Detección de 3 revisiones consecutivas en rojo y apertura prellenada de SGC-FOR-010.
"""
from __future__ import annotations

import calendar
import logging
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

logger = logging.getLogger(__name__)

MESES_CORTOS: tuple[str, ...] = (
    'ENE', 'FEB', 'MAR', 'ABR', 'MAY', 'JUN',
    'JUL', 'AGO', 'SEP', 'OCT', 'NOV', 'DIC',
)
MESES_LARGOS: tuple[str, ...] = (
    'Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio',
    'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre',
)
EMPRESAS_VALIDAS: frozenset[str] = frozenset({'PTCA', 'PTH', 'FP', 'FS'})


def codigo_formato_matriz(empresa_codigo: str) -> str:
    """Devuelve ``FS-FOR-007`` para FS y ``PTH-FOR-010`` para el resto de empresas."""
    return 'FS-FOR-007' if (empresa_codigo or '').strip().upper() == 'FS' else 'PTH-FOR-010'


def secuencia_meses_matriz(anio: int, mes_inicio: int = 1) -> list[dict[str, Any]]:
    """Devuelve los 12 meses consecutivos desde ``mes_inicio`` (ej. ENE..DIC u OCT..SEP)."""
    anio_int = int(anio)
    try:
        mi = int(mes_inicio or 1)
    except (TypeError, ValueError):
        mi = 1
    mi = max(1, min(12, mi))
    secuencia: list[dict[str, Any]] = []
    for offset in range(12):
        mes_total = (mi - 1) + offset
        anio_m = anio_int + (mes_total // 12)
        mes_m = (mes_total % 12) + 1
        etiqueta = (
            MESES_CORTOS[mes_m - 1]
            if mi == 1
            else f'{MESES_CORTOS[mes_m - 1]} {str(anio_m)[-2:]}'
        )
        secuencia.append({
            'anio': anio_m,
            'mes': mes_m,
            'etiqueta': etiqueta,
        })
    return secuencia


def _normalizar_area_para_indicador(
    indicador,
    area_medicion: str = '',
    *,
    exigir_valida: bool = False,
) -> str:
    """Resuelve el nombre canónico del área para ``indicador``."""
    areas = indicador.nombres_areas_medicion() if hasattr(indicador, 'nombres_areas_medicion') else []
    raw = str(area_medicion or '').strip()
    if not areas:
        if raw and exigir_valida:
            raise ValueError('Este indicador no tiene áreas de medición configuradas.')
        return ''
    if not raw:
        return '' if exigir_valida else areas[0]
    raw_low = raw.lower()
    for nombre in areas:
        if nombre.lower() == raw_low:
            return nombre
    if exigir_valida:
        raise ValueError(f'El área "{raw}" no está configurada para este indicador.')
    return areas[0]


def periodos_frecuencia(frecuencia: str, anio: int) -> list[dict[str, Any]]:
    """Lista ordenada de períodos válidos de ``anio`` según la frecuencia del indicador."""
    anio_int = int(anio)
    freq = (frecuencia or 'mensual').strip().lower()

    if freq == 'bimestral':
        bloques = [
            (1, 1, 2, 'B1 (Ene–Feb)', 'B1'),
            (2, 3, 4, 'B2 (Mar–Abr)', 'B2'),
            (3, 5, 6, 'B3 (May–Jun)', 'B3'),
            (4, 7, 8, 'B4 (Jul–Ago)', 'B4'),
            (5, 9, 10, 'B5 (Sep–Oct)', 'B5'),
            (6, 11, 12, 'B6 (Nov–Dic)', 'B6'),
        ]
    elif freq == 'trimestral':
        bloques = [
            (1, 1, 3, 'T1 (Ene–Mar)', 'T1'),
            (2, 4, 6, 'T2 (Abr–Jun)', 'T2'),
            (3, 7, 9, 'T3 (Jul–Sep)', 'T3'),
            (4, 10, 12, 'T4 (Oct–Dic)', 'T4'),
        ]
    elif freq == 'semestral':
        bloques = [
            (1, 1, 6, 'S1 (Ene–Jun)', 'S1'),
            (2, 7, 12, 'S2 (Jul–Dic)', 'S2'),
        ]
    elif freq == 'anual':
        bloques = [
            (1, 1, 12, f'Anual {anio_int}', str(anio_int)),
        ]
    else:
        # mensual, diaria, semanal, quincenal -> 12 cortes mensuales para SGC-FOR-018 y Matriz 6.2
        bloques = [
            (m, m, m, MESES_LARGOS[m - 1], MESES_CORTOS[m - 1])
            for m in range(1, 13)
        ]

    resultado: list[dict[str, Any]] = []
    for numero, mes_ini, mes_fin, etiqueta, etiqueta_corta in bloques:
        ultimo_dia = calendar.monthrange(anio_int, mes_fin)[1]
        resultado.append({
            'numero': numero,
            'mes_inicio': mes_ini,
            'mes_cierre': mes_fin,
            'etiqueta': etiqueta,
            'etiqueta_corta': etiqueta_corta,
            'periodo_inicio': date(anio_int, mes_ini, 1),
            'periodo_fin': date(anio_int, mes_fin, ultimo_dia),
        })
    return resultado


def q_indicador_con_dpr_aprobado() -> Q:
    """Filtro ORM para indicadores con al menos un DPR aprobado por GG (``estado='activo'``)."""
    return Q(usos_dpr__documento__estado='activo')


def indicador_tiene_dpr_aprobado(indicador) -> bool:
    """Devuelve ``True`` si el indicador está vinculado a al menos un DPR en estado ``activo``."""
    if indicador is None or not getattr(indicador, 'pk', None):
        return False
    usos_cache = getattr(indicador, '_prefetched_objects_cache', {}).get('usos_dpr')
    if usos_cache is not None:
        return any(
            getattr(u, 'documento', None) is not None and u.documento.estado == 'activo'
            for u in usos_cache
        )
    return indicador.usos_dpr.filter(documento__estado='activo').exists()


def motivo_bloqueo_indicador_dpr(indicador) -> str:
    """Mensaje legible explicando por qué un indicador no puede medirse ni exportarse."""
    if indicador_tiene_dpr_aprobado(indicador):
        return ''
    if indicador is None or not getattr(indicador, 'pk', None):
        return (
            'No se pueden registrar mediciones ni exportar este indicador porque aún no '
            'está vinculado a un DPR aprobado por Gerencia General.'
        )
    usos_cache = getattr(indicador, '_prefetched_objects_cache', {}).get('usos_dpr')
    if usos_cache is not None:
        usos = sorted(
            (u for u in usos_cache if getattr(u, 'documento', None) is not None),
            key=lambda u: (u.documento.codigo or ''),
        )
    else:
        usos = list(
            indicador.usos_dpr.select_related('documento').order_by('documento__codigo', 'id')
        )
    if not usos:
        return (
            'No se pueden registrar mediciones ni exportar este indicador porque aún no '
            'está vinculado a un DPR aprobado por Gerencia General.'
        )
    pendientes = [
        f'{u.documento.codigo} ({u.documento.get_estado_display()})'
        for u in usos[:3]
    ]
    return (
        'No se pueden registrar mediciones ni exportar este indicador hasta que su DPR '
        f'sea aprobado por Gerencia General (pendiente: {", ".join(pendientes)}).'
    )


def _empresa_por_defecto_indicador(indicador) -> str:
    depto = getattr(indicador, 'departamento', None)
    if depto is not None and getattr(depto, 'empresa_id', None) and getattr(depto, 'empresa', None):
        cod = (depto.empresa.codigo or '').strip().upper()
        if cod in EMPRESAS_VALIDAS:
            return cod
    uso = (
        indicador.usos_dpr
        .filter(documento__estado='activo')
        .select_related('documento')
        .order_by('orden', 'id')
        .first()
        or indicador.usos_dpr
        .select_related('documento')
        .order_by('orden', 'id')
        .first()
    )
    if uso and uso.documento and (uso.documento.empresa or '').strip().upper() in EMPRESAS_VALIDAS:
        return uso.documento.empresa.strip().upper()
    return ''


def _parsear_decimal_finito(raw, nombre_campo: str) -> Decimal | None:
    if raw in (None, ''):
        return None
    txt = str(raw).strip().replace(',', '.')
    try:
        dec = Decimal(txt)
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f'{nombre_campo} debe ser un número válido.') from exc
    if not dec.is_finite():
        raise ValueError(f'{nombre_campo} debe ser un número finito.')
    if abs(dec) >= Decimal('10000000000'):
        raise ValueError(f'{nombre_campo} excede el rango numérico permitido.')
    return dec


def _es_medicion_roja(medicion) -> bool:
    if medicion.semaforo:
        return medicion.semaforo == 'rojo'
    return medicion.cumple_meta is False


def evaluar_racha_rojos(indicador, *, empresa: str = '', area_medicion: str = '') -> dict[str, Any]:
    """Evalúa la racha final de revisiones consecutivas en rojo (cruza cambio de año)."""
    from ..models import MedicionIndicador, RegistroFormato

    qs = MedicionIndicador.objects.filter(indicador=indicador)
    emp_limpia = (empresa or '').strip().upper()
    if emp_limpia:
        qs = qs.filter(empresa=emp_limpia)
    areas_cfg = indicador.nombres_areas_medicion() if hasattr(indicador, 'nombres_areas_medicion') else []
    area_eff = _normalizar_area_para_indicador(indicador, area_medicion) if (area_medicion or areas_cfg) else ''
    if area_eff:
        qs = qs.filter(area_medicion__iexact=area_eff)
    else:
        qs = qs.filter(area_medicion='')
    mediciones = list(qs.order_by('periodo_fin', 'id'))

    racha = []
    for med in reversed(mediciones):
        if _es_medicion_roja(med):
            racha.append(med)
        else:
            break
    racha.reverse()

    ncs_qs = (
        RegistroFormato.objects
        .filter(
            formato_codigo='SGC-FOR-010',
            contexto_tipo='indicador',
            contexto_id=str(indicador.uuid),
        )
        .select_related('responsable', 'aprobador')
        .order_by('-creado', '-id')
    )
    area_low = area_eff.lower()
    nc_activa = None
    for nc in ncs_qs.filter(estado__in=('borrador', 'en_revision')).iterator():
        if str((nc.respuestas or {}).get('area_medicion') or '').strip().lower() == area_low:
            nc_activa = nc
            break
    ncs_lista = []
    for nc in ncs_qs.iterator():
        if str((nc.respuestas or {}).get('area_medicion') or '').strip().lower() == area_low:
            ncs_lista.append(nc)
            if len(ncs_lista) >= 20:
                break
    en_alerta = len(racha) >= 3
    return {
        'racha_rojos': len(racha),
        'en_alerta': en_alerta,
        'requiere_nc': en_alerta and nc_activa is None,
        'mediciones_racha': racha,
        'nc_activa': nc_activa,
        'ncs_historial': ncs_lista,
        'area_medicion': area_eff,
    }


def _notificar_alerta_3_rojos(indicador, racha_info: dict[str, Any], area_medicion: str = '') -> None:
    """Envía notificación interna al jefe del departamento y a SGC (sin duplicar no leídas)."""
    try:
        from urllib.parse import quote

        from django.contrib.auth.models import User
        from autenticacion.models import Notificacion

        destinatarios: set[int] = set()
        depto = getattr(indicador, 'departamento', None)
        if depto is not None:
            if depto.jefe_id:
                destinatarios.add(depto.jefe_id)
        for uid in (
            User.objects.filter(is_active=True, perfil__departamento__codigo='SGC')
            .values_list('id', flat=True)
        ):
            destinatarios.add(uid)
        if not destinatarios:
            return

        area_txt = str(area_medicion or '').strip()
        url_accion = reverse('documentos:indicador_detalle', args=[indicador.uuid])
        if area_txt:
            url_accion = f'{url_accion}?area={quote(area_txt)}'
        periodos_txt = ', '.join(
            f'{m.periodo_fin.strftime("%m/%Y")}' for m in racha_info.get('mediciones_racha', [])[-3:]
        )
        etiqueta_ind = f'{indicador.nombre} ({area_txt})' if area_txt else indicador.nombre
        mensaje = (
            f'Alerta ISO 9001:2015 (cl. 10.2): el indicador "{etiqueta_ind}" acumula '
            f'{racha_info["racha_rojos"]} revisiones consecutivas en ROJO ({periodos_txt}). '
            'Se recomienda abrir un Plan de Acción ante No Conformidad (SGC-FOR-010).'
        )

        ya_notificados = set(
            Notificacion.objects.filter(
                usuario_id__in=destinatarios,
                leida=False,
                url_accion=url_accion,
                titulo__startswith='Alerta 3 rojos:',
            ).values_list('usuario_id', flat=True)
        )
        nuevas = [
            Notificacion(
                usuario_id=uid,
                titulo=f'Alerta 3 rojos: {etiqueta_ind}'[:180],
                mensaje=mensaje,
                tipo='sistema',
                url_accion=url_accion,
                departamento=depto,
            )
            for uid in destinatarios
            if uid not in ya_notificados
        ]
        if nuevas:
            Notificacion.objects.bulk_create(nuevas)
    except Exception as exc:  # noqa: BLE001
        logger.warning('No se pudo notificar alerta de 3 rojos para indicador %s: %s', indicador.uuid, exc)


def registrar_medicion_periodo(
    indicador,
    *,
    usuario,
    anio: int,
    numero_periodo: int,
    valor_numerador=None,
    valor_denominador=None,
    valor_directo=None,
    valores_variables=None,
    empresa: str = '',
    area_medicion: str = '',
    documento_dpr=None,
    observaciones: str = '',
):
    """Registra o actualiza la medición de un período y evalúa alerta de 3 rojos."""
    from ..models import MedicionIndicador

    if not indicador_tiene_dpr_aprobado(indicador):
        raise ValueError(motivo_bloqueo_indicador_dpr(indicador))

    try:
        anio_int = int(anio)
    except (TypeError, ValueError) as exc:
        raise ValueError('Año inválido.') from exc
    if anio_int < 2020 or anio_int > 2100:
        raise ValueError('El año debe estar entre 2020 y 2100.')

    try:
        num_per_int = int(numero_periodo)
    except (TypeError, ValueError) as exc:
        raise ValueError('Número de período inválido.') from exc

    area_eff = _normalizar_area_para_indicador(
        indicador,
        area_medicion,
        exigir_valida=bool(str(area_medicion or '').strip()),
    )

    periodos = {p['numero']: p for p in periodos_frecuencia(indicador.frecuencia, anio_int)}
    periodo_info = periodos.get(num_per_int)
    if periodo_info is None:
        raise ValueError(
            f'El período {num_per_int} no es válido para la frecuencia '
            f'"{indicador.get_frecuencia_display()}".'
        )

    vars_norm: dict[str, str] = {}
    if getattr(indicador, 'tiene_formula_compuesta', False):
        from .indicadores_formulas import evaluar_expresion_decimal

        if not isinstance(valores_variables, dict):
            raise ValueError('Debes indicar los valores de todas las variables de la fórmula.')
        dec_vars: dict[str, Decimal] = {}
        for var in indicador.config_formula.get('variables') or []:
            clave = str(var.get('clave') or '').strip().upper()
            etiqueta = str(var.get('etiqueta') or clave).strip()
            val_dec = _parsear_decimal_finito(valores_variables.get(clave), f'{clave} ({etiqueta})')
            if val_dec is None:
                raise ValueError(f'Debes indicar el valor de la variable {clave} ({etiqueta}).')
            dec_vars[clave] = val_dec
            vars_norm[clave] = str(val_dec)
        # Pre-evaluación para devolver ValueError claro en división entre 0 u overflow
        evaluar_expresion_decimal(indicador.config_formula.get('expresion') or '', dec_vars)
        num = None
        den = None
    elif indicador.tipo_calculo in ('porcentaje', 'ratio'):
        num = _parsear_decimal_finito(valor_numerador, 'Numerador (A)')
        den = _parsear_decimal_finito(valor_denominador, 'Denominador (B)')
        if num is None or den is None:
            raise ValueError('Debes indicar Numerador (A) y Denominador (B).')
        if den == 0:
            raise ValueError('El denominador no puede ser cero.')
    else:
        raw_val = valor_numerador if valor_numerador not in (None, '') else valor_directo
        num = _parsear_decimal_finito(raw_val, 'Valor medido')
        if num is None:
            raise ValueError('Debes indicar el valor medido.')
        den = None

    if isinstance(empresa, (dict, list, bool)):
        raise ValueError('Empresa inválida.')
    if isinstance(observaciones, (dict, list, bool)):
        raise ValueError('Observaciones inválidas.')
    emp_eff = (str(empresa) if empresa is not None else '').strip().upper()
    if emp_eff and emp_eff not in EMPRESAS_VALIDAS:
        emp_eff = ''
    if not emp_eff:
        emp_eff = _empresa_por_defecto_indicador(indicador)

    obs_limpia = (str(observaciones) if observaciones is not None else '').strip()[:1500]
    estado_previo = evaluar_racha_rojos(indicador, empresa=emp_eff, area_medicion=area_eff)

    try:
        with transaction.atomic():
            medicion, _ = MedicionIndicador.objects.update_or_create(
                indicador=indicador,
                empresa=emp_eff,
                anio=anio_int,
                numero_periodo=num_per_int,
                area_medicion=area_eff,
                defaults={
                    'periodo_inicio': periodo_info['periodo_inicio'],
                    'periodo_fin': periodo_info['periodo_fin'],
                    'valor_numerador': num,
                    'valor_denominador': den,
                    'valores_variables': vars_norm,
                    'observaciones': obs_limpia,
                    'documento_dpr': documento_dpr,
                    'registrado_por': usuario,
                },
            )
    except InvalidOperation as exc:
        raise ValueError('El resultado calculado excede el rango numérico permitido.') from exc

    racha_info = evaluar_racha_rojos(indicador, empresa=emp_eff, area_medicion=area_eff)
    if racha_info['requiere_nc'] and not estado_previo['en_alerta']:
        _notificar_alerta_3_rojos(indicador, racha_info, area_medicion=area_eff)
    _auto_marcar_notifs_carga_leidas(indicador, empresa=emp_eff)
    return medicion, racha_info


def crear_nc_sgc_for_010_desde_indicador(indicador, usuario, *, empresa: str = '', area_medicion: str = ''):
    """Crea un borrador de ``RegistroFormato`` ``SGC-FOR-010`` prellenado desde el indicador."""
    from ..models import Formato, RegistroFormato

    if not indicador_tiene_dpr_aprobado(indicador):
        raise ValueError(motivo_bloqueo_indicador_dpr(indicador))

    formato = Formato.objects.filter(codigo='SGC-FOR-010', activo=True).first()
    if formato is None:
        raise ValueError(
            'El formato SGC-FOR-010 (Plan de Acción ante No Conformidades) '
            'no está cargado o activo en el sistema.'
        )

    area_eff = _normalizar_area_para_indicador(indicador, area_medicion)
    racha_info = evaluar_racha_rojos(indicador, empresa=empresa, area_medicion=area_eff)
    anio_actual = timezone.localdate().year
    prefijo = f'NC-IND-{anio_actual}-'
    with transaction.atomic():
        from ..models import Indicador
        Indicador.objects.select_for_update().get(pk=indicador.pk)
        existentes = RegistroFormato.objects.filter(
            formato_codigo='SGC-FOR-010',
            contexto_tipo='indicador',
            fecha__year=anio_actual,
        ).values_list('respuestas', flat=True)
        max_corr = 0
        for resp in existentes:
            num_txt = str((resp or {}).get('nc_numero') or '')
            if num_txt.startswith(prefijo):
                suf = num_txt[len(prefijo):]
                if suf.isdigit():
                    max_corr = max(max_corr, int(suf))
        nc_numero = f'{prefijo}{max_corr + 1:03d}'

    primer_uso = indicador.usos_dpr.select_related('documento').order_by('orden', 'id').first()
    depto = getattr(indicador, 'departamento', None)
    partes_origen = []
    if primer_uso and primer_uso.documento:
        partes_origen.append(f'{primer_uso.documento.codigo} {primer_uso.documento.nombre}')
    if depto:
        partes_origen.append(f'{depto.codigo} — {depto.nombre}')
    if area_eff:
        partes_origen.append(f'Área: {area_eff}')
    proceso_origen = ' / '.join(partes_origen) if partes_origen else 'Indicadores de Gestión SGC'

    etiqueta_ind = f'{indicador.nombre} ({area_eff})' if area_eff else indicador.nombre
    meta_txt = indicador.meta_display(area_medicion=area_eff) or 'Sin meta definida'
    if racha_info['mediciones_racha']:
        unidad = (indicador.unidad or '').strip()
        detalle_meds = '; '.join(
            f'{m.periodo_fin.strftime("%d/%m/%Y")}: '
            f'{Indicador_fmt_num(m.valor_calculado)}{(" " + unidad) if unidad else ""}'
            for m in racha_info['mediciones_racha']
        )
        descripcion_nc = (
            f'Incumplimiento reiterado del indicador "{etiqueta_ind}" '
            f'(Meta: {meta_txt}). Se registraron {racha_info["racha_rojos"]} revisiones '
            f'consecutivas en estado ROJO: {detalle_meds}. '
            'Corresponde análisis de causa raíz y plan de acción correctiva conforme a '
            'ISO 9001:2015 cláusulas 9.1 y 10.2.'
        )
    else:
        descripcion_nc = (
            f'No conformidad asociada al desempeño del indicador "{etiqueta_ind}" '
            f'(Meta: {meta_txt}). Describa la desviación detectada y la evidencia de soporte.'
        )

    respuestas = {
        'nc_numero': nc_numero,
        'fecha_analisis': timezone.localdate().isoformat(),
        'proceso_origen': proceso_origen,
        'descripcion_nc': descripcion_nc,
        'deteccion': ['otros'],
        'lider_equipo': (usuario.get_full_name() or usuario.username) if usuario else '',
        'area_medicion': area_eff,
    }

    registro = RegistroFormato.objects.create(
        formato=formato,
        formato_codigo=formato.codigo,
        formato_version=formato.version or '',
        formato_edicion=formato.edicion or '',
        contexto_tipo='indicador',
        contexto_id=str(indicador.uuid),
        titulo=f'NC Indicador: {etiqueta_ind}'[:200],
        descripcion=descripcion_nc[:500],
        fecha=timezone.localdate(),
        responsable=usuario,
        estado='borrador',
        respuestas=respuestas,
    )
    return registro


def Indicador_fmt_num(valor) -> str:
    """Formatea un Decimal de resultado sin ceros finales innecesarios."""
    if valor is None:
        return '—'
    try:
        dec = Decimal(str(valor)).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError, TypeError):
        return str(valor)
    if dec % 1 == 0:
        return str(int(dec))
    return f'{dec.normalize():f}'


def _mes_cierre_medicion(med, indicador) -> int:
    return med.periodo_fin.month


def obtener_datos_matriz_objetivos(
    anio: int,
    empresa_codigo: str,
    departamento=None,
    *,
    crear_si_no_existe: bool = False,
) -> dict[str, Any]:
    """Arma el dataset consolidado para PTH-FOR-010 (PTCA/PTH/FP) o FS-FOR-007 (FS)."""
    from ..models import (
        Indicador,
        MatrizObjetivosCalidad,
        MedicionIndicador,
    )

    anio_int = int(anio)
    emp = (empresa_codigo or 'PTCA').strip().upper()
    if departamento is not None and getattr(departamento, 'empresa_id', None) and getattr(departamento, 'empresa', None):
        emp = departamento.empresa.codigo.strip().upper()
    if emp not in EMPRESAS_VALIDAS:
        emp = 'PTCA'
    codigo_fmt = codigo_formato_matriz(emp)

    if crear_si_no_existe:
        matriz, _ = MatrizObjetivosCalidad.objects.get_or_create(
            anio=anio_int,
            empresa=emp,
            departamento=departamento,
        )
    else:
        matriz = (
            MatrizObjetivosCalidad.objects
            .filter(anio=anio_int, empresa=emp, departamento=departamento)
            .first()
        )

    filas_meta: dict[int, Any] = {}
    if matriz is not None:
        for fm in matriz.filas.all():
            filas_meta[fm.indicador_id] = fm

    qs_ind = (
        Indicador.objects
        .filter(activo=True)
        .filter(q_indicador_con_dpr_aprobado())
        .select_related('departamento', 'departamento__empresa')
        .prefetch_related('usos_dpr__documento')
    )
    if departamento is not None:
        qs_ind = qs_ind.filter(
            Q(departamento_id=departamento.id)
            | Q(usos_dpr__documento__departamento_id=departamento.id)
        ).distinct()
    else:
        qs_ind = qs_ind.filter(
            Q(departamento__empresa__codigo=emp)
            | Q(usos_dpr__documento__empresa=emp)
        ).distinct()

    mes_inicio = (
        matriz.mes_inicio
        if matriz is not None and 1 <= (matriz.mes_inicio or 1) <= 12
        else 1
    )
    sec_meses = secuencia_meses_matriz(anio_int, mes_inicio)
    anios_consulta = sorted({s['anio'] for s in sec_meses})

    indicadores = list(qs_ind.order_by('departamento__nombre', 'nombre', 'id'))
    ind_ids = [i.id for i in indicadores]

    meds_por_clave: dict[tuple[int, str, int, int], Any] = {}
    if ind_ids:
        q_anios = Q()
        for ay in anios_consulta:
            q_anios |= Q(anio=ay) | Q(anio__isnull=True, periodo_fin__year=ay)
        qs_meds = (
            MedicionIndicador.objects
            .filter(indicador_id__in=ind_ids)
            .filter(q_anios)
            .filter(Q(empresa=emp) | Q(empresa=''))
            .order_by('periodo_fin', 'id')
        )
        for m in qs_meds:
            ay = m.anio if m.anio is not None else m.periodo_fin.year
            mes_m = _mes_cierre_medicion(m, None)
            area_k = (m.area_medicion or '').strip().lower()
            meds_por_clave[(m.indicador_id, area_k, ay, mes_m)] = m

    filas: list[dict[str, Any]] = []
    for idx, ind in enumerate(indicadores, start=1):
        fm = filas_meta.get(ind.id)
        usos = list(ind.usos_dpr.all())
        proc_parts = sorted({
            f'{u.documento.codigo} — {u.documento.nombre}'
            for u in usos
            if getattr(u, 'documento', None) and u.documento.estado == 'activo'
        })
        if not proc_parts and ind.departamento:
            proc_parts = [f'{ind.departamento.codigo} — {ind.departamento.nombre}']

        areas_lista = ind.nombres_areas_medicion() or ['']
        total_areas = len(areas_lista)
        for idx_a, area_nom in enumerate(areas_lista):
            area_k = area_nom.strip().lower()
            meses: list[dict[str, Any]] = []
            for s in sec_meses:
                med = meds_por_clave.get((ind.id, area_k, s['anio'], s['mes']))
                if med is not None:
                    meses.append({
                        'mes': s['mes'],
                        'anio': s['anio'],
                        'etiqueta': s['etiqueta'],
                        'valor': float(med.valor_calculado) if med.valor_calculado is not None else None,
                        'valor_fmt': Indicador_fmt_num(med.valor_calculado),
                        'semaforo': med.semaforo or '',
                    })
                else:
                    meses.append({
                        'mes': s['mes'],
                        'anio': s['anio'],
                        'etiqueta': s['etiqueta'],
                        'valor': None,
                        'valor_fmt': '',
                        'semaforo': '',
                    })

            valores_serie = [cell['valor'] for cell in meses if cell['valor'] is not None]
            filas.append({
                'orden': fm.orden if fm else idx,
                'indicador': ind,
                'indicador_id': ind.id,
                'area_medicion': area_nom,
                'area_label': area_nom,
                'es_primera_fila_indicador': idx_a == 0,
                'total_filas_indicador': total_areas,
                'objetivo_general': fm.objetivo_general if fm else '',
                'objetivo_especifico': fm.objetivo_especifico if fm else '',
                'procesos': ' / '.join(proc_parts),
                'responsable': ind.responsable_cargo or (
                    usos[0].responsable_efectivo if usos else ''
                ),
                'nombre_indicador': ind.nombre,
                'formula_legible': ind.formula_legible(),
                'meta_display': ind.meta_display(area_medicion=area_nom),
                'frecuencia_display': ind.get_frecuencia_display(),
                'unidad': ind.unidad,
                'meses': meses,
                'valores_serie': valores_serie,
            })

    return {
        'codigo_formato': codigo_fmt,
        'anio': anio_int,
        'mes_inicio': mes_inicio,
        'empresa': emp,
        'departamento': departamento,
        'matriz': matriz,
        'politica_calidad': matriz.politica_calidad if matriz else '',
        'filas': filas,
        'meses_cabecera': [s['etiqueta'] for s in sec_meses],
        'meses_opciones': [(i, MESES_LARGOS[i - 1]) for i in range(1, 13)],
    }


# ---------------------------------------------------------------------------
# Completitud Ficha SGC-FOR-018, período vigente y seguimiento en /inicio/
# ---------------------------------------------------------------------------

CAMPOS_FICHA_018_TEXTO: tuple[tuple[str, str, str], ...] = (
    ('tendencia_esperada', 'f018_tendencia', 'Tendencia esperada'),
    ('objetivo_que', 'f018_que', 'Objetivo — ¿Qué?'),
    ('objetivo_como', 'f018_como', 'Objetivo — ¿Cómo?'),
    ('objetivo_para_que', 'f018_para_que', 'Objetivo — ¿Para qué?'),
    ('glosario', 'f018_glosario', 'Glosario de variables'),
    ('fuente_datos', 'f018_fuente', 'Fuente de información'),
    ('responsable_planes_accion', 'f018_resp_pa', 'Responsable de planes de acción'),
    ('impacto_resultado', 'f018_impacto', 'Impacto del resultado'),
)

_OPERADORES_CON_UMBRAL: tuple[str, ...] = ('gte', 'gt', 'lte', 'lt')


def evaluar_completitud_ficha_018(indicador) -> dict[str, Any]:
    """Evalúa qué campos de la Ficha Técnica SGC-FOR-018 faltan por completar."""
    faltantes: list[dict[str, str]] = []
    total = 0

    requiere_umbral = (
        getattr(indicador, 'meta_operador', '') in _OPERADORES_CON_UMBRAL
        and getattr(indicador, 'meta_valor', None) is not None
    )
    if requiere_umbral:
        total += 1
        if getattr(indicador, 'umbral_amarillo', None) is None:
            faltantes.append({
                'campo': 'umbral_amarillo',
                'input_id': 'f018_umbral',
                'etiqueta': 'Umbral amarillo',
            })

    for campo, input_id, etiqueta in CAMPOS_FICHA_018_TEXTO:
        total += 1
        valor = (getattr(indicador, campo, '') or '').strip()
        if not valor:
            faltantes.append({
                'campo': campo,
                'input_id': input_id,
                'etiqueta': etiqueta,
            })

    total_faltantes = len(faltantes)
    return {
        'completa': total_faltantes == 0,
        'completados': total - total_faltantes,
        'total': total,
        'total_faltantes': total_faltantes,
        'faltantes': faltantes,
        'primer_input_id': faltantes[0]['input_id'] if faltantes else '',
    }


def q_ficha_018_incompleta() -> Q:
    """Filtro ORM ``Q`` equivalente a ``not evaluar_completitud_ficha_018(ind)['completa']``."""
    cond = Q(
        meta_operador__in=_OPERADORES_CON_UMBRAL,
        meta_valor__isnull=False,
        umbral_amarillo__isnull=True,
    )
    for campo, _, _ in CAMPOS_FICHA_018_TEXTO:
        cond |= Q(**{f'{campo}__isnull': True}) | Q(**{f'{campo}__regex': r'^\s*$'})
    return cond


def _porcentajes_enteros_exactos(conteos: tuple[int, ...]) -> tuple[int, ...]:
    """Convierte conteos a porcentajes enteros que suman 100 sin asignar >0 a conteos en 0."""
    total = sum(conteos)
    if total <= 0:
        return tuple(0 for _ in conteos)
    exactos = [(c * 100) / total for c in conteos]
    pisos = [int(v) if c > 0 else 0 for c, v in zip(conteos, exactos)]
    resto = 100 - sum(pisos)
    orden = sorted(
        (i for i, c in enumerate(conteos) if c > 0),
        key=lambda i: (exactos[i] - pisos[i], conteos[i]),
        reverse=True,
    )
    for idx in orden[:max(0, resto)]:
        pisos[idx] += 1
    return tuple(pisos)


def periodo_actual_frecuencia(frecuencia: str, fecha_ref: date | None = None) -> dict[str, Any]:
    """Devuelve el período vigente para ``fecha_ref`` según la frecuencia del indicador."""
    ref = fecha_ref or timezone.localdate()
    periodos = periodos_frecuencia(frecuencia, ref.year)
    for p in periodos:
        if p['periodo_inicio'] <= ref <= p['periodo_fin']:
            return p
    anteriores = [p for p in periodos if p['periodo_inicio'] <= ref]
    return anteriores[-1] if anteriores else periodos[0]


def ajustar_a_lunes_si_fin_de_semana(fecha: date) -> date:
    """Si ``fecha`` cae sábado (+2) o domingo (+1), la traslada al lunes siguiente."""
    wd = fecha.weekday()
    if wd == 5:
        return fecha + timedelta(days=2)
    if wd == 6:
        return fecha + timedelta(days=1)
    return fecha


def fecha_limite_carga_periodo(periodo_fin: date) -> date:
    """Día 5 del mes siguiente al cierre (ajustado al lunes si cae fin de semana)."""
    return ajustar_a_lunes_si_fin_de_semana(periodo_fin + timedelta(days=5))


def ultimo_periodo_cerrado_frecuencia(frecuencia: str, fecha_ref: date | None = None) -> dict[str, Any]:
    """Devuelve el último período ya cerrado (``periodo_fin < fecha_ref``) con fechas límite."""
    ref = fecha_ref or timezone.localdate()
    candidatos = (
        periodos_frecuencia(frecuencia, ref.year - 1)
        + periodos_frecuencia(frecuencia, ref.year)
    )
    cerrados = [p for p in candidatos if p['periodo_fin'] < ref]
    base = dict(max(cerrados, key=lambda p: p['periodo_fin']) if cerrados else candidatos[0])
    anio_p = base['periodo_fin'].year
    fl = fecha_limite_carga_periodo(base['periodo_fin'])
    etq_corta = base['etiqueta_corta']
    etq_periodo = f'Anual {anio_p}' if str(etq_corta) == str(anio_p) else f'{etq_corta} {anio_p}'
    base.update({
        'anio': anio_p,
        'fecha_apertura': base['periodo_fin'] + timedelta(days=1),
        'fecha_limite': fl,
        'fecha_aviso_previo': fl - timedelta(days=3),
        'fecha_escalado_gg': fl + timedelta(days=3),
        'etiqueta_periodo': etq_periodo,
    })
    return base


def _medicion_cubre_periodo(med, periodo: dict[str, Any]) -> bool:
    if med.anio is not None and med.numero_periodo is not None:
        return med.anio == periodo['anio'] and med.numero_periodo == periodo['numero']
    return periodo['periodo_inicio'] <= med.periodo_fin <= periodo['periodo_fin']


def evaluar_estado_carga_indicador(
    indicador,
    mediciones_ind: list,
    fecha_ref: date | None = None,
) -> dict[str, Any]:
    """Evalúa si el último período cerrado del indicador está cargado, próximo o atrasado."""
    ref = fecha_ref or timezone.localdate()
    per = ultimo_periodo_cerrado_frecuencia(indicador.frecuencia, ref)
    creado_dt = getattr(indicador, 'fecha_creacion', None)
    if creado_dt is not None:
        creado_fecha = (
            timezone.localtime(creado_dt).date() if timezone.is_aware(creado_dt) else creado_dt.date()
        )
        if creado_fecha > per['periodo_fin']:
            return {
                'estado': 'al_dia',
                'pendiente': False,
                'no_aplica_aun': True,
                'dias_restantes': 0,
                'dias_atraso': 0,
                'escalado_gg': False,
                'areas_faltantes': [],
                'periodo': per,
                'label': 'Al día',
                'tono': 'success',
            }

    areas = indicador.nombres_areas_medicion() if hasattr(indicador, 'nombres_areas_medicion') else []
    if areas:
        cubiertas = {
            (m.area_medicion or '').strip().lower()
            for m in mediciones_ind
            if _medicion_cubre_periodo(m, per)
        }
        areas_faltantes = [a for a in areas if a.strip().lower() not in cubiertas]
        cargado = not areas_faltantes
    else:
        areas_faltantes = []
        cargado = any(_medicion_cubre_periodo(m, per) for m in mediciones_ind)

    if cargado:
        return {
            'estado': 'al_dia',
            'pendiente': False,
            'no_aplica_aun': False,
            'dias_restantes': 0,
            'dias_atraso': 0,
            'escalado_gg': False,
            'areas_faltantes': [],
            'periodo': per,
            'label': 'Al día',
            'tono': 'success',
        }

    fl = per['fecha_limite']
    etq_corta = per['etiqueta_corta']
    if ref < per['fecha_aviso_previo']:
        dias_rest = (fl - ref).days
        return {
            'estado': 'en_ventana',
            'pendiente': True,
            'no_aplica_aun': False,
            'dias_restantes': dias_rest,
            'dias_atraso': 0,
            'escalado_gg': False,
            'areas_faltantes': areas_faltantes,
            'periodo': per,
            'label': f"Cargar {etq_corta} (hasta {fl.strftime('%d/%m')})",
            'tono': 'info',
        }
    if ref < fl:
        dias_rest = (fl - ref).days
        lbl = (
            f'Mañana vence · {etq_corta}'
            if dias_rest == 1
            else f'Faltan {dias_rest} d · {etq_corta}'
        )
        return {
            'estado': 'por_vencer',
            'pendiente': True,
            'no_aplica_aun': False,
            'dias_restantes': dias_rest,
            'dias_atraso': 0,
            'escalado_gg': False,
            'areas_faltantes': areas_faltantes,
            'periodo': per,
            'label': lbl,
            'tono': 'warning',
        }
    if ref == fl:
        return {
            'estado': 'vence_hoy',
            'pendiente': True,
            'no_aplica_aun': False,
            'dias_restantes': 0,
            'dias_atraso': 0,
            'escalado_gg': False,
            'areas_faltantes': areas_faltantes,
            'periodo': per,
            'label': f'Vence hoy · {etq_corta}',
            'tono': 'warning',
        }
    dias_atraso = (ref - fl).days
    return {
        'estado': 'atrasado',
        'pendiente': True,
        'no_aplica_aun': False,
        'dias_restantes': 0,
        'dias_atraso': dias_atraso,
        'escalado_gg': dias_atraso >= 3,
        'areas_faltantes': areas_faltantes,
        'periodo': per,
        'label': f'Atrasado {dias_atraso} d · {etq_corta}',
        'tono': 'danger',
    }


def _destinatarios_jefe_departamento(depto, hoy: date) -> list:
    """Jefe natural activo del departamento + delegados temporales vigentes activos."""
    from ..models import DelegacionJefatura

    if depto is None or not getattr(depto, 'jefe_id', None):
        return []
    usuarios: dict[int, Any] = {}
    jefe = getattr(depto, 'jefe', None)
    if jefe is not None and jefe.is_active:
        usuarios[jefe.id] = jefe
    for delg in (
        DelegacionJefatura.objects
        .filter(
            jefe_id=depto.jefe_id,
            activa=True,
            fecha_inicio__lte=hoy,
            fecha_fin__gte=hoy,
        )
        .select_related('delegado')
    ):
        if delg.delegado is not None and delg.delegado.is_active:
            usuarios[delg.delegado.id] = delg.delegado
    return list(usuarios.values())


def _destinatarios_gg(hoy: date) -> list:
    """Jefe natural activo de Gerencia General + sus delegados temporales vigentes."""
    from ..models import DelegacionJefatura
    from .cambios_estado import jefe_gerencia_general

    jefe_gg = jefe_gerencia_general()
    if jefe_gg is None:
        return []
    usuarios: dict[int, Any] = {}
    if jefe_gg.is_active:
        usuarios[jefe_gg.id] = jefe_gg
    for delg in (
        DelegacionJefatura.objects
        .filter(
            jefe_id=jefe_gg.id,
            activa=True,
            fecha_inicio__lte=hoy,
            fecha_fin__gte=hoy,
        )
        .select_related('delegado')
    ):
        if delg.delegado is not None and delg.delegado.is_active:
            usuarios[delg.delegado.id] = delg.delegado
    return list(usuarios.values())


def _auto_marcar_notifs_carga_leidas(indicador, *, empresa: str = '') -> None:
    """Marca como leídas las alertas de carga al completar el período cerrado."""
    try:
        from autenticacion.models import Notificacion
        from ..models import Indicador, MedicionIndicador

        hoy = timezone.localdate()
        meds_ind = list(MedicionIndicador.objects.filter(indicador=indicador))
        if empresa:
            meds_eff = [m for m in meds_ind if (m.empresa or '').upper() in (empresa, '')]
        else:
            meds_eff = meds_ind
        est = evaluar_estado_carga_indicador(indicador, meds_eff, fecha_ref=hoy)
        if est['pendiente']:
            return

        Notificacion.objects.filter(
            leida=False,
            tipo__in=('indicador_recordatorio', 'indicador_vencimiento'),
            url_accion__contains=str(indicador.uuid),
        ).update(leida=True)

        if not indicador.departamento_id:
            return
        etq_per = est['periodo']['etiqueta_periodo']
        inds_depto = list(
            Indicador.objects
            .filter(activo=True, departamento_id=indicador.departamento_id)
            .filter(q_indicador_con_dpr_aprobado())
            .distinct()
        )
        if not inds_depto:
            return
        meds_depto: dict[int, list] = {}
        emp_filtro = (empresa or '').strip().upper()
        qs_meds_depto = MedicionIndicador.objects.filter(
            indicador_id__in=[i.id for i in inds_depto],
        )
        if emp_filtro:
            qs_meds_depto = qs_meds_depto.filter(Q(empresa=emp_filtro) | Q(empresa=''))
        for m in qs_meds_depto:
            meds_depto.setdefault(m.indicador_id, []).append(m)
        estados_mismo_per = []
        for i in inds_depto:
            est_i = evaluar_estado_carga_indicador(i, meds_depto.get(i.id, []), fecha_ref=hoy)
            if est_i['periodo']['etiqueta_periodo'] == etq_per:
                estados_mismo_per.append(est_i)
        todos_al_dia = bool(estados_mismo_per) and all(not e['pendiente'] for e in estados_mismo_per)
        if todos_al_dia:
            Notificacion.objects.filter(
                leida=False,
                tipo__in=('indicador_recordatorio', 'indicador_vencimiento'),
                departamento_id=indicador.departamento_id,
                titulo__contains=etq_per,
            ).update(leida=True)
    except Exception as exc:  # noqa: BLE001
        logger.warning('No se pudieron limpiar notificaciones de carga para %s: %s', indicador.uuid, exc)


def _enviar_correo_vencimiento_indicadores(destinatario, depto, etq_per: str, items: list[tuple[Any, dict]]) -> bool:
    """Envía 1 correo electrónico consolidado el día límite de carga."""
    email = (getattr(destinatario, 'email', '') or '').strip()
    if not email:
        return False
    from .canales import CanalCorreo

    depto_txt = f'{depto.codigo} — {depto.nombre}' if depto else 'Sin departamento'
    fl = items[0][1]['periodo']['fecha_limite']
    fl_txt = fl.strftime('%d/%m/%Y')
    asunto = f'[POLIDOC] Carga de indicadores — {depto.codigo if depto else "SGC"} ({etq_per})'

    lineas_txt = [
        f'Hola {destinatario.get_full_name() or destinatario.username},',
        '',
        f'Corresponde cargar los resultados del período {etq_per} (fecha límite: {fl_txt}) '
        f'para el departamento {depto_txt}:',
        '',
    ]
    items_html = []
    for ind, est in items:
        areas_txt = (
            f" — áreas pendientes: {', '.join(est['areas_faltantes'])}"
            if est.get('areas_faltantes') else ''
        )
        lineas_txt.append(f'- {ind.nombre} ({ind.get_frecuencia_display()}){areas_txt}')
        items_html.append(
            f'<li><strong>{escape(ind.nombre)}</strong> ({escape(ind.get_frecuencia_display())})'
            f'{escape(areas_txt)}</li>'
        )
    url_rel = (
        f"{reverse('documentos:indicador_detalle', args=[items[0][0].uuid])}?anio={items[0][1]['periodo']['anio']}"
        if len(items) == 1
        else f"{reverse('documentos:indicadores_lista')}?carga=pendiente"
    )
    lineas_txt += [
        '',
        f'Ingresa en POLIDOC ({url_rel}) para registrar las mediciones.',
        '',
        '— POLIDOC · Gestión de la Calidad',
    ]
    cuerpo = '\n'.join(lineas_txt)
    html = (
        f'<p>Hola <strong>{escape(destinatario.get_full_name() or destinatario.username)}</strong>,</p>'
        f'<p>Corresponde cargar los resultados del período <strong>{escape(etq_per)}</strong> '
        f'(fecha límite: <strong>{escape(fl_txt)}</strong>) para <strong>{escape(depto_txt)}</strong>:</p>'
        f'<ul>{"".join(items_html)}</ul>'
        f'<p>Ingresa en POLIDOC en la ruta <code>{escape(url_rel)}</code> para registrar las mediciones.</p>'
        '<p style="color:#64748B; font-size:12px;">— POLIDOC · Gestión de la Calidad</p>'
    )
    ok, _ = CanalCorreo().enviar(destinatario=email, asunto=asunto, cuerpo=cuerpo, html=html)
    return ok


def procesar_recordatorios_carga_indicadores(fecha_ref: date | None = None) -> dict[str, int]:
    """Emite notificaciones consolidadas de carga (3d antes, día límite + correo, +3d escalado GG)."""
    from autenticacion.models import Notificacion
    from ..models import Indicador, MedicionIndicador

    hoy = fecha_ref or timezone.localdate()
    resumen = {'recordatorios': 0, 'vencimientos': 0, 'correos': 0, 'escalados_gg': 0}

    indicadores = list(
        Indicador.objects
        .filter(activo=True)
        .filter(q_indicador_con_dpr_aprobado())
        .distinct()
        .select_related('departamento', 'departamento__empresa', 'departamento__jefe')
        .order_by('departamento__codigo', 'nombre', 'id')
    )
    if not indicadores:
        return resumen

    meds_por_ind: dict[int, list] = {}
    for med in (
        MedicionIndicador.objects
        .filter(indicador_id__in=[i.id for i in indicadores])
        .order_by('indicador_id', 'periodo_fin', 'id')
    ):
        meds_por_ind.setdefault(med.indicador_id, []).append(med)

    grupo_previo: dict[tuple[int | None, str], list[tuple[Any, dict]]] = {}
    grupo_vencimiento: dict[tuple[int | None, str], list[tuple[Any, dict]]] = {}
    grupo_escalado_gg: dict[str, dict[str, list[tuple[Any, dict]]]] = {}
    deptos_map: dict[int, Any] = {}

    for ind in indicadores:
        depto = getattr(ind, 'departamento', None)
        if depto is not None:
            deptos_map[depto.id] = depto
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
        est = evaluar_estado_carga_indicador(ind, meds_eff, fecha_ref=hoy)
        if not est['pendiente']:
            continue

        etq_per = est['periodo']['etiqueta_periodo']
        depto_id = depto.id if depto is not None else None
        if est['estado'] == 'por_vencer':
            grupo_previo.setdefault((depto_id, etq_per), []).append((ind, est))
        elif est['estado'] in ('vence_hoy', 'atrasado'):
            grupo_vencimiento.setdefault((depto_id, etq_per), []).append((ind, est))
        if est['escalado_gg']:
            depto_lbl = depto.codigo if depto is not None else 'Sin depto.'
            grupo_escalado_gg.setdefault(etq_per, {}).setdefault(depto_lbl, []).append((ind, est))

    def _emitir_consolidado_depto(grupos, tipo_notif: str, es_vencimiento: bool):
        for (depto_id, etq_per), items in grupos.items():
            depto = deptos_map.get(depto_id) if depto_id is not None else None
            destinatarios = _destinatarios_jefe_departamento(depto, hoy)
            if not destinatarios:
                continue
            per = items[0][1]['periodo']
            fl_txt = per['fecha_limite'].strftime('%d/%m/%Y')
            dias_rest = items[0][1]['dias_restantes']
            if len(items) == 1:
                ind0, est0 = items[0]
                pref = 'Carga de hoy' if es_vencimiento else 'Recordatorio'
                titulo = f'{pref} ({etq_per}): {ind0.nombre}'[:180]
                url_accion = f"{reverse('documentos:indicador_detalle', args=[ind0.uuid])}?anio={per['anio']}"
            else:
                depto_pref = f'{depto.codigo} · ' if depto is not None else ''
                if es_vencimiento:
                    titulo = f'Carga de indicadores ({depto_pref}{etq_per}): {len(items)} pendientes'[:180]
                else:
                    titulo = f'Recordatorio de indicadores ({depto_pref}{etq_per}): faltan {dias_rest} días'[:180]
                url_accion = f"{reverse('documentos:indicadores_lista')}?carga=pendiente"

            nombres_lista = ', '.join(
                f"{ind.nombre} (faltan: {', '.join(est['areas_faltantes'])})"
                if est.get('areas_faltantes') else ind.nombre
                for ind, est in items
            )
            if es_vencimiento:
                mensaje = (
                    f'Corresponde cargar los resultados de {etq_per} (fecha límite: {fl_txt}) '
                    f'para: {nombres_lista}.'
                )
            else:
                mensaje = (
                    f'Faltan {dias_rest} día(s) para el cierre de carga de {etq_per} '
                    f'(límite: {fl_txt}). Pendientes: {nombres_lista}.'
                )

            for user in destinatarios:
                ya_enviada = Notificacion.objects.filter(
                    usuario_id=user.id,
                    tipo=tipo_notif,
                    departamento_id=depto_id,
                    titulo__contains=etq_per,
                    fecha_creacion__date__gte=per['periodo_fin'],
                ).exists()
                if ya_enviada:
                    continue
                Notificacion.objects.create(
                    usuario=user,
                    titulo=titulo,
                    mensaje=mensaje,
                    tipo=tipo_notif,
                    url_accion=url_accion,
                    departamento=depto,
                )
                if es_vencimiento:
                    resumen['vencimientos'] += 1
                    if _enviar_correo_vencimiento_indicadores(user, depto, etq_per, items):
                        resumen['correos'] += 1
                else:
                    resumen['recordatorios'] += 1

    _emitir_consolidado_depto(grupo_previo, 'indicador_recordatorio', False)
    _emitir_consolidado_depto(grupo_vencimiento, 'indicador_vencimiento', True)

    if grupo_escalado_gg:
        destinatarios_gg = _destinatarios_gg(hoy)
        for etq_per, por_depto in grupo_escalado_gg.items():
            primer_item = next(iter(por_depto.values()))[0]
            per = primer_item[1]['periodo']
            partes = [
                f"{d_cod} ({len(lista)}): {', '.join(i.nombre for i, _ in lista)}"
                for d_cod, lista in sorted(por_depto.items())
            ]
            titulo_gg = f'Seguimiento GG: indicadores atrasados ({etq_per})'[:180]
            mensaje_gg = (
                f'Han transcurrido 3 o más días desde la fecha límite ({per["fecha_limite"].strftime("%d/%m/%Y")}) '
                f'sin cargar resultados de {etq_per}: ' + ' | '.join(partes) + '.'
            )
            url_gg = f"{reverse('documentos:indicadores_lista')}?carga=atrasado"
            for user_gg in destinatarios_gg:
                ya_env = Notificacion.objects.filter(
                    usuario_id=user_gg.id,
                    tipo='indicador_escalado_gg',
                    titulo__contains=etq_per,
                    fecha_creacion__date__gte=per['periodo_fin'],
                ).exists()
                if ya_env:
                    continue
                Notificacion.objects.create(
                    usuario=user_gg,
                    titulo=titulo_gg,
                    mensaje=mensaje_gg,
                    tipo='indicador_escalado_gg',
                    url_accion=url_gg,
                )
                resumen['escalados_gg'] += 1

    return resumen


def _color_sparkline_semaforo(semaforo: str) -> str:
    if semaforo == 'verde':
        return '#16A34A'
    if semaforo == 'amarillo':
        return '#D97706'
    if semaforo == 'rojo':
        return '#DC2626'
    return '#64748B'


def _semaforo_efectivo_medicion(medicion) -> str:
    if medicion.semaforo in ('verde', 'amarillo', 'rojo'):
        return medicion.semaforo
    if medicion.cumple_meta is True:
        return 'verde'
    if medicion.cumple_meta is False:
        return 'rojo'
    return ''


def _construir_sparkline_bars(meds_ind: list) -> list[dict[str, Any]]:
    """Genera rectángulos normalizados (últimas 6 mediciones) para SVG ``54x18``."""
    con_valor = [m for m in meds_ind if m.valor_calculado is not None][-6:]
    if not con_valor:
        return []
    valores = [float(m.valor_calculado) for m in con_valor]
    max_v = max(abs(v) for v in valores)
    if max_v <= 0:
        max_v = 1.0
    bars: list[dict[str, Any]] = []
    offset_inicio = 6 - len(con_valor)
    for idx, med in enumerate(con_valor):
        val = abs(float(med.valor_calculado))
        altura = int(round((val / max_v) * 15))
        altura = max(3, min(16, altura))
        bars.append({
            'x': (offset_inicio + idx) * 9 + 1,
            'y': 17 - altura,
            'h': altura,
            'color': _color_sparkline_semaforo(_semaforo_efectivo_medicion(med)),
        })
    return bars


def construir_seguimiento_indicadores_dashboard(usuario, perfil) -> dict[str, Any] | None:
    """Resumen agregado y Top 5 priorizado de indicadores para ``/inicio/``."""
    from ..models import MedicionIndicador, RegistroFormato
    from ..views_indicadores import _qs_indicadores_visibles, puede_acceder_indicadores
    from .configuracion_acceso import flags_modulos_para_usuario

    flags_mod = flags_modulos_para_usuario(usuario)
    if not flags_mod.get('mod_indicadores', True):
        return None
    if not puede_acceder_indicadores(usuario):
        return None

    ref = timezone.localdate()
    depto_perfil = getattr(perfil, 'departamento', None) if perfil else None
    emp_perfil = ''
    if depto_perfil is not None and getattr(depto_perfil, 'empresa_id', None) and getattr(depto_perfil, 'empresa', None):
        emp_perfil = (depto_perfil.empresa.codigo or '').strip().upper()
    codigo_matriz = codigo_formato_matriz(emp_perfil)
    url_lista = reverse('documentos:indicadores_lista')
    url_incompletas = f'{url_lista}?ficha=incompleta'
    url_matriz = reverse('documentos:indicadores_matriz_objetivos')

    indicadores = list(
        _qs_indicadores_visibles(usuario)
        .filter(activo=True)
        .filter(q_indicador_con_dpr_aprobado())
        .distinct()
        .select_related('departamento', 'departamento__empresa')
        .order_by('nombre')
    )
    total = len(indicadores)
    if not total:
        return {
            'total': 0,
            'verde': 0,
            'amarillo': 0,
            'rojo': 0,
            'sin_medicion': 0,
            'cumplen': 0,
            'alerta': 0,
            'pct_cumplimiento': 0,
            'pct_verde': 0,
            'pct_amarillo': 0,
            'pct_rojo': 0,
            'pct_sin_medicion': 0,
            'en_racha_critica': 0,
            'pendientes_medir': 0,
            'atrasados_carga': 0,
            'fichas_incompletas': 0,
            'prioritarios': [],
            'url': url_lista,
            'url_lista': url_lista,
            'url_pendientes_carga': f'{url_lista}?carga=pendiente',
            'url_incompletas': url_incompletas,
            'url_racha_o_lista': url_lista,
            'url_matriz': url_matriz,
            'codigo_matriz': codigo_matriz,
        }

    ids = [ind.id for ind in indicadores]
    uuids = [str(ind.uuid) for ind in indicadores]

    meds_por_ind: dict[int, list] = {}
    for med in (
        MedicionIndicador.objects
        .filter(indicador_id__in=ids)
        .order_by('indicador_id', 'periodo_fin', 'id')
    ):
        meds_por_ind.setdefault(med.indicador_id, []).append(med)

    nc_activas_claves: set[tuple[str, str]] = {
        (str(ctx_id), str((resp or {}).get('area_medicion') or '').strip().lower())
        for ctx_id, resp in (
            RegistroFormato.objects
            .filter(
                formato_codigo='SGC-FOR-010',
                contexto_tipo='indicador',
                contexto_id__in=uuids,
                estado__in=('borrador', 'en_revision'),
            )
            .values_list('contexto_id', 'respuestas')
        )
    }

    verde = amarillo = rojo = sin_medicion = 0
    en_racha_critica = pendientes_medir = atrasados_carga = fichas_incompletas = 0
    uuids_racha_critica: list[str] = []
    candidatos: list[tuple[tuple[int, int, str], dict[str, Any]]] = []
    es_global = bool(perfil and perfil.es_administrador)

    conteo_nombres: dict[str, int] = {}
    for ind in indicadores:
        clave_nombre = ind.nombre.strip().lower()
        conteo_nombres[clave_nombre] = conteo_nombres.get(clave_nombre, 0) + 1
    nombres_repetidos = {k for k, v in conteo_nombres.items() if v > 1}

    for ind in indicadores:
        meds_ind = meds_por_ind.get(ind.id, [])
        depto = getattr(ind, 'departamento', None)
        emp_cod = ''
        if depto is not None and getattr(depto, 'empresa_id', None) and getattr(depto, 'empresa', None):
            cod = (depto.empresa.codigo or '').strip().upper()
            if cod in EMPRESAS_VALIDAS:
                emp_cod = cod
        if emp_cod:
            meds_eff = [m for m in meds_ind if (m.empresa or '').upper() in (emp_cod, '')]
        else:
            meds_eff = meds_ind

        ultima = meds_eff[-1] if meds_eff else None
        sem_ultimo = _semaforo_efectivo_medicion(ultima) if ultima else ''
        if sem_ultimo == 'verde':
            verde += 1
        elif sem_ultimo == 'amarillo':
            amarillo += 1
        elif sem_ultimo == 'rojo':
            rojo += 1
        else:
            sin_medicion += 1

        # Racha consecutiva en rojo (sin NC activa -> crítica). Si hay áreas, evalúa NC por área.
        from urllib.parse import quote

        areas_ind = ind.nombres_areas_medicion()
        area_critica = ''
        if areas_ind:
            racha_rojos = 0
            racha_critica_max = 0
            meds_por_area: dict[str, list] = {}
            for m in meds_eff:
                meds_por_area.setdefault((m.area_medicion or '').strip().lower(), []).append(m)
            for area_nom in areas_ind:
                area_low = area_nom.strip().lower()
                lista_a = meds_por_area.get(area_low, [])
                r_a = 0
                for m in reversed(lista_a):
                    if _es_medicion_roja(m):
                        r_a += 1
                    else:
                        break
                if r_a > racha_rojos:
                    racha_rojos = r_a
                tiene_nc_area = (str(ind.uuid), area_low) in nc_activas_claves
                if r_a >= 3 and not tiene_nc_area and r_a > racha_critica_max:
                    racha_critica_max = r_a
                    area_critica = area_nom
            racha_critica = racha_critica_max >= 3
        else:
            racha_rojos = 0
            for m in reversed(meds_eff):
                if _es_medicion_roja(m):
                    racha_rojos += 1
                else:
                    break
            tiene_nc_activa = (str(ind.uuid), '') in nc_activas_claves
            racha_critica = racha_rojos >= 3 and not tiene_nc_activa
        if racha_critica:
            en_racha_critica += 1
            uuids_racha_critica.append(str(ind.uuid))

        # Estado de carga del último período cerrado (día 5 mes siguiente, ajuste a lunes)
        estado_carga = evaluar_estado_carga_indicador(ind, meds_eff, fecha_ref=ref)
        ya_medido_actual = not estado_carga['pendiente']
        if estado_carga['pendiente']:
            pendientes_medir += 1
            if estado_carga['estado'] == 'atrasado':
                atrasados_carga += 1

        # Completitud Ficha SGC-FOR-018
        ficha_info = evaluar_completitud_ficha_018(ind)
        if not ficha_info['completa']:
            fichas_incompletas += 1

        # Determinar prioridad de acción rápida
        url_det = reverse('documentos:indicador_detalle', args=[ind.uuid])
        anio_per = estado_carga['periodo']['anio']
        etq_corta = estado_carga['periodo']['etiqueta_corta']
        prioridad = None
        if racha_critica:
            prioridad = (0, -racha_rojos, ind.nombre.lower())
            accion_label = 'Abrir NC'
            accion_tono = 'danger'
            accion_url = f'{url_det}?area={quote(area_critica)}' if area_critica else url_det
        elif sem_ultimo == 'rojo':
            prioridad = (1, -racha_rojos, ind.nombre.lower())
            accion_label = 'Revisar rojo'
            accion_tono = 'danger'
            accion_url = url_det
        elif estado_carga['estado'] == 'atrasado':
            prioridad = (2, -estado_carga['dias_atraso'], ind.nombre.lower())
            accion_label = f'Atrasado {etq_corta}'
            accion_tono = 'danger'
            accion_url = f'{url_det}?anio={anio_per}'
        elif estado_carga['pendiente']:
            prioridad = (3, estado_carga['dias_restantes'], ind.nombre.lower())
            if estado_carga['estado'] == 'vence_hoy':
                accion_label = f'Cargar {etq_corta} hoy'
            elif estado_carga['estado'] == 'por_vencer':
                accion_label = f"Cargar {etq_corta} ({estado_carga['dias_restantes']}d)"
            else:
                accion_label = f'Cargar {etq_corta}'
            accion_tono = 'warning'
            accion_url = f'{url_det}?anio={anio_per}'
        elif sem_ultimo == 'amarillo':
            prioridad = (4, 0, ind.nombre.lower())
            accion_label = 'En alerta'
            accion_tono = 'warning'
            accion_url = url_det
        elif not ficha_info['completa']:
            prioridad = (5, -ficha_info['total_faltantes'], ind.nombre.lower())
            accion_label = 'Completar ficha'
            accion_tono = 'info'
            accion_url = f'{url_det}#sec-ficha-018'

        if prioridad is not None:
            ultimo_txt = 'Sin medición'
            if ultima and ultima.valor_calculado is not None:
                ultimo_txt = f'{Indicador_fmt_num(ultima.valor_calculado)}{(" " + ind.unidad) if ind.unidad else ""}'
            meta_txt = ind.meta_display()
            detalle_txt = f'{ultimo_txt} · Meta {meta_txt}' if meta_txt else ultimo_txt
            if ind.nombre.strip().lower() in nombres_repetidos:
                formula_raw = (ind.formula_legible() or '').strip()
                formula_corta = (
                    f'{formula_raw[:47]}…' if len(formula_raw) > 48 else formula_raw
                )
                if formula_corta:
                    detalle_txt = f'{formula_corta} · {detalle_txt}'
            candidatos.append((prioridad, {
                'uuid': str(ind.uuid),
                'nombre': ind.nombre,
                'departamento_codigo': depto.codigo if (depto is not None and (es_global or depto.id != getattr(depto_perfil, 'id', None))) else '',
                'semaforo': sem_ultimo or 'vacio',
                'semaforo_color': _color_sparkline_semaforo(sem_ultimo),
                'detalle_txt': detalle_txt,
                'accion_label': accion_label,
                'accion_tono': accion_tono,
                'accion_url': accion_url,
                'sparkline_bars': _construir_sparkline_bars(meds_eff),
            }))

    candidatos.sort(key=lambda item: item[0])
    prioritarios = [item[1] for item in candidatos[:5]]

    medidos = verde + amarillo + rojo
    pct_cumplimiento = round((verde / medidos) * 100) if medidos else 0
    pct_verde, pct_amarillo, pct_rojo, pct_sin_medicion = _porcentajes_enteros_exactos(
        (verde, amarillo, rojo, sin_medicion),
    )

    if len(uuids_racha_critica) == 1:
        url_racha_o_lista = reverse('documentos:indicador_detalle', args=[uuids_racha_critica[0]])
    else:
        url_racha_o_lista = url_lista

    return {
        'total': total,
        'verde': verde,
        'amarillo': amarillo,
        'rojo': rojo,
        'sin_medicion': sin_medicion,
        'cumplen': verde,
        'alerta': amarillo + rojo,
        'pct_cumplimiento': pct_cumplimiento,
        'pct_verde': pct_verde,
        'pct_amarillo': pct_amarillo,
        'pct_rojo': pct_rojo,
        'pct_sin_medicion': pct_sin_medicion,
        'en_racha_critica': en_racha_critica,
        'pendientes_medir': pendientes_medir,
        'atrasados_carga': atrasados_carga,
        'fichas_incompletas': fichas_incompletas,
        'prioritarios': prioritarios,
        'url': url_lista,
        'url_lista': url_lista,
        'url_pendientes_carga': f'{url_lista}?carga=pendiente',
        'url_incompletas': url_incompletas,
        'url_racha_o_lista': url_racha_o_lista,
        'url_matriz': url_matriz,
        'codigo_matriz': codigo_matriz,
    }
