"""Vistas HTML y APIs JSON del Contexto Anual (Porter + PESTEL -> FODA -> Riesgos -> PTR/PAO)."""
import json
import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from auditoria.middleware import get_client_ip, resolver_ip_cliente
from auditoria.services import detalles_acceso_usuario, registrar_log_iso

from .cache_utils import departamentos_activos
from .jefatura import departamentos_jefados
from .models import AnalisisContextoAnual, Departamento
from .services import acceso_apartado as svc_acc
from .services import contexto_estrategico as svc
from .services import contexto_export as export_svc
from .services.cambios_estado import es_jefe_gg

logger = logging.getLogger(__name__)


def _es_admin(usuario):
    perfil = getattr(usuario, 'perfil', None)
    return bool(perfil and perfil.es_administrador)


def _es_jefe_gg(usuario):
    """Solo el jefe natural de Gerencia General (no se propaga a delegados)."""
    return bool(usuario and getattr(usuario, 'is_authenticated', False) and es_jefe_gg(usuario))


def departamentos_visibles_contexto(usuario):
    """``None`` para admin, jefe de ``GG`` o concesión global; set de IDs para el resto."""
    if not usuario or not getattr(usuario, 'is_authenticated', False):
        return set()
    if _es_admin(usuario) or _es_jefe_gg(usuario):
        return None
    concedidos = svc_acc.departamentos_concedidos(
        usuario, svc_acc.APARTADO_CONTEXTO_ANUAL, solo_edicion=False,
    )
    if concedidos is None:
        return None
    return departamentos_jefados(usuario) | concedidos


def departamentos_editables_contexto(usuario):
    """``None`` para admin o concesión global de edición; set de IDs para el resto."""
    if not usuario or not getattr(usuario, 'is_authenticated', False):
        return set()
    if _es_admin(usuario):
        return None
    concedidos_edit = svc_acc.departamentos_concedidos(
        usuario, svc_acc.APARTADO_CONTEXTO_ANUAL, solo_edicion=True,
    )
    if concedidos_edit is None:
        return None
    return departamentos_jefados(usuario) | concedidos_edit


def departamentos_permitidos_contexto(usuario):
    """Alias de compatibilidad: departamentos visibles para ``usuario``."""
    return departamentos_visibles_contexto(usuario)


def puede_acceder_contexto(usuario):
    if not usuario or not getattr(usuario, 'is_authenticated', False):
        return False
    if _es_admin(usuario) or _es_jefe_gg(usuario) or departamentos_jefados(usuario):
        return True
    return svc_acc.tiene_acceso(usuario, svc_acc.APARTADO_CONTEXTO_ANUAL)


def _resolver_departamentos(usuario, scope_fn):
    permitidos = scope_fn(usuario)
    if permitidos is None:
        return list(departamentos_activos())
    if not permitidos:
        return []
    return list(
        Departamento.objects.filter(id__in=permitidos, activo=True).order_by('nombre')
    )


def _departamentos_usuario(usuario):
    return _resolver_departamentos(usuario, departamentos_visibles_contexto)


def _departamentos_editables_usuario(usuario):
    return _resolver_departamentos(usuario, departamentos_editables_contexto)


def puede_ver_analisis(usuario, analisis):
    if analisis is None:
        return False
    permitidos = departamentos_visibles_contexto(usuario)
    if permitidos is None:
        return True
    return analisis.departamento_id in permitidos


def puede_editar_analisis(usuario, analisis):
    """En ``aprobado`` nadie edita; ``jefe_gg`` solo edita ``GG`` (seguimiento en el resto)."""
    if analisis is None or analisis.estado == 'aprobado':
        return False
    if _es_admin(usuario):
        return True
    editables = departamentos_editables_contexto(usuario)
    if editables is not None and analisis.departamento_id not in editables:
        return False
    return analisis.estado == 'borrador'


def _auditar_contexto(request, analisis, accion, detalles=None):
    try:
        ip = get_client_ip() or resolver_ip_cliente(request)
        registrar_log_iso(
            usuario=request.user,
            accion_tipo=accion,
            accion_categoria='documento',
            recurso_tipo='contexto_anual',
            recurso_id=str(analisis.uuid),
            recurso_codigo=analisis.codigo_contexto or analisis.departamento.codigo,
            recurso_nombre=f'Contexto {analisis.anio} — {analisis.departamento.nombre}',
            detalles=detalles or {'anio': analisis.anio, 'departamento': analisis.departamento.codigo},
            resultado_exitoso=True,
            resultado_mensaje=accion,
            ip_address=ip,
            user_agent=request.META.get('HTTP_USER_AGENT', ''),
        )
    except Exception as exc:  # noqa: BLE001
        logger.error('Auditoría contexto %s (%s): %s', accion, analisis.uuid, exc)


def _resolver_anio(raw_anio):
    hoy = timezone.localdate().year
    if raw_anio in (None, ''):
        return hoy
    try:
        anio = int(raw_anio)
    except (TypeError, ValueError):
        return hoy
    return anio if 2000 <= anio <= 2100 else hoy


@login_required(login_url='/login/')
def contexto_lista(request):
    """Tablero anual de Contexto de la Organización (Porter, PESTEL, FODA, Riesgos, PTR/PAO)."""
    if not puede_acceder_contexto(request.user):
        messages.error(
            request,
            'Solo los jefes de departamento y administradores pueden acceder al Contexto Anual.',
        )
        return redirect('documentos:mis_documentos')

    es_admin = _es_admin(request.user)
    ve_todos_deptos = departamentos_visibles_contexto(request.user) is None
    anio_actual = timezone.localdate().year
    anio_sel = _resolver_anio(request.GET.get('anio'))

    deptos_visibles = _departamentos_usuario(request.user)
    deptos_editables = _departamentos_editables_usuario(request.user)
    editables_ids = {d.id for d in deptos_editables}

    anios_existentes = set(
        AnalisisContextoAnual.objects.filter(departamento__in=deptos_visibles)
        .values_list('anio', flat=True)
        .distinct()
    )
    anios_opciones = sorted(
        anios_existentes | {anio_actual - 1, anio_actual, anio_actual + 1, anio_sel},
        reverse=True,
    )

    filas, totales = svc.resumen_cumplimiento_anual(anio_sel, deptos_visibles)

    # Orden ascendente: en caso de múltiples años previos, prevalece el más reciente.
    previos_disponibles = {
        a.departamento_id: a.anio
        for a in AnalisisContextoAnual.objects.filter(
            departamento__in=deptos_editables, anio__lt=anio_sel,
        ).order_by('anio')
        if a.departamento_id
    }
    deptos_iniciados = []
    for fila in filas:
        fila['anio_anterior_disponible'] = previos_disponibles.get(fila['departamento'].id)
        fila['puede_iniciar'] = fila['departamento'].id in editables_ids
        fila['puede_editar'] = (
            puede_editar_analisis(request.user, fila['analisis'])
            if fila['analisis'] is not None else False
        )
        if fila['analisis'] is not None:
            deptos_iniciados.append(fila['departamento'].id)

    return render(request, 'documentos/contexto/lista.html', {
        'es_admin': es_admin,
        've_todos_deptos': ve_todos_deptos,
        'anio_sel': anio_sel,
        'anios_opciones': anios_opciones,
        'filas': filas,
        'totales': totales,
        'departamentos': deptos_editables,
        'previos_disponibles': previos_disponibles,
        'deptos_iniciados': deptos_iniciados,
    })


@login_required(login_url='/login/')
@require_POST
def contexto_iniciar(request):
    """Crea (o abre si ya existe) el análisis anual para un departamento editable."""
    if not puede_acceder_contexto(request.user):
        messages.error(request, 'No tienes permisos para iniciar un análisis de contexto.')
        return redirect('documentos:mis_documentos')

    raw_depto = request.POST.get('departamento_id')
    raw_anio = request.POST.get('anio')
    copiar_anterior = request.POST.get('copiar_anterior') in ('1', 'true', 'on', 'True')

    anio_fallback = _resolver_anio(raw_anio)
    lista_url = f"{reverse('documentos:contexto_lista')}?anio={anio_fallback}"

    try:
        anio = svc._validar_anio(raw_anio)
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect(lista_url)

    editables = departamentos_editables_contexto(request.user)
    depto = None
    if raw_depto and str(raw_depto).isdigit():
        depto = Departamento.objects.filter(pk=int(raw_depto), activo=True).first()
    elif editables is not None and len(editables) == 1:
        depto = Departamento.objects.filter(pk=next(iter(editables)), activo=True).first()

    if depto is None:
        messages.error(
            request,
            'Selecciona un departamento válido.'
            if editables is None else 'No tienes un departamento válido asignado.',
        )
        return redirect(lista_url)

    if editables is not None and depto.id not in editables:
        messages.error(request, 'No tienes permisos sobre el departamento seleccionado.')
        return redirect(lista_url)

    origen = None
    if copiar_anterior:
        origen = (
            AnalisisContextoAnual.objects.filter(departamento=depto, anio__lt=anio)
            .order_by('-anio')
            .first()
        )

    try:
        analisis, creado = svc.obtener_o_crear_analisis(
            depto, anio, usuario=request.user, copiar_de=origen,
        )
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect(lista_url)

    if creado:
        _auditar_contexto(
            request, analisis, 'contexto_anual_creado',
            {'anio': anio, 'departamento': depto.codigo, 'copiado': bool(origen)},
        )
        messages.success(
            request,
            f'Análisis de Contexto {anio} para {depto.codigo} creado correctamente.',
        )

    return redirect('documentos:contexto_workspace', analisis_uuid=analisis.uuid)


@login_required(login_url='/login/')
def contexto_workspace(request, analisis_uuid):
    """Espacio interactivo de 5 pestañas: Porter, PESTEL, FODA, Riesgos y PTR/PAO."""
    if not puede_acceder_contexto(request.user):
        messages.error(request, 'No tienes permisos para acceder al Contexto Anual.')
        return redirect('documentos:mis_documentos')

    analisis = get_object_or_404(
        AnalisisContextoAnual.objects.select_related('departamento', 'aprobado_por', 'actualizado_por'),
        uuid=analisis_uuid,
    )
    if not puede_ver_analisis(request.user, analisis):
        messages.error(request, 'No tienes acceso al análisis de otro departamento.')
        return redirect('documentos:contexto_lista')

    es_admin = _es_admin(request.user)
    puede_editar = puede_editar_analisis(request.user, analisis)

    return render(request, 'documentos/contexto/workspace.html', {
        'analisis': analisis,
        'es_admin': es_admin,
        'puede_editar': puede_editar,
        'datos_iniciales': svc.serializar_analisis(analisis),
        'resumen_anterior': svc.resumen_comparativo_anterior(analisis),
        'catalogos': svc.serializar_catalogos(),
        'urls_api': {
            'guardar_factores': reverse(
                'documentos:api_contexto_guardar_factores',
                kwargs={'analisis_uuid': analisis.uuid},
            ),
            'guardar_riesgos': reverse(
                'documentos:api_contexto_guardar_riesgos',
                kwargs={'analisis_uuid': analisis.uuid},
            ),
            'guardar_planes': reverse(
                'documentos:api_contexto_guardar_planes',
                kwargs={'analisis_uuid': analisis.uuid},
            ),
            'guardar_meta': reverse(
                'documentos:api_contexto_guardar_meta',
                kwargs={'analisis_uuid': analisis.uuid},
            ),
        },
    })


def _cargar_analisis_api(request, analisis_uuid):
    if not puede_acceder_contexto(request.user):
        return None, JsonResponse({'ok': False, 'error': 'Sin permisos.'}, status=403)
    analisis = get_object_or_404(
        AnalisisContextoAnual.objects.select_related('departamento'),
        uuid=analisis_uuid,
    )
    if not puede_ver_analisis(request.user, analisis):
        return None, JsonResponse({'ok': False, 'error': 'Departamento no autorizado.'}, status=403)
    if not puede_editar_analisis(request.user, analisis):
        return None, JsonResponse(
            {'ok': False, 'error': 'El análisis está en revisión o aprobado y bloqueado para edición.'},
            status=403,
        )
    return analisis, None


def _leer_json(request):
    try:
        data = json.loads(request.body.decode('utf-8') or '{}')
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


@login_required(login_url='/login/')
@require_POST
def api_contexto_guardar_factores(request, analisis_uuid):
    analisis, err = _cargar_analisis_api(request, analisis_uuid)
    if err:
        return err
    payload = _leer_json(request)
    if payload is None:
        return JsonResponse({'ok': False, 'error': 'Payload JSON inválido (se esperaba un objeto).'}, status=400)
    try:
        analisis = svc.guardar_factores(analisis, payload.get('factores'), usuario=request.user)
    except PermissionError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=403)
    except ValueError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)

    _auditar_contexto(request, analisis, 'contexto_factores_actualizados')
    return JsonResponse({'ok': True, 'analisis': svc.serializar_analisis(analisis)})


@login_required(login_url='/login/')
@require_POST
def api_contexto_guardar_riesgos(request, analisis_uuid):
    analisis, err = _cargar_analisis_api(request, analisis_uuid)
    if err:
        return err
    payload = _leer_json(request)
    if payload is None:
        return JsonResponse({'ok': False, 'error': 'Payload JSON inválido (se esperaba un objeto).'}, status=400)
    try:
        analisis = svc.guardar_riesgos(analisis, payload.get('riesgos'), usuario=request.user)
    except PermissionError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=403)
    except ValueError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)

    _auditar_contexto(request, analisis, 'contexto_riesgos_actualizados')
    return JsonResponse({'ok': True, 'analisis': svc.serializar_analisis(analisis)})


@login_required(login_url='/login/')
@require_POST
def api_contexto_guardar_planes(request, analisis_uuid):
    analisis, err = _cargar_analisis_api(request, analisis_uuid)
    if err:
        return err
    payload = _leer_json(request)
    if payload is None:
        return JsonResponse({'ok': False, 'error': 'Payload JSON inválido (se esperaba un objeto).'}, status=400)
    try:
        analisis = svc.guardar_planes(analisis, payload.get('planes'), usuario=request.user)
    except PermissionError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=403)
    except ValueError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)

    _auditar_contexto(request, analisis, 'contexto_planes_actualizados')
    return JsonResponse({'ok': True, 'analisis': svc.serializar_analisis(analisis)})


@login_required(login_url='/login/')
@require_POST
def api_contexto_guardar_meta(request, analisis_uuid):
    analisis, err = _cargar_analisis_api(request, analisis_uuid)
    if err:
        return err
    payload = _leer_json(request)
    if payload is None:
        return JsonResponse({'ok': False, 'error': 'Payload JSON inválido (se esperaba un objeto).'}, status=400)
    try:
        analisis = svc.guardar_metadatos(analisis, payload, usuario=request.user)
    except PermissionError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=403)
    except ValueError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)

    _auditar_contexto(request, analisis, 'contexto_metadatos_actualizados')
    return JsonResponse({'ok': True, 'analisis': svc.serializar_analisis(analisis)})


@login_required(login_url='/login/')
@require_POST
def contexto_cambiar_estado(request, analisis_uuid):
    if not puede_acceder_contexto(request.user):
        messages.error(request, 'No tienes permisos para cambiar el estado.')
        return redirect('documentos:mis_documentos')

    analisis = get_object_or_404(
        AnalisisContextoAnual.objects.select_related('departamento'),
        uuid=analisis_uuid,
    )
    if not puede_ver_analisis(request.user, analisis):
        messages.error(request, 'No tienes permisos sobre este departamento.')
        return redirect('documentos:contexto_lista')

    accion = request.POST.get('accion') or ''
    observaciones = request.POST.get('observaciones') or ''
    destino = reverse('documentos:contexto_workspace', kwargs={'analisis_uuid': analisis.uuid})

    editables = departamentos_editables_contexto(request.user)
    if (
        accion.strip().lower() == 'enviar'
        and editables is not None
        and analisis.departamento_id not in editables
    ):
        messages.error(
            request,
            'No tienes permisos para enviar a revisión el análisis de otro departamento.',
        )
        return redirect(destino)

    try:
        analisis = svc.cambiar_estado(analisis, accion, request.user, observaciones=observaciones)
    except PermissionError as exc:
        messages.error(request, str(exc))
        return redirect(destino)
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect(destino)

    _auditar_contexto(request, analisis, f'contexto_estado_{accion}', {'estado': analisis.estado})
    etiquetas = {
        'enviar': 'Análisis enviado a revisión del SGC / Administración.',
        'aprobar': 'Análisis anual aprobado correctamente.',
        'devolver': 'Análisis devuelto a borrador para ajustes.',
    }
    messages.success(request, etiquetas.get(accion, 'Estado actualizado.'))
    return redirect(destino)


@login_required(login_url='/login/')
def contexto_descargar(request, analisis_uuid, formato):
    if not puede_acceder_contexto(request.user):
        raise Http404
    if formato not in ('xlsx', 'pdf'):
        raise Http404
    analisis = get_object_or_404(
        AnalisisContextoAnual.objects.select_related('departamento'),
        uuid=analisis_uuid,
    )
    if not puede_ver_analisis(request.user, analisis):
        raise Http404

    campo = 'archivo_xlsx' if formato == 'xlsx' else 'archivo_pdf'
    destino = reverse('documentos:contexto_workspace', kwargs={'analisis_uuid': analisis.uuid})
    archivo = getattr(analisis, campo)
    if not export_svc._existe_en_disco(archivo):
        res = export_svc.generar_y_guardar(
            analisis, forzar=False, con_pdf=(formato == 'pdf'),
        )
        if not res.get('success'):
            messages.error(request, res.get('error') or 'No se pudo generar el archivo.')
            return redirect(destino)
        analisis.refresh_from_db()
        archivo = getattr(analisis, campo)

    if not export_svc._existe_en_disco(archivo):
        messages.error(
            request,
            'No se pudo convertir el análisis a PDF (LibreOffice).'
            if formato == 'pdf' else 'No se pudo generar el XLSX.',
        )
        return redirect(destino)

    try:
        fh = archivo.open('rb')
    except OSError:
        messages.error(request, 'No se pudo leer el archivo generado.')
        return redirect(destino)

    _auditar_contexto(request, analisis, 'contexto_descargado', {'formato': formato})
    response = FileResponse(
        fh,
        as_attachment=True,
        filename=export_svc.nombre_archivo(analisis, formato),
    )
    response['X-Content-Type-Options'] = 'nosniff'
    response['Cache-Control'] = 'no-store, max-age=0'
    return response


def _auditar_acceso_contexto(request, accion, detalles=None):
    try:
        ip = get_client_ip() or resolver_ip_cliente(request)
        registrar_log_iso(
            usuario=request.user,
            accion_tipo=accion,
            accion_categoria='configuracion',
            recurso_tipo='contexto_anual',
            recurso_id='contexto_anual',
            recurso_codigo='CONTEXTO',
            recurso_nombre='Contexto Anual (FODA y Riesgos)',
            detalles=detalles or {},
            resultado_exitoso=True,
            resultado_mensaje=accion,
            ip_address=ip,
            user_agent=request.META.get('HTTP_USER_AGENT', ''),
        )
    except Exception as exc:  # noqa: BLE001
        logger.error('Auditoría acceso contexto (%s): %s', accion, exc)


@login_required(login_url='/login/')
def contexto_accesos(request):
    """Gestión nominal de usuarios con acceso a Contexto Anual (solo Administrador)."""
    if not _es_admin(request.user):
        messages.error(request, 'Solo el administrador puede gestionar los accesos del Contexto Anual.')
        return redirect('documentos:contexto_lista')

    if request.method == 'POST':
        usuario_id = (request.POST.get('usuario_id') or '').strip()
        nivel = (request.POST.get('nivel') or svc_acc.NIVEL_VER).strip()
        raw_depto = (request.POST.get('departamento_id') or '').strip()

        if not usuario_id.isdigit() or nivel not in svc_acc.NIVELES:
            messages.error(request, 'Selecciona un usuario y un nivel de acceso válidos.')
            return redirect('documentos:contexto_accesos')

        usuario = (
            User.objects
            .filter(pk=int(usuario_id), is_active=True)
            .select_related('perfil')
            .first()
        )
        if usuario is None or _es_admin(usuario):
            messages.error(request, 'Selecciona un usuario no administrador activo.')
            return redirect('documentos:contexto_accesos')

        depto = None
        if raw_depto:
            if not raw_depto.isdigit():
                messages.error(request, 'El departamento seleccionado no es válido.')
                return redirect('documentos:contexto_accesos')
            depto = Departamento.objects.filter(pk=int(raw_depto), activo=True).first()
            if depto is None:
                messages.error(request, 'El departamento seleccionado no existe o está inactivo.')
                return redirect('documentos:contexto_accesos')

        svc_acc.otorgar(
            usuario,
            svc_acc.APARTADO_CONTEXTO_ANUAL,
            nivel=nivel,
            departamento=depto,
            otorgado_por=request.user,
        )
        alcance_lbl = depto.codigo if depto is not None else 'TODOS'
        _auditar_acceso_contexto(
            request,
            'contexto_acceso_otorgado',
            detalles_acceso_usuario(
                usuario, nivel=nivel, extra={'departamento': alcance_lbl},
            ),
        )
        messages.success(
            request,
            f'Acceso ({nivel} · {alcance_lbl}) guardado para '
            f'{usuario.get_full_name() or usuario.username}.',
        )
        return redirect('documentos:contexto_accesos')

    concesiones = list(svc_acc.concesiones(svc_acc.APARTADO_CONTEXTO_ANUAL, solo_activas=True))
    usuarios = list(
        User.objects
        .filter(is_active=True, is_superuser=False)
        .exclude(perfil__rol='administrador')
        .select_related('perfil', 'perfil__departamento')
        .order_by('first_name', 'last_name', 'username'),
    )
    departamentos = list(departamentos_activos())
    return render(request, 'documentos/contexto/accesos.html', {
        'concesiones': concesiones,
        'usuarios': usuarios,
        'departamentos': departamentos,
    })


@login_required(login_url='/login/')
@require_POST
def contexto_acceso_revocar(request, acceso_id):
    """Revoca una concesión nominal de acceso a Contexto Anual."""
    if not _es_admin(request.user):
        messages.error(request, 'Solo el administrador puede revocar accesos del Contexto Anual.')
        return redirect('documentos:contexto_lista')

    revocado = svc_acc.revocar_por_id(acceso_id, svc_acc.APARTADO_CONTEXTO_ANUAL)
    if revocado is not None:
        alcance_lbl = (
            revocado.departamento.codigo
            if revocado.departamento_id and revocado.departamento
            else 'TODOS'
        )
        _auditar_acceso_contexto(
            request,
            'contexto_acceso_revocado',
            detalles_acceso_usuario(
                revocado.usuario,
                nivel=revocado.nivel,
                extra={
                    'acceso_id': revocado.id,
                    'departamento': alcance_lbl,
                },
            ),
        )
        messages.success(
            request,
            f'Acceso revocado para {revocado.usuario.get_full_name() or revocado.usuario.username}.',
        )
    else:
        messages.info(request, 'La concesión indicada ya no se encontraba activa.')
    return redirect('documentos:contexto_accesos')
