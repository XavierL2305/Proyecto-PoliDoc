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
import re
import unicodedata
import uuid

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from .organigrama import OrganigramaValidationError, validar_datos_organigrama

logger = logging.getLogger(__name__)

TIPO_DPR = 'descripcion_procesos'
TIPOS_PROCESO_VALIDOS = frozenset({'contratado', 'no_contratado', 'mixto'})
CLASIFICACIONES_RIESGO_DPR = frozenset({'D', 'A'})
CLASIFICACIONES_OPORTUNIDAD_DPR = frozenset({'O'})
NIVELES_RIESGO_DPR = frozenset({'BAJO', 'MEDIANO', 'ALTO', 'EXTREMO'})
NIVEL_RIESGO_LABELS = {
    'BAJO': 'Bajo',
    'MEDIANO': 'Mediano',
    'ALTO': 'Alto',
    'EXTREMO': 'Extremo',
}
NIVEL_DPR_A_SEVERIDAD_CTX = {
    'BAJO': 'BAJO',
    'MEDIANO': 'MODERADO',
    'ALTO': 'ALTO',
    'EXTREMO': 'EXTREMO',
}
FRECUENCIAS_VALIDAS = frozenset({
    '', 'diaria', 'semanal', 'quincenal', 'mensual',
    'bimestral', 'trimestral', 'semestral', 'anual',
})
_STOPWORDS_SIGLA = frozenset({
    'de', 'del', 'la', 'las', 'los', 'el', 'y', 'e', 'o', 'u',
    'en', 'para', 'por', 'con', 'a', 'al',
})
_SHAPES_ACTIVIDAD_DPR = frozenset({'rounded', 'rect'})
_SIGLA_FINAL_RE = re.compile(r'\s*\(([A-Za-z0-9ÁÉÍÓÚÑáéíóúñ.\-/]{2,12})\)\s*$')


def extraer_sigla_responsable(nombre):
    """Extrae la sigla entre paréntesis al final o genera iniciales en mayúsculas."""
    txt = _clean_str(nombre, max_len=200)
    if not txt:
        return ''
    match = _SIGLA_FINAL_RE.search(txt)
    if match:
        return match.group(1).strip().upper()
    limpio = re.sub(r'[^A-Za-z0-9ÁÉÍÓÚÑáéíóúñ\s]', ' ', txt)
    palabras = [p for p in limpio.split() if p]
    if not palabras:
        return ''
    significativas = [p for p in palabras if p.lower() not in _STOPWORDS_SIGLA]
    if not significativas:
        significativas = palabras
    if len(significativas) == 1:
        palabra = unicodedata.normalize('NFKD', significativas[0])
        palabra = ''.join(ch for ch in palabra if not unicodedata.combining(ch))
        return palabra[:4].upper()
    iniciales = []
    for p in significativas:
        norm = unicodedata.normalize('NFKD', p)
        norm = ''.join(ch for ch in norm if not unicodedata.combining(ch))
        if norm:
            iniciales.append(norm[0].upper())
    sigla = ''.join(iniciales)[:5]
    return sigla


def _normalizar_clave_cargo(nombre):
    """Normaliza un nombre de cargo (sin tildes, minúsculas ni sigla final) para deduplicar."""
    txt = _clean_str(nombre, max_len=200)
    if not txt:
        return ''
    txt = _SIGLA_FINAL_RE.sub('', txt)
    txt = unicodedata.normalize('NFKD', txt)
    txt = ''.join(ch for ch in txt if not unicodedata.combining(ch))
    return ' '.join(txt.lower().split())


def _clave_orden_paso(step_num):
    """Clave de orden natural para pasos ('1' < '2' < '2.2' < '10')."""
    txt = _clean_str(step_num, max_len=20)
    if not txt:
        return ((1, ''),)
    tokens = re.findall(r'\d+|[^\d]+', txt)
    clave = []
    for tok in tokens:
        if tok.isdecimal():
            clave.append((0, int(tok)))
        else:
            clave.append((1, tok.lower()))
    return tuple(clave)


def formatear_rangos_pasos(pasos):
    """Ordena naturalmente pasos y compacta corridas de >=3 enteros consecutivos ('2–7, 12, 16')."""
    unicos = []
    vistos = set()
    for p in pasos or []:
        txt = _clean_str(p, max_len=16)
        if not txt or txt in vistos:
            continue
        vistos.add(txt)
        unicos.append(txt)
    unicos.sort(key=_clave_orden_paso)

    partes = []
    corrida = []

    def _vaciar_corrida():
        if not corrida:
            return
        if len(corrida) >= 3:
            partes.append(f'{corrida[0]}–{corrida[-1]}')
        else:
            for val in corrida:
                partes.append(str(val))
        corrida.clear()

    for txt in unicos:
        if re.fullmatch(r'\d+', txt):
            val = int(txt)
            if corrida and val == corrida[-1]:
                continue
            if not corrida or val == corrida[-1] + 1:
                corrida.append(val)
            else:
                _vaciar_corrida()
                corrida.append(val)
        else:
            _vaciar_corrida()
            partes.append(txt)
    _vaciar_corrida()
    return ', '.join(partes)


def actividades_sin_responsable(flujograma):
    """Devuelve nodos actividad ('rounded'/'rect') del flujograma sin responsables."""
    nodes = (flujograma or {}).get('nodes') or []
    ordenados = sorted(
        nodes,
        key=lambda n: (float(n.get('y', 0) or 0), float(n.get('x', 0) or 0)),
    )
    faltantes = []
    for n in ordenados:
        if (n.get('shape') or 'rounded') not in _SHAPES_ACTIVIDAD_DPR:
            continue
        resps = [r for r in (n.get('responsables') or []) if _clean_str(r, max_len=200)]
        if not resps:
            faltantes.append(n)
    return faltantes


def construir_responsables_desde_flujograma(flujograma):
    """Agrupa pasos asignados por cargo único en Formato B compacto."""
    nodes = (flujograma or {}).get('nodes') or []
    ordenados = sorted(
        nodes,
        key=lambda n: (
            0 if _clean_str(n.get('step_num'), max_len=16) else 1,
            _clave_orden_paso(n.get('step_num') or ''),
            float(n.get('y', 0) or 0),
            float(n.get('x', 0) or 0),
        ),
    )
    grupos = {}
    orden_claves = []
    for n in ordenados:
        resps = n.get('responsables') or []
        if not resps:
            continue
        step = _clean_str(n.get('step_num'), max_len=16)
        for raw_rol in resps:
            rol = _clean_str(raw_rol, max_len=200)
            clave = _normalizar_clave_cargo(rol)
            if not clave:
                continue
            if clave not in grupos:
                grupos[clave] = {'nombre': rol, 'pasos': []}
                orden_claves.append(clave)
            else:
                if _SIGLA_FINAL_RE.search(rol) and not _SIGLA_FINAL_RE.search(grupos[clave]['nombre']):
                    grupos[clave]['nombre'] = rol
            if step and step not in grupos[clave]['pasos']:
                grupos[clave]['pasos'].append(step)

    salida = []
    for clave in orden_claves:
        entry = grupos[clave]
        nombre_base = entry['nombre']
        sigla = extraer_sigla_responsable(nombre_base)
        if _SIGLA_FINAL_RE.search(nombre_base):
            nombre_con_sigla = nombre_base
        elif sigla:
            nombre_con_sigla = f'{nombre_base} ({sigla})'
        else:
            nombre_con_sigla = nombre_base
        pasos_ord = sorted(entry['pasos'], key=_clave_orden_paso)
        rangos = formatear_rangos_pasos(pasos_ord)
        if pasos_ord:
            prefijo = 'paso' if len(pasos_ord) == 1 else 'pasos'
            texto = f'{nombre_con_sigla}: {prefijo} {rangos}'
        else:
            texto = nombre_con_sigla
        salida.append({
            'nombre': nombre_con_sigla,
            'clave': clave,
            'sigla': sigla,
            'pasos': pasos_ord,
            'rangos': rangos,
            'texto': texto,
        })
    return salida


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


def _normalizar_nivel_riesgo_dpr(valor):
    """Normaliza el nivel de riesgo DPR a ``BAJO|MEDIANO|ALTO|EXTREMO``."""
    raw = _clean_str(valor, max_len=20).upper()
    if raw == 'MODERADO':
        return 'MEDIANO'
    if raw in NIVELES_RIESGO_DPR:
        return raw
    return 'MEDIANO'


def _normalizar_items_foda_dpr(raw_items, allowed_clasificaciones, default_clasificacion, con_nivel=False):
    """Normaliza ítems de Riesgos (nivel + D/A) u Oportunidades (O) preservando IDs."""
    if not isinstance(raw_items, list):
        return []
    salida = []
    vistos = set()
    for item in raw_items[:30]:
        if isinstance(item, dict):
            desc = _clean_str(item.get('descripcion'), max_len=800)
            clasif = _clean_str(item.get('clasificacion'), max_len=5).upper()
            raw_id = _clean_str(item.get('id'), max_len=40)
            raw_nivel = item.get('nivel') or item.get('severidad')
        else:
            desc = _clean_str(item, max_len=800)
            clasif = default_clasificacion
            raw_id = ''
            raw_nivel = ''
        if not desc:
            continue
        if clasif not in allowed_clasificaciones:
            clasif = default_clasificacion
        item_id = ''.join(ch for ch in raw_id if ch.isalnum() or ch in ('-', '_'))[:40]
        if not item_id or item_id in vistos:
            item_id = uuid.uuid4().hex[:12]
        vistos.add(item_id)
        entry = {
            'id': item_id,
            'descripcion': desc,
            'clasificacion': clasif,
        }
        if con_nivel:
            entry['nivel'] = _normalizar_nivel_riesgo_dpr(raw_nivel)
        salida.append(entry)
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
        'cargos_afectados': [],
        'riesgos': [],
        'oportunidades': [],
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


def validar_datos_dpr(
    raw,
    parcial=False,
    exigir_riesgos_oportunidades=True,
    exigir_responsables_actividades=True,
):
    """Valida y normaliza el JSON ``datos_dpr`` del DPR.

    Devuelve ``(datos_limpios, errores)``. Cuando ``parcial=True`` (borrador)
    tolera campos textuales obligatorios vacíos; al enviar (``parcial=False``)
    exige dueño, objetivo general, alcance, salidas, receptores, al menos una
    figura en el flujograma y, salvo adecuación diferida, al menos un riesgo y
    una oportunidad para la Matriz FODA.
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
    cargos_afectados = _clean_str_list(
        raw.get('cargos_afectados'), max_items=80, max_item_len=200,
    )
    riesgos = _normalizar_items_foda_dpr(
        raw.get('riesgos'), CLASIFICACIONES_RIESGO_DPR, 'D', con_nivel=True,
    )
    oportunidades = _normalizar_items_foda_dpr(
        raw.get('oportunidades'), CLASIFICACIONES_OPORTUNIDAD_DPR, 'O',
    )
    info_extra = _clean_str_list(
        raw.get('informacion_documentada_extra'), max_items=40, max_item_len=1500,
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

    if construir_responsables_desde_flujograma(flujograma):
        responsables_proceso = []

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
        elif exigir_responsables_actividades:
            faltantes = actividades_sin_responsable(flujograma)
            if faltantes:
                etiquetas = []
                for nodo in faltantes[:6]:
                    step_lbl = _clean_str(nodo.get('step_num'), max_len=16)
                    txt_corto = ' '.join(_clean_str(nodo.get('text'), max_len=60).split())
                    if len(txt_corto) > 36:
                        txt_corto = txt_corto[:35].rstrip() + '…'
                    if step_lbl and txt_corto:
                        etiquetas.append(f'Paso {step_lbl} ({txt_corto})')
                    elif step_lbl:
                        etiquetas.append(f'Paso {step_lbl}')
                    else:
                        etiquetas.append(txt_corto or 'Actividad sin texto')
                if len(faltantes) > 6:
                    etiquetas.append(f'+{len(faltantes) - 6} más')
                errores.append(
                    f'Faltan responsables por enlazar en el flujograma para '
                    f'{len(faltantes)} actividad(es): {", ".join(etiquetas)}.'
                )
        if exigir_riesgos_oportunidades:
            if not riesgos:
                errores.append(
                    'Debe registrar al menos un Riesgo del proceso (Debilidad o Amenaza) '
                    'en la Sección 3.'
                )
            if not oportunidades:
                errores.append(
                    'Debe registrar al menos una Oportunidad del proceso en la Sección 3.'
                )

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
        'cargos_afectados': cargos_afectados,
        'riesgos': riesgos,
        'oportunidades': oportunidades,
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
    if (
        not firmas.get('elaborado_nombre')
        and not firmas.get('elaborado_cargo')
        and getattr(documento, 'propietario_id', None)
    ):
        firmas['elaborado_nombre'] = _nombre_usuario(documento.propietario)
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
                items.append(txt)
    for extra in (datos_dpr or {}).get('informacion_documentada_extra') or []:
        txt = _clean_str(extra, 1500)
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
                'tiene_formula_compuesta': ind.tiene_formula_compuesta,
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
                'tiene_formula_compuesta': ind.tiene_formula_compuesta,
                'unidad': ind.unidad,
                'frecuencia': freq_map.get(freq_k, freq_k.capitalize()),
                'responsable': v.get('responsable_override') or ind.responsable_cargo,
                'meta_display': ind.meta_display(),
            })
    return filas


def dpr_pendiente_riesgos_oportunidades(documento_o_datos):
    """Indica si un DPR digital aún requiere completar Riesgos u Oportunidades."""
    if documento_o_datos is None:
        return False
    if isinstance(documento_o_datos, dict):
        datos = documento_o_datos
    else:
        if getattr(documento_o_datos, 'tipo_id', None) != TIPO_DPR:
            return False
        datos = getattr(documento_o_datos, 'datos_dpr', None)
        if not isinstance(datos, dict) or not datos:
            return False
    return not (bool(datos.get('riesgos')) and bool(datos.get('oportunidades')))


def _aplicar_severidad_inicial_dpr(analisis, mapa_factor_nivel):
    """Preasigna severidad en EvaluacionRiesgo desde el nivel DPR si no tiene P×I manual."""
    from ..models import EvaluacionRiesgo

    if not mapa_factor_nivel:
        return False
    actualizar = []
    qs = EvaluacionRiesgo.objects.filter(
        analisis=analisis,
        factor_id__in=list(mapa_factor_nivel.keys()),
        probabilidad__isnull=True,
        impacto__isnull=True,
    )
    for ev in qs:
        severidad_target = NIVEL_DPR_A_SEVERIDAD_CTX.get(mapa_factor_nivel.get(ev.factor_id))
        if severidad_target and ev.severidad != severidad_target:
            ev.severidad = severidad_target
            actualizar.append(ev)
    if not actualizar:
        return False
    EvaluacionRiesgo.objects.bulk_update(actualizar, ['severidad'])
    return True


def _upsert_factores_dpr(analisis, documento, datos_dpr, actor):
    """Inserta o actualiza ``FactorContexto(herramienta='dpr')`` de ``documento`` y devuelve sus IDs."""
    from ..models import FactorContexto

    datos = datos_dpr if isinstance(datos_dpr, dict) else (documento.datos_dpr or {})
    if not isinstance(datos, dict):
        return set(), False, {}

    riesgos = _normalizar_items_foda_dpr(
        datos.get('riesgos'), CLASIFICACIONES_RIESGO_DPR, 'D', con_nivel=True,
    )
    oportunidades = _normalizar_items_foda_dpr(
        datos.get('oportunidades'), CLASIFICACIONES_OPORTUNIDAD_DPR, 'O',
    )
    if not riesgos and not oportunidades:
        return set(), False, {}

    existentes = {
        f.origen_dpr_item_id: f
        for f in FactorContexto.objects.filter(
            analisis=analisis, herramienta='dpr', origen_dpr=documento,
        )
        if f.origen_dpr_item_id
    }
    ids_conservados = set()
    mapa_factor_nivel = {}
    orden_actual = 0

    for dimension, item in [('riesgo', r) for r in riesgos] + [('oportunidad', o) for o in oportunidades]:
        orden_actual += 1
        item_id = item['id']
        descripcion_foda = f"[{documento.codigo}] {item['descripcion']}"
        factor = existentes.get(item_id)
        if factor is not None:
            factor.dimension = dimension
            factor.clasificacion = item['clasificacion']
            factor.descripcion = descripcion_foda
            factor.orden = orden_actual
            factor.origen_departamento = documento.departamento
            if actor is not None:
                factor.actualizado_por = actor
            factor.save(update_fields=[
                'dimension', 'clasificacion', 'descripcion', 'orden',
                'origen_departamento', 'actualizado_por', 'actualizado',
            ])
            factor_id = factor.id
        else:
            creado = FactorContexto.objects.create(
                analisis=analisis,
                herramienta='dpr',
                dimension=dimension,
                clasificacion=item['clasificacion'],
                descripcion=descripcion_foda,
                orden=orden_actual,
                creado_por=actor,
                actualizado_por=actor,
                origen_dpr=documento,
                origen_dpr_item_id=item_id,
                origen_departamento=documento.departamento,
            )
            factor_id = creado.id
        ids_conservados.add(factor_id)
        if dimension == 'riesgo' and item.get('nivel'):
            mapa_factor_nivel[factor_id] = item['nivel']
    return ids_conservados, True, mapa_factor_nivel


def sincronizar_riesgos_oportunidades_dpr(documento, datos_dpr=None, usuario=None, anio=None):
    """Sincroniza los Riesgos (D/A) y Oportunidades (O) del DPR hacia la Matriz FODA del depto.

    Crea o actualiza ``FactorContexto(herramienta='dpr')`` en el ``AnalisisContextoAnual``
    departamental del año indicado sin destruir factores creados manualmente en Porter/PESTEL.
    Si el análisis del año ya estuviese ``aprobado``, no lo muta silenciosamente.
    """
    from ..models import AnalisisContextoAnual, FactorContexto
    from .contexto_estrategico import (
        invalidar_archivos,
        obtener_o_crear_analisis,
        sincronizar_riesgos_y_planes,
    )

    if not documento or documento.tipo_id != TIPO_DPR or not documento.departamento_id:
        return None
    datos = datos_dpr if isinstance(datos_dpr, dict) else (documento.datos_dpr or {})
    if not isinstance(datos, dict):
        return None

    riesgos = _normalizar_items_foda_dpr(
        datos.get('riesgos'), CLASIFICACIONES_RIESGO_DPR, 'D', con_nivel=True,
    )
    oportunidades = _normalizar_items_foda_dpr(
        datos.get('oportunidades'), CLASIFICACIONES_OPORTUNIDAD_DPR, 'O',
    )
    if not riesgos and not oportunidades and not FactorContexto.objects.filter(
        origen_dpr=documento,
    ).exists():
        return None

    anio_target = int(anio or timezone.localdate().year)
    actor = usuario or getattr(documento, 'propietario', None)

    with transaction.atomic():
        analisis, _ = obtener_o_crear_analisis(
            documento.departamento, anio_target, usuario=actor,
        )
        analisis = AnalisisContextoAnual.objects.select_for_update().get(pk=analisis.pk)
        if analisis.estado == 'aprobado':
            logger.info(
                'Contexto %s (%s) aprobado: se omite resincronización automática desde DPR %s.',
                documento.departamento.codigo, anio_target, documento.codigo,
            )
            return analisis

        ids_conservados, _, mapa_factor_nivel = _upsert_factores_dpr(
            analisis, documento, datos, actor,
        )
        FactorContexto.objects.filter(
            analisis=analisis, herramienta='dpr', origen_dpr=documento,
        ).exclude(id__in=ids_conservados).delete()

        sincronizar_riesgos_y_planes(analisis)
        if _aplicar_severidad_inicial_dpr(analisis, mapa_factor_nivel):
            sincronizar_riesgos_y_planes(analisis)
        if actor is not None:
            analisis.actualizado_por = actor
            analisis.save(update_fields=['actualizado_por', 'actualizado'])
        invalidar_archivos(analisis)
        return analisis


def sincronizar_dprs_activos_analisis(analisis, usuario=None):
    """Sincroniza todos los DPR activos del departamento hacia el ``AnalisisContextoAnual`` dado."""
    from ..models import AnalisisContextoAnual, Documento, FactorContexto
    from .contexto_estrategico import invalidar_archivos, sincronizar_riesgos_y_planes

    if not analisis or not getattr(analisis, 'pk', None):
        raise ValueError('Análisis de contexto inválido.')
    if getattr(analisis, 'ambito', 'departamental') != 'departamental':
        raise ValueError('La sincronización de DPRs activos solo aplica a análisis departamentales.')

    dprs = list(
        Documento.objects.filter(
            tipo_id=TIPO_DPR,
            departamento_id=analisis.departamento_id,
            estado='activo',
        )
        .exclude(datos_dpr__isnull=True)
        .select_related('departamento', 'propietario')
        .order_by('codigo', 'id')
    )

    with transaction.atomic():
        analisis_lock = AnalisisContextoAnual.objects.select_for_update().get(pk=analisis.pk)
        if analisis_lock.estado == 'aprobado':
            raise PermissionError(
                'El análisis está aprobado; devuélvelo a borrador antes de sincronizar DPRs.',
            )

        ids_conservados_totales = set()
        mapa_factor_nivel_total = {}
        dprs_procesados = 0
        for doc in dprs:
            actor = usuario or getattr(doc, 'propietario', None)
            ids_doc, tuvo_items, mapa_doc = _upsert_factores_dpr(
                analisis_lock, doc, doc.datos_dpr, actor,
            )
            if tuvo_items:
                dprs_procesados += 1
                ids_conservados_totales |= ids_doc
                mapa_factor_nivel_total.update(mapa_doc)

        borrados, _ = (
            FactorContexto.objects.filter(
                analisis=analisis_lock,
                herramienta='dpr',
            )
            .exclude(id__in=ids_conservados_totales)
            .delete()
        )
        if dprs_procesados > 0 or borrados > 0:
            sincronizar_riesgos_y_planes(analisis_lock)
            if _aplicar_severidad_inicial_dpr(analisis_lock, mapa_factor_nivel_total):
                sincronizar_riesgos_y_planes(analisis_lock)
            if usuario is not None:
                analisis_lock.actualizado_por = usuario
                analisis_lock.save(update_fields=['actualizado_por', 'actualizado'])
            invalidar_archivos(analisis_lock)

    return {
        'dprs_procesados': dprs_procesados,
        'factores_sincronizados': len(ids_conservados_totales),
    }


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
        else '—'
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
        'responsables_vinculados': construir_responsables_desde_flujograma(
            datos.get('flujograma') or esquema_flujograma_inicial()
        ),
        'responsables_proceso': datos.get('responsables_proceso') or [],
        'salidas_proceso': datos.get('salidas_proceso') or '',
        'receptores_proceso': datos.get('receptores_proceso') or '',
        'recursos': datos.get('recursos') or '',
        'riesgos': list(datos.get('riesgos') or []),
        'oportunidades': list(datos.get('oportunidades') or []),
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


def serializar_indicador(ind, *, puede_editar=None):
    """Representación JSON homogénea de ``Indicador`` para APIs y autocompletado DPR."""
    dprs_codigos = []
    usos_cache = getattr(ind, '_prefetched_objects_cache', {}).get('usos_dpr')
    if usos_cache is not None:
        dprs_codigos = sorted({
            u.documento.codigo for u in usos_cache if getattr(u, 'documento', None)
        })
    usos_count = getattr(ind, 'usos_count', None)
    if usos_count is None and usos_cache is not None:
        usos_count = len(usos_cache)
    data = {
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
        'config_formula': ind.config_formula or {},
        'tiene_formula_compuesta': ind.tiene_formula_compuesta,
        'unidad': ind.unidad,
        'meta_operador': ind.meta_operador,
        'meta_valor': str(ind.meta_valor) if ind.meta_valor is not None else '',
        'meta_valor_max': str(ind.meta_valor_max) if ind.meta_valor_max is not None else '',
        'umbral_amarillo': str(ind.umbral_amarillo) if ind.umbral_amarillo is not None else '',
        'umbral_amarillo_max': str(ind.umbral_amarillo_max) if ind.umbral_amarillo_max is not None else '',
        'areas_medicion': ind.normalizar_areas_medicion(ind.areas_medicion),
        'nombres_areas': ind.nombres_areas_medicion(),
        'meta_display': ind.meta_display(),
        'frecuencia': ind.frecuencia,
        'frecuencia_display': ind.get_frecuencia_display(),
        'responsable_cargo': ind.responsable_cargo,
        'usos_count': usos_count,
        'dprs_codigos': dprs_codigos,
    }
    if puede_editar is not None:
        data['puede_editar'] = bool(puede_editar)
    return data
