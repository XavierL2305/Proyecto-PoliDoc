"""Vistas del Hub de Formularios y Registros (Fase 1) y descargas protegidas.

Organiza los formularios (``{DEPTO}-FOR-NNN``) en 3 niveles para los usuarios
(Áreas accesibles → Procedimientos → Historial del formato) y provee los
endpoints auxiliares del panel de administración (sugerencia correlativa y
concesión nominal de acceso ``AccesoFormato``) junto con descargas protegidas
de plantillas y archivos adjuntos con auditoría ISO.
"""
from datetime import datetime
import logging
import os
import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from auditoria.services import detalles_acceso_usuario

from .jefatura import es_jefe_efectivo
from .models import Departamento, Documento, Formato, RegistroFormato
from .permissions import q_documentos_visibles
from .services import acceso_formato as svc_acceso
from .services import registros as svc_reg
from .services.formatos_oficiales import CODIGOS_CONTEXTO_ANUAL

logger = logging.getLogger(__name__)


def _es_admin(usuario):
    perfil = getattr(usuario, 'perfil', None)
    return bool(perfil and perfil.es_administrador)


def _es_admin_o_jefe(usuario):
    perfil = getattr(usuario, 'perfil', None)
    return bool(perfil and (perfil.es_administrador or perfil.es_jefe))


def _ip_auditoria(request):
    try:
        from auditoria.middleware import get_client_ip, resolver_ip_cliente

        return get_client_ip() or resolver_ip_cliente(request)
    except Exception:  # noqa: BLE001 - la auditoría nunca rompe la petición
        return request.META.get('REMOTE_ADDR')


def _auditar(request, *, accion, categoria='documento', recurso_tipo,
             recurso_id, recurso_codigo='', recurso_nombre='', detalles=None):
    """Registra trazabilidad ISO 9001 sin interrumpir el flujo en curso."""
    try:
        from auditoria.services import registrar_log_iso

        registrar_log_iso(
            usuario=request.user,
            accion_tipo=accion,
            accion_categoria=categoria,
            recurso_tipo=recurso_tipo,
            recurso_id=str(recurso_id),
            recurso_codigo=recurso_codigo or '',
            recurso_nombre=recurso_nombre or '',
            detalles=detalles or {},
            resultado_exitoso=True,
            resultado_mensaje=accion,
            ip_address=_ip_auditoria(request),
            user_agent=request.META.get('HTTP_USER_AGENT', ''),
        )
    except Exception as exc:  # noqa: BLE001
        logger.error('Auditoría hub formatos (%s): %s', accion, exc)


def _nombre_archivo_seguro(nombre):
    """Sanitiza nombres de descarga evitando caracteres de ruta o cabecera."""
    base = os.path.basename(str(nombre or 'archivo')).strip()
    limpio = re.sub(r'[^A-Za-z0-9._-]+', '_', base).strip('._')
    return limpio or 'archivo'


def _servir_archivo_protegido(field_file, filename):
    """Entrega un FieldFile con cabeceras seguras o ``None`` si falta."""
    if not field_file or not getattr(field_file, 'name', ''):
        return None
    try:
        if not field_file.storage.exists(field_file.name):
            return None
        fh = field_file.open('rb')
    except (OSError, ValueError):
        return None

    respuesta = FileResponse(
        fh, as_attachment=True, filename=_nombre_archivo_seguro(filename),
    )
    respuesta['X-Content-Type-Options'] = 'nosniff'
    respuesta['Cache-Control'] = 'no-store'
    return respuesta


# =============================================================================
# ADMINISTRACIÓN DE FORMATOS: CORRELATIVO, ACCESOS Y PLANTILLAS PROTEGIDAS
# =============================================================================

@login_required(login_url='/login/')
def api_formato_siguiente_codigo(request):
    """Devuelve el siguiente correlativo ``{DEPTO}-FOR-NNN`` en JSON."""
    if not _es_admin(request.user):
        return JsonResponse({'error': 'Solo administradores.'}, status=403)

    departamento_id = (request.GET.get('departamento_id') or '').strip()
    departamento = None
    if departamento_id:
        if not departamento_id.isdigit():
            return JsonResponse(
                {'error': 'Identificador de departamento inválido.'},
                status=400,
            )
        departamento = get_object_or_404(Departamento, pk=int(departamento_id))

    codigo = svc_acceso.sugerir_siguiente_codigo_formato(departamento)
    prefijo = codigo.rsplit('-', 1)[0] if '-' in codigo else codigo
    return JsonResponse({'codigo': codigo, 'prefijo': prefijo})


@login_required(login_url='/login/')
def formato_accesos(request, formato_id):
    """Gestiona concesiones nominales (``AccesoFormato``) para un formato."""
    if not _es_admin(request.user):
        messages.error(
            request,
            'Solo los administradores pueden gestionar accesos de formatos.',
        )
        return redirect('documentos:formatos_lista')

    formato = get_object_or_404(
        Formato.objects.select_related('departamento'), id=formato_id,
    )

    if request.method == 'POST':
        usuario_id = (request.POST.get('usuario_id') or '').strip()
        nivel = (request.POST.get('nivel') or 'editar').strip()
        if not usuario_id.isdigit() or nivel not in ('ver', 'editar'):
            messages.error(request, 'Selecciona un usuario y nivel válidos.')
            return redirect(
                'documentos:formato_accesos', formato_id=formato.id,
            )
        usuario = get_object_or_404(User, pk=int(usuario_id), is_active=True)
        svc_acceso.otorgar(
            usuario, formato, nivel=nivel, otorgado_por=request.user,
        )
        _auditar(
            request,
            accion='acceso_formato_otorgado',
            categoria='configuracion',
            recurso_tipo='formato',
            recurso_id=formato.id,
            recurso_codigo=formato.codigo,
            recurso_nombre=formato.nombre,
            detalles=detalles_acceso_usuario(usuario, nivel=nivel),
        )
        messages.success(
            request,
            f'Acceso ({nivel}) actualizado para '
            f'{usuario.get_full_name() or usuario.username}.',
        )
        return redirect('documentos:formato_accesos', formato_id=formato.id)

    concesiones = list(
        svc_acceso.concesiones(formato, solo_activas=True).select_related(
            'usuario', 'usuario__perfil', 'usuario__perfil__departamento',
            'creado_por',
        )
    )
    ya_con_acceso = {c.usuario_id for c in concesiones}
    usuarios_disponibles = (
        User.objects.filter(is_active=True, is_superuser=False)
        .exclude(pk__in=ya_con_acceso)
        .select_related('perfil', 'perfil__departamento')
        .order_by('first_name', 'last_name', 'username')
    )
    return render(
        request,
        'documentos/configuracion/formato_accesos.html',
        {
            'formato': formato,
            'concesiones': concesiones,
            'usuarios_disponibles': usuarios_disponibles,
        },
    )


@login_required(login_url='/login/')
@require_POST
def formato_acceso_revocar(request, formato_id, usuario_id):
    """Revoca la concesión nominal de un usuario sobre un formato."""
    if not _es_admin(request.user):
        messages.error(
            request,
            'Solo los administradores pueden revocar accesos de formatos.',
        )
        return redirect('documentos:formatos_lista')

    formato = get_object_or_404(Formato, id=formato_id)
    usuario = get_object_or_404(User, pk=usuario_id)
    revocado = svc_acceso.revocar(usuario, formato)
    if revocado:
        _auditar(
            request,
            accion='acceso_formato_revocado',
            categoria='configuracion',
            recurso_tipo='formato',
            recurso_id=formato.id,
            recurso_codigo=formato.codigo,
            recurso_nombre=formato.nombre,
            detalles=detalles_acceso_usuario(usuario),
        )
        messages.success(
            request,
            f'Acceso revocado para {usuario.get_full_name() or usuario.username}.',
        )
    else:
        messages.info(request, 'El usuario no tenía un acceso activo.')
    return redirect('documentos:formato_accesos', formato_id=formato.id)


def _puede_descargar_plantilla(usuario, formato):
    if _es_admin(usuario):
        return True
    if formato.departamento_id and es_jefe_efectivo(usuario, formato.departamento):
        return True
    if svc_acceso.puede_usar_formato(usuario, formato, para_crear=False):
        return True
    return svc_reg.registros_visibles(usuario).filter(formato=formato).exists()


@login_required(login_url='/login/')
def formato_descargar_plantilla(request, formato_id, tipo='xlsx'):
    """Descarga controlada de la plantilla (``xlsx`` o ``pdf``) de un formato."""
    if tipo not in ('xlsx', 'pdf'):
        raise Http404
    formato = get_object_or_404(
        Formato.objects.select_related('departamento'), id=formato_id,
    )
    if not _puede_descargar_plantilla(request.user, formato):
        raise Http404

    campo = formato.plantilla_xlsx if tipo == 'xlsx' else formato.plantilla_pdf
    ext = '.xlsx' if tipo == 'xlsx' else '.pdf'
    nombre = f'{formato.codigo}_v{formato.version}_E{formato.edicion}{ext}'
    respuesta = _servir_archivo_protegido(campo, nombre)
    if respuesta is None:
        raise Http404

    _auditar(
        request,
        accion='descarga_plantilla_formato',
        recurso_tipo='formato',
        recurso_id=formato.id,
        recurso_codigo=formato.codigo,
        recurso_nombre=formato.nombre,
        detalles={'tipo': tipo},
    )
    return respuesta


@login_required(login_url='/login/')
def registro_descargar_archivo(request, registro_uuid):
    """Descarga autenticada del archivo adjunto de un ``RegistroFormato``."""
    registro = get_object_or_404(
        RegistroFormato.objects.select_related('formato', 'formato__departamento'),
        uuid=registro_uuid,
    )
    if not svc_reg.puede_ver_registro(request.user, registro):
        raise Http404
    if not registro.archivo or not registro.archivo.name:
        raise Http404

    ext = os.path.splitext(registro.archivo.name)[1].lower() or '.bin'
    nombre = f'{registro.formato_codigo}_{registro.uuid.hex[:8]}{ext}'
    respuesta = _servir_archivo_protegido(registro.archivo, nombre)
    if respuesta is None:
        raise Http404

    _auditar(
        request,
        accion='descarga_archivo_registro',
        recurso_tipo='registro_formato',
        recurso_id=registro.uuid,
        recurso_codigo=registro.formato_codigo,
        recurso_nombre=registro.titulo,
    )
    return respuesta


# =============================================================================
# HUB DE FORMULARIOS Y REGISTROS PARA USUARIOS (NIVELES 1, 2 Y 3)
# =============================================================================

def _apartado_para_formato(formato):
    """Clave de apartado (Nivel 1) donde vive un formato en el hub."""
    if formato.visibilidad == 'todos' or not formato.departamento_id:
        return 'generales'
    return f'depto:{formato.departamento_id}'


def _construir_apartados(usuario, formatos_accesibles, conteos):
    """Construye los tabs/áreas del Nivel 1 según permisos del usuario."""
    perfil = getattr(usuario, 'perfil', None)
    mi_depto = (
        perfil.departamento
        if perfil and getattr(perfil, 'departamento_id', None)
        else None
    )

    por_apartado = {'generales': []}
    deptos_vistos = {}
    for formato in formatos_accesibles:
        clave = _apartado_para_formato(formato)
        por_apartado.setdefault(clave, []).append(formato)
        if formato.departamento_id and clave.startswith('depto:'):
            deptos_vistos[formato.departamento_id] = formato.departamento

    apartados = [
        {
            'id': 'generales',
            'titulo': 'Generales (toda la institución)',
            'codigo': 'SGC',
            'icono': 'fa-globe',
            'formatos': por_apartado['generales'],
            'total_formatos': len(por_apartado['generales']),
            'total_registros': sum(
                conteos.get(f.id, 0) for f in por_apartado['generales']
            ),
            'es_propio': False,
        },
    ]

    if mi_depto:
        clave_mi = f'depto:{mi_depto.id}'
        fmts_mi = por_apartado.get(clave_mi, [])
        apartados.append({
            'id': clave_mi,
            'titulo': f'Mi departamento — {mi_depto.nombre}',
            'codigo': mi_depto.codigo,
            'icono': 'fa-building-user',
            'formatos': fmts_mi,
            'total_formatos': len(fmts_mi),
            'total_registros': sum(conteos.get(f.id, 0) for f in fmts_mi),
            'es_propio': True,
        })
        deptos_vistos.pop(mi_depto.id, None)

    for depto in sorted(deptos_vistos.values(), key=lambda d: d.nombre.lower()):
        clave_d = f'depto:{depto.id}'
        fmts_d = por_apartado.get(clave_d, [])
        apartados.append({
            'id': clave_d,
            'titulo': f'{depto.codigo} — {depto.nombre}',
            'codigo': depto.codigo,
            'icono': 'fa-building',
            'formatos': fmts_d,
            'total_formatos': len(fmts_d),
            'total_registros': sum(conteos.get(f.id, 0) for f in fmts_d),
            'es_propio': False,
        })

    return apartados, por_apartado


def _ids_procedimientos_visibles(usuario, formatos_lista):
    """IDs de procedimientos (``Documento``) vinculados que el usuario puede ver."""
    doc_ids = {
        f.documento_procedimiento_id
        for f in formatos_lista
        if f.documento_procedimiento_id
    }
    if not doc_ids:
        return set()
    return set(
        Documento.objects.filter(pk__in=doc_ids)
        .filter(q_documentos_visibles(usuario))
        .values_list('id', flat=True)
    )


def _filtrar_formatos_area(formatos_lista, conteos, *, q='', modo='',
                           frecuencia='', con_registros='', docs_visibles=None):
    """Filtra los formatos de un área (búsqueda, modo, frecuencia y registros).

    El nombre del procedimiento vinculado solo participa en la búsqueda cuando
    el usuario puede ver ese documento (evita filtrar información restringida).
    """
    docs_visibles = docs_visibles or set()
    texto = (q or '').strip().lower()
    resultado = []
    for fmt in formatos_lista:
        if modo and fmt.modo_registro != modo:
            continue
        if frecuencia and fmt.frecuencia != frecuencia:
            continue
        total = conteos.get(fmt.id, 0)
        if con_registros == 'si' and total <= 0:
            continue
        if con_registros == 'no' and total > 0:
            continue
        if texto:
            campos = [fmt.codigo, fmt.nombre, fmt.procedimiento or '']
            if fmt.documento_procedimiento_id:
                campos.append(fmt.documento_procedimiento.codigo)
                if fmt.documento_procedimiento_id in docs_visibles:
                    campos.append(fmt.documento_procedimiento.nombre)
            if not any(texto in (c or '').lower() for c in campos):
                continue
        resultado.append(fmt)
    return resultado


def _agrupar_por_procedimiento(usuario, formatos_lista, conteos, docs_visibles=None):
    """Agrupa los formatos de un área (Nivel 2) por procedimiento."""
    if docs_visibles is None:
        docs_visibles = _ids_procedimientos_visibles(usuario, formatos_lista)

    grupos = {}
    for fmt in formatos_lista:
        if fmt.documento_procedimiento_id:
            doc = fmt.documento_procedimiento
            clave = (0, doc.codigo, f'doc:{doc.id}')
            enlace_doc = doc if doc.id in docs_visibles else None
            titulo = (
                f'{doc.codigo} — {doc.nombre}'
                if enlace_doc is not None
                else doc.codigo
            )
        elif (fmt.procedimiento or '').strip():
            texto_proc = fmt.procedimiento.strip()
            clave = (1, texto_proc.lower(), f'txt:{texto_proc}')
            titulo = texto_proc
            enlace_doc = None
        else:
            clave = (2, 'ZZZ', 'sin:0')
            titulo = 'Sin procedimiento asociado'
            enlace_doc = None

        grupo = grupos.setdefault(
            clave,
            {
                'titulo': titulo,
                'documento_procedimiento': enlace_doc,
                'formatos': [],
            },
        )
        grupo['formatos'].append({
            'formato': fmt,
            'total_registros': conteos.get(fmt.id, 0),
        })

    return [grupos[k] for k in sorted(grupos.keys())]


def _apartado_inicial(apartados, mi_depto_id):
    generales = next((a for a in apartados if a['id'] == 'generales'), None)
    if generales and generales['total_formatos'] > 0:
        return 'generales'
    if mi_depto_id:
        clave_mi = f'depto:{mi_depto_id}'
        mi = next((a for a in apartados if a['id'] == clave_mi), None)
        if mi and mi['total_formatos'] > 0:
            return clave_mi
    return 'generales'


@login_required(login_url='/login/')
def registros_hub(request):
    """Hub unificado de Formularios y Registros (Niveles 1 y 2 + tabla global)."""
    formatos_acceso = svc_acceso.formatos_accesibles(
        request.user, solo_registrables=False, excluir_exclusivos=True,
    )
    visibles_qs = svc_reg.registros_visibles(request.user).select_related(
        'formato', 'formato__departamento', 'responsable', 'aprobador',
    )
    conteos = dict(
        visibles_qs.values_list('formato_id').annotate(n=Count('id'))
    )
    apartados, por_apartado = _construir_apartados(
        request.user, formatos_acceso, conteos,
    )

    apartado_param = (request.GET.get('apartado') or '').strip()
    formato_id = (request.GET.get('formato') or '').strip()
    estado = (request.GET.get('estado') or '').strip()
    buscar = (request.GET.get('q') or '').strip()
    modo = (request.GET.get('modo') or '').strip()
    if modo not in {v for v, _ in Formato.MODO_REGISTRO_CHOICES}:
        modo = ''
    frecuencia = (request.GET.get('frecuencia') or '').strip()
    if frecuencia not in {v for v, _ in Formato.FRECUENCIA_CHOICES}:
        frecuencia = ''
    con_registros = (request.GET.get('con_registros') or '').strip()
    if con_registros not in ('si', 'no'):
        con_registros = ''
    hay_filtros_tabla = bool(
        formato_id or estado or (buscar and not apartado_param) or 'page' in request.GET
    )

    if apartado_param == 'todos' or (not apartado_param and hay_filtros_tabla):
        apartado_activo = 'todos'
    elif apartado_param and any(a['id'] == apartado_param for a in apartados):
        apartado_activo = apartado_param
    else:
        mi_depto_id = getattr(
            getattr(request.user, 'perfil', None), 'departamento_id', None,
        )
        apartado_activo = _apartado_inicial(apartados, mi_depto_id)

    qs_tabla = visibles_qs
    page = None
    formatos_filtro = Formato.objects.none()
    if apartado_activo == 'todos':
        if formato_id.isdigit():
            qs_tabla = qs_tabla.filter(formato_id=int(formato_id))
        if estado:
            qs_tabla = qs_tabla.filter(estado=estado)
        if buscar:
            qs_tabla = qs_tabla.filter(
                Q(titulo__icontains=buscar) | Q(formato_codigo__icontains=buscar),
            )
        page = Paginator(qs_tabla.order_by('-creado'), 20).get_page(
            request.GET.get('page', 1),
        )
        ids_en_visibles = set(conteos.keys())
        ids_en_acceso = {f.id for f in formatos_acceso}
        formatos_filtro = (
            Formato.objects.filter(Q(pk__in=ids_en_acceso) | Q(pk__in=ids_en_visibles))
            .exclude(codigo__in=svc_acceso.CODIGOS_VISTA_EXCLUSIVA)
            .order_by('codigo')
        )

    grupos_procedimiento = []
    area_actual = None
    total_formatos_area = 0
    total_formatos_filtrados = 0
    hay_filtros_area = bool(buscar or modo or frecuencia or con_registros)
    auto_expandir_grupos = False
    if apartado_activo != 'todos':
        area_actual = next(
            (a for a in apartados if a['id'] == apartado_activo), None,
        )
        formatos_area = por_apartado.get(apartado_activo, [])
        total_formatos_area = len(formatos_area)
        docs_visibles = _ids_procedimientos_visibles(request.user, formatos_area)
        formatos_filtrados = _filtrar_formatos_area(
            formatos_area, conteos, q=buscar, modo=modo, frecuencia=frecuencia,
            con_registros=con_registros, docs_visibles=docs_visibles,
        )
        total_formatos_filtrados = len(formatos_filtrados)
        grupos_procedimiento = _agrupar_por_procedimiento(
            request.user, formatos_filtrados, conteos, docs_visibles=docs_visibles,
        )
        auto_expandir_grupos = bool(hay_filtros_area or len(grupos_procedimiento) <= 2)

    # En la entrada inicial sin parámetros se incluyen también los registros
    # recientes visibles para acceso inmediato y compatibilidad de listados.
    mostrar_recientes = (not apartado_param and apartado_activo != 'todos')
    registros_recientes = list(visibles_qs.order_by('-creado')[:15]) if mostrar_recientes else []

    return render(request, 'documentos/registros_lista.html', {
        'apartados': apartados,
        'apartado_activo': apartado_activo,
        'area_actual': area_actual,
        'grupos_procedimiento': grupos_procedimiento,
        'registros': page,
        'page_obj': page,
        'registros_recientes': registros_recientes,
        'mostrar_recientes': mostrar_recientes,
        'total_registros_visibles': sum(conteos.values()),
        'codigos_contexto_anual': CODIGOS_CONTEXTO_ANUAL,
        'formatos': formatos_filtro,
        'filtro_formato': formato_id,
        'filtro_estado': estado,
        'filtro_modo': modo,
        'filtro_frecuencia': frecuencia,
        'filtro_con_registros': con_registros,
        'q': buscar,
        'estados': RegistroFormato.ESTADO_CHOICES,
        'modos_registro': Formato.MODO_REGISTRO_CHOICES,
        'frecuencias': Formato.FRECUENCIA_CHOICES,
        'hay_filtros_area': hay_filtros_area,
        'hay_filtros_todos': bool(formato_id or estado or buscar),
        'total_formatos_area': total_formatos_area,
        'total_formatos_filtrados': total_formatos_filtrados,
        'auto_expandir_grupos': auto_expandir_grupos,
    })


def _parsear_fecha(valor):
    texto = (valor or '').strip()
    if not texto:
        return None, False
    try:
        return datetime.strptime(texto, '%Y-%m-%d').date(), False
    except ValueError:
        return None, True


@login_required(login_url='/login/')
def registro_formato_lista(request, codigo):
    """Nivel 3: historial paginado y filtros de un formulario específico."""
    formato = get_object_or_404(
        Formato.objects.select_related(
            'departamento', 'documento_procedimiento',
        ),
        codigo=codigo,
    )
    if formato.codigo in svc_acceso.CODIGOS_VISTA_EXCLUSIVA:
        raise Http404

    visibles_base = svc_reg.registros_visibles(request.user).filter(
        formato=formato,
    ).select_related('responsable', 'aprobador')

    puede_ver = svc_acceso.puede_usar_formato(
        request.user, formato, para_crear=False,
    )
    if not puede_ver and not visibles_base.exists():
        messages.error(
            request,
            'No tienes permisos para acceder a este formulario.',
        )
        return redirect('documentos:registros_lista')

    puede_crear = (
        formato.permite_registros
        and svc_acceso.puede_usar_formato(
            request.user, formato, para_crear=True,
        )
    )

    estado = (request.GET.get('estado') or '').strip()
    responsable_id = (request.GET.get('responsable') or '').strip()
    fecha_desde_raw = (request.GET.get('fecha_desde') or '').strip()
    fecha_hasta_raw = (request.GET.get('fecha_hasta') or '').strip()
    buscar = (request.GET.get('q') or '').strip()

    qs = visibles_base
    if estado:
        qs = qs.filter(estado=estado)
    if responsable_id.isdigit():
        qs = qs.filter(responsable_id=int(responsable_id))

    fecha_desde, err_desde = _parsear_fecha(fecha_desde_raw)
    fecha_hasta, err_hasta = _parsear_fecha(fecha_hasta_raw)
    if err_desde or err_hasta:
        messages.warning(
            request,
            'Una de las fechas del filtro tiene formato inválido y fue omitida.',
        )
    if fecha_desde:
        qs = qs.filter(fecha__gte=fecha_desde)
    if fecha_hasta:
        qs = qs.filter(fecha__lte=fecha_hasta)
    if buscar:
        qs = qs.filter(
            Q(titulo__icontains=buscar) | Q(descripcion__icontains=buscar),
        )

    page = Paginator(qs.order_by('-fecha', '-creado'), 20).get_page(
        request.GET.get('page', 1),
    )

    responsables_ids = visibles_base.values_list(
        'responsable_id', flat=True,
    ).distinct()
    responsables_filtro = User.objects.filter(
        pk__in=responsables_ids,
    ).order_by('first_name', 'last_name', 'username')

    proc_doc = formato.documento_procedimiento
    puede_ver_proc_doc = bool(
        proc_doc
        and Documento.objects.filter(pk=proc_doc.pk)
        .filter(q_documentos_visibles(request.user))
        .exists()
    )

    return render(request, 'documentos/registro_formato_lista.html', {
        'formato': formato,
        'registros': page,
        'page_obj': page,
        'puede_crear': puede_crear,
        'es_contexto_anual': formato.codigo in CODIGOS_CONTEXTO_ANUAL,
        'puede_ver_proc_doc': puede_ver_proc_doc,
        'apartado_retorno': _apartado_para_formato(formato),
        'responsables_filtro': responsables_filtro,
        'estados': RegistroFormato.ESTADO_CHOICES,
        'filtro_estado': estado,
        'filtro_responsable': responsable_id,
        'filtro_fecha_desde': fecha_desde_raw,
        'filtro_fecha_hasta': fecha_hasta_raw,
        'q': buscar,
    })
