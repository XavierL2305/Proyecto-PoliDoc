"""Exportadores oficiales XLSX y PDF para SGC-FOR-018, PTH-FOR-010 y FS-FOR-007.

Los libros se construyen 100% con ``openpyxl`` sin depender de plantillas en
``/documentacion/`` (que no se versionan en producción), y la versión PDF se
convierte mediante LibreOffice headless reutilizando ``convertir_a_pdf_sync``.
"""
from __future__ import annotations

import io
import logging
import os
import re
import subprocess
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Any

from django.conf import settings
from django.db.models import Q
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.drawing.image import Image as XLImage
from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, TwoCellAnchor
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .indicadores_resultados import (
    Indicador_fmt_num,
    MESES_CORTOS,
    MESES_LARGOS,
    _empresa_por_defecto_indicador,
    _mes_cierre_medicion,
)

logger = logging.getLogger(__name__)

_THIN = Side(style='thin', color='1E293B')
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_FILL_HEADER = PatternFill('solid', fgColor='E2E8F0')
_FILL_YELLOW = PatternFill('solid', fgColor='FEF08A')
_FILL_VERDE_FUERTE = PatternFill('solid', fgColor='22C55E')
_FILL_AMARILLO_FUERTE = PatternFill('solid', fgColor='FACC15')
_FILL_ROJO_FUERTE = PatternFill('solid', fgColor='EF4444')
_FILL_VERDE_SUAVE = PatternFill('solid', fgColor='DCFCE7')
_FILL_AMARILLO_SUAVE = PatternFill('solid', fgColor='FEF9C3')
_FILL_ROJO_SUAVE = PatternFill('solid', fgColor='FEE2E2')


def _ruta_logo_png() -> str | None:
    candidatos = [
        Path(settings.BASE_DIR) / 'polidoc' / 'static' / 'imagenes' / 'logopoliclinicatachira.png',
        Path(settings.BASE_DIR) / 'docs' / 'manual-piloto-jefaturas' / 'imagenes' / 'logopoliclinicatachira.png',
        Path('/tmp/polidoc_logo_export.png'),
    ]
    for ruta in candidatos:
        if ruta.exists() and ruta.stat().st_size > 0:
            return str(ruta)

    svg = Path(settings.BASE_DIR) / 'polidoc' / 'static' / 'imagenes' / 'logopoliclinicatachira.svg'
    if not svg.exists():
        return None
    try:
        subprocess.run(
            ['libreoffice', '--headless', '--convert-to', 'png', '--outdir', '/tmp', str(svg)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=20,
        )
        generado = Path('/tmp') / f'{svg.stem}.png'
        if generado.exists():
            destino = Path('/tmp/polidoc_logo_export.png')
            generado.replace(destino)
            return str(destino)
    except Exception as exc:  # noqa: BLE001
        logger.warning('No se pudo convertir logo SVG a PNG para exportación Excel: %s', exc)
    return None


def _celda_segura(valor):
    """Neutraliza inyección de fórmulas en celdas de texto exportadas a XLSX."""
    if not isinstance(valor, str):
        return valor
    lstrip = valor.lstrip()
    if lstrip and lstrip[0] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + valor
    return valor


def _aplicar_borde_rango(ws, min_col: int, min_row: int, max_col: int, max_row: int) -> None:
    for r in range(min_row, max_row + 1):
        for c in range(min_col, max_col + 1):
            ws.cell(row=r, column=c).border = _BORDER


def _convertir_xlsx_bytes_a_pdf(xlsx_bytes: bytes) -> bytes:
    from documentos.tasks import convertir_a_pdf_sync

    with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as tmp:
        tmp.write(xlsx_bytes)
        tmp_xlsx = tmp.name

    pdf_path = None
    try:
        pdf_path = convertir_a_pdf_sync(tmp_xlsx, reparar_sincrono=True)
        if not pdf_path or not os.path.exists(pdf_path):
            raise RuntimeError('LibreOffice no generó el archivo PDF esperado.')
        with open(pdf_path, 'rb') as fh:
            return fh.read()
    finally:
        for path in (tmp_xlsx, pdf_path):
            if path and os.path.exists(path):
                try:
                    os.unlink(path)
                except OSError:
                    pass


def _nombre_hoja_excel_unico(base: str, usados: set[str]) -> str:
    """Devuelve un nombre de hoja Excel válido (≤31 chars, sin caracteres prohibidos) y único."""
    limpio = re.sub(r'[\[\]:*?/\\]', ' ', str(base or '').strip())
    limpio = ' '.join(limpio.split()) or 'SGC-FOR-018'
    cand = limpio[:31].rstrip() or 'SGC-FOR-018'
    if cand.lower() not in usados:
        usados.add(cand.lower())
        return cand
    idx = 2
    while True:
        suf = f'_{idx}'
        cand_n = f'{limpio[:31 - len(suf)].rstrip()}{suf}'
        if cand_n.lower() not in usados:
            usados.add(cand_n.lower())
            return cand_n
        idx += 1


def _obtener_historico_anual(
    indicador,
    anio: int,
    empresa: str = '',
    area_medicion: str = '',
) -> tuple[list[float | None], dict[str, Any]]:
    from ..models import MedicionIndicador

    qs = (
        MedicionIndicador.objects
        .filter(indicador=indicador)
        .filter(Q(anio=anio) | Q(anio__isnull=True, periodo_fin__year=anio))
    )
    emp = (empresa or '').strip().upper()
    if emp:
        qs = qs.filter(Q(empresa=emp) | Q(empresa=''))
    area_limpia = str(area_medicion or '').strip()
    if area_limpia:
        qs = qs.filter(area_medicion__iexact=area_limpia)
    else:
        areas_cfg = indicador.nombres_areas_medicion() if hasattr(indicador, 'nombres_areas_medicion') else []
        if not areas_cfg:
            qs = qs.filter(area_medicion='')
    mediciones = list(qs.order_by('periodo_fin', 'id'))

    valores: list[float | None] = [None] * 12
    semaforos: list[str] = [''] * 12
    ultima = mediciones[-1] if mediciones else None
    for med in mediciones:
        idx = _mes_cierre_medicion(med, indicador) - 1
        if 0 <= idx < 12 and med.valor_calculado is not None:
            valores[idx] = float(Decimal(str(med.valor_calculado)).quantize(Decimal('0.01')))
            semaforos[idx] = med.semaforo or ''
    return valores, {'ultima': ultima, 'total': len(mediciones), 'semaforos': semaforos}


def _poblar_hoja_sgc_for_018(
    ws,
    indicador,
    anio_int: int,
    *,
    empresa: str = '',
    area_medicion: str = '',
) -> None:
    """Rellena una hoja Excel con el formato oficial ``SGC-FOR-018``."""
    area_limpia = str(area_medicion or '').strip()
    valores_mes, info_hist = _obtener_historico_anual(
        indicador, anio_int, empresa=empresa, area_medicion=area_limpia,
    )
    semaforos_mes = info_hist['semaforos']
    ultima = info_hist['ultima']
    alertas = indicador.alertas_estrategicas(area_medicion=area_limpia)
    cfg_meta = indicador.resolver_config_meta(area_medicion=area_limpia)

    uso = (
        indicador.usos_dpr
        .filter(documento__estado='activo')
        .select_related('documento', 'documento__departamento')
        .order_by('orden', 'id')
        .first()
        or indicador.usos_dpr
        .select_related('documento', 'documento__departamento')
        .order_by('orden', 'id')
        .first()
    )
    depto = getattr(indicador, 'departamento', None)
    proceso_txt = (
        f'{uso.documento.codigo} — {uso.documento.nombre}'
        if uso and uso.documento
        else '—'
    )
    depto_txt = f'{depto.codigo} — {depto.nombre}' if depto else '—'
    encabezado_proceso = f'{proceso_txt} / {depto_txt}'
    if area_limpia:
        encabezado_proceso = f'{encabezado_proceso} / {area_limpia}'

    ws.views.sheetView[0].showGridLines = True

    anchos = {
        'A': 18, 'B': 18, 'C': 16, 'D': 12,
        'E': 18, 'F': 16, 'G': 16, 'H': 4,
        'I': 14, 'J': 15, 'K': 12.5, 'L': 12.5,
        'M': 12.5, 'N': 12.5, 'O': 12.5, 'P': 12.5,
    }
    for col, width in anchos.items():
        ws.column_dimensions[col].width = width

    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_LETTER
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.print_area = 'A1:P29'

    # Encabezado institucional A1:G5
    ws.merge_cells('A1:A5')
    ws.merge_cells('B1:G1')
    ws.merge_cells('B2:G2')
    ws.merge_cells('B3:G3')
    ws.merge_cells('B4:C4')
    ws.merge_cells('B5:C5')
    ws.merge_cells('F4:G4')
    ws.merge_cells('F5:G5')

    ws['B1'] = 'INDICADORES DE GESTIÓN'
    ws['B1'].font = Font(bold=True, size=13, color='0F172A')
    ws['B1'].alignment = Alignment(horizontal='center', vertical='center')

    ws['B2'] = 'INFORMACIÓN DOCUMENTADA'
    ws['B2'].font = Font(bold=True, size=10, color='334155')
    ws['B2'].alignment = Alignment(horizontal='center', vertical='center')

    ws['B3'] = '9.1 SEGUIMIENTO, MEDICIÓN, ANÁLISIS Y EVALUACIÓN'
    ws['B3'].font = Font(bold=True, size=9, color='475569')
    ws['B3'].alignment = Alignment(horizontal='center', vertical='center')

    for ref, texto in (
        ('B4', 'Nº DE IDENTIFICACIÓN:'), ('D4', 'VERSIÓN:'), ('E4', 'EDICIÓN:'),
        ('F4', 'FECHA DE VIGENCIA:'),
        ('B5', 'SGC-FOR-018'), ('D5', '1'), ('E5', '1'),
        ('F5', '15/04/2025'),
    ):
        cell = ws[ref]
        cell.value = texto
        cell.font = Font(bold=ref.endswith('4') or ref == 'B5', size=9)
        cell.alignment = Alignment(horizontal='center', vertical='center')

    logo_path = _ruta_logo_png()
    if logo_path:
        try:
            img = XLImage(logo_path)
            img.width = 76
            img.height = 76
            ws.add_image(img, 'A1')
        except Exception:  # noqa: BLE001
            pass

    for r in range(1, 6):
        ws.row_dimensions[r].height = 18
    _aplicar_borde_rango(ws, 1, 1, 7, 5)

    # Proceso / Departamento / Gerencia
    ws.merge_cells('A7:G7')
    ws.merge_cells('A8:G8')
    ws['A7'] = 'PROCESO / DEPARTAMENTO / GERENCIA'
    ws['A7'].fill = _FILL_YELLOW
    ws['A7'].font = Font(bold=True, size=9)
    ws['A7'].alignment = Alignment(horizontal='center', vertical='center')
    ws['A8'] = _celda_segura(encabezado_proceso)
    ws['A8'].alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    ws.row_dimensions[8].height = 24
    _aplicar_borde_rango(ws, 1, 7, 7, 8)

    # Objetivo General
    ws.merge_cells('A9:G9')
    ws['A9'] = 'OBJETIVO GENERAL'
    ws['A9'].fill = _FILL_YELLOW
    ws['A9'].font = Font(bold=True, size=9)
    ws['A9'].alignment = Alignment(horizontal='center', vertical='center')

    for fila, lbl, val in (
        (10, '¿Qué?', indicador.objetivo_que or indicador.objetivo),
        (11, '¿Cómo?', indicador.objetivo_como or 'Mediante seguimiento periódico del indicador.'),
        (12, '¿Para Qué?', indicador.objetivo_para_que or 'Garantizar el desempeño y mejora continua del proceso.'),
    ):
        ws.merge_cells(f'B{fila}:G{fila}')
        c_lbl = ws[f'A{fila}']
        c_lbl.value = lbl
        c_lbl.font = Font(bold=True, size=9)
        c_lbl.alignment = Alignment(horizontal='left', vertical='center')
        c_val = ws[f'B{fila}']
        c_val.value = _celda_segura(val)
        c_val.font = Font(size=9)
        c_val.alignment = Alignment(horizontal='left', vertical='center', wrap_text=True)
        ws.row_dimensions[fila].height = 24
    _aplicar_borde_rango(ws, 1, 9, 7, 12)

    # Nombre del indicador
    ws.merge_cells('A14:G14')
    ws.merge_cells('A15:G15')
    ws['A14'] = 'NOMBRE DEL INDICADOR'
    ws['A14'].fill = _FILL_YELLOW
    ws['A14'].font = Font(bold=True, size=9)
    ws['A14'].alignment = Alignment(horizontal='center', vertical='center')
    ws['A15'] = _celda_segura(f'{indicador.nombre} ({area_limpia})' if area_limpia else indicador.nombre)
    ws['A15'].font = Font(bold=True, size=11, color='0F172A')
    ws['A15'].alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    ws.row_dimensions[15].height = 26
    _aplicar_borde_rango(ws, 1, 14, 7, 15)

    # Fórmula / Unidades / Glosario
    ws.merge_cells('A16:C16')
    ws['A16'] = 'FÓRMULA DEL CÁLCULO'
    ws['A16'].fill = _FILL_YELLOW
    ws['A16'].font = Font(bold=True, size=9)
    ws['A16'].alignment = Alignment(horizontal='center', vertical='center')

    ws['D16'] = 'UNIDADES'
    ws['D16'].fill = _FILL_YELLOW
    ws['D16'].font = Font(bold=True, size=9)
    ws['D16'].alignment = Alignment(horizontal='center', vertical='center')

    ws.merge_cells('E16:G16')
    ws['E16'] = 'GLOSARIO'
    ws['E16'].fill = _FILL_YELLOW
    ws['E16'].font = Font(bold=True, size=9)
    ws['E16'].alignment = Alignment(horizontal='center', vertical='center')

    ws.merge_cells('A17:C20')
    ws['A17'] = _celda_segura(indicador.formula_legible())
    ws['A17'].font = Font(bold=True, size=10)
    ws['A17'].alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)

    ws.merge_cells('D17:D20')
    ws['D17'] = indicador.unidad or '—'
    ws['D17'].font = Font(bold=True, size=11)
    ws['D17'].alignment = Alignment(horizontal='center', vertical='center')

    ws.merge_cells('E17:G20')
    glosario_txt = (indicador.glosario or '').strip()
    if not glosario_txt:
        partes_g = []
        if indicador.etiqueta_numerador:
            partes_g.append(f'Numerador: {indicador.etiqueta_numerador}')
        if indicador.etiqueta_denominador:
            partes_g.append(f'Denominador: {indicador.etiqueta_denominador}')
        glosario_txt = '\n'.join(partes_g) or '—'
    ws['E17'] = _celda_segura(glosario_txt)
    ws['E17'].font = Font(size=8.5)
    ws['E17'].alignment = Alignment(horizontal='left', vertical='center', wrap_text=True)
    for r in range(18, 21):
        ws.row_dimensions[r].height = 21
    _aplicar_borde_rango(ws, 1, 16, 7, 20)

    # Estado, Meta, Rango, Tendencia + Alerta Estratégica
    for col_ref, titulo in (('A21', 'ESTADO'), ('B21', 'META'), ('C21', 'RANGO'), ('D21', 'TENDENCIA')):
        c = ws[col_ref]
        c.value = titulo
        c.fill = _FILL_YELLOW
        c.font = Font(bold=True, size=9)
        c.alignment = Alignment(horizontal='center', vertical='center')
    ws.merge_cells('E21:G21')
    ws['E21'] = 'ALERTA ESTRATÉGICA'
    ws['E21'].fill = _FILL_YELLOW
    ws['E21'].font = Font(bold=True, size=9)
    ws['E21'].alignment = Alignment(horizontal='center', vertical='center')

    estado_txt = 'Sin datos'
    if ultima and ultima.valor_calculado is not None:
        u = f' {indicador.unidad}' if indicador.unidad else ''
        estado_txt = f'{Indicador_fmt_num(ultima.valor_calculado)}{u}'

    op_meta = cfg_meta['meta_operador']
    tendencia_auto = (
        'Mayor es mejor' if op_meta in ('gte', 'gt')
        else ('Menor es mejor' if op_meta in ('lte', 'lt')
              else ('Dentro de rango' if op_meta == 'between' else '—'))
    )
    for col_l, val_txt in (
        ('A', estado_txt),
        ('B', indicador.meta_display(area_medicion=area_limpia) or '—'),
        ('C', indicador.rango_display(area_medicion=area_limpia) or '—'),
        ('D', indicador.tendencia_esperada or tendencia_auto),
    ):
        ws.merge_cells(f'{col_l}22:{col_l}24')
        cell = ws[f'{col_l}22']
        cell.value = _celda_segura(val_txt)
        cell.font = Font(bold=(col_l in ('A', 'B')), size=9.5)
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)

    for row_a, etiqueta, fill_a, txt_color, cond in (
        (22, 'VERDE', _FILL_VERDE_FUERTE, '052E16', alertas['verde']),
        (23, 'AMARILLO', _FILL_AMARILLO_FUERTE, '422006', alertas['amarillo']),
        (24, 'ROJO', _FILL_ROJO_FUERTE, 'FFFFFF', alertas['rojo']),
    ):
        c_lbl = ws[f'E{row_a}']
        c_lbl.value = etiqueta
        c_lbl.fill = fill_a
        c_lbl.font = Font(bold=True, size=8.5, color=txt_color)
        c_lbl.alignment = Alignment(horizontal='center', vertical='center')
        ws.merge_cells(f'F{row_a}:G{row_a}')
        c_val = ws[f'F{row_a}']
        c_val.value = _celda_segura(cond)
        c_val.font = Font(bold=True, size=9)
        c_val.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        ws.row_dimensions[row_a].height = 20
    _aplicar_borde_rango(ws, 1, 21, 7, 24)

    # Fuente / Frecuencia / Impacto
    ws.merge_cells('A25:B25')
    ws.merge_cells('C25:D25')
    ws.merge_cells('E25:G25')
    ws['A25'] = 'FUENTE'
    ws['C25'] = 'FRECUENCIA'
    ws['E25'] = 'IMPACTO DEL RESULTADO'
    for ref in ('A25', 'C25', 'E25'):
        ws[ref].fill = _FILL_YELLOW
        ws[ref].font = Font(bold=True, size=9)
        ws[ref].alignment = Alignment(horizontal='center', vertical='center')

    ws.merge_cells('A26:B26')
    ws.merge_cells('C26:D26')
    ws.merge_cells('E26:G26')
    ws['A26'] = _celda_segura(indicador.fuente_datos or 'Registros del departamento / POLIDOC')
    ws['C26'] = _celda_segura(indicador.get_frecuencia_display())
    ws['E26'] = _celda_segura(indicador.impacto_resultado or '—')
    for ref in ('A26', 'C26', 'E26'):
        ws[ref].font = Font(size=9)
        ws[ref].alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    ws.row_dimensions[26].height = 28
    _aplicar_borde_rango(ws, 1, 25, 7, 26)

    # Responsables
    ws.merge_cells('A27:C27')
    ws.merge_cells('D27:G27')
    ws['A27'] = 'RESPONSABLE DE PRESENTAR EL INDICADOR'
    ws['D27'] = 'RESPONSABLE DE LOS PLANES DE ACCIÓN'
    for ref in ('A27', 'D27'):
        ws[ref].fill = _FILL_YELLOW
        ws[ref].font = Font(bold=True, size=9)
        ws[ref].alignment = Alignment(horizontal='center', vertical='center')

    ws.merge_cells('A28:C28')
    ws.merge_cells('D28:G28')
    ws['A28'] = _celda_segura(indicador.responsable_cargo or '—')
    ws['D28'] = _celda_segura(indicador.responsable_planes_accion or indicador.responsable_cargo or '—')
    for ref in ('A28', 'D28'):
        ws[ref].font = Font(size=9)
        ws[ref].alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    ws.row_dimensions[28].height = 28
    _aplicar_borde_rango(ws, 1, 27, 7, 28)

    # Histórico anual (I16:P29) + BarChart
    ws.merge_cells('I16:P16')
    ws['I16'] = f'HISTÓRICO DEL INDICADOR ({anio_int})'
    ws['I16'].fill = _FILL_YELLOW
    ws['I16'].font = Font(bold=True, size=9)
    ws['I16'].alignment = Alignment(horizontal='center', vertical='center')

    ws['I17'] = 'FRECUENCIA'
    ws['J17'] = _celda_segura(f'ESTADO\n{area_limpia.upper()}') if area_limpia else 'ESTADO'
    for ref in ('I17', 'J17'):
        ws[ref].fill = _FILL_YELLOW
        ws[ref].font = Font(bold=True, size=9)
        ws[ref].alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    ws.row_dimensions[17].height = 28

    fills_sem = {
        'verde': _FILL_VERDE_SUAVE,
        'amarillo': _FILL_AMARILLO_SUAVE,
        'rojo': _FILL_ROJO_SUAVE,
    }
    for i, mes_nombre in enumerate(MESES_LARGOS):
        r = 18 + i
        ws[f'I{r}'] = mes_nombre.upper()
        ws[f'I{r}'].font = Font(size=8.5, bold=True)
        ws[f'I{r}'].alignment = Alignment(horizontal='left', vertical='center')
        c_val = ws[f'J{r}']
        if valores_mes[i] is not None:
            c_val.value = valores_mes[i]
            c_val.number_format = '0.##'
            fill_m = fills_sem.get(semaforos_mes[i])
            if fill_m is not None:
                c_val.fill = fill_m
        c_val.font = Font(size=8.5, bold=(valores_mes[i] is not None))
        c_val.alignment = Alignment(horizontal='center', vertical='center')
        ws.row_dimensions[r].height = 17
    _aplicar_borde_rango(ws, 9, 16, 10, 29)
    _aplicar_borde_rango(ws, 9, 16, 16, 16)
    for r in range(17, 29):
        ws.cell(row=r, column=16).border = Border(right=_THIN)
    for c in range(11, 16):
        ws.cell(row=29, column=c).border = Border(bottom=_THIN)
    ws.cell(row=29, column=16).border = Border(right=_THIN, bottom=_THIN)

    chart = BarChart()
    chart.type = 'col'
    chart.style = 10
    chart.title = (
        f'{indicador.nombre[:36]} — {area_limpia[:18]} ({anio_int})'
        if area_limpia
        else f'{indicador.nombre[:45]} ({anio_int})'
    )
    chart.y_axis.title = indicador.unidad or 'Valor'
    chart.legend = None
    data_ref = Reference(ws, min_col=10, min_row=17, max_row=29)
    cats_ref = Reference(ws, min_col=9, min_row=18, max_row=29)
    chart.add_data(data_ref, titles_from_data=True)
    chart.set_categories(cats_ref)
    anchor_chart = TwoCellAnchor(
        editAs='twoCell',
        _from=AnchorMarker(col=10, colOff=38100, row=16, rowOff=38100),
        to=AnchorMarker(col=16, colOff=0, row=29, rowOff=0),
    )
    ws.add_chart(chart, anchor_chart)


def generar_sgc_for_018_xlsx(
    indicador,
    anio: int,
    *,
    empresa: str = '',
    area_medicion: str = '',
    todas_las_areas: bool = False,
) -> bytes:
    """Genera la ficha oficial ``SGC-FOR-018`` (Indicadores de Gestión) en XLSX."""
    anio_int = int(anio)
    wb = Workbook()
    usados: set[str] = set()
    areas = indicador.nombres_areas_medicion() if hasattr(indicador, 'nombres_areas_medicion') else []

    if todas_las_areas and areas:
        for idx, area_nom in enumerate(areas):
            ws = wb.active if idx == 0 else wb.create_sheet()
            ws.title = _nombre_hoja_excel_unico(area_nom, usados)
            _poblar_hoja_sgc_for_018(ws, indicador, anio_int, empresa=empresa, area_medicion=area_nom)
    else:
        area_eff = str(area_medicion or '').strip()
        if not area_eff and areas:
            area_eff = areas[0]
        ws = wb.active
        ws.title = _nombre_hoja_excel_unico(area_eff or 'SGC-FOR-018', usados)
        _poblar_hoja_sgc_for_018(ws, indicador, anio_int, empresa=empresa, area_medicion=area_eff)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def generar_sgc_for_018_consolidado_xlsx(
    indicadores,
    anio: int,
    *,
    empresa: str = '',
) -> bytes:
    """Genera un único libro XLSX con una hoja ``SGC-FOR-018`` por cada indicador y área."""
    anio_int = int(anio)
    wb = Workbook()
    usados: set[str] = set()
    hojas_creadas = 0

    for ind in indicadores:
        emp_ind = (empresa or '').strip().upper() or _empresa_por_defecto_indicador(ind)
        areas = ind.nombres_areas_medicion() if hasattr(ind, 'nombres_areas_medicion') else []
        for area_nom in (areas or ['']):
            ws = wb.active if hojas_creadas == 0 else wb.create_sheet()
            base_nombre = f'{ind.nombre[:18]} {area_nom[:11]}'.strip() if area_nom else ind.nombre[:31]
            ws.title = _nombre_hoja_excel_unico(base_nombre, usados)
            _poblar_hoja_sgc_for_018(
                ws, ind, anio_int, empresa=emp_ind, area_medicion=area_nom,
            )
            hojas_creadas += 1

    if hojas_creadas == 0:
        ws = wb.active
        ws.title = 'Sin indicadores'
        ws['A1'] = f'No hay indicadores para exportar ({anio_int}).'

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def generar_sgc_for_018_pdf(
    indicador,
    anio: int,
    *,
    empresa: str = '',
    area_medicion: str = '',
) -> bytes:
    """Genera el PDF oficial ``SGC-FOR-018`` convirtiendo el XLSX vía LibreOffice."""
    xlsx_bytes = generar_sgc_for_018_xlsx(
        indicador, anio, empresa=empresa, area_medicion=area_medicion,
    )
    return _convertir_xlsx_bytes_a_pdf(xlsx_bytes)


def generar_matriz_objetivos_xlsx(datos_matriz: dict[str, Any]) -> bytes:
    """Genera la Matriz 6.2 ``PTH-FOR-010`` (PTCA/PTH/FP) o ``FS-FOR-007`` (FS)."""
    codigo = datos_matriz.get('codigo_formato') or 'PTH-FOR-010'
    anio = datos_matriz.get('anio')
    empresa = datos_matriz.get('empresa') or 'PTCA'
    politica = datos_matriz.get('politica_calidad') or ''
    filas = datos_matriz.get('filas') or []

    wb = Workbook()
    ws = wb.active
    ws.title = codigo
    ws.views.sheetView[0].showGridLines = True

    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_TABLOID
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0

    for idx_col in range(1, 31):
        col = get_column_letter(idx_col)
        if idx_col <= 14:
            ws.column_dimensions[col].width = 11
        elif idx_col <= 16:
            ws.column_dimensions[col].width = 11
        elif idx_col <= 28:
            ws.column_dimensions[col].width = 7
        else:
            ws.column_dimensions[col].width = 12

    # Encabezado institucional A1:AD8
    ws.merge_cells('A1:B5')
    ws.merge_cells('C1:AD2')
    ws.merge_cells('C3:AD3')
    ws.merge_cells('C4:AD5')
    ws.merge_cells('A6:E7')
    ws.merge_cells('F6:K7')
    ws.merge_cells('L6:Q7')
    ws.merge_cells('R6:X7')
    ws.merge_cells('Y6:AD7')
    ws.merge_cells('A8:AD8')

    ws['C1'] = 'OBJETIVOS DE LA CALIDAD Y PLANIFICACIÓN PARA LOGRARLOS'
    ws['C1'].font = Font(bold=True, size=13, color='0F172A')
    ws['C1'].alignment = Alignment(horizontal='center', vertical='center')

    ws['C3'] = 'INFORMACIÓN DOCUMENTADA'
    ws['C3'].font = Font(bold=True, size=10, color='334155')
    ws['C3'].alignment = Alignment(horizontal='center', vertical='center')

    ws['C4'] = '6.2 OBJETIVOS DE LA CALIDAD Y PLANIFICACIÓN PARA LOGRARLOS'
    ws['C4'].font = Font(bold=True, size=10, color='475569')
    ws['C4'].alignment = Alignment(horizontal='center', vertical='center')

    meses_cabecera = list(datos_matriz.get('meses_cabecera') or MESES_CORTOS)
    mes_inicio = int(datos_matriz.get('mes_inicio') or 1)
    if mes_inicio > 1 and meses_cabecera:
        periodo_lbl = f'{meses_cabecera[0]}–{meses_cabecera[-1]}'
    else:
        periodo_lbl = f'AÑO {anio}'
    meta_cells = (
        ('A6', f'Nº DE IDENTIFICACIÓN: {codigo}'),
        ('F6', 'VERSIÓN: 1'),
        ('L6', 'EDICIÓN: 1'),
        ('R6', 'FECHA DE VIGENCIA: 18/03/2025'),
        ('Y6', f'EMPRESA: {empresa} · {periodo_lbl}'),
    )
    for ref, txt in meta_cells:
        ws[ref] = txt
        ws[ref].font = Font(bold=True, size=9)
        ws[ref].alignment = Alignment(horizontal='center', vertical='center')

    ws['A8'] = 'PROCEDIMIENTO DE PLANIFICACIÓN ESTRATÉGICA'
    ws['A8'].fill = _FILL_HEADER
    ws['A8'].font = Font(bold=True, size=9)
    ws['A8'].alignment = Alignment(horizontal='center', vertical='center')

    logo_path = _ruta_logo_png()
    if logo_path:
        try:
            img = XLImage(logo_path)
            img.width = 74
            img.height = 74
            ws.add_image(img, 'A1')
        except Exception:  # noqa: BLE001
            pass

    _aplicar_borde_rango(ws, 1, 1, 30, 8)

    # Cabeceras tabla fila 10
    bloques_hdr = [
        ('A10:B10', 'POLÍTICA DE LA CALIDAD'),
        ('C10:D10', 'OBJETIVOS GENERALES'),
        ('E10:F10', 'OBJETIVOS ESPECÍFICOS'),
        ('G10:H10', 'PROCESOS'),
        ('I10:J10', 'RESPONSABLE'),
        ('K10:L10', 'NOMBRE DEL INDICADOR'),
        ('M10:N10', 'FÓRMULA DEL INDICADOR'),
        ('O10:O10', 'META'),
        ('P10:P10', 'FRECUENCIA'),
    ]
    for rng, txt in bloques_hdr:
        ini, fin = rng.split(':')
        if ini != fin:
            ws.merge_cells(rng)
        c = ws[ini]
        c.value = txt
        c.fill = _FILL_HEADER
        c.font = Font(bold=True, size=8.5)
        c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)

    for m_idx, mes_lbl in enumerate(meses_cabecera):
        c = ws.cell(row=10, column=17 + m_idx, value=mes_lbl)
        c.fill = _FILL_HEADER
        c.font = Font(bold=True, size=8.5)
        c.alignment = Alignment(horizontal='center', vertical='center')

    ws.merge_cells('AC10:AD10')
    ws['AC10'] = 'TENDENCIA'
    ws['AC10'].fill = _FILL_HEADER
    ws['AC10'].font = Font(bold=True, size=8.5)
    ws['AC10'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[10].height = 28
    _aplicar_borde_rango(ws, 1, 10, 30, 10)

    total_filas = max(len(filas), 1)
    fila_fin = 10 + total_filas
    if fila_fin > 11:
        ws.merge_cells(f'A11:B{fila_fin}')
    else:
        ws.merge_cells('A11:B11')
    ws['A11'] = _celda_segura(politica or '—')
    ws['A11'].font = Font(size=9)
    ws['A11'].alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)

    fills_sem = {
        'verde': _FILL_VERDE_SUAVE,
        'amarillo': _FILL_AMARILLO_SUAVE,
        'rojo': _FILL_ROJO_SUAVE,
    }

    if not filas:
        ws.merge_cells('C11:AD11')
        ws['C11'] = 'No hay indicadores activos registrados para este alcance.'
        ws['C11'].alignment = Alignment(horizontal='center', vertical='center')
        ws.row_dimensions[11].height = 30
        _aplicar_borde_rango(ws, 1, 11, 30, 11)
    else:
        for offset, fila in enumerate(filas):
            r = 11 + offset
            ws.row_dimensions[r].height = 38
            nombre_celda = fila.get('nombre_indicador') or ''
            if fila.get('area_label'):
                nombre_celda = f"{nombre_celda}\n[Área: {fila['area_label']}]"
            pares = (
                (f'C{r}:D{r}', fila.get('objetivo_general') or ''),
                (f'E{r}:F{r}', fila.get('objetivo_especifico') or ''),
                (f'G{r}:H{r}', fila.get('procesos') or ''),
                (f'I{r}:J{r}', fila.get('responsable') or ''),
                (f'K{r}:L{r}', nombre_celda),
                (f'M{r}:N{r}', fila.get('formula_legible') or ''),
            )
            for rng, val in pares:
                ws.merge_cells(rng)
                ini = rng.split(':')[0]
                c = ws[ini]
                c.value = _celda_segura(val)
                c.font = Font(size=8.5)
                c.alignment = Alignment(horizontal='left', vertical='center', wrap_text=True)

            for col_l, val in (('O', fila.get('meta_display') or '—'), ('P', fila.get('frecuencia_display') or '—')):
                c = ws[f'{col_l}{r}']
                c.value = _celda_segura(val)
                c.font = Font(size=8.5, bold=(col_l == 'O'))
                c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)

            for m_idx, cel_m in enumerate(fila.get('meses') or []):
                c = ws.cell(row=r, column=17 + m_idx)
                if cel_m.get('valor') is not None:
                    c.value = cel_m['valor']
                    c.number_format = '0.##'
                fill = fills_sem.get(cel_m.get('semaforo') or '')
                if fill is not None:
                    c.fill = fill
                c.font = Font(size=8, bold=(cel_m.get('valor') is not None))
                c.alignment = Alignment(horizontal='center', vertical='center')

            serie = fila.get('valores_serie') or []
            if len(serie) >= 2:
                delta = serie[-1] - serie[0]
                tend_txt = '↗ Al alza' if delta > 0 else ('↘ A la baja' if delta < 0 else '→ Estable')
            elif len(serie) == 1:
                tend_txt = f'{Indicador_fmt_num(serie[0])}'
            else:
                tend_txt = '—'
            ws.merge_cells(f'AC{r}:AD{r}')
            ws[f'AC{r}'] = tend_txt
            ws[f'AC{r}'].font = Font(size=8.5, bold=True)
            ws[f'AC{r}'].alignment = Alignment(horizontal='center', vertical='center')

        _aplicar_borde_rango(ws, 1, 11, 30, fila_fin)

    ws.print_area = f'A1:AD{fila_fin}'
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def generar_matriz_objetivos_pdf(datos_matriz: dict[str, Any]) -> bytes:
    """Genera el PDF de la Matriz 6.2 (``PTH-FOR-010`` o ``FS-FOR-007``)."""
    xlsx_bytes = generar_matriz_objetivos_xlsx(datos_matriz)
    return _convertir_xlsx_bytes_a_pdf(xlsx_bytes)
