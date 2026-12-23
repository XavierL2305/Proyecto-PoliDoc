"""Vistas del flujo 100% digital para Descripciones de Procesos (DPR / SGC-FOR-017)."""
import copy
import json
import uuid

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from auditoria.middleware import get_client_ip, resolver_ip_cliente
from auditoria.services import registrar_log_iso
from autenticacion.services.rrhh_sync import listar_cargos_catalogo

from .cache_utils import departamentos_activos
from .forms import DocumentoForm, validar_respuestas
from .jefatura import departamentos_jefados, es_jefe_efectivo
from .models import (
    Departamento,
    Documento,
    DocumentoAsociadoPlanilla,
    Formato,
    Indicador,
    IndicadorDPR,
    Periodo,
    PlanillaCambios,
    SolicitudCambio,
    TipoDocumento,
    VersionDocumento,
)
from .permissions import q_documentos_visibles
from .services import for_003 as svc_for_003
from .services.aprobacion_flujo import (
    crear_cadena_aprobacion_documento,
    crear_cadena_aprobacion_planilla,
)
from .services.dpr import (
    CLASIFICACIONES_OPORTUNIDAD_DPR,
    CLASIFICACIONES_RIESGO_DPR,
    TIPO_DPR,
    _normalizar_items_foda_dpr,
    dpr_pendiente_riesgos_oportunidades,
    esquema_dpr_inicial,
    generar_archivo_pdf_dpr_bytes,
    guardar_pdf_dpr,
    serializar_indicador,
    sincronizar_indicadores_dpr,
    sincronizar_riesgos_oportunidades_dpr,
    validar_datos_dpr,
)


def _es_jefe_usuario(user):
    if not user or not user.is_authenticated:
        return False
    perfil = getattr(user, 'perfil', None)
    if perfil and (perfil.es_administrador or perfil.ejerce_jefatura):
        return True
    return es_jefe_efectivo(user)


def _parsear_raw_dpr(request, *, default_si_vacio=True, fallback_datos=None):
    raw_str = (request.POST.get('datos_dpr_json') or '').strip()
    if not raw_str:
        if default_si_vacio:
            if isinstance(fallback_datos, dict) and fallback_datos:
                return copy.deepcopy(fallback_datos), None
            return esquema_dpr_inicial(), None
        return None, None
    try:
        obj = json.loads(raw_str)
    except (json.JSONDecodeError, TypeError, ValueError):
        return esquema_dpr_inicial(), 'Los datos JSON del proceso tienen un formato inválido.'
    if not isinstance(obj, dict):
        return esquema_dpr_inicial(), 'Los datos del proceso deben ser un objeto JSON.'
    return obj, None


def _selector_relacionados_desde_post(request, documento=None):
    """Reconstruye ``selector_relacionados`` desde el POST para preservar tags ante errores."""
    from .views import _selector_relacionados

    cfg = _selector_relacionados(documento)
    if request.method != 'POST':
        return cfg
    if 'documentos_relacionados' not in request.POST and 'referencias_pendientes_json' not in request.POST:
        return cfg

    items = []
    ids_rel = [int(x) for x in request.POST.getlist('documentos_relacionados') if str(x).isdigit()]
    if ids_rel:
        docs_map = {
            d.id: d for d in Documento.objects.filter(id__in=ids_rel)
        }
        vistos_ids = set()
        for doc_id in ids_rel:
            if doc_id in vistos_ids or doc_id not in docs_map:
                continue
            vistos_ids.add(doc_id)
            d = docs_map[doc_id]
            items.append({
                'id': d.id, 'uuid': str(d.uuid), 'codigo': d.codigo,
                'nombre': d.nombre, 'estado': d.estado, 'tipo': d.tipo_id,
            })

    raw_pend = request.POST.get('referencias_pendientes_json', '[]')
    try:
        pend_list = json.loads(raw_pend) if raw_pend else []
    except (json.JSONDecodeError, TypeError, ValueError):
        pend_list = []
    if isinstance(pend_list, list):
        vistos_cod = {str(it.get('codigo') or '').upper() for it in items}
        for cod in pend_list:
            c = str(cod or '').strip().upper()
            if c and c not in vistos_cod:
                vistos_cod.add(c)
                items.append({'codigo': c, 'pendiente': True})

    cfg['initial_items'] = items
    return cfg


def _indicadores_iniciales_desde_datos(documento, datos_dpr, usuario=None):
    """Serializa indicadores ya vinculados al DPR (o desde ``datos_dpr``)."""
    from .views_indicadores import (
        _qs_indicadores_visibles,
        departamentos_editables_indicadores,
    )

    editables = departamentos_editables_indicadores(usuario) if usuario is not None else None

    def _armar_item_ind(ind, freq_ov, resp_ov, meta_ov):
        puede_ed = (
            True
            if usuario is None
            else (editables is None or ind.departamento_id in editables)
        )
        info = serializar_indicador(ind, puede_editar=puede_ed)
        return {
            'indicador_id': ind.id,
            'uuid': info['uuid'],
            'nombre': info['nombre'],
            'objetivo': info['objetivo'],
            'tipo_calculo': info['tipo_calculo'],
            'etiqueta_numerador': info['etiqueta_numerador'],
            'etiqueta_denominador': info['etiqueta_denominador'],
            'formula_texto': info['formula_texto'],
            'formula_legible': info['formula_legible'],
            'unidad': info['unidad'],
            'meta_operador': info['meta_operador'],
            'meta_valor': info['meta_valor'],
            'meta_display': info['meta_display'],
            'frecuencia': info['frecuencia'],
            'frecuencia_display': info['frecuencia_display'],
            'responsable_cargo': info['responsable_cargo'],
            'usos_count': info['usos_count'],
            'dprs_codigos': info['dprs_codigos'],
            'puede_editar': info['puede_editar'],
            'frecuencia_override': freq_ov or '',
            'responsable_override': resp_ov or '',
            'meta_valor_override': meta_ov,
        }

    resultado = []
    if documento is not None and getattr(documento, 'pk', None) and not (datos_dpr or {}).get('_desde_post'):
        qs = (
            IndicadorDPR.objects
            .filter(documento=documento)
            .select_related('indicador')
            .prefetch_related('indicador__usos_dpr__documento')
            .order_by('orden', 'id')
        )
        for vinc in qs:
            resultado.append(_armar_item_ind(
                vinc.indicador,
                vinc.frecuencia_override,
                vinc.responsable_override,
                str(vinc.meta_valor_override) if vinc.meta_valor_override is not None else '',
            ))
        if resultado:
            return resultado

    vincs = (datos_dpr or {}).get('indicadores_vinc') or []
    ids = [v.get('indicador_id') for v in vincs if v.get('indicador_id')]
    if not ids:
        return []
    qs_inds = (
        _qs_indicadores_visibles(usuario)
        if usuario is not None
        else Indicador.objects.all()
    )
    ind_map = {
        ind.id: ind
        for ind in qs_inds.filter(id__in=ids, activo=True).prefetch_related('usos_dpr__documento')
    }
    for v in vincs:
        ind = ind_map.get(v.get('indicador_id'))
        if not ind:
            continue
        resultado.append(_armar_item_ind(
            ind,
            v.get('frecuencia_override') or '',
            v.get('responsable_override') or '',
            str(v.get('meta_valor_override') or ''),
        ))
    return resultado


def _contexto_base_dpr(request, *, modo, datos_dpr, documento=None, form=None,
                       codigo_preview='', empresa_sel='PTCA',
                       formato_dinamico=None, respuestas_formato=None,
                       selector_relacionados=None, justificacion=''):
    perfil = request.user.perfil
    datos_efectivos = datos_dpr or esquema_dpr_inicial()
    flujo_json = json.dumps(
        datos_efectivos.get('flujograma') or esquema_dpr_inicial()['flujograma'],
        ensure_ascii=False,
    )
    deptos_cat = [
        {'id': d.id, 'codigo': d.codigo, 'nombre': d.nombre}
        for d in departamentos_activos()
    ]
    empresas_cat = [
        {'codigo': cod, 'nombre': nom}
        for cod, nom in Documento.EMPRESA_CHOICES
    ]
    periodos_activos = Periodo.objects.filter(activo=True).order_by('meses', 'nombre')
    tipo_obj = TipoDocumento.objects.filter(key=TIPO_DPR, activo=True).first()
    if form and form.is_bound:
        periodo_vig_sel = str(form.data.get('periodo_vigencia') or '')
        periodo_ret_sel = str(form.data.get('periodo_retencion') or '')
    elif documento is not None:
        periodo_vig_sel = str(documento.periodo_vigencia_id or '')
        periodo_ret_sel = str(documento.periodo_retencion_id or '')
    else:
        periodo_vig_sel = str(getattr(tipo_obj, 'periodo_vigencia_id', '') or '')
        periodo_ret_sel = str(getattr(tipo_obj, 'periodo_retencion_id', '') or '')

    if request.method == 'POST':
        afecta_todos_sel = request.POST.get('afecta_todos') in ('on', 'true', '1', True)
        deptos_afectados_ids = [
            str(x) for x in request.POST.getlist('departamentos_afectados') if str(x).isdigit()
        ]
        cargos_post = [c.strip()[:200] for c in request.POST.getlist('cargos_afectados') if c.strip()]
        cargos_afectados_sel = (
            []
            if afecta_todos_sel
            else (cargos_post or list(datos_efectivos.get('cargos_afectados') or []))
        )
    elif documento is not None and getattr(documento, 'pk', None):
        afecta_todos_sel = bool(documento.afecta_todos)
        deptos_afectados_ids = [
            str(x) for x in documento.departamentos_afectados.values_list('id', flat=True)
        ]
        cargos_afectados_sel = (
            [] if afecta_todos_sel else list(datos_efectivos.get('cargos_afectados') or [])
        )
    else:
        afecta_todos_sel = False
        deptos_afectados_ids = []
        cargos_afectados_sel = list(datos_efectivos.get('cargos_afectados') or [])

    cargos_catalogo = list(listar_cargos_catalogo())
    cargos_vistos = {c.casefold() for c in cargos_catalogo}
    for cargo_extra in cargos_afectados_sel:
        if cargo_extra and cargo_extra.casefold() not in cargos_vistos:
            cargos_catalogo.append(cargo_extra)
            cargos_vistos.add(cargo_extra.casefold())

    depto_ctx = (
        documento.departamento
        if (documento is not None and getattr(documento, 'departamento_id', None))
        else getattr(perfil, 'departamento', None)
    )
    return {
        'modo': modo,
        'tipo': TIPO_DPR,
        'documento': documento,
        'form': form,
        'auto_departamento_id': depto_ctx.id if depto_ctx else '',
        'auto_departamento_nombre': str(depto_ctx or ''),
        'codigo_preview': codigo_preview,
        'empresa_seleccionada': empresa_sel,
        'empresas_choices': Documento.EMPRESA_CHOICES,
        'datos_dpr': datos_efectivos,
        'flujograma_json': flujo_json,
        'indicadores_iniciales': _indicadores_iniciales_desde_datos(
            documento, datos_efectivos, usuario=request.user,
        ),
        'frecuencias_choices': [[k, lbl] for k, lbl in Indicador.FRECUENCIA_CHOICES],
        'tipos_calculo_choices': Indicador.TIPO_CALCULO_CHOICES,
        'operadores_meta_choices': Indicador.META_OPERADOR_CHOICES,
        'tipos_proceso_choices': [
            ('contratado', 'Contratado'),
            ('no_contratado', 'No Contratado'),
            ('mixto', 'Mixto'),
        ],
        'clasificacion_choices': Documento.CLASIFICACION_CHOICES,
        'clasificacion_sel': (
            (form.data.get('clasificacion') if form and form.is_bound else None)
            or (documento.clasificacion if documento else 'interno')
        ),
        'periodos_activos': periodos_activos,
        'periodo_vigencia_sel': periodo_vig_sel,
        'periodo_retencion_sel': periodo_ret_sel,
        'afecta_todos_sel': afecta_todos_sel,
        'deptos_afectados_ids': deptos_afectados_ids,
        'cargos_catalogo': cargos_catalogo,
        'cargos_afectados_sel': cargos_afectados_sel,
        'nombre_val': (
            (form.data.get('nombre') if form and form.is_bound else None)
            or (documento.nombre if documento else '')
        ),
        'descripcion_val': (
            (form.data.get('descripcion') if form and form.is_bound else None)
            or (documento.descripcion if documento else '')
        ),
        'secuencia_val': (
            (request.POST.get('secuencia') if request.method == 'POST' else None)
            or (codigo_preview.split('-')[-1] if codigo_preview else '001')
        ),
        'justificacion_val': justificacion,
        'selector_relacionados': selector_relacionados or {},
        'formato_dinamico': formato_dinamico,
        'respuestas_formato': respuestas_formato or {},
        'departamentos_catalogo': deptos_cat,
        'empresas_catalogo': empresas_cat,
    }


def _normalizar_cargos_post(datos_guardar, request):
    """Sincroniza ``cargos_afectados`` desde el POST del formulario DPR."""
    if request.POST.get('afecta_todos') in ('on', 'true', '1', True):
        datos_guardar['cargos_afectados'] = []
        return
    fuente = list(datos_guardar.get('cargos_afectados') or [])
    if not fuente:
        fuente = list(request.POST.getlist('cargos_afectados'))
    vistos = set()
    cargos = []
    for raw_c in fuente:
        limpio = str(raw_c or '').strip()[:200]
        clave = limpio.casefold()
        if limpio and clave not in vistos:
            vistos.add(clave)
            cargos.append(limpio)
    datos_guardar['cargos_afectados'] = cargos


def _sincronizar_deptos_afectados_doc(doc, request):
    """Sincroniza ``afecta_todos`` y ``departamentos_afectados`` en crear/editar DPR."""
    afecta_todos = request.POST.get('afecta_todos') in ('on', 'true', '1', True)
    if doc.afecta_todos != afecta_todos:
        doc.afecta_todos = afecta_todos
        doc.save(update_fields=['afecta_todos'])
    if afecta_todos:
        doc.departamentos_afectados.clear()
        return
    ids_deptos = [
        int(x) for x in request.POST.getlist('departamentos_afectados')
        if str(x).isdigit()
    ]
    if ids_deptos:
        doc.departamentos_afectados.set(
            Departamento.objects.filter(id__in=ids_deptos, activo=True)
        )
    elif 'datos_dpr_json' in request.POST:
        doc.departamentos_afectados.clear()


def _procesar_referencias_y_docs_creacion(doc, request, perfil, limpiar_si_vacio=False):
    from .services.for_004 import filtrar_relaciones_bloqueadas
    from .views import _procesar_referencias

    ids_rel = [
        int(x) for x in request.POST.getlist('documentos_relacionados')
        if str(x).isdigit()
    ]
    if ids_rel:
        qs_acc = Documento.objects.filter(
            id__in=ids_rel, estado__in=('borrador', 'activo'),
        ).exclude(pk=doc.pk)
        if not getattr(perfil, 'es_administrador', False):
            qs_acc = qs_acc.filter(
                Q(clasificacion='publico')
                | Q(departamento_id=getattr(perfil, 'departamento_id', None))
            )
        accesibles = list(qs_acc)
        permitidos = filtrar_relaciones_bloqueadas(doc, accesibles)
        doc.documentos_relacionados.set(permitidos)
    elif limpiar_si_vacio:
        doc.documentos_relacionados.clear()

    _procesar_referencias(
        doc, request, perfil, sincronizar_pendientes=limpiar_si_vacio,
    )


def _ajustar_qs_relacionados(form, perfil):
    if 'documentos_relacionados' in form.fields:
        qs_rel = Documento.objects.filter(estado__in=('borrador', 'activo'))
        if not getattr(perfil, 'es_administrador', False):
            qs_rel = qs_rel.filter(
                Q(clasificacion='publico') | Q(departamento_id=perfil.departamento_id)
            )
        form.fields['documentos_relacionados'].queryset = qs_rel


def dpr_crear(request):
    """Creación de un DPR 100% digital (SGC-FOR-017 + SGC-FOR-001 automático)."""
    from .views import _autollenar_envio, _selector_relacionados

    tipo_obj = TipoDocumento.objects.filter(key=TIPO_DPR, activo=True).first()
    if not tipo_obj:
        messages.error(request, 'Tipo de documento Descripción de Procesos no disponible.')
        return redirect('documentos:mis_documentos')

    perfil = request.user.perfil
    if not perfil.departamento:
        messages.error(request, 'No tienes un departamento asignado. Contacta al administrador.')
        return redirect('documentos:mis_documentos')

    if tipo_obj.solo_jefes and not _es_jefe_usuario(request.user):
        messages.error(request, 'Solo los jefes de departamento pueden crear este tipo de documento.')
        return redirect('documentos:seleccionar_tipo')

    empresa_sel = (request.POST.get('empresa') or request.GET.get('empresa') or 'PTCA').strip().upper()
    plantillas_disponibles = Documento.objects.filter(
        tipo=tipo_obj, es_plantilla=True, estado='activo',
    ).filter(q_documentos_visibles(request.user)).order_by('codigo')

    formato_dinamico = Formato.objects.filter(
        activo=True, aplica_creacion=True,
    ).order_by('codigo').first()

    datos_dpr = esquema_dpr_inicial()
    respuestas_formato = {}

    if request.method == 'POST':
        accion = request.POST.get('accion', 'enviar')
        form = DocumentoForm(
            request.POST, request.FILES,
            departamento_id=perfil.departamento.id,
            tipo_documento=TIPO_DPR,
            con_plantilla=True,
            usuario=request.user,
            plantillas_queryset=plantillas_disponibles,
        )
        _ajustar_qs_relacionados(form, perfil)
        raw_dpr, err_json = _parsear_raw_dpr(
            request, default_si_vacio=(accion == 'borrador'),
        )
        if err_json:
            messages.error(request, err_json)

        datos_limpios, errores_dpr = validar_datos_dpr(
            raw_dpr, parcial=(accion == 'borrador'),
        )
        datos_limpios['_desde_post'] = True
        datos_dpr = datos_limpios

        for err in errores_dpr:
            messages.error(request, err)

        errores_formato = []
        if formato_dinamico:
            respuestas_formato, errores_formato = validar_respuestas(
                formato_dinamico, request.POST, parcial=(accion == 'borrador'),
            )
            if form.is_valid():
                respuestas_formato['descripcion'] = form.cleaned_data.get('descripcion') or ''
            for err in errores_formato:
                messages.error(request, err)

        if empresa_sel not in Documento.EMPRESAS_VALIDAS:
            messages.error(
                request,
                'Debes seleccionar una empresa válida (PTCA, PTH, FP o FS).',
            )
        elif form.is_valid() and not err_json and not errores_dpr and not errores_formato:
            from .services.referencias import existe_codigo_documento

            secuencia = request.POST.get('secuencia', '001')
            codigo = Documento.construir_codigo(
                perfil.departamento, TIPO_DPR, secuencia, empresa=empresa_sel,
            )
            if existe_codigo_documento(codigo):
                messages.error(request, f'El código {codigo} ya existe. Usa otro número de secuencia.')
            else:
                datos_guardar = {k: v for k, v in datos_limpios.items() if k != '_desde_post'}
                _normalizar_cargos_post(datos_guardar, request)
                with transaction.atomic():
                    doc = form.save(commit=False)
                    doc.tipo = tipo_obj
                    doc.propietario = request.user
                    doc.departamento = perfil.departamento
                    doc.empresa = empresa_sel
                    doc.estado = 'borrador'
                    doc.codigo = codigo
                    doc.datos_dpr = datos_guardar
                    doc.plantilla_origen = form.cleaned_data.get('plantilla_origen')
                    try:
                        doc.clean()
                    except ValidationError as exc:
                        messages.error(request, ' '.join(exc.messages))
                        return redirect('documentos:crear_documento', tipo=TIPO_DPR)
                    doc.save()
                    form.save_m2m()

                    version_v1 = VersionDocumento.objects.create(
                        documento=doc,
                        numero_version='1',
                        archivo=None,
                        datos_dpr=datos_guardar,
                        cambios='Versión inicial digital SGC-FOR-017',
                        creado_por=request.user,
                    )
                    sincronizar_indicadores_dpr(doc, datos_guardar.get('indicadores_vinc'))
                    _sincronizar_deptos_afectados_doc(doc, request)
                    _procesar_referencias_y_docs_creacion(doc, request, perfil)
                    guardar_pdf_dpr(doc, datos_guardar, version_obj=version_v1)

                    sol_cambio = None
                    if formato_dinamico:
                        codigo_sol = f"SC-{timezone.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6].upper()}"
                        sol_cambio = SolicitudCambio.objects.create(
                            codigo=codigo_sol,
                            formato=formato_dinamico,
                            operacion='creacion',
                            documento=doc,
                            solicitante=request.user,
                            departamento=perfil.departamento,
                            respuestas=respuestas_formato or {},
                            estado='borrador',
                        )

                    solicitud_aprob = None
                    if accion != 'borrador':
                        if sol_cambio:
                            sol_cambio.estado = 'en_revision'
                            sol_cambio.save(update_fields=['estado'])
                            _autollenar_envio(sol_cambio, request.user)
                        solicitud_aprob = crear_cadena_aprobacion_documento(
                            documento=doc,
                            usuario=request.user,
                            departamento=perfil.departamento,
                            accion='creacion',
                        )
                        doc.estado = 'en_revision'
                        doc.save(update_fields=['estado'])

                if accion == 'borrador':
                    messages.success(
                        request,
                        f'Descripción de Procesos "{doc.nombre}" ({doc.codigo}) guardada como borrador.',
                    )
                elif solicitud_aprob and solicitud_aprob.aprobador_id:
                    messages.success(
                        request,
                        f'Descripción de Procesos "{doc.nombre}" ({doc.codigo}) creada con PDF SGC-FOR-017 y enviada a aprobación.',
                    )
                else:
                    messages.warning(
                        request,
                        f'Descripción de Procesos "{doc.nombre}" ({doc.codigo}) creada y en espera de aprobación.',
                    )
                return redirect('documentos:detalle', tipo=TIPO_DPR, documento_id=doc.uuid)
    else:
        form = DocumentoForm(
            departamento_id=perfil.departamento.id,
            tipo_documento=TIPO_DPR,
            con_plantilla=True,
            usuario=request.user,
            plantillas_queryset=plantillas_disponibles,
        )

    emp_preview = empresa_sel if empresa_sel in Documento.EMPRESAS_VALIDAS else 'PTCA'
    codigo_preview = Documento.generar_codigo_secuencial(
        perfil.departamento, TIPO_DPR, empresa=emp_preview,
    )
    ctx = _contexto_base_dpr(
        request,
        modo='crear',
        datos_dpr=datos_dpr,
        form=form,
        codigo_preview=codigo_preview,
        empresa_sel=emp_preview,
        formato_dinamico=formato_dinamico,
        respuestas_formato=respuestas_formato,
        selector_relacionados=(
            _selector_relacionados_desde_post(request)
            if request.method == 'POST'
            else _selector_relacionados()
        ),
    )
    return render(request, 'documentos/dpr_formulario.html', ctx)


def dpr_editar_borrador(request, documento):
    """Edita un DPR en borrador preservando su estructura SGC-FOR-017 e indicadores."""
    from .views import _autollenar_envio, _selector_relacionados

    perfil = request.user.perfil
    depto_doc = documento.departamento or perfil.departamento
    depto_doc_id = getattr(depto_doc, 'id', None)
    sol_cambio = SolicitudCambio.objects.filter(
        documento=documento, operacion='creacion',
    ).order_by('-id').first()
    if sol_cambio and sol_cambio.formato:
        formato_dinamico = sol_cambio.formato
    else:
        formato_dinamico = Formato.objects.filter(
            activo=True, aplica_creacion=True,
        ).order_by('codigo').first()

    respuestas_formato = sol_cambio.respuestas if sol_cambio else {}
    datos_dpr = documento.datos_dpr or esquema_dpr_inicial()

    if request.method == 'POST':
        accion = request.POST.get('accion', 'borrador')
        form = DocumentoForm(
            request.POST, request.FILES,
            instance=documento,
            departamento_id=depto_doc_id,
            tipo_documento=TIPO_DPR,
        )
        _ajustar_qs_relacionados(form, perfil)
        raw_dpr, err_json = _parsear_raw_dpr(
            request,
            default_si_vacio=(accion == 'borrador'),
            fallback_datos=documento.datos_dpr,
        )
        if err_json:
            messages.error(request, err_json)

        datos_limpios, errores_dpr = validar_datos_dpr(
            raw_dpr, parcial=(accion == 'borrador'),
        )
        datos_limpios['_desde_post'] = True
        datos_dpr = datos_limpios
        for err in errores_dpr:
            messages.error(request, err)

        errores_formato = []
        respuestas_post = respuestas_formato
        if formato_dinamico:
            respuestas_post, errores_formato = validar_respuestas(
                formato_dinamico, request.POST, parcial=(accion == 'borrador'),
            )
            if form.is_valid():
                respuestas_post['descripcion'] = form.cleaned_data.get('descripcion') or ''
            for err in errores_formato:
                messages.error(request, err)
        respuestas_formato = respuestas_post

        if form.is_valid() and not err_json and not errores_dpr and not errores_formato:
            datos_guardar = {k: v for k, v in datos_limpios.items() if k != '_desde_post'}
            _normalizar_cargos_post(datos_guardar, request)
            with transaction.atomic():
                doc = form.save(commit=False)
                doc.datos_dpr = datos_guardar
                doc.save()
                form.save_m2m()

                sincronizar_indicadores_dpr(doc, datos_guardar.get('indicadores_vinc'))
                _sincronizar_deptos_afectados_doc(doc, request)
                _procesar_referencias_y_docs_creacion(
                    doc, request, perfil,
                    limpiar_si_vacio=bool(request.POST.get('datos_dpr_json')),
                )
                version_v1 = VersionDocumento.objects.filter(
                    documento=doc, numero_version=doc.version_actual, activa=True,
                ).first()
                guardar_pdf_dpr(doc, datos_guardar, version_obj=version_v1)

                if formato_dinamico:
                    if sol_cambio:
                        sol_cambio.respuestas = respuestas_post or {}
                        sol_cambio.save(update_fields=['respuestas'])
                    else:
                        codigo_sol = f"SC-{timezone.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6].upper()}"
                        sol_cambio = SolicitudCambio.objects.create(
                            codigo=codigo_sol,
                            formato=formato_dinamico,
                            operacion='creacion',
                            documento=doc,
                            solicitante=request.user,
                            departamento=depto_doc,
                            respuestas=respuestas_post or {},
                            estado='borrador',
                        )

                if accion != 'borrador':
                    if sol_cambio:
                        sol_cambio.estado = 'en_revision'
                        sol_cambio.save(update_fields=['estado'])
                        _autollenar_envio(sol_cambio, request.user)
                    crear_cadena_aprobacion_documento(
                        documento=doc,
                        usuario=request.user,
                        departamento=depto_doc,
                        accion='creacion',
                    )
                    doc.estado = 'en_revision'
                    doc.save(update_fields=['estado'])

            if accion == 'borrador':
                messages.success(request, f'Borrador "{doc.nombre}" actualizado.')
            else:
                messages.success(request, f'Descripción de Procesos "{doc.nombre}" enviada para aprobación.')
            return redirect('documentos:detalle', tipo=TIPO_DPR, documento_id=doc.uuid)
    else:
        form = DocumentoForm(
            instance=documento,
            departamento_id=depto_doc_id,
            tipo_documento=TIPO_DPR,
        )

    ctx = _contexto_base_dpr(
        request,
        modo='editar_borrador',
        datos_dpr=datos_dpr,
        documento=documento,
        form=form,
        codigo_preview=documento.codigo,
        empresa_sel=documento.empresa or 'PTCA',
        formato_dinamico=formato_dinamico,
        respuestas_formato=respuestas_formato,
        selector_relacionados=(
            _selector_relacionados_desde_post(request, documento)
            if request.method == 'POST'
            else _selector_relacionados(documento)
        ),
    )
    return render(request, 'documentos/dpr_formulario.html', ctx)


@login_required(login_url='/login/')
def dpr_modificar(request, documento_id):
    """Genera una Planilla de Cambios digital para actualizar un DPR activo."""
    from .views import _autollenar_envio, _selector_relacionados, calcular_proxima_version
    from .views import puede_editar_documento

    documento = get_object_or_404(
        Documento.objects.select_related('departamento', 'propietario', 'tipo'),
        uuid=documento_id,
        tipo_id=TIPO_DPR,
    )
    if documento.estado == 'borrador':
        return redirect('documentos:editar_borrador', tipo=TIPO_DPR, documento_id=documento.uuid)
    if documento.estado == 'obsoleto':
        messages.error(request, 'No se puede modificar un documento obsoleto.')
        return redirect('documentos:detalle', tipo=TIPO_DPR, documento_id=documento.uuid)
    if documento.estado == 'en_revision':
        messages.error(request, 'El documento está en revisión. Espera a que se resuelva.')
        return redirect('documentos:detalle', tipo=TIPO_DPR, documento_id=documento.uuid)
    if not puede_editar_documento(request.user, documento):
        messages.error(request, 'No tienes permisos para modificar este documento.')
        return redirect('documentos:detalle', tipo=TIPO_DPR, documento_id=documento.uuid)

    formato_dinamico = Formato.objects.filter(
        activo=True, aplica_modificacion=True,
    ).order_by('codigo').first()

    datos_dpr = copy.deepcopy(documento.datos_dpr) if documento.datos_dpr else esquema_dpr_inicial()
    respuestas_formato = {}
    justificacion = ''
    form = None
    selector_override = None

    planilla_uuid = (request.GET.get('planilla') or '').strip()
    if request.method == 'GET' and planilla_uuid:
        planilla_borr = PlanillaCambios.objects.select_related('solicitud_cambio').filter(
            uuid=planilla_uuid,
            documento=documento,
            estado='borrador',
        ).first()
        perfil_usr = getattr(request.user, 'perfil', None)
        if planilla_borr and (
            planilla_borr.responsable_id == request.user.id
            or getattr(perfil_usr, 'es_administrador', False)
            or _es_jefe_usuario(request.user)
        ):
            if planilla_borr.datos_dpr_propuestos:
                datos_dpr = copy.deepcopy(planilla_borr.datos_dpr_propuestos)
            justificacion = planilla_borr.justificacion or ''
            if planilla_borr.solicitud_cambio_id and planilla_borr.solicitud_cambio.respuestas:
                respuestas_formato = copy.deepcopy(planilla_borr.solicitud_cambio.respuestas)
            selector_override = _selector_relacionados(documento)
            docs_asoc_p = list(
                Documento.objects.filter(
                    id__in=DocumentoAsociadoPlanilla.objects.filter(
                        planilla=planilla_borr,
                    ).values_list('documento_id', flat=True)
                )
            )
            if docs_asoc_p or planilla_borr.referencias_pendientes:
                items_init = [
                    {
                        'id': d.id, 'uuid': str(d.uuid), 'codigo': d.codigo,
                        'nombre': d.nombre, 'estado': d.estado, 'tipo': d.tipo_id,
                    }
                    for d in docs_asoc_p
                ]
                for ref_cod in (planilla_borr.referencias_pendientes or []):
                    items_init.append({'codigo': ref_cod, 'pendiente': True})
                selector_override['initial_items'] = items_init

    if request.method == 'POST':
        accion = request.POST.get('accion', 'enviar')
        nombre_prop = (request.POST.get('nombre') or documento.nombre).strip()[:200]
        desc_prop = (request.POST.get('descripcion') or documento.descripcion or '').strip()
        clasif_prop = (request.POST.get('clasificacion') or documento.clasificacion).strip()
        if clasif_prop not in dict(Documento.CLASIFICACION_CHOICES):
            clasif_prop = documento.clasificacion
        justificacion = (request.POST.get('justificacion') or '').strip()

        raw_dpr, err_json = _parsear_raw_dpr(request, default_si_vacio=False)
        if err_json:
            messages.error(request, err_json)
        datos_limpios, errores_dpr = validar_datos_dpr(
            raw_dpr, parcial=(accion == 'borrador'),
        )
        datos_limpios['_desde_post'] = True
        datos_dpr = datos_limpios
        for err in errores_dpr:
            messages.error(request, err)

        if accion != 'borrador' and not justificacion:
            errores_dpr.append('Debes indicar la justificación del cambio en el DPR.')
            messages.error(request, 'Debes indicar la justificación del cambio en el DPR.')

        errores_formato = []
        if formato_dinamico:
            respuestas_formato, errores_formato = validar_respuestas(
                formato_dinamico, request.POST, parcial=(accion == 'borrador'),
            )
            respuestas_formato['descripcion_cambio'] = justificacion or desc_prop
            for err in errores_formato:
                messages.error(request, err)

        if not err_json and not errores_dpr and not errores_formato:
            datos_guardar = {k: v for k, v in datos_limpios.items() if k != '_desde_post'}
            _normalizar_cargos_post(datos_guardar, request)
            version_destino = calcular_proxima_version(documento)

            # Documentos asociados + pendientes seleccionados desde el formulario
            ids_rel = [x for x in request.POST.getlist('documentos_relacionados') if str(x).isdigit()]
            docs_asoc = list(
                Documento.objects.filter(
                    id__in=ids_rel, estado__in=('borrador', 'activo'),
                ).filter(
                    Q(clasificacion='publico')
                    | Q(departamento_id=getattr(documento, 'departamento_id', None))
                    | Q(id__in=documento.documentos_relacionados.values_list('id', flat=True))
                )
            )
            try:
                refs_pend = [
                    str(c).strip().upper()
                    for c in json.loads(request.POST.get('referencias_pendientes_json', '[]') or '[]')
                    if str(c).strip()
                ]
            except (json.JSONDecodeError, TypeError):
                refs_pend = []

            info_doc_override = [f'{d.codigo} {d.nombre}'.strip() for d in docs_asoc]
            info_doc_override.extend(refs_pend)
            info_doc_override.extend(datos_guardar.get('informacion_documentada_extra') or [])

            pdf_bytes = generar_archivo_pdf_dpr_bytes(
                documento,
                datos_guardar,
                version_str=version_destino,
                nombre_override=nombre_prop,
                info_doc_override=info_doc_override,
                solo_desde_datos=True,
            )

            with transaction.atomic():
                sol_cambio = None
                if formato_dinamico:
                    sol_cambio = SolicitudCambio.objects.create(
                        codigo=f"SC-{timezone.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6].upper()}",
                        formato=formato_dinamico,
                        operacion='modificacion',
                        documento=documento,
                        solicitante=request.user,
                        departamento=documento.departamento,
                        respuestas=respuestas_formato or {},
                        estado='borrador' if accion == 'borrador' else 'en_revision',
                    )

                afecta_todos_prop = request.POST.get('afecta_todos') in ('on', 'true', '1', True)
                ids_deptos_prop = [
                    int(x) for x in request.POST.getlist('departamentos_afectados')
                    if str(x).isdigit()
                ]
                planilla = PlanillaCambios(
                    codigo=f"PC-{timezone.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4].upper()}",
                    documento=documento,
                    tipo_cambio='modificacion',
                    justificacion=justificacion or desc_prop or 'Actualización digital de Descripción de Procesos',
                    responsable=request.user,
                    version_destino=version_destino,
                    version_actual_snapshot=documento.version_actual,
                    clasificacion_actual_snapshot=documento.clasificacion,
                    nombre_propuesto=nombre_prop,
                    descripcion_propuesta=desc_prop,
                    clasificacion_propuesta=clasif_prop,
                    afecta_todos=afecta_todos_prop,
                    datos_dpr_propuestos=datos_guardar,
                    referencias_pendientes=refs_pend,
                    solicitud_cambio=sol_cambio,
                    estado='borrador' if accion == 'borrador' else 'en_revision',
                )
                nombre_pdf = f'{documento.codigo}_v{version_destino}_propuesto.pdf'
                planilla.archivo_propuesto.save(nombre_pdf, ContentFile(pdf_bytes), save=False)
                planilla.archivo_propuesto_pdf.save(nombre_pdf, ContentFile(pdf_bytes), save=False)
                planilla.save()

                if not afecta_todos_prop:
                    if ids_deptos_prop:
                        planilla.departamentos_afectados.set(
                            Departamento.objects.filter(id__in=ids_deptos_prop, activo=True)
                        )
                    elif documento.departamentos_afectados.exists():
                        planilla.departamentos_afectados.set(documento.departamentos_afectados.all())
                    elif documento.departamento_id:
                        planilla.departamentos_afectados.add(documento.departamento)
                if docs_asoc:
                    DocumentoAsociadoPlanilla.objects.bulk_create(
                        [DocumentoAsociadoPlanilla(planilla=planilla, documento=d) for d in docs_asoc],
                        ignore_conflicts=True,
                    )

                filas_003 = [{
                    'ubicacion': 'SGC-FOR-017 (Descripción de Procesos)',
                    'descripcion_cambio': planilla.justificacion[:500],
                }]
                svc_for_003.guardar_filas(planilla, filas_003)

                if accion != 'borrador':
                    if sol_cambio:
                        _autollenar_envio(sol_cambio, request.user)
                    documento.estado = 'en_revision'
                    documento.save(update_fields=['estado'])
                    crear_cadena_aprobacion_planilla(
                        planilla=planilla, usuario=request.user, documento=documento,
                    )

            messages.success(
                request,
                (
                    f'Planilla {planilla.codigo} guardada como borrador.'
                    if accion == 'borrador'
                    else f'Planilla de Cambios {planilla.codigo} enviada a revisión con nuevo PDF SGC-FOR-017.'
                ),
            )
            return redirect('documentos:detalle_planilla', planilla_uuid=planilla.uuid)

    if request.method == 'POST':
        form = DocumentoForm(
            request.POST,
            instance=documento,
            departamento_id=getattr(documento.departamento, 'id', request.user.perfil.departamento_id),
            tipo_documento=TIPO_DPR,
        )
    else:
        form = DocumentoForm(
            instance=documento,
            departamento_id=getattr(documento.departamento, 'id', request.user.perfil.departamento_id),
            tipo_documento=TIPO_DPR,
        )
    ctx = _contexto_base_dpr(
        request,
        modo='modificar',
        datos_dpr=datos_dpr,
        documento=documento,
        form=form,
        codigo_preview=documento.codigo,
        empresa_sel=documento.empresa or 'PTCA',
        formato_dinamico=formato_dinamico,
        respuestas_formato=respuestas_formato,
        selector_relacionados=(
            _selector_relacionados_desde_post(request, documento)
            if request.method == 'POST'
            else (selector_override or _selector_relacionados(documento))
        ),
        justificacion=justificacion,
    )
    return render(request, 'documentos/dpr_formulario.html', ctx)


@login_required(login_url='/login/')
def dpr_adecuar_riesgos_oportunidades(request, documento_id):
    """Adecuación de Sección 3 (Riesgos D/A y Oportunidades O) en DPR existentes.

    Permite completar o actualizar Riesgos y Oportunidades sobre DPR activos o en
    borrador preservando íntegramente el resto de su estructura SGC-FOR-017,
    regenera el PDF oficial y sincroniza automáticamente con la Matriz FODA del
    Contexto Anual departamental.
    """
    from .views import puede_editar_documento

    documento = get_object_or_404(
        Documento.objects.select_related('departamento', 'propietario', 'tipo'),
        uuid=documento_id,
        tipo_id=TIPO_DPR,
    )
    perfil = getattr(request.user, 'perfil', None)
    es_admin = bool(getattr(perfil, 'es_administrador', False))
    deptos_jef = departamentos_jefados(request.user)
    puede_adecuar = (
        es_admin
        or puede_editar_documento(request.user, documento)
        or (documento.departamento_id and documento.departamento_id in deptos_jef)
    )
    if not puede_adecuar:
        messages.error(request, 'No tienes permisos para actualizar Riesgos y Oportunidades de este DPR.')
        return redirect('documentos:detalle', tipo=TIPO_DPR, documento_id=documento.uuid)

    if documento.estado not in ('activo', 'borrador') or not isinstance(documento.datos_dpr, dict) or not documento.datos_dpr:
        messages.error(
            request,
            'Esta adecuación aplica a DPR digitales activos o en borrador con estructura SGC-FOR-017.',
        )
        return redirect('documentos:detalle', tipo=TIPO_DPR, documento_id=documento.uuid)

    datos_base = copy.deepcopy(documento.datos_dpr)
    riesgos_actuales = list(datos_base.get('riesgos') or [])
    oportunidades_actuales = list(datos_base.get('oportunidades') or [])

    if request.method == 'POST':
        raw_str = (request.POST.get('riesgos_oportunidades_json') or '').strip()
        try:
            payload = json.loads(raw_str) if raw_str else {}
        except (json.JSONDecodeError, TypeError, ValueError):
            payload = None

        if not isinstance(payload, dict):
            messages.error(request, 'El formato de Riesgos y Oportunidades es inválido.')
        else:
            riesgos = _normalizar_items_foda_dpr(
                payload.get('riesgos'), CLASIFICACIONES_RIESGO_DPR, 'D', con_nivel=True,
            )
            oportunidades = _normalizar_items_foda_dpr(
                payload.get('oportunidades'), CLASIFICACIONES_OPORTUNIDAD_DPR, 'O',
            )
            riesgos_actuales = riesgos
            oportunidades_actuales = oportunidades

            errores = []
            if not riesgos:
                errores.append('Debe registrar al menos un Riesgo del proceso (Debilidad o Amenaza).')
            if not oportunidades:
                errores.append('Debe registrar al menos una Oportunidad del proceso (O).')

            for err in errores:
                messages.error(request, err)

            if not errores:
                datos_base['riesgos'] = riesgos
                datos_base['oportunidades'] = oportunidades
                with transaction.atomic():
                    version_vigente = VersionDocumento.objects.filter(
                        documento=documento,
                        numero_version=documento.version_actual,
                        activa=True,
                    ).first()
                    guardar_pdf_dpr(documento, datos_base, version_obj=version_vigente)
                    analisis = None
                    if documento.estado == 'activo':
                        analisis = sincronizar_riesgos_oportunidades_dpr(
                            documento, datos_base, usuario=request.user,
                        )
                try:
                    ip = get_client_ip() or resolver_ip_cliente(request)
                    registrar_log_iso(
                        usuario=request.user,
                        accion_tipo='adecuacion_riesgos_oportunidades_dpr',
                        accion_categoria='documento',
                        recurso_tipo='documento',
                        recurso_id=str(documento.uuid),
                        recurso_codigo=documento.codigo,
                        recurso_nombre=documento.nombre,
                        detalles={
                            'riesgos_count': len(riesgos),
                            'oportunidades_count': len(oportunidades),
                            'sincronizado_foda': bool(analisis),
                            'analisis_uuid': str(analisis.uuid) if analisis else '',
                        },
                        resultado_exitoso=True,
                        resultado_mensaje='Adecuación Sección 3 (Riesgos y Oportunidades)',
                        ip_address=ip,
                        user_agent=request.META.get('HTTP_USER_AGENT', ''),
                    )
                except Exception:
                    pass

                messages.success(
                    request,
                    (
                        f'Riesgos y Oportunidades de {documento.codigo} actualizados. '
                        'Se regeneró el PDF SGC-FOR-017 y se sincronizó con la Matriz FODA del Contexto Anual.'
                        if documento.estado == 'activo'
                        else f'Riesgos y Oportunidades guardados en el borrador {documento.codigo}.'
                    ),
                )
                return redirect('documentos:detalle', tipo=TIPO_DPR, documento_id=documento.uuid)

    return render(request, 'documentos/dpr_riesgos_oportunidades.html', {
        'documento': documento,
        'riesgos_iniciales': riesgos_actuales,
        'oportunidades_iniciales': oportunidades_actuales,
        'pendiente': dpr_pendiente_riesgos_oportunidades(documento),
    })


@login_required(login_url='/login/')
@require_POST
def dpr_regenerar_pdf(request, documento_id):
    """Regenera el PDF SGC-FOR-017 de un DPR digital con el layout/coordenadas actuales."""
    from .views import puede_editar_documento

    documento = get_object_or_404(
        Documento, uuid=documento_id, tipo__key=TIPO_DPR, es_plantilla=False,
    )
    es_admin = bool(getattr(getattr(request.user, 'perfil', None), 'es_administrador', False))
    if not (puede_editar_documento(request.user, documento) or es_admin):
        messages.error(request, 'No tienes permisos para regenerar el PDF de este documento.')
        return redirect('documentos:detalle', tipo=TIPO_DPR, documento_id=documento.uuid)

    if documento.estado == 'obsoleto':
        messages.error(request, 'No se puede regenerar el PDF de un documento obsoleto.')
        return redirect('documentos:detalle', tipo=TIPO_DPR, documento_id=documento.uuid)

    datos_base = documento.datos_dpr if isinstance(documento.datos_dpr, dict) and documento.datos_dpr else None
    if not datos_base:
        messages.warning(
            request,
            'Este DPR no tiene datos estructurados digitales para regenerar el PDF.',
        )
        return redirect('documentos:detalle', tipo=TIPO_DPR, documento_id=documento.uuid)

    with transaction.atomic():
        version_vigente = VersionDocumento.objects.filter(
            documento=documento,
            numero_version=documento.version_actual,
            activa=True,
        ).first()
        if version_vigente is None:
            version_vigente = documento.versiones.order_by('-fecha_creacion', '-id').first()
        guardar_pdf_dpr(documento, datos_base, version_obj=version_vigente)

    try:
        ip = get_client_ip() or resolver_ip_cliente(request)
        registrar_log_iso(
            usuario=request.user,
            accion_tipo='regeneracion_pdf_dpr',
            accion_categoria='documento',
            recurso_tipo='documento',
            recurso_id=str(documento.uuid),
            recurso_codigo=documento.codigo,
            recurso_nombre=documento.nombre,
            detalles={'version': documento.version_actual, 'estado': documento.estado},
            resultado_exitoso=True,
            resultado_mensaje='Regeneración manual de PDF SGC-FOR-017',
            ip_address=ip,
            user_agent=request.META.get('HTTP_USER_AGENT', ''),
        )
    except Exception:
        pass

    messages.success(
        request,
        f'PDF SGC-FOR-017 de {documento.codigo} regenerado correctamente.',
    )
    return redirect('documentos:detalle', tipo=TIPO_DPR, documento_id=documento.uuid)
