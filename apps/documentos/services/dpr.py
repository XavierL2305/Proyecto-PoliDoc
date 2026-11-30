"""Servicio de dominio para Descripciones de Procesos (DPR) basadas en SGC-FOR-017.

Gestiona:
- Esquema inicial y validación estricta de ``datos_dpr`` (incluyendo flujograma
  validado con ``validar_datos_organigrama``).
- Sincronización de vínculos ``IndicadorDPR`` con el catálogo independiente
  ``Indicador``.
- Generación y persistencia automática del PDF oficial ``SGC-FOR-017`` en
  ``Documento.archivo`` y ``VersionDocumento`` al crear, modificar o aprobar.
"""
import copy
import logging

from django.core.files.base import ContentFile
from django.db import transaction

from .organigrama import OrganigramaValidationError, validar_datos_organigrama

logger = logging.getLogger(__name__)

TIPO_DPR = 'descripcion_procesos'
TIPOS_PROCESO_VALIDOS = frozenset({'contratado', 'no_contratado', 'mixto'})
FRECUENCIAS_VALIDAS = frozenset({
    '', 'diaria', 'semanal', 'quincenal', 'mensual',
    'bimestral', 'trimestral', 'semestral', 'anual',
})


def _clean_str(valor, max_len=2000):
    if valor is None:
        return ''
    if not isinstance(valor, str):
        valor = str(valor)
    return valor.replace('\x00', '').strip()[:max_len]


def _clean_str_list(valor, max_items=60, max_item_len=400):
    if not isinstance(valor, list):
        return []
    salida = []
    for item in valor[:max_items]:
        txt = _clean_str(item, max_len=max_item_len)
        if txt:
            salida.append(txt)
    return salida


def esquema_flujograma_inicial():
    """Flujograma base mínimo válido (Inicio -> Actividad -> Fin)."""
    return {
        'schema_version': 1,
        'settings': {'gridSize': 20, 'snapToGrid': True},
        'sections': [],
        'nodes': [
            {
                'id': 'fl_inicio',
                'section_id': None,
                'shape': 'pill',
                'x': 140,
                'y': 40,
                'w': 140,
                'h': 48,
                'text': 'Inicio',
                'zIndex': 2,
                'style': {
                    'bgColor': '#F8FAFC',
                    'textColor': '#0F172A',
                    'borderColor': '#334155',
                    'borderWidth': 2,
                    'borderStyle': 'solid',
                    'borderRadius': 24,
                    'fontWeight': 'bold',
                    'fontStyle': 'normal',
                    'fontSize': 12,
                    'textAlign': 'center',
                },
            },
            {
                'id': 'fl_act_1',
                'section_id': None,
                'shape': 'rounded',
                'x': 100,
                'y': 140,
                'w': 220,
                'h': 72,
                'text': 'Ejecutar actividad\ndel proceso',
                'zIndex': 2,
                'style': {
                    'bgColor': '#EFF6FF',
                    'textColor': '#0F172A',
                    'borderColor': '#2563EB',
                    'borderWidth': 2,
                    'borderStyle': 'solid',
                    'borderRadius': 8,
                    'fontWeight': 'normal',
                    'fontStyle': 'normal',
                    'fontSize': 12,
                    'textAlign': 'center',
                },
            },
            {
                'id': 'fl_fin',
                'section_id': None,
                'shape': 'pill',
                'x': 140,
                'y': 260,
                'w': 140,
                'h': 48,
                'text': 'Fin',
                'zIndex': 2,
                'style': {
                    'bgColor': '#F8FAFC',
                    'textColor': '#0F172A',
                    'borderColor': '#334155',
                    'borderWidth': 2,
                    'borderStyle': 'solid',
                    'borderRadius': 24,
                    'fontWeight': 'bold',
                    'fontStyle': 'normal',
                    'fontSize': 12,
                    'textAlign': 'center',
                },
            },
        ],
        'edges': [
            {
                'id': 'fe_1',
                'from': 'fl_inicio',
                'to': 'fl_act_1',
                'fromAnchor': 'bottom',
                'toAnchor': 'top',
                'routing': 'orthogonal',
                'color': '#334155',
                'width': 2,
                'style': 'solid',
                'arrowEnd': True,
                'label': '',
            },
            {
                'id': 'fe_2',
                'from': 'fl_act_1',
                'to': 'fl_fin',
                'fromAnchor': 'bottom',
                'toAnchor': 'top',
                'routing': 'orthogonal',
                'color': '#334155',
                'width': 2,
                'style': 'solid',
                'arrowEnd': True,
                'label': '',
            },
        ],
    }


def esquema_dpr_inicial():
    """Estructura vacía normalizada de un DPR digital (SGC-FOR-017)."""
    return {
        'schema_version': 1,
        'tipo_proceso': 'no_contratado',
        'dueno_proceso': '',
        'participa': [],
        'cliente': '',
        'objetivo_general': '',
        'alcance': '',
        'entradas_sipoc': [{'fuente': '', 'entrada': ''}],
        'flujograma': esquema_flujograma_inicial(),
        'responsables_proceso': [],
        'salidas_proceso': '',
        'receptores_proceso': '',
        'recursos': '',
        'informacion_documentada_extra': [],
        'interaccion_procesos': 'Todos los procesos interactúan',
        'indicadores_vinc': [],
        'firmas': {
            'elaborado_nombre': '',
            'elaborado_cargo': '',
            'elaborado_fecha': '',
            'revisado_nombre': '',
            'revisado_cargo': '',
            'revisado_fecha': '',
            'aprobado_nombre': '',
            'aprobado_cargo': '',
            'aprobado_fecha': '',
        },
    }


def validar_datos_dpr(raw, parcial=False):
    """Valida y normaliza el JSON ``datos_dpr`` del DPR.

    Devuelve ``(datos_limpios, errores)``. Cuando ``parcial=True`` (borrador)
    tolera campos textuales obligatorios vacíos; al enviar (``parcial=False``)
    exige dueño, objetivo general, alcance, salidas, receptores y al menos una
    figura en el flujograma.
    """
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        return esquema_dpr_inicial(), ['Los datos del proceso deben enviarse como JSON válido.']

    errores = []

    tipo_proc = _clean_str(raw.get('tipo_proceso') or 'no_contratado', max_len=30).lower()
    if tipo_proc not in TIPOS_PROCESO_VALIDOS:
        tipo_proc = 'no_contratado'

    dueno = _clean_str(raw.get('dueno_proceso'), max_len=300)
    participa = _clean_str_list(raw.get('participa'), max_items=40, max_item_len=200)
    cliente = _clean_str(raw.get('cliente'), max_len=500)
    objetivo_general = _clean_str(raw.get('objetivo_general'), max_len=2000)
    alcance = _clean_str(raw.get('alcance'), max_len=2000)

    entradas_raw = raw.get('entradas_sipoc')
    entradas_sipoc = []
    if isinstance(entradas_raw, list):
        for item in entradas_raw[:40]:
            if not isinstance(item, dict):
                continue
            fuente = _clean_str(item.get('fuente'), max_len=500)
            entrada = _clean_str(item.get('entrada'), max_len=500)
            if fuente or entrada:
                entradas_sipoc.append({'fuente': fuente, 'entrada': entrada})

    responsables_proceso = _clean_str_list(
        raw.get('responsables_proceso'), max_items=40, max_item_len=250,
    )
    salidas_proceso = _clean_str(raw.get('salidas_proceso'), max_len=1500)
    receptores_proceso = _clean_str(raw.get('receptores_proceso'), max_len=1500)
    recursos = _clean_str(raw.get('recursos'), max_len=1500)
    info_extra = _clean_str_list(
        raw.get('informacion_documentada_extra'), max_items=40, max_item_len=300,
    )
    interaccion = _clean_str(
        raw.get('interaccion_procesos') or 'Todos los procesos interactúan',
        max_len=1500,
    )

    # Flujograma reutilizando exactamente el validador estricto de organigrama
    raw_flujo = raw.get('flujograma')
    if not raw_flujo or (
        isinstance(raw_flujo, dict)
        and not raw_flujo.get('nodes')
        and parcial
    ):
        flujograma = esquema_flujograma_inicial()
    else:
        try:
            flujograma = validar_datos_organigrama(raw_flujo)
        except OrganigramaValidationError as exc:
            errores.append(f'Flujograma del proceso inválido: {exc}')
            flujograma = esquema_flujograma_inicial()

    # Indicadores vinculados (orden + overrides opcionales; se verifican en BD al sincronizar)
    indicadores_raw = raw.get('indicadores_vinc')
    indicadores_vinc = []
    vistos_ind = set()
    if isinstance(indicadores_raw, list):
        for idx, item in enumerate(indicadores_raw[:30]):
            if not isinstance(item, dict):
                continue
            ind_id = item.get('indicador_id')
            try:
                ind_id_int = int(ind_id)
            except (TypeError, ValueError):
                continue
            if ind_id_int <= 0 or ind_id_int in vistos_ind:
                continue
            vistos_ind.add(ind_id_int)
            freq_ov = _clean_str(item.get('frecuencia_override'), max_len=20).lower()
            if freq_ov not in FRECUENCIAS_VALIDAS:
                freq_ov = ''
            resp_ov = _clean_str(item.get('responsable_override'), max_len=200)
            meta_ov_raw = item.get('meta_valor_override')
            meta_ov = None
            if meta_ov_raw not in (None, ''):
                try:
                    meta_ov = str(float(meta_ov_raw))
                except (TypeError, ValueError):
                    meta_ov = None
            indicadores_vinc.append({
                'indicador_id': ind_id_int,
                'orden': idx,
                'frecuencia_override': freq_ov,
                'responsable_override': resp_ov,
                'meta_valor_override': meta_ov,
            })

    firmas_raw = raw.get('firmas') if isinstance(raw.get('firmas'), dict) else {}
    firmas = {
        'elaborado_nombre': _clean_str(firmas_raw.get('elaborado_nombre'), 150),
        'elaborado_cargo': _clean_str(firmas_raw.get('elaborado_cargo'), 150),
        'elaborado_fecha': _clean_str(firmas_raw.get('elaborado_fecha'), 30),
        'revisado_nombre': _clean_str(firmas_raw.get('revisado_nombre'), 150),
        'revisado_cargo': _clean_str(firmas_raw.get('revisado_cargo'), 150),
        'revisado_fecha': _clean_str(firmas_raw.get('revisado_fecha'), 30),
        'aprobado_nombre': _clean_str(firmas_raw.get('aprobado_nombre'), 150),
        'aprobado_cargo': _clean_str(firmas_raw.get('aprobado_cargo'), 150),
        'aprobado_fecha': _clean_str(firmas_raw.get('aprobado_fecha'), 30),
    }

    if not parcial:
        if not dueno:
            errores.append('El campo Dueño (líder) del proceso es obligatorio.')
        if not objetivo_general:
            errores.append('El Objetivo general del proceso es obligatorio.')
        if not alcance:
            errores.append('El Alcance del proceso es obligatorio.')
        if not salidas_proceso:
            errores.append('Las Salidas del proceso son obligatorias.')
        if not receptores_proceso:
            errores.append('Los Receptores del proceso son obligatorios.')
        if not flujograma.get('nodes'):
            errores.append('El flujograma del proceso debe contener al menos una figura.')

    limpios = {
        'schema_version': 1,
        'tipo_proceso': tipo_proc,
        'dueno_proceso': dueno,
        'participa': participa,
        'cliente': cliente,
        'objetivo_general': objetivo_general,
        'alcance': alcance,
        'entradas_sipoc': entradas_sipoc,
        'flujograma': flujograma,
        'responsables_proceso': responsables_proceso,
        'salidas_proceso': salidas_proceso,
        'receptores_proceso': receptores_proceso,
        'recursos': recursos,
        'informacion_documentada_extra': info_extra,
        'interaccion_procesos': interaccion,
        'indicadores_vinc': indicadores_vinc,
        'firmas': firmas,
    }
    return limpios, errores


def sincronizar_indicadores_dpr(documento, indicadores_vinc):
    """Sincroniza la tabla puente ``IndicadorDPR`` del ``documento``."""
    from decimal import Decimal, InvalidOperation

    from ..models import Indicador, IndicadorDPR

    items = indicadores_vinc or []
    ids_solicitados = [item['indicador_id'] for item in items if item.get('indicador_id')]
    indicadores_map = {
        ind.id: ind
        for ind in Indicador.objects.filter(id__in=ids_solicitados, activo=True)
    }

    with transaction.atomic():
        IndicadorDPR.objects.filter(documento=documento).delete()
        nuevos = []
        for idx, item in enumerate(items):
            ind = indicadores_map.get(item.get('indicador_id'))
            if ind is None:
                continue
            meta_dec = None
            raw_meta = item.get('meta_valor_override')
            if raw_meta not in (None, ''):
                try:
                    meta_dec = Decimal(str(raw_meta))
                except (InvalidOperation, ValueError, TypeError):
                    meta_dec = None
            nuevos.append(
                IndicadorDPR(
                    documento=documento,
                    indicador=ind,
                    orden=idx,
                    frecuencia_override=item.get('frecuencia_override') or '',
                    responsable_override=item.get('responsable_override') or '',
                    meta_valor_override=meta_dec,
                )
            )
        if nuevos:
            IndicadorDPR.objects.bulk_create(nuevos)


def _cargo_usuario(usuario):
    if not usuario:
        return ''
    perfil = getattr(usuario, 'perfil', None)
    return (perfil.cargo_efectivo if perfil else '') or ''


def _nombre_usuario(usuario):
    if not usuario:
        return ''
    return usuario.get_full_name() or usuario.username


def _resolver_firmas_pdf(documento, datos_dpr):
    from ..models import SolicitudAprobacionDocumento

    firmas = copy.deepcopy((datos_dpr or {}).get('firmas') or {})
    if not firmas.get('elaborado_nombre') and getattr(documento, 'propietario_id', None):
        firmas['elaborado_nombre'] = _nombre_usuario(documento.propietario)
        if not firmas.get('elaborado_cargo'):
            firmas['elaborado_cargo'] = _cargo_usuario(documento.propietario)

    if getattr(documento, 'pk', None):
        aprobaciones = (
            SolicitudAprobacionDocumento.objects
            .filter(documento=documento, estado='aprobada')
            .select_related('aprobador', 'aprobador__perfil', 'aprobador__perfil__departamento')
            .order_by('-fecha_respuesta', '-id')
        )
        eval_sol = aprobaciones.filter(rol_aprobador='evaluador').first()
        aut_sol = aprobaciones.filter(rol_aprobador='autorizador').first()
        if eval_sol and eval_sol.aprobador:
            firmas['revisado_nombre'] = firmas.get('revisado_nombre') or _nombre_usuario(eval_sol.aprobador)
            firmas['revisado_cargo'] = firmas.get('revisado_cargo') or _cargo_usuario(eval_sol.aprobador)
            if not firmas.get('revisado_fecha') and eval_sol.fecha_respuesta:
                firmas['revisado_fecha'] = eval_sol.fecha_respuesta.strftime('%d/%m/%Y')
            firmas['revisado_firma'] = 'Firmado electrónicamente'
        if aut_sol and aut_sol.aprobador:
            firmas['aprobado_nombre'] = firmas.get('aprobado_nombre') or _nombre_usuario(aut_sol.aprobador)
            firmas['aprobado_cargo'] = firmas.get('aprobado_cargo') or _cargo_usuario(aut_sol.aprobador)
            if not firmas.get('aprobado_fecha') and aut_sol.fecha_respuesta:
                firmas['aprobado_fecha'] = aut_sol.fecha_respuesta.strftime('%d/%m/%Y')
            firmas['aprobado_firma'] = 'Firmado electrónicamente'
            if not firmas.get('revisado_nombre') and aut_sol.es_paso_unico():
                firmas['revisado_nombre'] = firmas['aprobado_nombre']
                firmas['revisado_cargo'] = firmas['aprobado_cargo']
                firmas['revisado_fecha'] = firmas.get('aprobado_fecha', '')
                firmas['revisado_firma'] = 'Firmado electrónicamente'

    if not firmas.get('aprobado_nombre') and getattr(documento, 'aprobado_por_id', None):
        firmas['aprobado_nombre'] = _nombre_usuario(documento.aprobado_por)
        firmas['aprobado_cargo'] = firmas.get('aprobado_cargo') or _cargo_usuario(documento.aprobado_por)
        if not firmas.get('aprobado_fecha') and documento.fecha_aprobacion:
            firmas['aprobado_fecha'] = documento.fecha_aprobacion.strftime('%d/%m/%Y')
    return firmas


def _items_informacion_documentada(documento, datos_dpr):
    items = []
    vistos = set()
    if getattr(documento, 'pk', None):
        for rel in documento.documentos_relacionados.all().order_by('codigo'):
            txt = f'{rel.codigo} {rel.nombre}'.strip()
            if txt and txt not in vistos:
                vistos.add(txt)
                items.append(txt)
        for ref in documento.referencias_salientes.filter(documento_destino__isnull=True):
            txt = ref.codigo_destino
            if txt and txt not in vistos:
                vistos.add(txt)
                items.append(f'{txt} (pendiente)')
    for extra in (datos_dpr or {}).get('informacion_documentada_extra') or []:
        txt = _clean_str(extra, 300)
        if txt and txt not in vistos:
            vistos.add(txt)
            items.append(txt)
    return items


def _items_indicadores_pdf(documento, datos_dpr, solo_desde_datos=False):
    from ..models import Indicador, IndicadorDPR

    filas = []
    if not solo_desde_datos and getattr(documento, 'pk', None):
        qs = (
            IndicadorDPR.objects
            .filter(documento=documento)
            .select_related('indicador')
            .order_by('orden', 'id')
        )
        for vinc in qs:
            ind = vinc.indicador
            filas.append({
                'nombre': ind.nombre,
                'objetivo': ind.objetivo,
                'tipo_calculo': ind.tipo_calculo,
                'etiqueta_numerador': ind.etiqueta_numerador,
                'etiqueta_denominador': ind.etiqueta_denominador,
                'formula_texto': ind.formula_texto,
                'formula_legible': ind.formula_legible(),
                'unidad': ind.unidad,
                'frecuencia': vinc.frecuencia_efectiva_display,
                'responsable': vinc.responsable_efectivo,
                'meta_display': ind.meta_display(),
            })
        if filas:
            return filas

    # Previsualización, modificación propuesta o borrador previo a sincronización
    vincs = (datos_dpr or {}).get('indicadores_vinc') or []
    ids = [v.get('indicador_id') for v in vincs if v.get('indicador_id')]
    if ids:
        inds = {i.id: i for i in Indicador.objects.filter(id__in=ids)}
        freq_map = dict(Indicador.FRECUENCIA_CHOICES)
        for v in vincs:
            ind = inds.get(v.get('indicador_id'))
            if not ind:
                continue
            freq_k = v.get('frecuencia_override') or ind.frecuencia
            filas.append({
                'nombre': ind.nombre,
                'objetivo': ind.objetivo,
                'tipo_calculo': ind.tipo_calculo,
                'etiqueta_numerador': ind.etiqueta_numerador,
                'etiqueta_denominador': ind.etiqueta_denominador,
                'formula_texto': ind.formula_texto,
                'formula_legible': ind.formula_legible(),
                'unidad': ind.unidad,
                'frecuencia': freq_map.get(freq_k, freq_k.capitalize()),
                'responsable': v.get('responsable_override') or ind.responsable_cargo,
                'meta_display': ind.meta_display(),
            })
    return filas


def construir_contexto_pdf_dpr(
    documento,
    datos_dpr,
    *,
    version_str=None,
    nombre_override=None,
    indicadores_override=None,
    info_doc_override=None,
    solo_desde_datos=False,
):
    """Construye el diccionario estructurado para ``dpr_pdf.generar_pdf_dpr``."""
    datos = datos_dpr or esquema_dpr_inicial()
    fecha_vig = (
        documento.fecha_vigencia.strftime('%d/%m/%Y')
        if getattr(documento, 'fecha_vigencia', None)
        else 'Pendiente'
    )
    return {
        'codigo_formato': 'SGC-FOR-017',
        'version': str(version_str or getattr(documento, 'version_actual', '1') or '1'),
        'edicion': str(getattr(documento, 'revision', '1') or '1'),
        'fecha_vigencia': fecha_vig,
        'codigo_proceso': documento.codigo,
        'nombre_proceso': nombre_override or documento.nombre,
        'tipo_proceso': datos.get('tipo_proceso') or 'no_contratado',
        'dueno_proceso': datos.get('dueno_proceso') or '',
        'participa': datos.get('participa') or [],
        'cliente': datos.get('cliente') or '',
        'objetivo_general': datos.get('objetivo_general') or '',
        'alcance': datos.get('alcance') or '',
        'entradas_sipoc': datos.get('entradas_sipoc') or [],
        'flujograma': datos.get('flujograma') or esquema_flujograma_inicial(),
        'responsables_proceso': datos.get('responsables_proceso') or [],
        'salidas_proceso': datos.get('salidas_proceso') or '',
        'receptores_proceso': datos.get('receptores_proceso') or '',
        'recursos': datos.get('recursos') or '',
        'informacion_documentada': (
            info_doc_override
            if info_doc_override is not None
            else _items_informacion_documentada(documento, datos)
        ),
        'interaccion_procesos': datos.get('interaccion_procesos') or 'Todos los procesos interactúan',
        'indicadores': (
            indicadores_override
            if indicadores_override is not None
            else _items_indicadores_pdf(documento, datos, solo_desde_datos=solo_desde_datos)
        ),
        'firmas': _resolver_firmas_pdf(documento, datos),
        'es_obsoleto': getattr(documento, 'estado', '') == 'obsoleto',
    }


def generar_archivo_pdf_dpr_bytes(
    documento,
    datos_dpr=None,
    *,
    version_str=None,
    nombre_override=None,
    info_doc_override=None,
    solo_desde_datos=False,
):
    """Genera los bytes del PDF oficial ``SGC-FOR-017`` para ``documento``."""
    from .dpr_pdf import generar_pdf_dpr

    datos_efectivos = datos_dpr if datos_dpr is not None else (documento.datos_dpr or esquema_dpr_inicial())
    ctx = construir_contexto_pdf_dpr(
        documento,
        datos_efectivos,
        version_str=version_str,
        nombre_override=nombre_override,
        info_doc_override=info_doc_override,
        solo_desde_datos=solo_desde_datos,
    )
    return generar_pdf_dpr(ctx)


def guardar_pdf_dpr(documento, datos_dpr, version_obj=None):
    """Genera el PDF SGC-FOR-017 y lo persiste en ``documento.archivo`` (+ ``version_obj``)."""
    version_str = (
        version_obj.numero_version
        if version_obj is not None
        else documento.version_actual
    )
    pdf_bytes = generar_archivo_pdf_dpr_bytes(
        documento, datos_dpr, version_str=version_str,
    )
    nombre_archivo = f'{documento.codigo}_v{version_str}.pdf'

    documento.datos_dpr = datos_dpr
    documento.archivo.save(nombre_archivo, ContentFile(pdf_bytes), save=False)
    documento.archivo_pdf = ''
    documento.tipo_archivo = 'pdf'
    documento.hash_integridad = ''
    documento.save(update_fields=[
        'datos_dpr', 'archivo', 'archivo_pdf', 'tipo_archivo', 'hash_integridad',
    ])

    if version_obj is not None:
        version_obj.datos_dpr = datos_dpr
        version_obj.archivo.save(nombre_archivo, ContentFile(pdf_bytes), save=False)
        version_obj.save(update_fields=['datos_dpr', 'archivo'])

    return pdf_bytes


def regenerar_pdf_dpr_aprobado(documento):
    """Re-renderiza el PDF SGC-FOR-017 vigente con vigencia y firmas actualizadas."""
    from ..models import VersionDocumento

    if not documento or documento.tipo_id != TIPO_DPR or not documento.datos_dpr:
        return None
    version_obj = (
        VersionDocumento.objects
        .filter(documento=documento, numero_version=documento.version_actual, activa=True)
        .first()
    )
    return guardar_pdf_dpr(documento, documento.datos_dpr, version_obj=version_obj)


def serializar_indicador(ind):
    """Representación JSON homogénea de ``Indicador`` para APIs y autocompletado DPR."""
    dprs_codigos = []
    usos_cache = getattr(ind, '_prefetched_objects_cache', {}).get('usos_dpr')
    if usos_cache is not None:
        dprs_codigos = sorted({
            u.documento.codigo for u in usos_cache if getattr(u, 'documento', None)
        })
    return {
        'id': ind.id,
        'uuid': str(ind.uuid),
        'nombre': ind.nombre,
        'objetivo': ind.objetivo,
        'tipo_calculo': ind.tipo_calculo,
        'tipo_calculo_display': ind.get_tipo_calculo_display(),
        'etiqueta_numerador': ind.etiqueta_numerador,
        'etiqueta_denominador': ind.etiqueta_denominador,
        'formula_texto': ind.formula_texto,
        'formula_legible': ind.formula_legible(),
        'unidad': ind.unidad,
        'meta_operador': ind.meta_operador,
        'meta_valor': str(ind.meta_valor) if ind.meta_valor is not None else '',
        'meta_display': ind.meta_display(),
        'frecuencia': ind.frecuencia,
        'frecuencia_display': ind.get_frecuencia_display(),
        'responsable_cargo': ind.responsable_cargo,
        'usos_count': getattr(ind, 'usos_count', None),
        'dprs_codigos': dprs_codigos,
    }
