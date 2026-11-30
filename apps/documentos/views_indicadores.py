"""Vistas HTML y APIs JSON del Catálogo Escalable de Indicadores de Gestión."""
import json
import logging
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from auditoria.middleware import get_client_ip, resolver_ip_cliente
from auditoria.services import registrar_log_iso

from .cache_utils import departamentos_activos
from .jefatura import departamentos_jefados
from .models import Departamento, Indicador, IndicadorDPR, MedicionIndicador
from .services.dpr import serializar_indicador

logger = logging.getLogger(__name__)


def _es_admin(usuario):
    perfil = getattr(usuario, 'perfil', None)
    return bool(perfil and perfil.es_administrador)


def departamentos_permitidos_indicadores(usuario):
    """``None`` para administradores (acceso total); set de IDs para jefes efectivos."""
    if not usuario or not getattr(usuario, 'is_authenticated', False):
        return set()
    if _es_admin(usuario):
        return None
    return departamentos_jefados(usuario)


def puede_acceder_indicadores(usuario):
    """Exclusivo para administradores y jefes efectivos de su departamento."""
    permitidos = departamentos_permitidos_indicadores(usuario)
    return permitidos is None or bool(permitidos)


def puede_gestionar_indicadores(usuario):
    """Solo jefes efectivos (de su departamento) y administradores pueden gestionar indicadores."""
    return puede_acceder_indicadores(usuario)


def _qs_indicadores_visibles(usuario):
    permitidos = departamentos_permitidos_indicadores(usuario)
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
    permitidos = departamentos_permitidos_indicadores(usuario)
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
    permitidos = departamentos_permitidos_indicadores(usuario)
    if permitidos is None:
        return True
    if not permitidos:
        return False
    return indicador.departamento_id in permitidos


def _departamentos_selector_usuario(usuario):
    permitidos = departamentos_permitidos_indicadores(usuario)
    if permitidos is None:
        return list(departamentos_activos())
    if not permitidos:
        return []
    return list(
        Departamento.objects.filter(id__in=permitidos, activo=True).order_by('nombre')
    )


def _resolver_departamento_permitido(usuario, raw_depto_id, *, instancia=None):
    """Resuelve el departamento asignable respetando aislamiento por jefatura."""
    permitidos = departamentos_permitidos_indicadores(usuario)
    if permitidos is None:
        if raw_depto_id in (None, ''):
            return None, None
        try:
            depto = Departamento.objects.filter(pk=int(raw_depto_id), activo=True).first()
        except (TypeError, ValueError):
            depto = None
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

    meta_val_raw = data.get('meta_valor')
    meta_val = None
    if meta_val_raw not in (None, ''):
        try:
            meta_val = Decimal(str(meta_val_raw).strip())
            if not meta_val.is_finite():
                errores.append('El valor meta debe ser un número finito.')
                meta_val = None
        except (InvalidOperation, ValueError, TypeError):
            errores.append('El valor meta debe ser numérico.')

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

    if not nombre:
        errores.append('El nombre del indicador es obligatorio.')
    if not objetivo:
        errores.append('El objetivo del indicador es obligatorio.')
    if tipo_calc in ('porcentaje', 'ratio') and not (num and den) and not formula_txt:
        errores.append(
            'Indica el Numerador y Denominador (o la fórmula libre) para este indicador.'
        )
    if tipo_calc == 'formula_libre' and not formula_txt:
        errores.append('Debes escribir la fórmula del indicador.')

    if nombre:
        qs_dup = Indicador.objects.filter(nombre__iexact=nombre)
        if instancia is not None:
            qs_dup = qs_dup.exclude(pk=instancia.pk)
        if qs_dup.exists():
            errores.append(
                f'Ya existe otro indicador con el nombre "{nombre}". Reutilízalo desde el catálogo.'
            )

    limpios = {
        'nombre': nombre,
        'objetivo': objetivo,
        'tipo_calculo': tipo_calc,
        'etiqueta_numerador': num,
        'etiqueta_denominador': den,
        'formula_texto': formula_txt,
        'unidad': unidad,
        'meta_operador': meta_op,
        'meta_valor': meta_val if meta_op != 'none' else None,
        'frecuencia': frecuencia,
        'responsable_cargo': responsable_cargo,
        'departamento': departamento,
    }
    return limpios, errores


@login_required(login_url='/login/')
def indicadores_lista(request):
    """Catálogo de Indicadores de Gestión restringido a jefes de su propio departamento y admins."""
    if not puede_acceder_indicadores(request.user):
        messages.error(
            request,
            'Solo los jefes de departamento pueden acceder a los Indicadores de Gestión.',
        )
        return redirect('documentos:mis_documentos')

    es_admin = _es_admin(request.user)
    deptos_visibles = _departamentos_selector_usuario(request.user)
    q = (request.GET.get('q') or '').strip()
    frecuencia_f = (request.GET.get('frecuencia') or '').strip()
    tipo_f = (request.GET.get('tipo_calculo') or '').strip()
    estado_f = (request.GET.get('estado') or 'activos').strip()
    depto_f = (request.GET.get('departamento') or '').strip() if es_admin else ''

    base_qs = _qs_indicadores_visibles(request.user)
    qs = base_qs.select_related('departamento', 'creado_por').prefetch_related(
        'usos_dpr__documento',
    ).annotate(
        usos_count=Count('usos_dpr', distinct=True),
    )
    if estado_f == 'activos':
        qs = qs.filter(activo=True)
    elif estado_f == 'inactivos':
        qs = qs.filter(activo=False)

    if q:
        qs = qs.filter(
            Q(nombre__icontains=q)
            | Q(objetivo__icontains=q)
            | Q(responsable_cargo__icontains=q)
            | Q(usos_dpr__documento__codigo__icontains=q)
        ).distinct()
    if frecuencia_f:
        qs = qs.filter(frecuencia=frecuencia_f)
    if tipo_f:
        qs = qs.filter(tipo_calculo=tipo_f)
    if es_admin and depto_f.isdigit():
        depto_id_int = int(depto_f)
        qs = qs.filter(
            Q(departamento_id=depto_id_int)
            | Q(usos_dpr__documento__departamento_id=depto_id_int)
        ).distinct()

    qs = qs.order_by('-usos_count', 'nombre')
    paginator = Paginator(qs, 20)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(request, 'documentos/indicadores/lista.html', {
        'page_obj': page_obj,
        'indicadores': page_obj.object_list,
        'q': q,
        'frecuencia_filter': frecuencia_f,
        'tipo_filter': tipo_f,
        'estado_filter': estado_f,
        'depto_filter': depto_f,
        'es_admin': es_admin,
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
                    f'Ya existe un indicador con el nombre "{limpios["nombre"]}".',
                )
            else:
                _auditar_indicador(request, ind, 'indicador_creado')
                messages.success(request, f'Indicador "{ind.nombre}" creado correctamente.')
                return redirect('documentos:indicador_detalle', indicador_uuid=ind.uuid)

    return render(request, 'documentos/indicadores/formulario.html', {
        'modo': 'crear',
        'valores': valores,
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
                    f'Ya existe otro indicador con el nombre "{limpios["nombre"]}".',
                )
            else:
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
            'frecuencia': ind.frecuencia,
            'responsable_cargo': ind.responsable_cargo,
            'departamento': str(ind.departamento_id or ''),
            'activo': ind.activo,
        }

    return render(request, 'documentos/indicadores/formulario.html', {
        'modo': 'editar',
        'indicador': ind,
        'valores': valores,
        'es_admin': es_admin,
        'departamentos': deptos_sel,
        'tipos_calculo': Indicador.TIPO_CALCULO_CHOICES,
        'frecuencias': Indicador.FRECUENCIA_CHOICES,
        'operadores_meta': Indicador.META_OPERADOR_CHOICES,
    })


@login_required(login_url='/login/')
def indicador_detalle(request, indicador_uuid):
    """Ficha del indicador: restringida a jefes del departamento y admins."""
    if not puede_acceder_indicadores(request.user):
        messages.error(
            request,
            'Solo los jefes de departamento pueden consultar Indicadores de Gestión.',
        )
        return redirect('documentos:mis_documentos')

    ind = get_object_or_404(
        Indicador.objects.select_related('departamento', 'creado_por'),
        uuid=indicador_uuid,
    )
    if not puede_ver_indicador(request.user, ind):
        messages.error(request, 'Solo puedes consultar indicadores de tu departamento.')
        return redirect('documentos:indicadores_lista')

    permitidos = departamentos_permitidos_indicadores(request.user)
    usos_qs = IndicadorDPR.objects.filter(indicador=ind).select_related(
        'documento', 'documento__departamento',
    )
    mediciones_qs = MedicionIndicador.objects.filter(indicador=ind).select_related(
        'documento_dpr', 'registrado_por',
    )
    if permitidos is not None:
        usos_qs = usos_qs.filter(documento__departamento_id__in=permitidos)
        mediciones_qs = mediciones_qs.filter(
            Q(documento_dpr__departamento_id__in=permitidos)
            | Q(documento_dpr__isnull=True)
        )

    return render(request, 'documentos/indicadores/detalle.html', {
        'indicador': ind,
        'usos': usos_qs.order_by('documento__codigo'),
        'mediciones': mediciones_qs[:25],
        'puede_gestionar': puede_editar_indicador(request.user, ind),
    })


@login_required(login_url='/login/')
@require_GET
def api_indicadores_buscar(request):
    """Autocompletado JSON para jefes efectivos (filtrado a su departamento) y admins."""
    if not puede_acceder_indicadores(request.user):
        return JsonResponse(
            {'error': 'Solo los jefes de departamento pueden consultar indicadores.'},
            status=403,
        )

    q = (request.GET.get('q') or '').strip()
    qs = _qs_indicadores_visibles(request.user).filter(activo=True).prefetch_related(
        'usos_dpr__documento',
    ).annotate(
        usos_count=Count('usos_dpr', distinct=True),
    )
    if q:
        qs = qs.filter(
            Q(nombre__icontains=q)
            | Q(objetivo__icontains=q)
            | Q(responsable_cargo__icontains=q)
            | Q(usos_dpr__documento__codigo__icontains=q)
        ).distinct().order_by('-usos_count', 'nombre')
    else:
        qs = qs.order_by('-usos_count', '-fecha_creacion', 'nombre')

    items = [serializar_indicador(ind) for ind in qs[:25]]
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

    ctype = (request.content_type or '').lower()
    if 'application/json' in ctype:
        try:
            payload = json.loads((request.body or b'{}').decode('utf-8'))
            if not isinstance(payload, dict):
                raise ValueError('JSON inválido')
        except (ValueError, UnicodeDecodeError):
            return JsonResponse({'error': 'Cuerpo JSON inválido.'}, status=400)
    else:
        payload = request.POST

    limpios, errores = _validar_y_extraer_indicador(payload, usuario=request.user)
    if errores:
        return JsonResponse({'error': errores[0], 'errores': errores}, status=400)

    try:
        ind = Indicador.objects.create(**limpios, activo=True, creado_por=request.user)
    except IntegrityError:
        return JsonResponse(
            {'error': 'Ya existe un indicador con ese nombre. Búscalo para reutilizarlo.'},
            status=409,
        )

    _auditar_indicador(request, ind, 'indicador_creado_inline')
    return JsonResponse({'ok': True, 'indicador': serializar_indicador(ind)}, status=201)
