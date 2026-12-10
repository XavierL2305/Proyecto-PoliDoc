"""
Servicio de exportación SGC-FOR-005: genera XLSX a partir de la plantilla
rellenando celdas y rellenando formas de checkbox.
"""
import copy
from datetime import date, datetime
import io
import logging
import math
import os
import re
import tempfile
import textwrap
import zipfile

from lxml import etree

from .validadores_campos import (
    extraer_numero_banda,
    resolver_modo_excel_matriz,
)

logger = logging.getLogger(__name__)

NS = {
    'xdr': 'http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing',
    'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
    's': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
}

#: Ajustes puntuales por formato que no caben en el modelo actual (evita
#: migraciones por un puñado de flags). Claves soportadas:
#:
#: * ``rotulo_en_celda``: al escribir texto/fecha/bloque se conserva el rótulo
#:   que trae la plantilla ("Nombre y Apellido:") y se le concatena el valor.
#: * ``fecha_dma``: las fechas se escriben como ``dd/mm/aaaa`` (oficial).
#: * ``pdf_sin_ajuste``: el PDF usa el pageSetup de la plantilla (no se
#:   fuerza fitToWidth ni área de impresión); solo se ocultan hojas aux.
#: * ``pdf_rango_dinamico``: acota el rango de impresión y poda filas vacías
#:   finales al exportar PDF (p. ej. ``FS-FOR-028`` con 3.196 filas).
#: * ``pdf_fit_height``: número de páginas de alto para ``fitToHeight`` en PDF
#:   (``0`` = automático; ``2`` evita páginas en blanco en ``FS-FOR-004``/``SNd-FOR-005``).
#: * ``hoja_datos``: nombre de la pestaña a editar/imprimir cuando no es la 1.ª.
#: * ``pdf_area_fija``: rango fijo (p. ej. ``'A1:H32'``) para ocultar tablas
#:   auxiliares laterales o boletas duplicadas al generar PDF.
#: * ``limpiar_celdas``: lista de celdas/rangos a vaciar antes de escribir.
#: * ``reemplazos_formulas``: mapa ``{celda_ref: (viejo, nuevo)}`` para
#:   corregir subcadenas puntuales en fórmulas no compartidas ni matriciales.
#: * ``merges_extra``: lista de rangos (p. ej. ``'B47:C47'``) a combinar en
#:   la hoja de datos antes de escribir celdas.
#: * ``celdas_ajuste_wrap``: lista de pares ``(ref, altura_min)`` para activar
#:   ``wrapText`` y asegurar altura mínima en rótulos estrechos (p. ej. ``A47``).
AJUSTES_FORMATO = {
    'SGC-FOR-017': {
        'rotulo_en_celda': True,
        'fecha_dma': True,
        'pdf_sin_ajuste': True,
    },
    'SNd-FOR-001': {'fecha_dma': True},
    'SNd-FOR-005': {'fecha_dma': True, 'pdf_fit_height': 2},
    'FS-FOR-001': {'fecha_dma': True, 'rotulo_en_celda': True},
    'FS-FOR-002': {'fecha_dma': True},
    'FS-FOR-032': {'rotulo_en_celda': True},
    'FS-FOR-004': {'rotulo_en_celda': True, 'fecha_dma': True, 'pdf_fit_height': 2},
    'FS-FOR-005': {'fecha_dma': True},
    'FS-FOR-028': {
        'fecha_dma': True,
        'pdf_rango_dinamico': True,
        'pdf_fila_min': 20,
    },
    # Lote 4: formatos tabulares
    'FS-FOR-014': {
        'rotulo_en_celda': True,
        'pdf_rango_dinamico': True,
        'pdf_fila_min': 12,
    },
    'FS-FOR-021': {
        'fecha_dma': True,
        'pdf_area_fija': 'A1:O41',
    },
    'FS-FOR-027': {
        'hoja_datos': 'REQUISITOS DE LAS PARTES INTERE',
    },
    'FS-FOR-010': {
        'fecha_dma': True,
    },
    'FS-FOR-007': {
        'pdf_area_fija': 'A1:AD14',
    },
    # Lote 5: formatos con fórmulas
    'FS-FOR-003': {},
    'FS-FOR-031': {
        'rotulo_en_celda': True,
    },
    'FS-FOR-006': {
        'fecha_dma': True,
        'rotulo_en_celda': True,
        'pdf_area_fija': 'A1:H32',
        'pdf_fit_height': 1,
        'limpiar_celdas': ['D10', 'H12:H16'],
        'merges_extra': ['A31:C31', 'E31:F31'],
        'reemplazos_formulas': {
            'A12': (
                'VLOOKUP($D$10,anexo!A1:B7,2,TRUE)',
                'VLOOKUP($D$10,anexo!A3:B12,2,FALSE)',
            ),
        },
    },
    'FS-FOR-008': {
        'fecha_dma': True,
        'rotulo_en_celda': True,
        'pdf_fit_height': 1,
    },
    'FS-FOR-009': {
        'hoja_datos': 'FS-FOR-009',
        'fecha_dma': True,
        'pdf_area_fija': 'A1:G47',
        'pdf_fit_height': 1,
        'limpiar_celdas': ['B31:F31'],
        'merges_extra': ['B47:C47', 'E47:G47'],
        'celdas_ajuste_wrap': [('A47', 30), ('D47', 30)],
    },
    'FS-FOR-019': {
        'fecha_dma': True,
        'rotulo_en_celda': True,
        'pdf_area_fija': 'A1:G29',
        'merges_extra': ['A29:C29', 'D29:G29'],
    },
    # Lote 6: formatos operativos
    'FS-FOR-011': {
        'rotulo_en_celda': True,
        'limpiar_celdas': ['Q10', 'Q23'],
        'pdf_fit_height': 1,
        'merges_extra': ['A9:E9'],
    },
    'FS-FOR-012': {
        'rotulo_en_celda': True,
        'limpiar_celdas': ['Q10', 'Q24'],
        'pdf_fit_height': 1,
        'merges_extra': ['B8:F8', 'A9:E9', 'A22:E22'],
    },
    'FS-FOR-013': {
        'rotulo_en_celda': True,
        'limpiar_celdas': ['Q10', 'Q24'],
        'pdf_fit_height': 1,
        'merges_extra': ['B8:F8', 'A9:E9', 'A23:E23'],
    },
    'FS-FOR-015': {
        'fecha_dma': True,
        'pdf_fit_height': 1,
        'merges_extra': ['A65:D65', 'F65:I65'],
    },
    'FS-FOR-017': {
        'hoja_datos': 'FS-FOR-017',
        'fecha_dma': True,
        'rotulo_en_celda': True,
        'pdf_fit_height': 1,
        'merges_extra': [
            'D40:E40', 'D41:E41', 'G40:H40', 'G41:H41',
            'J40:K40', 'J41:K41', 'J45:K45', 'J46:K46',
        ],
    },
    'FS-FOR-018': {
        'hoja_datos': 'FS-FOR-018',
        'fecha_dma': True,
        'pdf_area_fija': 'A1:J57',
        'pdf_fit_height': 1,
        'limpiar_celdas': ['I8'],
        'merges_extra': [
            'E52:F52', 'E53:F53', 'E56:F56', 'E57:F57',
            'I52:J52', 'I53:J53', 'I56:J56', 'I57:J57',
        ],
        'celdas_ajuste_wrap': [
            ('D52', 30), ('D53', 30), ('H52', 30), ('H53', 30),
            ('E52', 30), ('E53', 30), ('E56', 30), ('E57', 30),
            ('I52', 30), ('I53', 30), ('I56', 30), ('I57', 30),
        ],
    },
}


def _ajuste(formato, clave):
    """¿El formato declara el ajuste ``clave`` en :data:`AJUSTES_FORMATO`?"""
    codigo = str(getattr(formato, 'codigo', '') or '')
    return bool((AJUSTES_FORMATO.get(codigo) or {}).get(clave))


def _ajuste_valor(formato, clave, default=None):
    """Valor declarado para ``clave`` en :data:`AJUSTES_FORMATO`."""
    codigo = str(getattr(formato, 'codigo', '') or '')
    return (AJUSTES_FORMATO.get(codigo) or {}).get(clave, default)


def _fecha_dma(valor):
    """Fecha → ``dd/mm/aaaa``; conserva el texto si no se reconoce."""
    if isinstance(valor, (datetime, date)):
        return valor.strftime('%d/%m/%Y')
    texto = str(valor).strip()
    for plantilla in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%Y/%m/%d'):
        try:
            return datetime.strptime(texto, plantilla).strftime('%d/%m/%Y')
        except ValueError:
            continue
    return texto


def _col_to_idx(col_str):
    """Convert column letter to 0-based index. 'A' -> 0, 'Z' -> 25, 'AA' -> 26."""
    result = 0
    for ch in col_str.upper():
        result = result * 26 + (ord(ch) - 64)
    return result - 1


def _cell_col_idx(ref):
    """Extract column index from a cell ref like 'B30' -> 1."""
    col = ''
    for ch in ref:
        if ch.isalpha():
            col += ch
        else:
            break
    return _col_to_idx(col)


def _ref_desplazada(ref, offset):
    """``'A29'`` + 1 → ``'A30'`` (para sellos multilínea)."""
    ref = (ref or '').strip().upper()
    if not offset:
        return ref
    col = ''
    fila = ''
    for ch in ref:
        if ch.isalpha():
            col += ch
        elif ch.isdigit():
            fila += ch
        else:
            break
    if not col or not fila:
        return ref
    return f'{col}{int(fila) + offset}'


def _build_inline_cell(ref, text, style='0'):
    """Build an inlineStr cell element."""
    cell = etree.Element(f'{{{NS["s"]}}}c')
    cell.set('r', ref)
    cell.set('t', 'inlineStr')
    cell.set('s', style)
    is_el = etree.SubElement(cell, f'{{{NS["s"]}}}is')
    t_el = etree.SubElement(is_el, f'{{{NS["s"]}}}t')
    t_el.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
    t_el.text = text
    return cell


def _resolve_shared_strings(zf):
    """Load sharedStrings.xml and return list of strings (incl. rich text)."""
    try:
        ss_xml = zf.read('xl/sharedStrings.xml')
        root = etree.fromstring(ss_xml)
        strings = []
        for si in root.findall(f'{{{NS["s"]}}}si'):
            partes = [t.text for t in si.iter(f'{{{NS["s"]}}}t') if t.text]
            strings.append(''.join(partes))
        return strings
    except Exception:
        return []


def _get_existing_style(sheet_xml, ref):
    """Find existing style index for a cell ref in sheet XML.

    El fallback es ``'0'`` (estilo por defecto de ``cellXfs``): usar un índice
    fijo como ``'15'`` rompía plantillas mínimas, donde ese índice no existe,
    y dejaba el XLSX ilegible con ``openpyxl``.
    """
    for c in sheet_xml.iter(f'{{{NS["s"]}}}c'):
        if c.get('r') == ref:
            return c.get('s', '0')
    return '0'


def _get_existing_label(sheet_xml, ref, shared_strings):
    """Get the existing text content of a cell (ignoring formula cells)."""
    ns_s = NS['s']
    for c in sheet_xml.iter(f'{{{ns_s}}}c'):
        if c.get('r') == ref:
            if c.find(f'{{{ns_s}}}f') is not None:
                return ''
            t = c.get('t')
            if t == 's':
                v = c.find(f'{{{ns_s}}}v')
                if v is not None and v.text:
                    try:
                        idx = int(v.text)
                    except ValueError:
                        return ''
                    if 0 <= idx < len(shared_strings):
                        return shared_strings[idx]
            elif t == 'inlineStr':
                is_el = c.find(f'{{{ns_s}}}is')
                if is_el is not None:
                    partes = [
                        t_el.text for t_el in is_el.iter(f'{{{ns_s}}}t') if t_el.text
                    ]
                    if partes:
                        return ''.join(partes)
            elif t == 'str':
                v = c.find(f'{{{ns_s}}}v')
                if v is not None and v.text:
                    return v.text
    return ''


def _normalizar_ruta_zip(base_dir, target):
    """Normaliza ``Target`` relativo de un ``.rels`` a ruta dentro del ZIP."""
    target = (target or '').strip().lstrip('/')
    if not target:
        return None
    if target.startswith('xl/'):
        return target
    partes = [p for p in (base_dir.rstrip('/') + '/' + target).split('/') if p and p != '.']
    res = []
    for p in partes:
        if p == '..':
            if res:
                res.pop()
        else:
            res.append(p)
    return '/'.join(res)


def _drawing_en_otra_hoja(zf, nombres_zip, sheet_path):
    """True si alguna otra hoja referencia ``xl/drawings/drawing1.xml``."""
    excl = f"xl/worksheets/_rels/{sheet_path.rpartition('/')[2]}.rels"
    for nombre in nombres_zip:
        if (
            nombre.startswith('xl/worksheets/_rels/')
            and nombre.endswith('.rels')
            and nombre != excl
        ):
            try:
                rels = etree.fromstring(zf.read(nombre))
            except Exception:
                continue
            for rel in rels:
                if (rel.get('Type') or '').endswith('/drawing'):
                    cand = _normalizar_ruta_zip('xl/worksheets', rel.get('Target'))
                    if cand == 'xl/drawings/drawing1.xml':
                        return True
    return False


def _resolver_hoja_datos(zf, formato):
    """Resuelve ruta XML, índice 0-based y drawing de la hoja objetivo."""
    ns_s = NS['s']
    hoja_objetivo = str(_ajuste_valor(formato, 'hoja_datos') or '').strip()
    nombres_zip = set(zf.namelist())
    sheet_path = 'xl/worksheets/sheet1.xml'
    hoja_idx = 0
    drawing_path = (
        'xl/drawings/drawing1.xml'
        if 'xl/drawings/drawing1.xml' in nombres_zip
        and not _drawing_en_otra_hoja(zf, nombres_zip, sheet_path)
        else None
    )

    try:
        wb = etree.fromstring(zf.read('xl/workbook.xml'))
        rels = etree.fromstring(zf.read('xl/_rels/workbook.xml.rels'))
    except KeyError:
        return sheet_path, hoja_idx, drawing_path

    rel_map = {
        rel.get('Id'): rel.get('Target')
        for rel in rels
        if rel.get('Id') and rel.get('Target')
    }
    sheets = wb.findall(f'{{{ns_s}}}sheets/{{{ns_s}}}sheet')
    if not sheets:
        return sheet_path, hoja_idx, drawing_path

    elegida_idx = 0
    if hoja_objetivo:
        obj_low = hoja_objetivo.lower()
        exact = None
        ci_match = None
        for idx, sh in enumerate(sheets):
            nombre = sh.get('name') or ''
            if nombre == hoja_objetivo:
                exact = idx
                break
            if ci_match is None and nombre.strip().lower() == obj_low:
                ci_match = idx
        if exact is not None:
            elegida_idx = exact
        elif ci_match is not None:
            elegida_idx = ci_match
        else:
            raise ValueError(
                f'La hoja configurada "{hoja_objetivo}" no existe en la plantilla de {getattr(formato, "codigo", "?")}'
            )

    sh_el = sheets[elegida_idx]
    rid = sh_el.get(
        '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id',
    )
    target = rel_map.get(rid)
    resolved = _normalizar_ruta_zip('xl', target) if target else None
    if resolved and resolved in nombres_zip:
        sheet_path = resolved
        hoja_idx = elegida_idx
    elif hoja_objetivo:
        raise ValueError(
            f'La relación XML de la hoja "{hoja_objetivo}" no apunta a un archivo válido en {getattr(formato, "codigo", "?")}'
        )

    ws_dir, _, ws_file = sheet_path.rpartition('/')
    rels_sheet = f'{ws_dir}/_rels/{ws_file}.rels'
    if rels_sheet in nombres_zip:
        drawing_path = None
        ws_rels = etree.fromstring(zf.read(rels_sheet))
        for rel in ws_rels:
            if (rel.get('Type') or '').endswith('/drawing'):
                cand = _normalizar_ruta_zip(ws_dir, rel.get('Target'))
                if cand and cand in nombres_zip:
                    drawing_path = cand
                    break
    elif hoja_idx != 0 or _drawing_en_otra_hoja(zf, nombres_zip, sheet_path):
        drawing_path = None

    return sheet_path, hoja_idx, drawing_path


def exportar_xlsx(solicitud):
    """Genera XLSX lleno a partir de la plantilla del formato.

    Los campos auto (vigencia, versión, título, operación…) se releen de la
    BD en el momento, no del snapshot guardado en ``solicitud.respuestas``.

    Returns:
        bytes: El contenido XLSX generado.
    """
    from ..models import respuestas_planilla_actual
    from .firmas import firmas_de_solicitud, respuestas_con_sello

    respuestas = respuestas_planilla_actual(solicitud)
    if solicitud.formato:
        respuestas = respuestas_con_sello(
            solicitud.formato, firmas_de_solicitud(solicitud), respuestas,
        )
    return exportar_xlsx_formato(solicitud.formato, respuestas)


def exportar_xlsx_formato(formato, respuestas, para_pdf=False):
    """Genera XLSX lleno dado un ``formato`` y sus ``respuestas``.

    Camino genérico usado también por formatos que NO cuelgan de una
    ``SolicitudCambio`` (p. ej. la planilla SGC-FOR-002 de un lote de
    distribución).

    Args:
        formato: Objeto ``Formato`` con ``plantilla_xlsx`` y campos.
        respuestas: Dict ``{campo.clave: valor}`` ya resuelto.
        para_pdf: Ajusta el libro para imprimir el formulario (hoja activa,
            área de impresión con los gráficos y escala a una página de
            ancho). Se usa solo para generar el PDF; el XLSX descargable
            conserva todas las hojas.

    Returns:
        bytes: El contenido XLSX generado.

    Raises:
        ValueError: Si el formato no tiene plantilla XLSX.
    """
    plantilla = formato.plantilla_xlsx
    if not plantilla:
        raise ValueError('El formato no tiene plantilla XLSX')

    plantilla_path = plantilla.path

    with zipfile.ZipFile(plantilla_path, 'r') as zf_in:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf_out:
            shared_strings = _resolve_shared_strings(zf_in)
            estilos = _EstilosXlsx(zf_in)
            anexos = []
            estado = {}
            hoja_path, hoja_idx, drawing_path = _resolver_hoja_datos(zf_in, formato)

            try:
                sheet1 = _patch_sheet1(
                    zf_in.read(hoja_path),
                    formato, respuestas, shared_strings,
                    estilos=estilos, anexos=anexos, estado=estado,
                )
            except KeyError:
                sheet1 = None

            reemplazos = _quitar_vinculos_externos(zf_in)
            descartar_calc_chain = bool(sheet1) and 'xl/calcChain.xml' in zf_in.namelist()
            if descartar_calc_chain:
                _descartar_calc_chain(zf_in, reemplazos)
            nuevos = {}
            if anexos:
                reemplazos, nuevos = _preparar_anexo(
                    zf_in, formato, anexos, reemplazos,
                    estilo_wrap=estilos.con_wrap('0'),
                )
            rango_impresion = None
            if para_pdf and sheet1 and not _ajuste(formato, 'pdf_sin_ajuste'):
                raiz = etree.fromstring(sheet1)
                rango_impresion = _preparar_pdf_hoja(
                    raiz, zf_in, formato=formato, drawing_path=drawing_path,
                )
                sheet1 = _serializar(raiz)

            if (estado.get('recalcular') or anexos or para_pdf):
                wb_data = reemplazos.get(
                    'xl/workbook.xml', zf_in.read('xl/workbook.xml'),
                )
                wb = etree.fromstring(wb_data)
                if estado.get('recalcular') or anexos:
                    _marcar_recalculo(wb)
                if para_pdf:
                    _preparar_pdf_workbook(wb, rango_impresion, hoja_idx=hoja_idx)
                reemplazos['xl/workbook.xml'] = etree.tostring(
                    wb, xml_declaration=True, encoding='UTF-8',
                    standalone=True,
                )

            for item in zf_in.infolist():
                if item.filename.startswith('xl/externalLinks/'):
                    continue
                if descartar_calc_chain and item.filename == 'xl/calcChain.xml':
                    continue
                data = zf_in.read(item.filename)

                if item.filename == hoja_path and sheet1:
                    data = sheet1

                elif drawing_path and item.filename == drawing_path:
                    data = _patch_drawing1(data, formato, respuestas)

                elif item.filename == 'xl/styles.xml':
                    data = estilos.xml() or data

                elif item.filename in reemplazos:
                    data = reemplazos[item.filename]

                zf_out.writestr(item, data)

            for nombre_archivo, contenido in nuevos.items():
                zf_out.writestr(nombre_archivo, contenido)

        return buf.getvalue()


def _opcion_valor_numerico(campo, valor):
    """Si la opción elegida define ``valor_numerico`` (p. ej. 0, 1, 2), lo retorna."""
    if valor in (None, '') or not campo.opciones:
        return None
    texto = str(valor).strip().lower()
    for opt in campo.opciones:
        if not isinstance(opt, dict):
            continue
        opt_val = opt.get('valor') if ('valor' in opt and opt.get('valor') is not None) else opt.get('etiqueta', opt.get('label', ''))
        if str(opt_val).strip().lower() == texto:
            if opt.get('valor_numerico') is not None:
                return opt.get('valor_numerico')
            return None
    return None


def _limpiar_rango_o_celda(root, item):
    """Limpia una celda (``'D10'``) o rango (``'H12:H16'``) preservando fórmulas."""
    item = str(item or '').strip().upper()
    if not item:
        return
    if ':' in item:
        datos = _parse_rango(item)
        if not datos:
            return
        c1, r1, c2, r2 = datos
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                _limpiar_celda(root, f'{_col_letter(c)}{r}', preservar_formula=True)
    else:
        _limpiar_celda(root, item, preservar_formula=True)


def _limpiar_caches_formulas(root, excluir=None):
    """Elimina caché ``<v>`` y ``t`` en celdas con fórmula, sin tocar ``<f>``."""
    ns = NS['s']
    excluir = excluir or set()
    for c in root.iter(f'{{{ns}}}c'):
        if c.get('r') in excluir:
            continue
        if c.find(f'{{{ns}}}f') is None:
            continue
        for v in list(c.findall(f'{{{ns}}}v')):
            c.remove(v)
        if c.get('t') in ('str', 'e', 'b'):
            c.attrib.pop('t', None)


def _aplicar_bloque_tabla(root, config, filas, *, estilos, anchos, fecha_dma, estado):
    """Escribe un bloque tabular en ``root`` aplicando estilos, merges y limpieza."""
    fila_inicio = config.get('fila_inicio', 36)
    max_filas = (
        config.get('max_filas')
        or len(config.get('filas_fijas') or [])
        or 6
    )
    columnas = config.get('columnas', [])

    fila_estilo = config.get('estilo_fila')
    if fila_estilo:
        cols_estilo = _columnas_estilos_fila(root, fila_estilo, config)
        forzar_estilo = bool(config.get('estilo_fila_forzar'))
        existentes_estilo = {
            c.get('r'): c for c in root.iter(f'{{{NS["s"]}}}c')
        }
        for i in range(max_filas):
            _copiar_estilos_fila(
                root, fila_estilo, fila_inicio + i,
                columnas=cols_estilo, forzar=forzar_estilo,
                existentes=existentes_estilo,
            )

    for i in range(max_filas):
        row_num = fila_inicio + i
        for col_def in columnas:
            _agregar_merge_columna(root, col_def, row_num)

    if config.get('limpiar_filas'):
        for i in range(0, max_filas):
            row_num = fila_inicio + i
            for col_def in columnas:
                if col_def.get('solo_lectura') or col_def.get('preservar'):
                    continue
                preservar_f = bool(col_def.get('preservar_formula'))
                for ref in _refs_columna(col_def, row_num):
                    _limpiar_celda(root, ref, preservar_formula=preservar_f)

    for i, fila_data in enumerate(filas[:max_filas]):
        if not isinstance(fila_data, dict):
            continue
        row_num = fila_inicio + i
        lineas_max = 1
        for col_def in columnas:
            if col_def.get('solo_lectura') or col_def.get('preservar'):
                continue
            cell_val = fila_data.get(col_def.get('clave', ''), '')
            if cell_val in (None, ''):
                continue
            _escribir_columna_tabla(
                root, col_def, row_num, cell_val,
                estilos=estilos, anchos=anchos, fecha_dma=fecha_dma,
            )
            if col_def.get('wrap'):
                lineas_max = max(
                    lineas_max,
                    _lineas_envueltas(
                        cell_val, _ancho_columna_span(anchos, col_def),
                    ),
                )
        if lineas_max > 1:
            _set_row_height_max(
                root, row_num, lineas_max * 15 + 2,
            )

    if config.get('totales'):
        actualizadas = _actualizar_totales(root, config, filas[:max_filas])
        estado.setdefault('formulas_actualizadas', set()).update(actualizadas)
        estado['recalcular'] = True


def _escribir_matriz_puntos(root, matriz_cfg, filas, modo_marca=None):
    """Limpia la cuadrícula ``día × banda`` y marca la banda o escribe el valor exacto."""
    col_ini_idx = _col_to_idx(str(matriz_cfg.get('col_inicio') or 'B').strip())
    try:
        dias_max = max(1, int(matriz_cfg.get('dias_max', 31)))
    except (TypeError, ValueError):
        dias_max = 31
    mapa_filas = matriz_cfg.get('mapa_filas') or {}
    clave_dia = matriz_cfg.get('clave_dia', 'dia')
    clave_banda = matriz_cfg.get('clave_banda', 'banda')
    marca = str(matriz_cfg.get('marca') or '•')
    modo = resolver_modo_excel_matriz(
        modo_marca if modo_marca is not None else matriz_cfg.get('modo_marca'),
    )

    filas_unicas = []
    for v in mapa_filas.values():
        try:
            r_int = int(v)
        except (TypeError, ValueError):
            continue
        if r_int > 0:
            filas_unicas.append(r_int)
    for row_num in sorted(set(filas_unicas)):
        for d in range(dias_max):
            _limpiar_celda(
                root, f'{_col_letter(col_ini_idx + d)}{row_num}',
                preservar_formula=True,
            )

    mapa_int = {}
    bandas_numericas = []
    for k, v in mapa_filas.items():
        try:
            r_int = int(v)
        except (TypeError, ValueError):
            continue
        mapa_int[str(k).strip().lower()] = r_int
        num_banda = extraer_numero_banda(k)
        if num_banda is not None and r_int > 0:
            bandas_numericas.append((num_banda, r_int))

    for fila_data in (filas or []):
        if not isinstance(fila_data, dict):
            continue
        dia_num = _numero(fila_data.get(clave_dia))
        if dia_num is None or not isinstance(dia_num, int) or not (1 <= dia_num <= dias_max):
            continue
        raw_banda = fila_data.get(clave_banda)
        banda = '' if raw_banda is None else str(raw_banda).strip()
        if not banda:
            continue
        row_num = mapa_int.get(banda.lower())
        val_num = extraer_numero_banda(raw_banda if not isinstance(raw_banda, str) else banda)
        if not row_num and val_num is not None and bandas_numericas:
            _, row_num = min(
                bandas_numericas,
                key=lambda par: (abs(val_num - par[0]), par[1]),
            )
        if not row_num:
            continue
        ref = f'{_col_letter(col_ini_idx + dia_num - 1)}{row_num}'
        style = _get_existing_style(root, ref)
        if modo == 'valor':
            numero = _numero(raw_banda)
            if numero is None and val_num is not None:
                numero = _numero(str(val_num))
            if numero is not None:
                cell = _build_number_cell(ref, numero, style)
            else:
                cell = _build_inline_cell(ref, banda, style)
        else:
            cell = _build_inline_cell(ref, marca, style)
        _replace_or_add_cell(root, cell, ref)


def _aplicar_reemplazos_formulas(root, reemplazos, estado=None):
    """Parchea subcadenas en fórmulas específicas (no compartidas/array)."""
    if not isinstance(reemplazos, dict) or not reemplazos:
        return
    ns_s = NS['s']
    por_ref = {
        (c.get('r') or '').strip().upper(): c
        for c in root.iter(f'{{{ns_s}}}c')
        if c.get('r')
    }
    for raw_ref, par in reemplazos.items():
        ref = str(raw_ref or '').strip().upper()
        if not ref or not isinstance(par, (tuple, list)) or len(par) != 2:
            continue
        viejo, nuevo = par
        if not isinstance(viejo, str) or not isinstance(nuevo, str) or not viejo:
            continue
        c = por_ref.get(ref)
        if c is None:
            continue
        f_el = c.find(f'{{{ns_s}}}f')
        if f_el is None or f_el.get('t') in ('shared', 'array'):
            continue
        if f_el.text and viejo in f_el.text:
            f_el.text = f_el.text.replace(viejo, nuevo)
            for v_el in list(c.findall(f'{{{ns_s}}}v')):
                c.remove(v_el)
            c.attrib.pop('t', None)
            if estado is not None:
                estado['recalcular'] = True


def _aplicar_merges_y_wraps_extra(root, formato, estilos):
    """Aplica merges y ajustes de wrap/altura definidos en ``AJUSTES_FORMATO``."""
    for rango in (_ajuste_valor(formato, 'merges_extra') or []):
        _agregar_merge(root, rango)
    wraps = _ajuste_valor(formato, 'celdas_ajuste_wrap') or []
    if not wraps:
        return
    ns_s = NS['s']
    por_ref = {
        (c.get('r') or '').strip().upper(): c
        for c in root.iter(f'{{{ns_s}}}c')
        if c.get('r')
    }
    for item in wraps:
        if not isinstance(item, (tuple, list)) or len(item) != 2:
            continue
        ref, altura_min = item
        ref_norm = str(ref or '').strip().upper()
        celda = por_ref.get(ref_norm)
        if celda is not None:
            celda.set('s', estilos.con_wrap(celda.get('s', '0')))
        partes = _split_ref(ref_norm)
        if partes and altura_min:
            _set_row_height_max(root, partes[1], altura_min)


def _patch_sheet1(sheet_data, formato, respuestas, shared_strings,
                  estilos=None, anexos=None, estado=None):
    """Patch sheet1.xml: celdas, tablas y bloques de texto multilínea.

    ``estilos`` permite crear variantes con ``wrapText`` para los bloques;
    ``anexos`` acumula los textos que no caben en la plantilla (CA-1) y
    ``estado['recalcular']`` avisa que hay fórmulas con caché actualizada.
    """
    root = etree.fromstring(sheet_data)
    estilos = estilos or _EstilosXlsx(None)
    anexos = anexos if anexos is not None else []
    estado = estado if estado is not None else {}

    for item in (_ajuste_valor(formato, 'limpiar_celdas') or []):
        _limpiar_rango_o_celda(root, item)
    _aplicar_reemplazos_formulas(root, _ajuste_valor(formato, 'reemplazos_formulas'), estado)
    _aplicar_merges_y_wraps_extra(root, formato, estilos)

    fecha_dma = _ajuste(formato, 'fecha_dma')
    rotulo_en_celda = _ajuste(formato, 'rotulo_en_celda')
    merges_hoja = _rangos_mergeados(root)
    anchos_hoja = _anchos_columnas(root)
    campos = formato.get_todos_los_campos()
    for campo in campos:
        valor = respuestas.get(campo.clave)
        if campo.tipo != 'tabla' and (valor is None or valor == ''):
            continue

        if campo.tipo == 'select':
            marca = _marca_de_opcion(campo, valor)
            if marca:
                for opt in (campo.opciones or []):
                    if isinstance(opt, dict):
                        opt_ref = str(opt.get('celda_marca') or '').strip()
                        if opt_ref:
                            _limpiar_celda(root, opt_ref)
                ref, texto_marca = marca
                style = _get_existing_style(root, ref)
                cell = _build_inline_cell(ref, texto_marca, style)
                _replace_or_add_cell(root, cell, ref)
                continue

        if campo.tipo in ('entero', 'numero') and campo.celda_excel:
            numero = _numero(valor)
            if numero is not None:
                ref = campo.celda_excel.strip().split(':')[0]
                style = _get_existing_style(root, ref)
                rotulo = ''
                if rotulo_en_celda:
                    rotulo = _get_existing_label(root, ref, shared_strings).strip()
                if rotulo or getattr(campo, 'incluir_etiqueta', False):
                    prefijo = rotulo or f'{campo.etiqueta}:'
                    style = estilos.con_wrap(style)
                    cell = _build_inline_cell(ref, f'{prefijo} {numero}', style)
                else:
                    cell = _build_number_cell(ref, numero, style)
                _replace_or_add_cell(root, cell, ref)
            continue

        if campo.tipo in ('texto', 'fecha', 'select') and campo.celda_excel:
            ref = campo.celda_excel.strip().split(':')[0]
            style = _get_existing_style(root, ref)
            if campo.tipo == 'select':
                val_num = _opcion_valor_numerico(campo, valor)
                if val_num is not None:
                    num = _numero(val_num)
                    if num is not None:
                        cell = _build_number_cell(ref, num, style)
                        _replace_or_add_cell(root, cell, ref)
                        continue
            es_multifila = _en_merge_multifila(ref, merges_hoja)
            if es_multifila or rotulo_en_celda:
                style = estilos.con_wrap(style)
            texto = str(valor)
            if campo.tipo == 'fecha' and fecha_dma:
                texto = _fecha_dma(valor)
            rotulo = ''
            if rotulo_en_celda:
                rotulo = _get_existing_label(
                    root, ref, shared_strings,
                ).strip()
            if rotulo:
                # La plantilla ya trae el rótulo ("Nombre y Apellido:"):
                # se conserva y se le concatena el valor (SGC-FOR-017).
                texto = f'{rotulo} {texto}'
            elif getattr(campo, 'incluir_etiqueta', False):
                texto = f'{campo.etiqueta}: {texto}'
            cell = _build_inline_cell(ref, texto, style)
            _replace_or_add_cell(root, cell, ref)
            if rotulo_en_celda and not es_multifila:
                partes_ref = _split_ref(ref)
                if partes_ref:
                    ancho_celda = _ancho_celda_en_merges(ref, anchos_hoja, merges_hoja)
                    lineas_celda = _lineas_envueltas(texto, max(10, int(ancho_celda * 0.85)))
                    if lineas_celda > 1:
                        _set_row_height_max(root, partes_ref[1], lineas_celda * 15 + 4)

        elif campo.tipo == 'textarea' and campo.celda_excel:
            celda = campo.celda_excel.strip()
            if ':' in celda:
                rotulo = ''
                if _ajuste(formato, 'rotulo_en_celda'):
                    datos_rango = _parse_rango(celda)
                    if datos_rango:
                        ref_top = f'{_col_letter(datos_rango[0])}{datos_rango[1]}'
                        rotulo = _get_existing_label(
                            root, ref_top, shared_strings,
                        ).strip()
                _escribir_bloque(
                    root, celda, valor, campo.etiqueta, estilos, anexos,
                    rotulo=rotulo,
                )
                continue
            ref = celda
            style = estilos.con_wrap(_get_existing_style(root, ref))
            existing_label = _get_existing_label(
                root, ref, shared_strings,
            ).strip()
            if existing_label:
                full_text = existing_label + '\n' + str(valor)
            else:
                full_text = str(valor)
            cell = _build_inline_cell(ref, full_text, style)
            _replace_or_add_cell(root, cell, ref)

        elif campo.tipo == 'sello' and campo.celda_excel and valor:
            ref_base = campo.celda_excel.strip().split(':')[0]
            lineas = valor if isinstance(valor, (list, tuple)) else [valor]
            for i, linea in enumerate(lineas):
                ref = _ref_desplazada(ref_base, i)
                style = _get_existing_style(root, ref)
                cell = _build_inline_cell(ref, str(linea), style)
                _replace_or_add_cell(root, cell, ref)

        elif campo.tipo == 'tabla':
            config = campo.config_tabla or {}
            filas = list(valor) if isinstance(valor, list) else []
            anchos = _anchos_columnas(root)

            if config.get('matriz_puntos'):
                modo_excel = respuestas.get(f'{campo.clave}__modo_excel')
                _escribir_matriz_puntos(
                    root, config['matriz_puntos'], filas, modo_marca=modo_excel,
                )
            elif config.get('bloques_columnas'):
                offset = 0
                for bloque in config['bloques_columnas']:
                    try:
                        cap = int(bloque.get('max_filas') or 0)
                    except (TypeError, ValueError):
                        cap = 0
                    sub = filas[offset:offset + cap] if cap > 0 else []
                    _aplicar_bloque_tabla(
                        root, bloque, sub,
                        estilos=estilos, anchos=anchos, fecha_dma=fecha_dma, estado=estado,
                    )
                    offset += max(0, cap)
            else:
                _aplicar_bloque_tabla(
                    root, config, filas,
                    estilos=estilos, anchos=anchos, fecha_dma=fecha_dma, estado=estado,
                )

    if root.find(f'.//{{{NS["s"]}}}f') is not None:
        estado['recalcular'] = True
        _limpiar_caches_formulas(root, excluir=estado.get('formulas_actualizadas'))

    return etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)


def _columna_marca_opciones(col_def, valor):
    """Devuelve la columna declarada en ``celdas_marca`` para ``valor`` (o ``''``)."""
    mapa = col_def.get('celdas_marca') or {}
    texto = str(valor).strip()
    if texto in mapa:
        return str(mapa[texto] or '').strip()
    texto_low = texto.lower()
    for k, col in mapa.items():
        if str(k).strip().lower() == texto_low:
            return str(col or '').strip()
    return ''


def _escribir_columna_tabla(root, col_def, row_num, cell_val, estilos=None,
                            anchos=None, fecha_dma=False):
    """Escribe una celda de columna de tabla según su definición.

    Formas soportadas en ``col_def``:

    * ``{'celda': 'A'}`` — valor normal en ``A{row}``.
    * ``{'tipo': 'si_no', 'celda_si': 'G', 'celda_no': 'H'}`` — escribe una
      marca (``X``) en la columna que corresponda según el valor booleano
      (``si``/``no``, ``True``/``False``, ``1``/``0``).
    * ``{'tipo': 'marca_opciones', 'celdas_marca': {'5': 'E', ...}}`` — escribe
      una marca (``X``) en la columna asociada al valor elegido.
    * ``{'tipo': 'entero'|'numero'}`` — escribe una celda **numérica** real
      (``<v>87</v>``): el gráfico Pareto del FOR-010 solo lee números.
    * ``{'tipo': 'fecha'}`` — con ``fecha_dma=True`` formatea a ``dd/mm/aaaa``.
    * ``{'wrap': True}`` — aplica una variante del estilo con ``wrapText``
      (con ``estilos``) para que el texto envuelto se lea completo.
    """
    tipo = str(col_def.get('tipo') or '').strip().lower()
    if tipo == 'si_no':
        marca = col_def.get('marca', 'X')
        ref_col = _columna_si_no(col_def, cell_val)
        if not ref_col:
            return
        ref = f'{ref_col}{row_num}'
    elif tipo == 'marca_opciones':
        marca = col_def.get('marca', 'X')
        ref_col = _columna_marca_opciones(col_def, cell_val)
        if not ref_col:
            return
        ref = f'{ref_col}{row_num}'
    else:
        ref_col = (col_def.get('celda') or '').strip()
        if not ref_col:
            return
        ref = f'{ref_col}{row_num}'
        marca = _fecha_dma(cell_val) if (tipo == 'fecha' and fecha_dma) else str(cell_val)

    style = _get_existing_style(root, ref)
    if tipo in ('entero', 'numero'):
        numero = _numero(cell_val)
        if numero is None:
            return
        cell = _build_number_cell(ref, numero, style)
    else:
        if col_def.get('wrap') and estilos is not None:
            style = estilos.con_wrap(style)
        cell = _build_inline_cell(ref, marca, style)
    _replace_or_add_cell(root, cell, ref)


def _columna_si_no(col_def, valor):
    """Devuelve la columna (``G``/``H``…) que corresponde a un valor sí/no.

    Acepta ``'si'``/``'no'`` (cualquier variación de mayúsculas y acentos),
    ``True``/``False`` y ``1``/``0``. Devuelve ``''`` si el valor no es
    reconocible (no se marca nada en vez de marcar mal).
    """
    if isinstance(valor, bool):
        es_si = valor
    else:
        texto = str(valor).strip().lower()
        if texto in ('si', 'sí', 's', '1', 'true', 'x'):
            es_si = True
        elif texto in ('no', 'n', '0', 'false'):
            es_si = False
        else:
            return ''
    clave = 'celda_si' if es_si else 'celda_no'
    return (col_def.get(clave) or '').strip()


def _marca_de_opcion(campo, valor):
    """Si la opción elegida define ``celda_marca``, devuelve ``(ref, marca)``.

    Permite marcar una casilla de la plantilla con una X en vez de escribir
    el texto (p. ej. ORIGEN EXT/INT del SGC-FOR-002: ``C12``/``D12``). Las
    opciones sin ``celda_marca`` no se ven afectadas: los formatos existentes
    (FOR-005) que solo declaran ``celda``/``shape`` siguen igual.
    """
    if valor in (None, '', []) or not campo.opciones:
        return None
    texto = str(valor).strip().lower()
    for opt in campo.opciones:
        if not isinstance(opt, dict):
            continue
        if str(opt.get('valor', '')).strip().lower() != texto:
            continue
        ref = str(opt.get('celda_marca') or '').strip()
        if not ref:
            return None
        return ref, str(opt.get('marca') or 'X')
    return None


def _replace_or_add_cell(root, new_cell, ref):
    """Replace existing cell or add new one in sorted column position within the row."""
    ns_s = NS['s']
    sheet_data = root.find(f'{{{ns_s}}}sheetData')
    if sheet_data is None:
        return

    row_num = int(''.join(c for c in ref if c.isdigit()))
    new_col_idx = _cell_col_idx(ref)

    target_row = None
    for row in sheet_data.iter(f'{{{ns_s}}}row'):
        if row.get('r') == str(row_num):
            target_row = row
            break

    if target_row is None:
        target_row = etree.Element(f'{{{ns_s}}}row')
        target_row.set('r', str(row_num))
        insertada = False
        for row in sheet_data.findall(f'{{{ns_s}}}row'):
            existente = row.get('r') or ''
            if existente.isdigit() and int(existente) > row_num:
                sheet_data.insert(list(sheet_data).index(row), target_row)
                insertada = True
                break
        if not insertada:
            sheet_data.append(target_row)

    for existing in target_row.findall(f'{{{ns_s}}}c'):
        if existing.get('r') == ref:
            target_row.remove(existing)
            break

    existing_cells = list(target_row.findall(f'{{{ns_s}}}c'))
    insert_pos = len(existing_cells)
    for i, c in enumerate(existing_cells):
        if _cell_col_idx(c.get('r', '')) > new_col_idx:
            insert_pos = i
            break

    if insert_pos < len(existing_cells):
        target_row.insert(list(target_row).index(existing_cells[insert_pos]), new_cell)
    else:
        target_row.append(new_cell)


# ---------------------------------------------------------------------------
# Utilidades de bloques de texto, tablas numéricas y anexo (FOR-010)
# ---------------------------------------------------------------------------

def _split_ref(ref):
    """``'B11'`` → ``('B', 11)``; ``None`` si no es una celda válida."""
    ref = (ref or '').strip().upper()
    letras = ''.join(c for c in ref if c.isalpha())
    digitos = ''.join(c for c in ref if c.isdigit())
    if not letras or not digitos:
        return None
    return letras, int(digitos)


def _col_letter(idx):
    """Índice de columna 0-based → letra (``0`` → ``A``)."""
    letras = ''
    idx += 1
    while idx:
        idx, resto = divmod(idx - 1, 26)
        letras = chr(65 + resto) + letras
    return letras


def _parse_rango(rango):
    """``'B11:G13'`` → ``(col_ini0, fila_ini, col_fin0, fila_fin)``."""
    if not rango or ':' not in rango:
        return None
    ini, _, fin = rango.partition(':')
    a, b = _split_ref(ini), _split_ref(fin)
    if not a or not b:
        return None
    col_ini, fila_ini = _col_to_idx(a[0]), a[1]
    col_fin, fila_fin = _col_to_idx(b[0]), b[1]
    if col_fin < col_ini:
        col_ini, col_fin = col_fin, col_ini
    if fila_fin < fila_ini:
        fila_ini, fila_fin = fila_fin, fila_ini
    return col_ini, fila_ini, col_fin, fila_fin


def _anchos_columnas(root):
    """Anchos (en caracteres) de ``<cols>``, con clave 1-based."""
    ns = NS['s']
    anchos = {}
    cols = root.find(f'{{{ns}}}cols')
    if cols is None:
        return anchos
    for col in cols.findall(f'{{{ns}}}col'):
        try:
            minimo = int(col.get('min'))
            maximo = int(col.get('max') or minimo)
            ancho = float(col.get('width'))
        except (TypeError, ValueError):
            continue
        for idx in range(minimo, maximo + 1):
            anchos[idx] = ancho
    return anchos


def _rangos_mergeados(root):
    ns = NS['s']
    rangos = []
    celdas = root.find(f'{{{ns}}}mergeCells')
    if celdas is None:
        return rangos
    for merge in celdas.findall(f'{{{ns}}}mergeCell'):
        datos = _parse_rango(merge.get('ref'))
        if datos:
            rangos.append(datos)
    return rangos


def _celda_en_merge_no_topleft(ref, merges):
    """``True`` si la celda es parte de un merge pero no su esquina superior."""
    partes = _split_ref(ref)
    if not partes:
        return False
    col = _col_to_idx(partes[0])
    fila = partes[1]
    for col_ini, fila_ini, col_fin, fila_fin in merges:
        if col_ini <= col <= col_fin and fila_ini <= fila <= fila_fin:
            return not (col == col_ini and fila == fila_ini)
    return False


def _en_merge_multifila(ref, merges):
    """``True`` si la celda pertenece a un rango combinado de más de 1 fila."""
    partes = _split_ref(ref)
    if not partes:
        return False
    col, fila = _col_to_idx(partes[0]), partes[1]
    for col_ini, fila_ini, col_fin, fila_fin in merges:
        if col_ini <= col <= col_fin and fila_ini <= fila <= fila_fin:
            if fila_fin > fila_ini:
                return True
    return False


def _ancho_celda_en_merges(ref, anchos, merges):
    """Ancho disponible (en caracteres) de ``ref`` o del merge que la cubre."""
    partes = _split_ref(ref)
    if not partes:
        return 8.43
    col_idx, fila = _col_to_idx(partes[0]), partes[1]
    for col_ini, fila_ini, col_fin, fila_fin in merges:
        if col_ini <= col_idx <= col_fin and fila_ini <= fila <= fila_fin:
            return sum(anchos.get(idx, 8.43) for idx in range(col_ini + 1, col_fin + 2))
    return anchos.get(col_idx + 1, 8.43)


def _set_row_height(root, fila, altura):
    ns = NS['s']
    data = root.find(f'{{{ns}}}sheetData')
    if data is None:
        return
    for row in data.findall(f'{{{ns}}}row'):
        if row.get('r') == str(fila):
            row.set('ht', f'{min(altura, 409):.1f}')
            row.set('customHeight', '1')
            return


def _get_row_height(root, fila):
    """Altura declarada de la fila (``None`` si la plantilla no la fija)."""
    ns = NS['s']
    data = root.find(f'{{{ns}}}sheetData')
    if data is None:
        return None
    for row in data.findall(f'{{{ns}}}row'):
        if row.get('r') == str(fila):
            try:
                return float(row.get('ht'))
            except (TypeError, ValueError):
                return None
    return None


def _set_row_height_max(root, fila, altura):
    """Sube la altura de la fila si hace falta; nunca la reduce.

    Respeta las alturas fijadas por la plantilla (p. ej. 121.5/63.75 de las
    filas 24/25 del SGC-FOR-017, que no deben aplastarse).
    """
    actual = _get_row_height(root, fila)
    if actual is not None and actual >= altura:
        return
    _set_row_height(root, fila, altura)


def _agregar_merge_columna(root, col_def, row_num):
    """Merge declarado en ``col_def['merge']`` (``'C:E'``) para la fila."""
    rango = str(col_def.get('merge') or '').strip().upper()
    if not rango:
        return
    ini, _, fin = rango.partition(':')
    ini, fin = ini.strip(), fin.strip()
    if not ini or not fin or ini == fin:
        return
    _agregar_merge(root, f'{ini}{row_num}:{fin}{row_num}')


def _columnas_estilos_fila(root, fila_origen, config=None):
    """Columnas (letras ordenadas) presentes en ``fila_origen`` o en ``config``."""
    ns = NS['s']
    cols = {}
    data = root.find(f'{{{ns}}}sheetData')
    if data is not None and fila_origen:
        for row in data.findall(f'{{{ns}}}row'):
            if row.get('r') == str(fila_origen):
                for c in row.findall(f'{{{ns}}}c'):
                    partes = _split_ref(c.get('r') or '')
                    if partes:
                        cols[partes[0]] = _col_to_idx(partes[0])
                break
    for col_def in ((config or {}).get('columnas') or []):
        if not isinstance(col_def, dict):
            continue
        for clave in ('celda', 'celda_si', 'celda_no'):
            val = (col_def.get(clave) or '').strip().upper()
            if val and val.isalpha():
                cols[val] = _col_to_idx(val)
        for col in (col_def.get('celdas_marca') or {}).values():
            val = str(col or '').strip().upper()
            if val and val.isalpha():
                cols[val] = _col_to_idx(val)
        rango = str(col_def.get('merge') or '').strip().upper()
        if ':' in rango:
            ini, _, fin = rango.partition(':')
            ini, fin = ini.strip(), fin.strip()
            if ini.isalpha() and fin.isalpha():
                c1, c2 = _col_to_idx(ini), _col_to_idx(fin)
                if c2 < c1:
                    c1, c2 = c2, c1
                for idx in range(c1, c2 + 1):
                    letra = _col_letter(idx)
                    cols[letra] = idx
    if not cols:
        return list('ABCDEFGH')
    return [c for c, _ in sorted(cols.items(), key=lambda par: par[1])]


def _copiar_estilos_fila(root, fila_origen, fila_destino, columnas=None, *,
                         forzar=False, existentes=None):
    """Crea o actualiza en ``fila_destino`` las celdas con el estilo de origen.

    Por defecto solo crea celdas faltantes (caso ``SGC-FOR-017`` fila 59).
    Con ``forzar=True`` sobreescribe también el atributo ``s`` de celdas
    existentes en ``fila_destino`` (caso ``FS-FOR-005`` filas 15-27 sin bordes).
    """
    if not fila_origen or fila_destino == fila_origen:
        return
    if columnas is None:
        columnas = _columnas_estilos_fila(root, fila_origen)
    ns = NS['s']
    if existentes is None:
        existentes = {c.get('r'): c for c in root.iter(f'{{{ns}}}c')}
    for col in columnas:
        ref = f'{col}{fila_destino}'
        ref_orig = f'{col}{fila_origen}'
        prev_orig = existentes.get(ref_orig)
        style = prev_orig.get('s', '0') if prev_orig is not None else '0'
        prev = existentes.get(ref)
        if prev is not None:
            if forzar and prev_orig is not None:
                prev.set('s', style)
            continue
        cell = etree.Element(f'{{{ns}}}c')
        cell.set('r', ref)
        cell.set('s', style)
        _replace_or_add_cell(root, cell, ref)
        existentes[ref] = cell

    if forzar:
        data = root.find(f'{{{ns}}}sheetData')
        if data is not None:
            ht_orig = _get_row_height(root, fila_origen)
            dest_str = str(fila_destino)
            for row in data.findall(f'{{{ns}}}row'):
                if row.get('r') == dest_str:
                    if ht_orig is not None:
                        row.set('ht', f'{min(ht_orig, 409):.1f}')
                        row.set('customHeight', '1')
                    else:
                        actual = _get_row_height(root, fila_destino)
                        if actual is not None and actual < 15.0:
                            row.attrib.pop('ht', None)
                            row.attrib.pop('customHeight', None)
                    break


def _ancho_columna_span(anchos, col_def):
    """Ancho en caracteres de la celda (o del merge) de una columna."""
    rango = str(col_def.get('merge') or '').strip().upper()
    if rango:
        ini, _, fin = rango.partition(':')
        ini, fin = ini.strip(), fin.strip()
        if not ini or not fin or not (ini.isalpha() and fin.isalpha()):
            return 8.43
        c1, c2 = _col_to_idx(ini), _col_to_idx(fin)
        if c2 < c1:
            c1, c2 = c2, c1
        return sum(anchos.get(idx, 8.43) for idx in range(c1 + 1, c2 + 2))
    col = (col_def.get('celda') or '').strip()
    if not col or not col.isalpha():
        return 8.43
    return anchos.get(_col_to_idx(col) + 1, 8.43)


def _lineas_envueltas(valor, ancho):
    """Cantidad de líneas que ocupa ``valor`` envuelto en ``ancho``."""
    limite = max(10, int(ancho))
    total = 0
    for parrafo in str(valor or '').split('\n'):
        if not parrafo.strip():
            total += 1
        else:
            total += len(textwrap.wrap(parrafo, width=limite)) or 1
    return total


def _agregar_merge(root, ref):
    """Agrega un merge de fila si no existe ni solapa con otro."""
    datos = _parse_rango(ref)
    if not datos:
        return
    col_ini, fila_ini, col_fin, fila_fin = datos
    for ci, fi, cf, ff in _rangos_mergeados(root):
        cubre = ci <= col_ini and cf >= col_fin and fi <= fila_ini and ff >= fila_fin
        if cubre:
            return
        solapa = not (cf < col_ini or ci > col_fin or ff < fila_ini or fi > fila_fin)
        if solapa:
            return
    ns = NS['s']
    celdas = root.find(f'{{{ns}}}mergeCells')
    if celdas is None:
        celdas = etree.Element(f'{{{ns}}}mergeCells')
        data = root.find(f'{{{ns}}}sheetData')
        indice = list(root).index(data) + 1 if data is not None else len(root)
        root.insert(indice, celdas)
    nueva = etree.SubElement(celdas, f'{{{ns}}}mergeCell')
    nueva.set('ref', ref)
    celdas.set('count', str(len(celdas.findall(f'{{{ns}}}mergeCell'))))


def _escribir_bloque(root, rango, texto, etiqueta, estilos, anexos, rotulo=''):
    """Reparte ``texto`` por las filas del rango (CA-1).

    Respeta merges (no escribe en celdas internas), estima el ancho de cada
    fila con los anchos de columna y, si el texto no cabe ni con la altura
    máxima de Excel, lo envía completo a la hoja de anexo.
    """
    datos = _parse_rango(rango)
    if not datos:
        return
    if rotulo:
        texto = f'{rotulo} {texto}'
    col_ini, fila_ini, col_fin, fila_fin = datos
    anchos = _anchos_columnas(root)
    ancho = sum(anchos.get(idx, 8.43) for idx in range(col_ini + 1, col_fin + 2))
    limite = max(10, int(ancho * 0.85))

    lineas = []
    for parrafo in str(texto or '').split('\n'):
        if not parrafo.strip():
            lineas.append('')
        else:
            lineas.extend(textwrap.wrap(parrafo, width=limite) or [''])

    merges = _rangos_mergeados(root)
    destinos = []
    for fila in range(fila_ini, fila_fin + 1):
        ref = f'{_col_letter(col_ini)}{fila}'
        if _celda_en_merge_no_topleft(ref, merges):
            continue
        destinos.append((ref, fila))
    if not destinos or not lineas:
        return

    if col_fin > col_ini:
        # El rango abarca varias columnas: se une CADA fila del rango aunque
        # el texto no llegue a ella (p. ej. A11:B13 del SGC-FOR-017). Los
        # merges que ya trae la plantilla se ignoran.
        for _, fila in destinos:
            _agregar_merge(
                root,
                f'{_col_letter(col_ini)}{fila}:{_col_letter(col_fin)}{fila}',
            )

    es_merge_vertical = len(destinos) == 1 and fila_fin > fila_ini
    altura_bloque = (
        sum((_get_row_height(root, r) or 15.0) for r in range(fila_ini, fila_fin + 1))
        if es_merge_vertical
        else None
    )
    if len(lineas) <= len(destinos):
        por_fila = 1
        altura = None
    else:
        tope_por_fila = (
            min(27, max(fila_fin - fila_ini + 1, int(altura_bloque // 15)))
            if es_merge_vertical
            else 27
        )
        por_fila = math.ceil(len(lineas) / len(destinos))
        if por_fila > tope_por_fila:  # Evita colapsar bloques mergeados o superar 409pt
            por_fila = tope_por_fila
            anexos.append((etiqueta, str(texto)))
        altura = por_fila * 15 + 2

    pos = 0
    ultimo_idx = len(destinos) - 1
    for idx, (ref, fila) in enumerate(destinos):
        bloque = lineas[pos:pos + por_fila]
        pos += por_fila
        if not bloque:
            # El texto ocupó menos filas que el rango: las sobrantes pueden
            # traer contenido de la plantilla, así que se limpian.
            _limpiar_celda(root, ref)
            continue
        if idx == ultimo_idx and pos < len(lineas):
            # Quien lea la página impresa debe saber que el resto está en el
            # anexo.
            bloque = list(bloque)
            bloque[-1] = f'{bloque[-1]} … (ver anexo)'
        style = estilos.con_wrap(_get_existing_style(root, ref))
        cell = _build_inline_cell(ref, '\n'.join(bloque), style)
        _replace_or_add_cell(root, cell, ref)
        if por_fila > 1:
            if es_merge_vertical and altura_bloque is not None:
                exceso = altura - altura_bloque
                if exceso > 0:
                    ht_fila = _get_row_height(root, fila) or 15.0
                    _set_row_height_max(root, fila, ht_fila + exceso)
            else:
                _set_row_height_max(root, fila, altura)

    if pos < len(lineas) and (etiqueta, str(texto)) not in anexos:
        anexos.append((etiqueta, str(texto)))


def _refs_columna(col_def, row_num):
    """Celdas que ocupa una columna de tabla en la fila (1, 2 si/no, o N marcas)."""
    tipo = str(col_def.get('tipo') or '').strip().lower()
    if tipo == 'si_no':
        refs = []
        for clave in ('celda_si', 'celda_no'):
            col = (col_def.get(clave) or '').strip()
            if col:
                refs.append(f'{col}{row_num}')
        return refs
    if tipo == 'marca_opciones':
        vistos = set()
        refs = []
        for col in (col_def.get('celdas_marca') or {}).values():
            col_txt = str(col or '').strip()
            if col_txt and col_txt not in vistos:
                vistos.add(col_txt)
                refs.append(f'{col_txt}{row_num}')
        return refs
    col = (col_def.get('celda') or '').strip()
    return [f'{col}{row_num}'] if col else []


def _limpiar_celda(root, ref, preservar_formula=False):
    """Deja la celda vacía conservando su estilo (bordes/fuente)."""
    ns = NS['s']
    if preservar_formula:
        for existing in root.iter(f'{{{ns}}}c'):
            if existing.get('r') == ref and existing.find(f'{{{ns}}}f') is not None:
                for v in list(existing.findall(f'{{{ns}}}v')):
                    existing.remove(v)
                if existing.get('t') in ('str', 'e', 'b'):
                    existing.attrib.pop('t', None)
                return
    style = _get_existing_style(root, ref)
    cell = etree.Element(f'{{{ns}}}c')
    cell.set('r', ref)
    cell.set('s', style)
    _replace_or_add_cell(root, cell, ref)


def _build_number_cell(ref, numero, style='0'):
    """Celda numérica real (sin ``t``), necesaria para gráficos y SUM."""
    ns = NS['s']
    cell = etree.Element(f'{{{ns}}}c')
    cell.set('r', ref)
    if style:
        cell.set('s', style)
    valor = etree.SubElement(cell, f'{{{ns}}}v')
    valor.text = str(numero) if isinstance(numero, int) else f'{numero:.15g}'
    return cell


def _numero(valor):
    """Convierte a ``int``/``float`` finito; ``None`` si no es un número válido."""
    if isinstance(valor, bool):
        return None
    if isinstance(valor, int):
        return valor
    if isinstance(valor, float):
        if not math.isfinite(valor):
            return None
        return int(valor) if valor.is_integer() else valor
    try:
        numero = float(str(valor).strip().replace(',', '.'))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(numero):
        return None
    return int(numero) if numero.is_integer() else numero


def _actualizar_cache_formula(root, ref, valor):
    """Actualiza ``<v>`` de una celda con fórmula, conservando ``<f>``."""
    ns = NS['s']
    for cell in root.iter(f'{{{ns}}}c'):
        if cell.get('r') != ref:
            continue
        if cell.find(f'{{{ns}}}f') is None:
            return
        cache = cell.find(f'{{{ns}}}v')
        if cache is None:
            cache = etree.SubElement(cell, f'{{{ns}}}v')
        if isinstance(valor, str):
            cell.set('t', 'str')
            cache.text = valor
        else:
            cell.attrib.pop('t', None)
            cache.text = (
                str(valor) if isinstance(valor, int) else f'{valor:.15g}'
            )
        return


def _actualizar_totales(root, config, filas):
    """Recalcula totales/porcentajes de una tabla y retorna las celdas actualizadas."""
    totales = config.get('totales') or {}
    fila_total = totales.get('fila')
    col_valor = (totales.get('columna_valor') or '').strip()
    col_pct = (totales.get('columna_porcentaje') or '').strip()
    if not fila_total or not col_valor:
        return set()
    clave_valor = None
    for col in (config.get('columnas') or []):
        if (col.get('celda') or '').strip() == col_valor:
            clave_valor = col.get('clave')
            break
    if not clave_valor:
        return set()

    max_filas = int(
        config.get('max_filas')
        or (config.get('fila_fin', 0) - config.get('fila_inicio', 0) + 1)
        or len(filas)
    )
    incidencias = [
        _numero((fila or {}).get(clave_valor)) for fila in filas[:max_filas]
    ]
    # También se recalculan las filas no usadas: la plantilla trae fórmulas
    # con caché de los datos de ejemplo y quedarían porcentajes viejos.
    incidencias.extend([None] * (max_filas - len(incidencias)))
    total = sum(v for v in incidencias if isinstance(v, (int, float)))
    actualizadas = set()
    ref_tot = f'{col_valor}{fila_total}'
    _actualizar_cache_formula(root, ref_tot, total)
    actualizadas.add(ref_tot)

    fila_ini = config.get('fila_inicio', 0)
    if col_pct:
        for i, valor in enumerate(incidencias):
            ref = f'{col_pct}{fila_ini + i}'
            if total:
                _actualizar_cache_formula(
                    root, ref, (valor or 0) / total,
                )
            else:
                _actualizar_cache_formula(root, ref, '')
            actualizadas.add(ref)
        ref_pct_tot = f'{col_pct}{fila_total}'
        _actualizar_cache_formula(
            root, ref_pct_tot, 1 if total else 0,
        )
        actualizadas.add(ref_pct_tot)
    return actualizadas


class _EstilosXlsx:
    """Crea variantes con ``wrapText`` de los estilos existentes."""

    def __init__(self, zf):
        self._root = None
        self._modificado = False
        self._wrap = {}
        if zf is None:
            return
        try:
            self._root = etree.fromstring(zf.read('xl/styles.xml'))
        except KeyError:
            self._root = None

    def con_wrap(self, style_idx):
        if self._root is None:
            return style_idx
        style_idx = str(style_idx or '0')
        if style_idx in self._wrap:
            return self._wrap[style_idx]
        ns = NS['s']
        cell_xfs = self._root.find(f'{{{ns}}}cellXfs')
        if cell_xfs is None:
            return style_idx
        xfs = list(cell_xfs)
        try:
            original = xfs[int(style_idx)]
        except (ValueError, IndexError):
            return style_idx
        nuevo = copy.deepcopy(original)
        alineacion = nuevo.find(f'{{{ns}}}alignment')
        if alineacion is None:
            alineacion = etree.SubElement(nuevo, f'{{{ns}}}alignment')
        alineacion.set('wrapText', '1')
        nuevo.set('applyAlignment', '1')
        cell_xfs.append(nuevo)
        nuevo_idx = str(len(cell_xfs) - 1)
        cell_xfs.set('count', str(len(cell_xfs)))
        self._wrap[style_idx] = nuevo_idx
        self._modificado = True
        return nuevo_idx

    def xml(self):
        if self._root is None or not self._modificado:
            return None
        return etree.tostring(
            self._root, xml_declaration=True, encoding='UTF-8',
            standalone=True,
        )


def _serializar(root):
    return etree.tostring(
        root, xml_declaration=True, encoding='UTF-8', standalone=True,
    )


def _hoja_anexo_xml(anexos, *, estilo_wrap=None):
    """Hoja simple con etiqueta + texto completo de los bloques desbordados."""
    ns = NS['s']
    root = etree.Element(f'{{{ns}}}worksheet')
    filas = []
    for etiqueta, texto in anexos:
        lineas = [etiqueta]
        for linea in str(texto).split('\n'):
            # El límite de una celda de Excel es 32.767 caracteres.
            while len(linea) > 30000:
                lineas.append(linea[:30000])
                linea = linea[30000:]
            lineas.append(linea)
        filas.extend(lineas + [''])
    sheet_pr = etree.SubElement(root, f'{{{ns}}}sheetPr')
    page_pr = etree.SubElement(sheet_pr, f'{{{ns}}}pageSetUpPr')
    page_pr.set('fitToPage', '1')
    dimension = etree.SubElement(root, f'{{{ns}}}dimension')
    dimension.set('ref', f'A1:A{max(len(filas), 1)}')
    vistas = etree.SubElement(root, f'{{{ns}}}sheetViews')
    vista = etree.SubElement(vistas, f'{{{ns}}}sheetView')
    vista.set('workbookViewId', '0')
    formato = etree.SubElement(root, f'{{{ns}}}sheetFormatPr')
    formato.set('defaultRowHeight', '15')
    cols = etree.SubElement(root, f'{{{ns}}}cols')
    col = etree.SubElement(cols, f'{{{ns}}}col')
    col.set('min', '1')
    col.set('max', '1')
    col.set('width', '100')
    col.set('customWidth', '1')
    data = etree.SubElement(root, f'{{{ns}}}sheetData')
    for numero, linea in enumerate(filas, start=1):
        row = etree.SubElement(data, f'{{{ns}}}row')
        row.set('r', str(numero))
        if not linea:
            continue
        if len(linea) > 90:
            num_l = len(textwrap.wrap(linea, width=90)) or 1
            if num_l > 1:
                row.set('ht', f'{min(num_l * 15 + 4, 409):.1f}')
                row.set('customHeight', '1')
        cell = etree.SubElement(row, f'{{{ns}}}c')
        cell.set('r', f'A{numero}')
        if estilo_wrap is not None:
            cell.set('s', str(estilo_wrap))
        cell.set('t', 'inlineStr')
        inline = etree.SubElement(cell, f'{{{ns}}}is')
        texto = etree.SubElement(inline, f'{{{ns}}}t')
        texto.set(
            '{http://www.w3.org/XML/1998/namespace}space', 'preserve',
        )
        texto.text = linea
    margenes = etree.SubElement(root, f'{{{ns}}}pageMargins')
    for clave, valor in (
        ('left', '0.5'), ('right', '0.5'), ('top', '0.75'),
        ('bottom', '0.75'), ('header', '0.3'), ('footer', '0.3'),
    ):
        margenes.set(clave, valor)
    page_setup = etree.SubElement(root, f'{{{ns}}}pageSetup')
    page_setup.set('fitToWidth', '1')
    page_setup.set('fitToHeight', '0')
    return _serializar(root)


def _preparar_anexo(zf, formato, anexos, previos=None, *, estilo_wrap=None):
    """Añade la hoja ``<código> (Anexo)`` al paquete.

    Args:
        zf: ZIP de entrada.
        formato: Formato dueño del registro.
        anexos: Textos que no caben en la plantilla.
        previos: Reemplazos ya calculados (p. ej. tras quitar los vínculos
            externos); se parte de ellos para no perder esos parches.

    Returns:
        ``(reemplazos, nuevas_entradas)``: contenidos que sustituyen partes
        existentes del zip y archivos nuevos que hay que agregar.
    """
    ns = NS['s']
    reemplazos = dict(previos or {})
    nombres = set(zf.namelist())
    numeros = [
        int(m.group(1))
        for nombre in nombres
        for m in [re.fullmatch(r'xl/worksheets/sheet(\d+)\.xml', nombre)]
        if m
    ]
    numero = max([n for n in numeros if n >= 1], default=1) + 1
    ruta = f'xl/worksheets/sheet{numero}.xml'

    wb = etree.fromstring(
        reemplazos.get('xl/workbook.xml', zf.read('xl/workbook.xml')),
    )
    hojas = wb.find(f'{{{ns}}}sheets')
    if hojas is None:
        hojas = etree.SubElement(wb, f'{{{ns}}}sheets')
    nombre_hoja = f'{formato.codigo} (Anexo)'
    usados = {h.get('name') for h in hojas}
    if nombre_hoja in usados:
        i = 2
        while f'{nombre_hoja} {i}' in usados:
            i += 1
        nombre_hoja = f'{nombre_hoja} {i}'
    ids = [
        int(h.get('sheetId'))
        for h in hojas
        if (h.get('sheetId') or '').isdigit()
    ]
    nuevo_sheet_id = (max(ids) + 1) if ids else 1

    rels = etree.fromstring(reemplazos.get(
        'xl/_rels/workbook.xml.rels',
        zf.read('xl/_rels/workbook.xml.rels'),
    ))
    rel_ns = 'http://schemas.openxmlformats.org/package/2006/relationships'
    usados_rid = [
        int(m.group(1))
        for rel in rels
        for m in [re.fullmatch(r'rId(\d+)', rel.get('Id') or '')]
        if m
    ]
    nuevo_rid = f'rId{(max(usados_rid) + 1) if usados_rid else 1}'
    etree.SubElement(
        rels, f'{{{rel_ns}}}Relationship',
        Id=nuevo_rid,
        Type=(
            'http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/worksheet'
        ),
        Target=f'worksheets/sheet{numero}.xml',
    )

    hoja = etree.SubElement(hojas, f'{{{ns}}}sheet')
    hoja.set('name', nombre_hoja)
    hoja.set('sheetId', str(nuevo_sheet_id))
    hoja.set(
        '{http://schemas.openxmlformats.org/officeDocument/2006/'
        'relationships}id', nuevo_rid,
    )

    tipos = etree.fromstring(reemplazos.get(
        '[Content_Types].xml', zf.read('[Content_Types].xml'),
    ))
    ct_ns = 'http://schemas.openxmlformats.org/package/2006/content-types'
    etree.SubElement(
        tipos, f'{{{ct_ns}}}Override',
        PartName=f'/{ruta}',
        ContentType=(
            'application/vnd.openxmlformats-officedocument.spreadsheetml.'
            'worksheet+xml'
        ),
    )

    reemplazos['xl/workbook.xml'] = _serializar(wb)
    reemplazos['xl/_rels/workbook.xml.rels'] = _serializar(rels)
    reemplazos['[Content_Types].xml'] = _serializar(tipos)
    nuevos = {ruta: _hoja_anexo_xml(anexos, estilo_wrap=estilo_wrap)}
    return reemplazos, nuevos


def _filtrar_xml_parte(zf, nombre, reemplazos, predicado_eliminar):
    """Elimina hijos XML de ``nombre`` que cumplen ``predicado_eliminar``."""
    raw = reemplazos.get(nombre)
    if raw is None:
        if nombre not in zf.namelist():
            return
        raw = zf.read(nombre)
    tree = etree.fromstring(raw)
    cambio = False
    for el in list(tree):
        if predicado_eliminar(el):
            tree.remove(el)
            cambio = True
    if cambio:
        reemplazos[nombre] = _serializar(tree)


def _descartar_calc_chain(zf, reemplazos):
    """Elimina referencias a ``calcChain.xml`` tras borrar o parchear fórmulas."""
    _filtrar_xml_parte(
        zf,
        'xl/_rels/workbook.xml.rels',
        reemplazos,
        lambda rel: (
            (rel.get('Type') or '').endswith('/calcChain')
            or 'calcChain.xml' in (rel.get('Target') or '')
        ),
    )
    _filtrar_xml_parte(
        zf,
        '[Content_Types].xml',
        reemplazos,
        lambda ov: (
            'calcChain' in (ov.get('ContentType') or '')
            or (ov.get('PartName') or '').endswith('/calcChain.xml')
        ),
    )


def _quitar_vinculos_externos(zf):
    """Elimina los vínculos externos de la plantilla.

    La plantilla oficial del FOR-010 trae un ``externalLink`` a un XLSX de
    otra máquina; al abrir el export, Excel avisa de "vínculos a fuentes
    externas". Se eliminan las partes ``xl/externalLinks/*`` y sus
    referencias: ``<externalReferences>`` y los ``definedName`` que apuntan a
    ``[n]...`` en ``workbook.xml``, la relación en
    ``xl/_rels/workbook.xml.rels`` y el ``Override`` en
    ``[Content_Types].xml``.

    Returns:
        dict: partes reemplazadas (vacío si la plantilla no trae vínculos).
    """
    if not any(
        nombre.startswith('xl/externalLinks/') for nombre in zf.namelist()
    ):
        return {}
    ns = NS['s']
    reemplazos = {}

    wb = etree.fromstring(zf.read('xl/workbook.xml'))
    cambio = False
    referencias = wb.find(f'{{{ns}}}externalReferences')
    if referencias is not None:
        wb.remove(referencias)
        cambio = True
    definidos = wb.find(f'{{{ns}}}definedNames')
    if definidos is not None:
        for nombre in list(definidos):
            if re.search(r'\[\d+\]', nombre.text or ''):
                definidos.remove(nombre)
                cambio = True
        if len(definidos) == 0:
            wb.remove(definidos)
    if cambio:
        reemplazos['xl/workbook.xml'] = _serializar(wb)

    _filtrar_xml_parte(
        zf,
        'xl/_rels/workbook.xml.rels',
        reemplazos,
        lambda rel: (
            (rel.get('Type') or '').endswith('/externalLink')
            or (rel.get('Target') or '').startswith('externalLinks/')
        ),
    )
    _filtrar_xml_parte(
        zf,
        '[Content_Types].xml',
        reemplazos,
        lambda ov: 'externalLink' in (ov.get('ContentType') or ''),
    )
    return reemplazos


def _rango_impresion(root, zf, drawing_path='xl/drawings/drawing1.xml'):
    """Área de impresión que cubre las celdas y los dibujos/gráficos de la hoja."""
    max_col = 0
    max_row = 0
    ns = NS['s']
    dimension = root.find(f'{{{ns}}}dimension')
    ref_dim = dimension.get('ref') if dimension is not None else ''
    datos = _parse_rango(ref_dim)
    if datos:
        max_col = datos[2]
        max_row = datos[3]
    elif ref_dim:
        simple = _split_ref(ref_dim)
        if simple:
            max_col = _col_to_idx(simple[0])
            max_row = simple[1]
    dibujo = None
    if drawing_path:
        try:
            dibujo = etree.fromstring(zf.read(drawing_path))
        except KeyError:
            dibujo = None
    if dibujo is not None:
        xdr = NS['xdr']
        for etiqueta in ('from', 'to'):
            for marca in dibujo.iter(f'{{{xdr}}}{etiqueta}'):
                col = marca.find(f'{{{xdr}}}col')
                fila = marca.find(f'{{{xdr}}}row')
                if col is not None and (col.text or '').isdigit():
                    max_col = max(max_col, int(col.text))
                if fila is not None and (fila.text or '').isdigit():
                    # Los anchors usan filas 0-based; la dimensión, 1-based.
                    max_row = max(max_row, int(fila.text) + 1)
    return f'A1:{_col_letter(max_col)}{max_row}'


def _ultima_fila_con_contenido(root):
    """Índice de la última fila en ``sheetData`` con algún valor o texto."""
    ns = NS['s']
    data = root.find(f'{{{ns}}}sheetData')
    if data is None:
        return 1
    ultima = 1
    for row in data.findall(f'{{{ns}}}row'):
        r_attr = row.get('r') or ''
        if not r_attr.isdigit():
            continue
        tiene_valor = False
        for c in row.findall(f'{{{ns}}}c'):
            v = c.find(f'{{{ns}}}v')
            if v is not None and (v.text or '').strip():
                tiene_valor = True
                break
            is_el = c.find(f'{{{ns}}}is')
            if is_el is not None and any(
                (t.text or '').strip() for t in is_el.iter(f'{{{ns}}}t')
            ):
                tiene_valor = True
                break
        if tiene_valor:
            ultima = max(ultima, int(r_attr))
    return ultima


def _podar_hoja_para_pdf(root, col_fin_idx, fila_fin):
    """Poda filas vacías posteriores a ``fila_fin`` y acota ``<dimension>``."""
    ns = NS['s']
    celdas_merge = root.find(f'{{{ns}}}mergeCells')
    if celdas_merge is not None:
        merges_list = list(celdas_merge.findall(f'{{{ns}}}mergeCell'))
        rangos = [(_parse_rango(m.get('ref')), m) for m in merges_list]
        cambio = True
        while cambio:
            cambio = False
            for datos_m, _ in rangos:
                if datos_m and datos_m[1] <= fila_fin < datos_m[3]:
                    fila_fin = datos_m[3]
                    cambio = True
        for datos_m, merge in rangos:
            if datos_m and datos_m[1] > fila_fin:
                celdas_merge.remove(merge)
        restantes = len(celdas_merge.findall(f'{{{ns}}}mergeCell'))
        if restantes:
            celdas_merge.set('count', str(restantes))
        else:
            root.remove(celdas_merge)

    data = root.find(f'{{{ns}}}sheetData')
    if data is not None:
        for row in list(data.findall(f'{{{ns}}}row')):
            r_attr = row.get('r') or ''
            if r_attr.isdigit() and int(r_attr) > fila_fin:
                data.remove(row)

    dimension = root.find(f'{{{ns}}}dimension')
    nueva_dim = f'A1:{_col_letter(col_fin_idx)}{fila_fin}'
    if dimension is not None:
        dimension.set('ref', nueva_dim)
    else:
        dimension = etree.Element(f'{{{ns}}}dimension')
        dimension.set('ref', nueva_dim)
        sheet_pr = root.find(f'{{{ns}}}sheetPr')
        pos = (list(root).index(sheet_pr) + 1) if sheet_pr is not None else 0
        root.insert(pos, dimension)

    dvs = root.find(f'{{{ns}}}dataValidations')
    if dvs is not None:
        for dv in list(dvs.findall(f'{{{ns}}}dataValidation')):
            tokens = (dv.get('sqref') or '').split()
            nuevos_tokens = []
            for tok in tokens:
                if ':' in tok:
                    r_parsed = _parse_rango(tok)
                    if r_parsed:
                        c1, r1, c2, r2 = r_parsed
                        if r1 <= fila_fin:
                            nuevos_tokens.append(
                                f'{_col_letter(c1)}{r1}:{_col_letter(c2)}{min(r2, fila_fin)}'
                            )
                else:
                    s_parsed = _split_ref(tok)
                    if s_parsed and s_parsed[1] <= fila_fin:
                        nuevos_tokens.append(tok)
            if nuevos_tokens:
                dv.set('sqref', ' '.join(nuevos_tokens))
            else:
                dvs.remove(dv)
        rest_dvs = len(dvs.findall(f'{{{ns}}}dataValidation'))
        if rest_dvs:
            dvs.set('count', str(rest_dvs))
        else:
            root.remove(dvs)

    table_parts = root.find(f'{{{ns}}}tableParts')
    if table_parts is not None:
        root.remove(table_parts)

    return fila_fin


def _preparar_pdf_hoja(root, zf, formato=None, drawing_path='xl/drawings/drawing1.xml'):
    """Prepara la hoja del formulario para el PDF (una página de ancho)."""
    ns = NS['s']
    area_fija = _ajuste_valor(formato, 'pdf_area_fija')
    if area_fija:
        datos = _parse_rango(area_fija)
        if not datos:
            return None
        col_ini, fila_ini, col_fin, fila_fin = datos
        rango = (
            f'${_col_letter(col_ini)}${fila_ini}:'
            f'${_col_letter(col_fin)}${fila_fin}'
        )
    else:
        datos = _parse_rango(_rango_impresion(root, zf, drawing_path=drawing_path))
        if not datos:
            return None
        _, _, col_fin, fila_fin = datos

        if _ajuste(formato, 'pdf_rango_dinamico'):
            fila_min = int(_ajuste_valor(formato, 'pdf_fila_min', 20) or 20)
            ultima = _ultima_fila_con_contenido(root)
            max_disponible = max(fila_fin, ultima)
            objetivo = min(max_disponible, max(ultima + 2, fila_min))
            fila_fin = _podar_hoja_para_pdf(root, col_fin, objetivo)

        rango = f'$A$1:${_col_letter(col_fin)}${fila_fin}'

    sheet_pr = root.find(f'{{{ns}}}sheetPr')
    if sheet_pr is None:
        sheet_pr = etree.Element(f'{{{ns}}}sheetPr')
        root.insert(0, sheet_pr)
    page_pr = sheet_pr.find(f'{{{ns}}}pageSetUpPr')
    if page_pr is None:
        page_pr = etree.SubElement(sheet_pr, f'{{{ns}}}pageSetUpPr')
    page_pr.set('fitToPage', '1')

    fit_height = int(_ajuste_valor(formato, 'pdf_fit_height', 0) or 0)
    page_setup = root.find(f'{{{ns}}}pageSetup')
    if page_setup is None:
        page_setup = etree.SubElement(root, f'{{{ns}}}pageSetup')
    page_setup.set('fitToWidth', '1')
    page_setup.set('fitToHeight', str(fit_height))
    page_setup.attrib.pop('scale', None)
    return rango


def _preparar_pdf_workbook(wb, rango_impresion, hoja_idx=0):
    """Oculta las hojas auxiliares y fija el área de impresión del formulario."""
    ns = NS['s']
    hojas = wb.find(f'{{{ns}}}sheets')
    if hojas is None:
        return
    lista_hojas = list(hojas)
    if not lista_hojas or hoja_idx < 0 or hoja_idx >= len(lista_hojas):
        return
    objetivo = None
    for idx, hoja in enumerate(lista_hojas):
        if idx == hoja_idx:
            objetivo = hoja
            hoja.attrib.pop('state', None)
        elif (hoja.get('name') or '').endswith('(Anexo)'):
            # El anexo también se imprime: es donde va el texto que no cupo.
            hoja.attrib.pop('state', None)
        else:
            hoja.set('state', 'hidden')

    vistas = wb.find(f'{{{ns}}}bookViews')
    if vistas is not None:
        for vista in vistas.findall(f'{{{ns}}}workbookView'):
            vista.set('activeTab', str(hoja_idx))

    if objetivo is None or not rango_impresion:
        return
    nombre = (objetivo.get('name') or '').replace("'", "''")

    definidos = wb.find(f'{{{ns}}}definedNames')
    if definidos is None:
        definidos = etree.Element(f'{{{ns}}}definedNames')
        indice = list(wb).index(hojas) + 1
        wb.insert(indice, definidos)
    idx_str = str(hoja_idx)
    for viejo in list(definidos):
        if viejo.get('name') == '_xlnm.Print_Area' and viejo.get('localSheetId') == idx_str:
            definidos.remove(viejo)
    area = etree.SubElement(definidos, f'{{{ns}}}definedName')
    area.set('name', '_xlnm.Print_Area')
    area.set('localSheetId', idx_str)
    area.text = f"'{nombre}'!{rango_impresion}"


def _marcar_recalculo(wb):
    """Fuerza el recálculo al abrir (por si algún visor ignora la caché)."""
    ns = NS['s']
    calc = wb.find(f'{{{ns}}}calcPr')
    if calc is None:
        calc = etree.Element(f'{{{ns}}}calcPr')
        ext = wb.find(f'{{{ns}}}extLst')
        if ext is not None:
            wb.insert(list(wb).index(ext), calc)
        else:
            wb.append(calc)
    calc.set('fullCalcOnLoad', '1')


def _patch_drawing1(drawing_data, formato, respuestas):
    """Patch drawing1.xml: fill shapes for selected checkbox options."""
    root = etree.fromstring(drawing_data)

    campos = formato.get_todos_los_campos()
    selected_shapes = set()

    for campo in campos:
        valor = respuestas.get(campo.clave)
        if valor in (None, '', []) or not campo.opciones:
            continue

        if campo.tipo == 'checkbox_grupo':
            selected_vals = valor if isinstance(valor, list) else [valor]
            for opt in campo.opciones:
                if isinstance(opt, dict) and opt.get('valor') in selected_vals:
                    shape = opt.get('shape', '')
                    if shape:
                        selected_shapes.add(shape)

        elif campo.tipo == 'select':
            for opt in campo.opciones:
                if isinstance(opt, dict) and opt.get('valor') == valor:
                    shape = opt.get('shape', '')
                    if shape:
                        selected_shapes.add(shape)

    if not selected_shapes:
        return drawing_data

    for sp in root.iter(f'{{{NS["xdr"]}}}sp'):
        nv_sp = sp.find(f'{{{NS["xdr"]}}}nvSpPr')
        if nv_sp is None:
            continue
        cnv_pr = nv_sp.find(f'{{{NS["xdr"]}}}cNvPr')
        if cnv_pr is None:
            continue
        name = cnv_pr.get('name', '')
        if name in selected_shapes:
            sp_pr = sp.find(f'{{{NS["xdr"]}}}spPr')
            if sp_pr is not None:
                solid_fill = sp_pr.find(f'{{{NS["a"]}}}solidFill')
                if solid_fill is not None:
                    for child in list(solid_fill):
                        solid_fill.remove(child)
                    srgb = etree.SubElement(solid_fill, f'{{{NS["a"]}}}srgbClr')
                    srgb.set('val', '00A651')

    return etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)


def exportar_pdf(solicitud):
    """Genera PDF a partir del XLSX lleno usando LibreOffice.

    El XLSX vive en un temporal que se borra al salir, así que la maquetación
    se repara **en línea** (``reparar_sincrono=True``): una reparación en
    Celery se perdería. No toca la base de datos (también lo usa
    ``verificar_exportacion``).

    Returns:
        str: Ruta del PDF generado, o None si falla.
    """
    from documentos.tasks import convertir_a_pdf_sync

    xlsx_bytes = exportar_xlsx(solicitud)

    with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as tmp:
        tmp.write(xlsx_bytes)
        tmp_path = tmp.name

    try:
        pdf_path = convertir_a_pdf_sync(tmp_path, reparar_sincrono=True)
        return pdf_path
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
