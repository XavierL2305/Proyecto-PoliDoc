"""Exportación XLSX/PDF del Análisis Anual de Contexto (SGC-IDL-001..004)."""
import io
import logging
import re
import textwrap

from django.core.files.base import ContentFile
from django.db import transaction

from . import contexto_estrategico as svc
from .xlsx_comun import _una_pagina_de_ancho, xlsx_bytes_a_pdf

logger = logging.getLogger(__name__)

HOJA_ESCALAS = 'ESCALAS REFERENCIA'

_COLOR_CABECERA = '1E3A5F'
_COLOR_SUBCAB = 'E2E8F0'
_COLOR_SECCION = 'F1F5F9'
_COLOR_BORDE = 'CBD5E1'

_ESTILOS_CLASIF = {
    'F': ('DCFCE7', '166534'),
    'D': ('FEF3C7', '92400E'),
    'O': ('DBEAFE', '1E40AF'),
    'A': ('FEE2E2', '991B1B'),
}

_ESTILOS_SEVERIDAD = {
    'EXTREMO': ('FEE2E2', '991B1B'),
    'ALTO': ('FFEDD5', '9A3412'),
    'MODERADO': ('FEF9C3', '854D0E'),
    'BAJO': ('DCFCE7', '166534'),
}

_PREFIJOS_FORMULA = ('=', '+', '-', '@', '\t', '\r')


def _texto_celda(val):
    """Neutraliza Formula Injection anteponiendo apóstrofe en cadenas peligrosas."""
    if val is None:
        return ''
    texto = str(val)
    if texto.lstrip().startswith(_PREFIJOS_FORMULA):
        return f"'{texto}"
    return texto


def _asignar_texto(celda, val):
    celda.value = _texto_celda(val)
    celda.data_type = 's'
    return celda


def _borde():
    from openpyxl.styles import Border, Side

    lado = Side(style='thin', color=_COLOR_BORDE)
    return Border(left=lado, right=lado, top=lado, bottom=lado)


def _lineas_envueltas(texto, ancho):
    limite = max(8, int(ancho * 0.85))
    total = 0
    for parrafo in str(texto or '').split('\n'):
        env = textwrap.wrap(
            parrafo, width=limite, break_long_words=True,
            break_on_hyphens=True,
        ) or ['']
        total += len(env)
    return max(1, total)


def _ajustar_alto_fila(hoja, fila, pares_texto_ancho, alto_min=20):
    max_lineas = 1
    for texto, ancho in pares_texto_ancho:
        if texto:
            lineas = _lineas_envueltas(texto, ancho)
            if lineas > max_lineas:
                max_lineas = lineas
    hoja.row_dimensions[fila].height = min(409, max(alto_min, max_lineas * 14.5 + 8))


def _configurar_hoja(hoja, anchos, *, landscape=False):
    hoja.page_setup.orientation = 'landscape' if landscape else 'portrait'
    hoja.page_setup.paperSize = hoja.PAPERSIZE_LETTER
    hoja.page_margins.left = 0.35
    hoja.page_margins.right = 0.35
    hoja.page_margins.top = 0.45
    hoja.page_margins.bottom = 0.45
    hoja.sheet_view.showGridLines = True
    for col, ancho in anchos.items():
        hoja.column_dimensions[col].width = ancho


def _pintar_encabezado(hoja, max_col, titulo, clausula, codigo, analisis):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    ultima = get_column_letter(max_col)
    borde = _borde()
    fill_azul = PatternFill('solid', fgColor=_COLOR_CABECERA)
    fill_sub = PatternFill('solid', fgColor=_COLOR_SUBCAB)

    hoja.merge_cells(f'A1:{ultima}1')
    _asignar_texto(hoja['A1'], titulo)
    hoja['A1'].font = Font(name='Arial', size=12, bold=True, color='FFFFFF')
    hoja['A1'].fill = fill_azul
    hoja['A1'].alignment = Alignment(horizontal='center', vertical='center')
    hoja.row_dimensions[1].height = 24

    hoja.merge_cells(f'A2:{ultima}2')
    _asignar_texto(hoja['A2'], f'INFORMACIÓN DOCUMENTADA · {clausula}')
    hoja['A2'].font = Font(name='Arial', size=9, bold=True, color='1E293B')
    hoja['A2'].fill = fill_sub
    hoja['A2'].alignment = Alignment(horizontal='center', vertical='center')
    hoja.row_dimensions[2].height = 18

    vigencia = (
        analisis.fecha_vigencia.strftime('%d/%m/%Y')
        if analisis.fecha_vigencia else '—'
    )
    aprobado_txt = ''
    if analisis.aprobado_por_id:
        nombre_ap = analisis.aprobado_por.get_full_name() or analisis.aprobado_por.username
        fecha_ap = (
            analisis.aprobado_en.strftime('%d/%m/%Y')
            if analisis.aprobado_en else ''
        )
        aprobado_txt = f'   |   Aprobado por: {nombre_ap}' + (
            f' ({fecha_ap})' if fecha_ap else ''
        )

    ambito_txt = (
        '   |   Ámbito: Consolidado Gerencia General'
        if getattr(analisis, 'ambito', 'departamental') == 'gerencia_consolidado'
        else ''
    )
    info = (
        f'N° ID: {codigo or "—"}   |   Departamento: {analisis.departamento.codigo} — '
        f'{analisis.departamento.nombre}{ambito_txt}   |   Año: {analisis.anio}   |   '
        f'Ver: {analisis.version} · Ed: {analisis.edicion}   |   '
        f'Vigencia: {vigencia}   |   Estado: {analisis.get_estado_display()}{aprobado_txt}'
    )
    hoja.merge_cells(f'A3:{ultima}3')
    _asignar_texto(hoja['A3'], info)
    hoja['A3'].font = Font(name='Arial', size=8.5, color='334155')
    hoja['A3'].alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    hoja.row_dimensions[3].height = 30

    for r in range(1, 4):
        for c in range(1, max_col + 1):
            hoja.cell(r, c).border = borde
    return 5


def _pintar_herramienta(hoja, herramienta, dimensiones, datos, analisis):
    from openpyxl.styles import Alignment, Font, PatternFill

    anchos = {'A': 8, 'B': 8, 'C': 8, 'D': 8, 'E': 28, 'F': 58}
    _configurar_hoja(hoja, anchos, landscape=False)
    titulo = '5 FUERZAS DE PORTER' if herramienta == 'porter' else 'ANÁLISIS PESTEL'
    fila = _pintar_encabezado(
        hoja, 6, f'{titulo} — CONTEXTO DE LA ORGANIZACIÓN',
        '4.1 COMPRENSIÓN DE LA ORGANIZACIÓN Y SU CONTEXTO',
        analisis.codigo_contexto, analisis,
    )

    borde = _borde()
    fill_hdr = PatternFill('solid', fgColor=_COLOR_CABECERA)
    fill_dim = PatternFill('solid', fgColor=_COLOR_SECCION)
    font_hdr = Font(name='Arial', size=9, bold=True, color='FFFFFF')
    font_txt = Font(name='Arial', size=9, color='0F172A')

    headers = ['F', 'D', 'O', 'A', 'Dimensión', 'Causa / Hallazgo identificado']
    for col_idx, texto in enumerate(headers, start=1):
        celda = hoja.cell(fila, col_idx, texto)
        celda.font = font_hdr
        celda.fill = fill_hdr
        celda.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        celda.border = borde
    hoja.row_dimensions[fila].height = 22
    fila += 1

    por_dim = {}
    for f in datos['factores']:
        if f['herramienta'] == herramienta:
            por_dim.setdefault(f['dimension'], []).append(f)

    for dim in dimensiones:
        hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=6)
        celda_dim = hoja.cell(fila, 1, dim['nombre'].upper())
        celda_dim.font = Font(name='Arial', size=9, bold=True, color='1E3A5F')
        celda_dim.fill = fill_dim
        celda_dim.alignment = Alignment(horizontal='left', vertical='center')
        for c in range(1, 7):
            hoja.cell(fila, c).border = borde
            hoja.cell(fila, c).fill = fill_dim
        hoja.row_dimensions[fila].height = 20
        fila += 1

        lista = por_dim.get(dim['clave']) or []
        if not lista:
            hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=6)
            vacia = hoja.cell(fila, 1, 'Sin factores registrados en esta dimensión.')
            vacia.font = Font(name='Arial', size=8.5, italic=True, color='64748B')
            for c in range(1, 7):
                hoja.cell(fila, c).border = borde
            hoja.row_dimensions[fila].height = 18
            fila += 1
            continue

        for item in lista:
            clasif = item['clasificacion']
            for idx, letra in enumerate(('F', 'D', 'O', 'A'), start=1):
                c = hoja.cell(fila, idx)
                _asignar_texto(c, item['codigo_foda'] if clasif == letra else '')
                c.alignment = Alignment(horizontal='center', vertical='center')
                c.border = borde
                if clasif == letra and letra in _ESTILOS_CLASIF:
                    bg, fg = _ESTILOS_CLASIF[letra]
                    c.fill = PatternFill('solid', fgColor=bg)
                    c.font = Font(name='Arial', size=9, bold=True, color=fg)
                else:
                    c.font = font_txt
            c_dim = hoja.cell(fila, 5)
            _asignar_texto(c_dim, item['dimension_nombre'])
            c_dim.font = font_txt
            c_dim.alignment = Alignment(horizontal='left', vertical='top', wrap_text=True)
            c_dim.border = borde

            c_desc = hoja.cell(fila, 6)
            _asignar_texto(c_desc, item['descripcion'])
            c_desc.font = font_txt
            c_desc.alignment = Alignment(horizontal='left', vertical='top', wrap_text=True)
            c_desc.border = borde

            _ajustar_alto_fila(
                hoja, fila,
                [(item['dimension_nombre'], anchos['E']), (item['descripcion'], anchos['F'])],
            )
            fila += 1

    hoja.print_area = f'A1:F{max(fila - 1, 6)}'


def _etiqueta_traza_foda(item):
    partes = [item.get('dimension_nombre') or '']
    if item.get('origen_dpr_codigo'):
        partes.append(f"DPR {item['origen_dpr_codigo']}")
    if item.get('origen_departamento_codigo'):
        partes.append(item['origen_departamento_codigo'])
    if item.get('creado_por_nombre'):
        partes.append(item['creado_por_nombre'])
    limpias = [p for p in partes if p]
    return f" [{' · '.join(limpias)}]" if limpias else ''


def _pintar_foda(hoja, datos, analisis):
    from openpyxl.styles import Alignment, Font, PatternFill

    anchos = {'A': 9, 'B': 42, 'C': 9, 'D': 42}
    _configurar_hoja(hoja, anchos, landscape=False)
    fila = _pintar_encabezado(
        hoja, 4, 'MATRIZ FODA — CONTEXTO DE LA ORGANIZACIÓN',
        '4.1 COMPRENSIÓN DE LA ORGANIZACIÓN Y SU CONTEXTO',
        analisis.codigo_contexto, analisis,
    )
    borde = _borde()

    bloques = [
        ('FACTORES INTERNOS', 'FORTALEZAS', 'F', 'DEBILIDADES', 'D'),
        ('FACTORES EXTERNOS', 'OPORTUNIDADES', 'O', 'AMENAZAS', 'A'),
    ]
    for titulo_bloque, tit_izq, cl_izq, tit_der, cl_der in bloques:
        hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=4)
        c_b = hoja.cell(fila, 1, titulo_bloque)
        c_b.font = Font(name='Arial', size=9.5, bold=True, color='FFFFFF')
        c_b.fill = PatternFill('solid', fgColor=_COLOR_CABECERA)
        c_b.alignment = Alignment(horizontal='center', vertical='center')
        for c in range(1, 5):
            hoja.cell(fila, c).border = borde
            hoja.cell(fila, c).fill = PatternFill('solid', fgColor=_COLOR_CABECERA)
        hoja.row_dimensions[fila].height = 21
        fila += 1

        hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=2)
        hoja.merge_cells(start_row=fila, start_column=3, end_row=fila, end_column=4)
        bg_i, fg_i = _ESTILOS_CLASIF[cl_izq]
        bg_d, fg_d = _ESTILOS_CLASIF[cl_der]
        c_si = hoja.cell(fila, 1, tit_izq)
        c_si.font = Font(name='Arial', size=9, bold=True, color=fg_i)
        c_si.fill = PatternFill('solid', fgColor=bg_i)
        c_si.alignment = Alignment(horizontal='center', vertical='center')
        c_sd = hoja.cell(fila, 3, tit_der)
        c_sd.font = Font(name='Arial', size=9, bold=True, color=fg_d)
        c_sd.fill = PatternFill('solid', fgColor=bg_d)
        c_sd.alignment = Alignment(horizontal='center', vertical='center')
        for col_idx, bg in ((1, bg_i), (2, bg_i), (3, bg_d), (4, bg_d)):
            hoja.cell(fila, col_idx).border = borde
            hoja.cell(fila, col_idx).fill = PatternFill('solid', fgColor=bg)
        hoja.row_dimensions[fila].height = 20
        fila += 1

        izq = datos['foda'][cl_izq]
        der = datos['foda'][cl_der]
        total = max(len(izq), len(der), 1)
        for i in range(total):
            f_i = izq[i] if i < len(izq) else None
            f_d = der[i] if i < len(der) else None
            pares = []
            if f_i:
                c1 = hoja.cell(fila, 1)
                _asignar_texto(c1, f_i['codigo_foda'])
                c1.font = Font(name='Arial', size=9, bold=True, color=fg_i)
                c1.alignment = Alignment(horizontal='center', vertical='top')
                c2 = hoja.cell(fila, 2)
                txt_i = f"{f_i['descripcion']}{_etiqueta_traza_foda(f_i)}"
                _asignar_texto(c2, txt_i)
                c2.font = Font(name='Arial', size=9, color='0F172A')
                c2.alignment = Alignment(horizontal='left', vertical='top', wrap_text=True)
                pares.append((txt_i, anchos['B']))
            if f_d:
                c3 = hoja.cell(fila, 3)
                _asignar_texto(c3, f_d['codigo_foda'])
                c3.font = Font(name='Arial', size=9, bold=True, color=fg_d)
                c3.alignment = Alignment(horizontal='center', vertical='top')
                c4 = hoja.cell(fila, 4)
                txt_d = f"{f_d['descripcion']}{_etiqueta_traza_foda(f_d)}"
                _asignar_texto(c4, txt_d)
                c4.font = Font(name='Arial', size=9, color='0F172A')
                c4.alignment = Alignment(horizontal='left', vertical='top', wrap_text=True)
                pares.append((txt_d, anchos['D']))
            for col_idx in range(1, 5):
                hoja.cell(fila, col_idx).border = borde
            _ajustar_alto_fila(hoja, fila, pares, alto_min=20)
            fila += 1
        fila += 1

    if analisis.notas_contexto:
        hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=4)
        c_nt = hoja.cell(fila, 1)
        texto_notas = f'Notas / Definición del contexto: {analisis.notas_contexto}'
        _asignar_texto(c_nt, texto_notas)
        c_nt.font = Font(name='Arial', size=8.5, color='334155')
        c_nt.alignment = Alignment(horizontal='left', vertical='top', wrap_text=True)
        for col_idx in range(1, 5):
            hoja.cell(fila, col_idx).border = borde
        _ajustar_alto_fila(hoja, fila, [(texto_notas, 100)], alto_min=22)
        fila += 1

    hoja.print_area = f'A1:D{max(fila - 1, 8)}'


def _pintar_riesgos(hoja, datos, analisis):
    from openpyxl.styles import Alignment, Font, PatternFill

    anchos = {
        'A': 8, 'B': 32, 'C': 12, 'D': 15,
        'E': 16, 'F': 8, 'G': 16, 'H': 8,
        'I': 12, 'J': 8, 'K': 22, 'L': 30,
    }
    _configurar_hoja(hoja, anchos, landscape=True)
    fila = _pintar_encabezado(
        hoja, 12, 'ANÁLISIS DE RIESGOS',
        '6.1 ACCIONES PARA ABORDAR RIESGOS Y OPORTUNIDADES',
        analisis.codigo_riesgos, analisis,
    )
    borde = _borde()
    fill_hdr = PatternFill('solid', fgColor=_COLOR_CABECERA)
    font_hdr = Font(name='Arial', size=8.5, bold=True, color='FFFFFF')
    font_txt = Font(name='Arial', size=8.5, color='0F172A')

    headers = [
        'FODA', 'Identificación del Riesgo', 'Origen', 'Tipo de Riesgo',
        'Probabilidad', 'Niv. P', 'Impacto', 'Niv. I',
        'Severidad', 'P×I', 'Opción de Tratamiento', 'Acción para Abordar',
    ]
    for col_idx, texto in enumerate(headers, start=1):
        c = hoja.cell(fila, col_idx, texto)
        c.font = font_hdr
        c.fill = fill_hdr
        c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        c.border = borde
    hoja.row_dimensions[fila].height = 24
    fila += 1

    if not datos['riesgos']:
        hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=12)
        c = hoja.cell(fila, 1, 'No hay Debilidades ni Amenazas clasificadas todavía.')
        c.font = Font(name='Arial', size=9, italic=True, color='64748B')
        for col_idx in range(1, 13):
            hoja.cell(fila, col_idx).border = borde
        hoja.row_dimensions[fila].height = 20
        fila += 1
    else:
        for r in datos['riesgos']:
            vals = [
                (r['codigo_foda'], True),
                (r['descripcion'], True),
                (r['origen_label'], True),
                (r['tipo_riesgo_label'] or '—', True),
                (r['probabilidad_label'] or '—', True),
                (r['probabilidad'] if r['probabilidad'] is not None else '—', False),
                (r['impacto_label'] or '—', True),
                (r['impacto'] if r['impacto'] is not None else '—', False),
                (r['severidad'] or '—', True),
                (r['nivel_severidad'] if r['nivel_severidad'] is not None else '—', False),
                (r['opcion_tratamiento'] or '—', True),
                (r['accion_abordar'] or '—', True),
            ]
            for col_idx, (val, es_texto) in enumerate(vals, start=1):
                celda = hoja.cell(fila, col_idx)
                if es_texto:
                    _asignar_texto(celda, val)
                else:
                    celda.value = val
                celda.border = borde
                celda.font = font_txt
                if col_idx in (1, 6, 8, 9, 10):
                    celda.alignment = Alignment(horizontal='center', vertical='top', wrap_text=True)
                else:
                    celda.alignment = Alignment(horizontal='left', vertical='top', wrap_text=True)
                if col_idx == 9 and r['severidad'] in _ESTILOS_SEVERIDAD:
                    bg, fg = _ESTILOS_SEVERIDAD[r['severidad']]
                    celda.fill = PatternFill('solid', fgColor=bg)
                    celda.font = Font(name='Arial', size=8.5, bold=True, color=fg)
            _ajustar_alto_fila(hoja, fila, [
                (r['descripcion'], anchos['B']),
                (r['origen_label'], anchos['C']),
                (r['tipo_riesgo_label'], anchos['D']),
                (r['probabilidad_label'], anchos['E']),
                (r['impacto_label'], anchos['G']),
                (r['opcion_tratamiento'], anchos['K']),
                (r['accion_abordar'], anchos['L']),
            ])
            fila += 1

    hoja.print_area = f'A1:L{max(fila - 1, 6)}'


def _pintar_planes(hoja, tipo, planes, codigo, analisis):
    from openpyxl.styles import Alignment, Font, PatternFill

    anchos = {
        'A': 10, 'B': 28, 'C': 14, 'D': 36,
        'E': 18, 'F': 22, 'G': 14, 'H': 10,
    }
    _configurar_hoja(hoja, anchos, landscape=True)
    titulo = (
        'PLAN PARA TRATAMIENTO DE RIESGOS (PTR)'
        if tipo == 'PTR' else 'PLAN PARA ABORDAR OPORTUNIDADES (PAO)'
    )
    fila = _pintar_encabezado(
        hoja, 8, titulo,
        '6.1 ACCIONES PARA ABORDAR RIESGOS Y OPORTUNIDADES',
        codigo, analisis,
    )
    borde = _borde()
    fill_hdr = PatternFill('solid', fgColor=_COLOR_CABECERA)
    font_hdr = Font(name='Arial', size=8.5, bold=True, color='FFFFFF')
    font_txt = Font(name='Arial', size=8.5, color='0F172A')

    etiqueta_factor = 'Identificación del Riesgo' if tipo == 'PTR' else 'Identificación de la Oportunidad'
    headers = [
        f'N° {tipo}', etiqueta_factor, 'Estrategia / Cruce',
        'Plan de Acción y Actividades', 'Recursos',
        'Responsable', 'Frecuencia', '% Avance',
    ]
    for col_idx, texto in enumerate(headers, start=1):
        c = hoja.cell(fila, col_idx, texto)
        c.font = font_hdr
        c.fill = fill_hdr
        c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        c.border = borde
    hoja.row_dimensions[fila].height = 24
    fila += 1

    if not planes:
        hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=8)
        c = hoja.cell(
            fila, 1,
            'Sin riesgos Altos/Extremos.' if tipo == 'PTR' else 'Sin Oportunidades registradas.',
        )
        c.font = Font(name='Arial', size=9, italic=True, color='64748B')
        for col_idx in range(1, 9):
            hoja.cell(fila, col_idx).border = borde
        hoja.row_dimensions[fila].height = 20
        fila += 1
    else:
        for plan in planes:
            acciones = plan.get('acciones') or []
            cruce = plan.get('tipo_cruce') or ('FO' if tipo == 'PAO' else '—')
            if plan.get('factores_relacionados'):
                cruce = f"{cruce}\n({plan['factores_relacionados']})"
            recursos_txt = ', '.join(plan.get('recursos') or []) or '—'
            plan_txt_parts = []
            if plan.get('estrategia'):
                plan_txt_parts.append(plan['estrategia'])
            for idx, acc in enumerate(acciones, start=1):
                plan_txt_parts.append(
                    f"{idx}. {acc.get('descripcion', '')} ({acc.get('avance', 0)}%)"
                )
            plan_txt = '\n'.join(plan_txt_parts) or '—'
            freq_txt = '\n'.join(
                f"{idx}. {acc.get('frecuencia', 'Trimestral')}"
                for idx, acc in enumerate(acciones, start=1)
            ) or '—'
            avance_txt = f"{plan.get('avance_promedio', 0)}%"

            factor_txt = f"[{plan['codigo_foda']}] {plan['factor_descripcion']}"
            resp_txt = plan.get('responsables') or '—'
            vals = [
                plan['codigo_plan'],
                factor_txt,
                cruce,
                plan_txt,
                recursos_txt,
                resp_txt,
                freq_txt,
                avance_txt,
            ]
            for col_idx, val in enumerate(vals, start=1):
                celda = hoja.cell(fila, col_idx)
                _asignar_texto(celda, val)
                celda.border = borde
                celda.font = font_txt
                if col_idx in (1, 3, 8):
                    celda.alignment = Alignment(horizontal='center', vertical='top', wrap_text=True)
                else:
                    celda.alignment = Alignment(horizontal='left', vertical='top', wrap_text=True)
            _ajustar_alto_fila(hoja, fila, [
                (factor_txt, anchos['B']),
                (cruce, anchos['C']),
                (plan_txt, anchos['D']),
                (recursos_txt, anchos['E']),
                (resp_txt, anchos['F']),
                (freq_txt, anchos['G']),
            ])
            fila += 1

    hoja.print_area = f'A1:H{max(fila - 1, 6)}'


def _pintar_escalas(hoja):
    from openpyxl.styles import Alignment, Font, PatternFill

    anchos = {'A': 24, 'B': 14, 'C': 18, 'D': 58, 'E': 16, 'F': 16}
    _configurar_hoja(hoja, anchos, landscape=True)
    borde = _borde()
    fill_hdr = PatternFill('solid', fgColor=_COLOR_CABECERA)
    fill_sub = PatternFill('solid', fgColor=_COLOR_SUBCAB)
    font_hdr = Font(name='Arial', size=9, bold=True, color='FFFFFF')
    font_sub = Font(name='Arial', size=8.5, bold=True, color='1E293B')
    font_txt = Font(name='Arial', size=8.5, color='0F172A')

    hoja.merge_cells('A1:F1')
    hoja['A1'] = 'ESCALAS OFICIALES DE REFERENCIA (SGC-IDL-002)'
    hoja['A1'].font = Font(name='Arial', size=11, bold=True, color='FFFFFF')
    hoja['A1'].fill = fill_hdr
    hoja['A1'].alignment = Alignment(horizontal='center', vertical='center')
    hoja.row_dimensions[1].height = 22
    fila = 3

    for titulo_t, items in (
        ('TABLA N°2 — NIVEL DE PROBABILIDAD', svc.ESCALA_PROBABILIDAD),
        ('TABLA N°3 — NIVEL DE IMPACTO', svc.ESCALA_IMPACTO),
    ):
        hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=6)
        c = hoja.cell(fila, 1, titulo_t)
        c.font = font_hdr
        for k in range(1, 7):
            hoja.cell(fila, k).border = borde
            hoja.cell(fila, k).fill = fill_hdr
        fila += 1

        hoja.merge_cells(start_row=fila, start_column=4, end_row=fila, end_column=6)
        for k, col_hdr in ((1, 'Nivel'), (2, 'Valor'), (3, 'Rango %'), (4, 'Descripción')):
            ch = hoja.cell(fila, k, col_hdr)
            ch.font = font_sub
            ch.fill = fill_sub
            ch.alignment = Alignment(horizontal='center' if k == 2 else 'left', vertical='center')
        for k in range(1, 7):
            hoja.cell(fila, k).border = borde
            hoja.cell(fila, k).fill = fill_sub
        hoja.row_dimensions[fila].height = 18
        fila += 1

        for item in items:
            hoja.merge_cells(start_row=fila, start_column=4, end_row=fila, end_column=6)
            row_vals = [(1, item['nombre']), (2, item['valor']), (3, item['porcentaje']), (4, item['descripcion'])]
            for k, val in row_vals:
                celda = hoja.cell(fila, k, val)
                celda.font = font_txt
                celda.alignment = Alignment(
                    horizontal='center' if k == 2 else 'left', vertical='top', wrap_text=True,
                )
            for k in range(1, 7):
                hoja.cell(fila, k).border = borde
            _ajustar_alto_fila(hoja, fila, [(item['descripcion'], 85)], alto_min=18)
            fila += 1
        fila += 1

    # Tabla Nº4 — Matriz 5x5 de Severidad
    hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=6)
    c4 = hoja.cell(fila, 1, 'TABLA N°4 — MATRIZ DE SEVERIDAD DEL RIESGO (PROBABILIDAD × IMPACTO)')
    c4.font = font_hdr
    for k in range(1, 7):
        hoja.cell(fila, k).border = borde
        hoja.cell(fila, k).fill = fill_hdr
    fila += 1

    hdr_matriz = ['Probabilidad \\ Impacto', '1 - Insignificante', '2 - Menores', '3 - Moderado', '4 - Mayores', '5 - Catastrófico']
    for k, texto in enumerate(hdr_matriz, start=1):
        cm = hoja.cell(fila, k, texto)
        cm.font = font_sub
        cm.fill = fill_sub
        cm.border = borde
        cm.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    hoja.row_dimensions[fila].height = 20
    fila += 1

    prob_por_val = {p['valor']: p['nombre'] for p in svc.ESCALA_PROBABILIDAD}
    for prob in (5, 4, 3, 2, 1):
        c_p = hoja.cell(fila, 1, f"{prob} - {prob_por_val[prob]}")
        c_p.font = font_sub
        c_p.fill = fill_sub
        c_p.border = borde
        c_p.alignment = Alignment(horizontal='left', vertical='center')
        for imp in range(1, 6):
            sev = svc.MATRIZ_SEVERIDAD[prob][imp]
            bg, fg = _ESTILOS_SEVERIDAD[sev]
            celda = hoja.cell(fila, imp + 1, f'{sev} ({prob * imp})')
            celda.fill = PatternFill('solid', fgColor=bg)
            celda.font = Font(name='Arial', size=8.5, bold=True, color=fg)
            celda.border = borde
            celda.alignment = Alignment(horizontal='center', vertical='center')
        hoja.row_dimensions[fila].height = 20
        fila += 1

    hoja.print_area = f'A1:F{max(fila - 1, 6)}'


def generar_xlsx(analisis):
    """Genera los bytes XLSX del análisis completo (7 pestañas)."""
    import openpyxl

    datos = svc.serializar_analisis(analisis)
    wb = openpyxl.Workbook()

    hoja_porter = wb.active
    hoja_porter.title = 'FUERZAS DE PORTER'
    _pintar_herramienta(hoja_porter, 'porter', svc.DIMENSIONES_PORTER, datos, analisis)

    hoja_pestel = wb.create_sheet('PESTEL')
    _pintar_herramienta(hoja_pestel, 'pestel', svc.DIMENSIONES_PESTEL, datos, analisis)

    hoja_foda = wb.create_sheet('FODA')
    _pintar_foda(hoja_foda, datos, analisis)

    hoja_riesgos = wb.create_sheet('ANALISIS DE RIESGOS')
    _pintar_riesgos(hoja_riesgos, datos, analisis)

    hoja_ptr = wb.create_sheet('PTR')
    _pintar_planes(hoja_ptr, 'PTR', datos['ptr'], analisis.codigo_ptr, analisis)

    hoja_pao = wb.create_sheet('PAO')
    _pintar_planes(hoja_pao, 'PAO', datos['pao'], analisis.codigo_pao, analisis)

    hoja_escalas = wb.create_sheet(HOJA_ESCALAS)
    _pintar_escalas(hoja_escalas)

    salida = io.BytesIO()
    wb.save(salida)
    return salida.getvalue()


def preparar_para_pdf_contexto(xlsx_bytes):
    """Elimina ESCALAS REFERENCIA en copia PDF y ajusta hojas a 1 página de ancho."""
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    if HOJA_ESCALAS in wb.sheetnames and len(wb.sheetnames) > 1:
        wb.remove(wb[HOJA_ESCALAS])
    for hoja in wb.worksheets:
        _una_pagina_de_ancho(hoja)
    salida = io.BytesIO()
    wb.save(salida)
    return salida.getvalue()


def nombre_archivo(analisis, extension='xlsx'):
    if getattr(analisis, 'ambito', 'departamental') == 'gerencia_consolidado':
        return f'GG_Consolidado_Contexto_FODA_Riesgos_{analisis.anio}.{extension}'
    depto = re.sub(r'[^A-Za-z0-9_-]+', '_', analisis.departamento.codigo).strip('_') or 'DEP'
    return f'{depto}_Contexto_FODA_Riesgos_{analisis.anio}.{extension}'


def _existe_en_disco(campo_archivo):
    if not campo_archivo or not campo_archivo.name:
        return False
    try:
        return bool(campo_archivo.storage.exists(campo_archivo.name))
    except OSError:
        return False


def _programar_borrado(archivo):
    if archivo and archivo.name:
        storage, name = archivo.storage, archivo.name
        transaction.on_commit(lambda s=storage, n=name: s.delete(n) if s.exists(n) else None)


def generar_y_guardar(analisis, forzar=False, con_pdf=True):
    """Genera y persiste XLSX (y PDF si ``con_pdf=True``) de forma atómica."""
    from ..models import AnalisisContextoAnual

    with transaction.atomic():
        analisis = AnalisisContextoAnual.objects.select_for_update().select_related(
            'departamento', 'aprobado_por',
        ).get(pk=analisis.pk)

        tiene_xlsx = _existe_en_disco(analisis.archivo_xlsx)
        tiene_pdf = _existe_en_disco(analisis.archivo_pdf)
        if not forzar and tiene_xlsx and (not con_pdf or tiene_pdf):
            return {
                'success': True,
                'xlsx': analisis.archivo_xlsx.name or None,
                'pdf': analisis.archivo_pdf.name or None,
                'error': '',
            }

        try:
            xlsx = generar_xlsx(analisis)
        except Exception as exc:  # noqa: BLE001
            logger.error('No se pudo generar XLSX de Contexto %s: %s', analisis.uuid, exc)
            return {'success': False, 'xlsx': None, 'pdf': None, 'error': str(exc)}

        if forzar or not tiene_xlsx:
            _programar_borrado(analisis.archivo_xlsx)
            analisis.archivo_xlsx.save(
                nombre_archivo(analisis, 'xlsx'), ContentFile(xlsx), save=False,
            )

        if con_pdf and (forzar or not tiene_pdf):
            pdf = xlsx_bytes_a_pdf(preparar_para_pdf_contexto(xlsx))
            if pdf:
                _programar_borrado(analisis.archivo_pdf)
                analisis.archivo_pdf.save(
                    nombre_archivo(analisis, 'pdf'), ContentFile(pdf), save=False,
                )

        analisis.save(update_fields=['archivo_xlsx', 'archivo_pdf', 'actualizado'])
        return {
            'success': True,
            'xlsx': analisis.archivo_xlsx.name or None,
            'pdf': analisis.archivo_pdf.name or None,
            'error': '',
        }
