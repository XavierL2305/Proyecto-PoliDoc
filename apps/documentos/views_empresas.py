"""Vistas de administración de Empresas y tablero interactivo Departamentos <-> Empresas."""
import json
import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from auditoria.middleware import get_client_ip, resolver_ip_cliente
from auditoria.services import registrar_log_iso

from .cache_utils import invalidar_departamentos
from .forms import EmpresaForm
from .models import Departamento, Empresa

logger = logging.getLogger(__name__)


def _es_admin(usuario):
    perfil = getattr(usuario, 'perfil', None)
    return bool(perfil and perfil.es_administrador)


def _auditar(request, *, accion, recurso_tipo, recurso_id, recurso_codigo='',
             recurso_nombre='', detalles=None):
    try:
        ip = get_client_ip() or resolver_ip_cliente(request)
        registrar_log_iso(
            usuario=request.user,
            accion_tipo=accion,
            accion_categoria='configuracion',
            recurso_tipo=recurso_tipo,
            recurso_id=str(recurso_id),
            recurso_codigo=recurso_codigo,
            recurso_nombre=recurso_nombre,
            detalles=detalles or {},
            resultado_exitoso=True,
            resultado_mensaje=accion,
            ip_address=ip,
            user_agent=request.META.get('HTTP_USER_AGENT', ''),
        )
    except Exception as exc:  # noqa: BLE001 - la auditoría nunca bloquea la operación
        logger.error('Auditoría empresas (%s): %s', accion, exc)


@login_required(login_url='/login/')
def empresas_lista(request):
    """Tablero interactivo (Drag & Drop + móvil) de Empresas y sus Departamentos."""
    if not _es_admin(request.user):
        messages.error(request, 'Solo los administradores pueden gestionar empresas.')
        return redirect('documentos:configuracion')

    empresas_activas = list(
        Empresa.objects.filter(activo=True).order_by('orden', 'nombre'),
    )
    empresas_inactivas = list(
        Empresa.objects.filter(activo=False).order_by('orden', 'nombre'),
    )
    activas_ids = {e.id for e in empresas_activas}

    deptos_activos = list(
        Departamento.objects.filter(activo=True)
        .select_related('empresa', 'jefe')
        .order_by('nombre'),
    )
    deptos_por_empresa = {e.id: [] for e in empresas_activas}
    departamentos_huerfanos = []

    for depto in deptos_activos:
        if depto.empresa_id and depto.empresa_id in activas_ids:
            deptos_por_empresa[depto.empresa_id].append(depto)
        else:
            departamentos_huerfanos.append(depto)

    columnas = [
        {
            'empresa': emp,
            'departamentos': deptos_por_empresa[emp.id],
        }
        for emp in empresas_activas
    ]

    empresas_catalogo = [
        {
            'id': emp.id,
            'codigo': emp.codigo,
            'nombre': emp.nombre,
            'color': emp.color or '#0284C7',
        }
        for emp in empresas_activas
    ]

    return render(request, 'documentos/configuracion/empresas_lista.html', {
        'columnas': columnas,
        'departamentos_huerfanos': departamentos_huerfanos,
        'empresas_inactivas': empresas_inactivas,
        'total_empresas': len(empresas_activas),
        'total_departamentos': len(deptos_activos),
        'empresas_catalogo': empresas_catalogo,
        'url_mover_api': reverse('documentos:api_empresa_mover_departamento'),
    })


@login_required(login_url='/login/')
def empresa_crear(request):
    """Alta de una nueva empresa o bloque organizacional."""
    if not _es_admin(request.user):
        messages.error(request, 'Solo los administradores pueden crear empresas.')
        return redirect('documentos:configuracion')

    if request.method == 'POST':
        form = EmpresaForm(request.POST)
        if form.is_valid():
            emp = form.save()
            _auditar(
                request,
                accion='empresa_creada',
                recurso_tipo='empresa',
                recurso_id=emp.id,
                recurso_codigo=emp.codigo,
                recurso_nombre=emp.nombre,
                detalles={'color': emp.color, 'orden': emp.orden},
            )
            messages.success(request, f'Empresa "{emp.codigo}" creada correctamente.')
            return redirect('documentos:empresas_lista')
    else:
        form = EmpresaForm()

    return render(request, 'documentos/configuracion/empresa_form.html', {
        'form': form,
        'accion': 'Crear',
    })


@login_required(login_url='/login/')
def empresa_editar(request, empresa_id):
    """Edición de una empresa existente."""
    if not _es_admin(request.user):
        messages.error(request, 'Solo los administradores pueden editar empresas.')
        return redirect('documentos:configuracion')

    emp = get_object_or_404(Empresa, pk=empresa_id)
    if request.method == 'POST':
        form = EmpresaForm(request.POST, instance=emp)
        if form.is_valid():
            emp = form.save()
            _auditar(
                request,
                accion='empresa_editada',
                recurso_tipo='empresa',
                recurso_id=emp.id,
                recurso_codigo=emp.codigo,
                recurso_nombre=emp.nombre,
                detalles={'color': emp.color, 'orden': emp.orden, 'activo': emp.activo},
            )
            messages.success(request, f'Empresa "{emp.codigo}" actualizada correctamente.')
            return redirect('documentos:empresas_lista')
    else:
        form = EmpresaForm(instance=emp)

    return render(request, 'documentos/configuracion/empresa_form.html', {
        'form': form,
        'accion': 'Editar',
        'empresa': emp,
    })


@login_required(login_url='/login/')
@require_POST
def empresa_cambiar_estado(request, empresa_id):
    """Desactiva o reactiva una empresa, impidiendo dejar departamentos activos huérfanos."""
    if not _es_admin(request.user):
        messages.error(request, 'Solo los administradores pueden cambiar el estado de empresas.')
        return redirect('documentos:configuracion')

    emp = get_object_or_404(Empresa, pk=empresa_id)
    if emp.activo:
        activos_count = emp.departamentos.filter(activo=True).count()
        if activos_count > 0:
            messages.error(
                request,
                f'No puedes desactivar "{emp.codigo}" porque tiene {activos_count} '
                'departamento(s) activo(s) asignado(s). Muévelos primero desde el tablero.',
            )
            return redirect('documentos:empresas_lista')
        emp.activo = False
        accion = 'empresa_desactivada'
        msg = f'Empresa "{emp.codigo}" desactivada correctamente.'
    else:
        emp.activo = True
        accion = 'empresa_reactivada'
        msg = f'Empresa "{emp.codigo}" reactivada correctamente.'

    emp.save(update_fields=['activo'])
    _auditar(
        request,
        accion=accion,
        recurso_tipo='empresa',
        recurso_id=emp.id,
        recurso_codigo=emp.codigo,
        recurso_nombre=emp.nombre,
    )
    messages.success(request, msg)
    return redirect('documentos:empresas_lista')


@login_required(login_url='/login/')
@require_POST
def api_empresa_mover_departamento(request):
    """Asigna o desasigna la empresa de un departamento vía JSON (Drag & Drop / móvil)."""
    if not _es_admin(request.user):
        return JsonResponse(
            {'ok': False, 'error': 'Solo los administradores pueden reubicar departamentos.'},
            status=403,
        )

    try:
        payload = json.loads((request.body or b'{}').decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({'ok': False, 'error': 'JSON inválido.'}, status=400)

    if not isinstance(payload, dict):
        return JsonResponse({'ok': False, 'error': 'Se esperaba un objeto JSON.'}, status=400)

    raw_depto_id = payload.get('departamento_id')
    if isinstance(raw_depto_id, bool):
        raw_depto_id = None
    try:
        depto_id = int(raw_depto_id)
    except (TypeError, ValueError):
        depto_id = 0
    if depto_id <= 0:
        return JsonResponse({'ok': False, 'error': 'Identificador de departamento inválido.'}, status=400)

    raw_emp_id = payload.get('empresa_id')
    if raw_emp_id in (None, ''):
        destino_id = None
    elif isinstance(raw_emp_id, bool):
        return JsonResponse({'ok': False, 'error': 'Identificador de empresa inválido.'}, status=400)
    else:
        try:
            destino_id = int(raw_emp_id)
        except (TypeError, ValueError):
            return JsonResponse({'ok': False, 'error': 'Identificador de empresa inválido.'}, status=400)
        if destino_id <= 0:
            return JsonResponse({'ok': False, 'error': 'Identificador de empresa inválido.'}, status=400)

    with transaction.atomic():
        depto = Departamento.objects.select_for_update().select_related('empresa').filter(pk=depto_id).first()
        if depto is None:
            return JsonResponse({'ok': False, 'error': 'Departamento no encontrado.'}, status=404)

        empresa_dest = None
        if destino_id is not None:
            empresa_dest = Empresa.objects.filter(pk=destino_id).first()
            if empresa_dest is None:
                return JsonResponse({'ok': False, 'error': 'Empresa no encontrada.'}, status=404)
            if not empresa_dest.activo:
                return JsonResponse(
                    {'ok': False, 'error': f'La empresa "{empresa_dest.codigo}" está inactiva.'},
                    status=400,
                )

        anterior = depto.empresa.codigo if depto.empresa_id and depto.empresa else ''
        nuevo = empresa_dest.codigo if empresa_dest is not None else ''
        destino_final_id = empresa_dest.id if empresa_dest is not None else None
        cambio = depto.empresa_id != destino_final_id
        if cambio:
            depto.empresa = empresa_dest
            depto.save(update_fields=['empresa'])

    if cambio:
        invalidar_departamentos()
        _auditar(
            request,
            accion='departamento_empresa_actualizada',
            recurso_tipo='departamento',
            recurso_id=depto.id,
            recurso_codigo=depto.codigo,
            recurso_nombre=depto.nombre,
            detalles={
                'empresa_anterior': anterior or None,
                'empresa_nueva': nuevo or None,
            },
        )

    return JsonResponse({
        'ok': True,
        'sin_cambios': not cambio,
        'departamento_id': depto.id,
        'departamento_codigo': depto.codigo,
        'empresa_id': destino_final_id,
        'empresa_codigo': nuevo,
        'empresa_nombre': empresa_dest.nombre if empresa_dest is not None else 'Sin empresa asignada',
    })
