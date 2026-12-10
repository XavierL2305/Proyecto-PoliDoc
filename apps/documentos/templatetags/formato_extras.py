from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe
import json
import re

register = template.Library()


# Códigos tipo TI-FOR-001, TI-PRG-002, SGC-FOR-001, DPR-001
CODIGO_DOCUMENTO = r'[A-Z]{2,6}(?:-[A-Z]{2,6})?-\d{2,4}'


@register.simple_tag(name='resaltar')
def resaltar(texto, palabras_clave=None):
    """Resalta en negrita códigos y palabras clave de forma segura.

    Escapa el HTML del texto antes de insertar las etiquetas <strong>, por lo
    que es seguro aunque el contenido provenga de la IA.
    """
    if not texto:
        return ''

    texto = escape(str(texto))

    terminos = [CODIGO_DOCUMENTO]
    if palabras_clave:
        claves = sorted(
            {str(k).strip() for k in palabras_clave if str(k).strip()},
            key=len, reverse=True,
        )
        for clave in claves:
            terminos.append(re.escape(escape(clave)))

    patron = re.compile(
        r'(?<![\w-])(' + '|'.join(terminos) + r')(?![\w-])',
        re.IGNORECASE,
    )
    return mark_safe(patron.sub(r'<strong>\1</strong>', texto))


@register.filter(name='get_item')
def get_item(dictionary, key):
    """Retrieve a value from a dictionary by key."""
    if isinstance(dictionary, dict):
        return dictionary.get(key, '')
    return ''


@register.filter(name='to_json')
def to_json(value):
    """Serialize a value to JSON string for safe use in <script> tags."""
    try:
        return (
            json.dumps(value, ensure_ascii=False)
            .replace('<', '\\u003c')
            .replace('>', '\\u003e')
            .replace('&', '\\u0026')
        )
    except (TypeError, ValueError):
        return '[]'


@register.filter(name='entero_seguro')
def entero_seguro(value):
    """Convierte a entero no negativo para uso seguro como literal numérico JS."""
    if isinstance(value, bool):
        return 0
    try:
        num = int(value)
    except (TypeError, ValueError):
        return 0
    return num if num >= 0 else 0


@register.filter(name='opt_valor')
def opt_valor(option):
    """Extract valor from an option dict, or return the string itself."""
    if isinstance(option, dict):
        return option.get('valor', option.get('label', ''))
    return option


@register.filter(name='opt_etiqueta')
def opt_etiqueta(option):
    """Extract etiqueta from an option dict, or return the string itself."""
    if isinstance(option, dict):
        return option.get('etiqueta', option.get('label', option.get('valor', '')))
    return option


@register.filter(name='opt_cell')
def opt_cell(option):
    """Extract celda from an option dict."""
    if isinstance(option, dict):
        return option.get('celda', '')
    return ''


@register.filter(name='opt_shape')
def opt_shape(option):
    """Extract shape from an option dict."""
    if isinstance(option, dict):
        return option.get('shape', '')
    return ''


@register.filter(name='a_lista')
def a_lista(value):
    """Normaliza a lista: un string pasa a [string] (evita iterar por carácter)."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value else []
    return value


def _nombre_completo(user):
    if not user:
        return ''
    try:
        return user.get_full_name() or ''
    except Exception:  # noqa: BLE001 - usuarios sin perfil en test
        return ''


def _campo_visible_en_edicion(campo, user, permitir_nombre_manual=True):
    """True si el campo debe mostrarse cuando se llena el formulario."""
    if campo.origen == 'usuario':
        return True
    if campo.origen == 'nombre_solicitante':
        if not _nombre_completo(user) and permitir_nombre_manual is not False:
            return True
    return False


@register.simple_tag(takes_context=True, name='campo_visible_edicion')
def campo_visible_edicion(context, campo):
    """True si el campo debe renderizarse al llenar el formulario."""
    if not campo:
        return False
    if context.get('read_only'):
        return True
    return _campo_visible_en_edicion(
        campo,
        getattr(context.get('request'), 'user', None),
        context.get('permitir_nombre_manual'),
    )


@register.simple_tag(takes_context=True, name='seccion_visible_edicion')
def seccion_visible_edicion(context, seccion):
    """True si la sección tiene algún campo visible al llenar el formulario."""
    if context.get('read_only'):
        return True
    if not seccion:
        return False
    user = getattr(context.get('request'), 'user', None)
    permitir = context.get('permitir_nombre_manual')
    return any(
        _campo_visible_en_edicion(c, user, permitir)
        for c in seccion.campos.all()
    )


@register.filter(name='etiqueta_opcion')
def etiqueta_opcion(valor, opciones):
    """Etiqueta legible de un valor (preserva '0'; devuelve '—' si está vacío)."""
    if valor is None or valor == '':
        return '—'
    texto = str(valor).strip()
    if texto == '':
        return '—'
    for opt in (opciones or []):
        if isinstance(opt, dict):
            opt_val = str(opt.get('valor', opt.get('label', ''))).strip()
            if opt_val == texto or opt_val.lower() == texto.lower():
                return str(opt.get('etiqueta', opt.get('label', opt_val)))
    return texto


@register.filter(name='etiqueta_celda_tabla')
def etiqueta_celda_tabla(fila, col):
    """Valor legible de una celda de tabla en modo solo lectura."""
    if not isinstance(fila, dict) or not isinstance(col, dict):
        return ''
    valor = fila.get(col.get('clave', ''))
    if valor is None or valor == '':
        return ''
    tipo = str(col.get('tipo') or '').strip().lower()
    if tipo == 'si_no':
        if valor is True:
            return 'Sí'
        if valor is False:
            return 'No'
        low = str(valor).strip().lower()
        if low in ('si', 'sí', 's', '1', 'true', 'x'):
            return 'Sí'
        if low in ('no', 'n', '0', 'false'):
            return 'No'
    if tipo in ('select', 'marca_opciones'):
        return etiqueta_opcion(valor, col.get('opciones'))
    return str(valor)


@register.filter(name='modo_excel_tabla')
def modo_excel_tabla(respuestas, clave):
    """Retorna 'valor' o 'punto' para una tabla ``matriz_puntos`` guardada."""
    if not isinstance(respuestas, dict) or not clave:
        return 'punto'
    raw = str(respuestas.get(f'{clave}__modo_excel') or '').strip().lower()
    return 'valor' if raw == 'valor' else 'punto'


@register.filter(name='sugerencias_campo')
def sugerencias_campo(sugerencias_recientes, clave):
    """Retorna el dict de sugerencias recientes por columna para ``clave``."""
    if not isinstance(sugerencias_recientes, dict) or not clave:
        return {}
    val = sugerencias_recientes.get(clave)
    return val if isinstance(val, dict) else {}


@register.simple_tag(takes_context=True, name='formato_visible_edicion')
def formato_visible_edicion(context, formato):
    """True si el Formato aporta algún campo visible al llenar el formulario."""
    if not formato:
        return False
    if context.get('read_only'):
        return True
    return any(
        seccion_visible_edicion(context, s)
        for s in formato.get_secciones()
    )
