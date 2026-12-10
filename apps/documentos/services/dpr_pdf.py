"""Generador PDF vectorial oficial SGC-FOR-017 (Descripción de Procesos).

Construye un PDF multipágina Carta vertical con:
- Membrete institucional repetido en todas las páginas (logo Policlínica Táchira
  + código SGC-FOR-017 + versión, edición, fecha de vigencia y Página X de Y).
- Pie de página ISO ("TODA VERSIÓN IMPRESA ... COPIA NO CONTROLADA").
- Bloque de identificación, alcance y objetivo general.
- Matriz SIPOC con el flujograma vectorial en ``SECUENCIA DEL PROCESO`` usando
  el mismo enrutador ortogonal anticolisiones de ``organigrama_router``.
- Información documentada en grilla multi-columna e interacción de procesos.
- Tabla dinámica de Indicadores de Gestión (N indicadores, fracciones dibujadas).
- Bloque de firmas (Elaborado / Revisado / Aprobado).
"""
import io
import logging
import os
from xml.sax.saxutils import escape

from django.conf import settings
from reportlab.graphics import renderPDF
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    Flowable,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from svglib.svglib import svg2rlg

from .organigrama_export import (
    _draw_pdf_arrow,
    _ensure_pdf_fonts,
    _hex_to_rl_color,
    _primitivas_a_polyline,
    _wrap_text,
)
from .organigrama_router import enrutar_todas_aristas

logger = logging.getLogger(__name__)

_BORDER_COLOR = colors.HexColor('#1E293B')
_HEADER_FILL = colors.HexColor('#F8FAFC')
_BAND_FILL = colors.HexColor('#F1F5F9')
_MUTED_TEXT = colors.HexColor('#475569')
_TEXT_DARK = colors.HexColor('#0F172A')


class _NumberedCanvas(canvas.Canvas):
    """Canvas de dos pasadas para imprimir encabezado SGC-FOR-017 y Página X de Y."""

    def __init__(self, *args, meta_header=None, font_map=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []
        self._meta_header = meta_header or {}
        self._font_map = font_map or {}

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_chrome(num_pages)
            super().showPage()
        super().save()

    def _draw_chrome(self, total_pages):
        pw, ph = self._pagesize
        margin = 26.0
        font_reg = self._font_map.get((False, False), 'Helvetica')
        font_bold = self._font_map.get((True, False), 'Helvetica-Bold')
        meta = self._meta_header

        self.saveState()

        # --- Membrete superior (68 pt) ---
        box_w = pw - 2 * margin
        box_h = 68.0
        box_y = ph - margin - box_h

        self.setFillColor(colors.white)
        self.setStrokeColor(_BORDER_COLOR)
        self.setLineWidth(0.9)
        self.rect(margin, box_y, box_w, box_h, stroke=1, fill=1)

        logo_col_w = 72.0
        self.line(margin + logo_col_w, box_y, margin + logo_col_w, box_y + box_h)

        # Logo SVG
        logo_path = os.path.join(
            str(settings.BASE_DIR), 'polidoc', 'static', 'imagenes', 'logopoliclinicatachira.svg',
        )
        if os.path.isfile(logo_path):
            try:
                drawing = svg2rlg(logo_path)
                if drawing and drawing.width and drawing.height:
                    s = min((logo_col_w - 10) / drawing.width, (box_h - 10) / drawing.height)
                    drawing.width *= s
                    drawing.height *= s
                    drawing.scale(s, s)
                    renderPDF.draw(
                        drawing, self,
                        margin + (logo_col_w - drawing.width) / 2.0,
                        box_y + (box_h - drawing.height) / 2.0,
                    )
            except Exception as exc:  # noqa: BLE001
                logger.debug('Logo SVG DPR omitido: %s', exc)

        # Títulos apilados (3 filas superiores) + fila de metadatos (24 pt)
        right_x = margin + logo_col_w
        right_w = box_w - logo_col_w
        meta_row_h = 24.0
        top_title_y = box_y + meta_row_h
        row_title_h = (box_h - meta_row_h) / 3.0

        self.line(right_x, top_title_y, right_x + right_w, top_title_y)
        self.line(right_x, top_title_y + row_title_h, right_x + right_w, top_title_y + row_title_h)
        self.line(right_x, top_title_y + 2 * row_title_h, right_x + right_w, top_title_y + 2 * row_title_h)

        cx = right_x + right_w / 2.0
        self.setFillColor(_TEXT_DARK)
        self.setFont(font_bold, 9.5)
        self.drawCentredString(cx, top_title_y + 2 * row_title_h + 4.0, 'DESCRIPCIÓN DE PROCESOS')
        self.setFont(font_bold, 8.5)
        self.drawCentredString(cx, top_title_y + row_title_h + 4.0, 'INFORMACIÓN DOCUMENTADA')
        self.drawCentredString(
            cx, top_title_y + 4.0, 'SISTEMA DE GESTIÓN DE LA CALIDAD Y SUS PROCESOS',
        )

        # 5 celdas de identificación de plantilla SGC-FOR-017
        col_widths = [
            right_w * 0.28,
            right_w * 0.14,
            right_w * 0.14,
            right_w * 0.26,
            right_w * 0.18,
        ]
        cols_data = [
            ('Nº DE IDENTIFICACIÓN:', meta.get('codigo_formato', 'SGC-FOR-017')),
            ('VERSIÓN:', meta.get('version', '1')),
            ('EDICIÓN:', meta.get('edicion', '1')),
            ('FECHA DE VIGENCIA:', meta.get('fecha_vigencia', 'Pendiente')),
            ('PÁGINA:', f'{self._pageNumber} de {total_pages}'),
        ]
        cur_x = right_x
        for idx, ((lbl, val), cw) in enumerate(zip(cols_data, col_widths)):
            if idx > 0:
                self.line(cur_x, box_y, cur_x, top_title_y)
            cell_cx = cur_x + cw / 2.0
            self.setFillColor(_MUTED_TEXT)
            self.setFont(font_bold, 6.2)
            self.drawCentredString(cell_cx, box_y + 15.0, lbl)
            self.setFillColor(_TEXT_DARK)
            self.setFont(font_bold, 7.8)
            self.drawCentredString(cell_cx, box_y + 4.5, str(val)[:28])
            cur_x += cw

        # --- Marca de agua OBSOLETO si aplica ---
        if meta.get('es_obsoleto'):
            self.saveState()
            self.setFillColor(colors.Color(0.86, 0.15, 0.15, alpha=0.14))
            self.setFont(font_bold, 64)
            self.translate(pw / 2.0, ph / 2.0)
            self.rotate(35)
            self.drawCentredString(0, 0, 'OBSOLETO')
            self.restoreState()

        # --- Pie de página ISO 9001 ---
        self.setFillColor(_MUTED_TEXT)
        self.setFont(font_bold, 7.0)
        self.drawCentredString(
            pw / 2.0, 26.0,
            '“TODA VERSIÓN IMPRESA O FUERA DEL SITIO ESTABLECIDO PARA SU ALMACENAMIENTO SE CONSIDERA',
        )
        self.drawCentredString(pw / 2.0, 17.0, 'COPIA NO CONTROLADA”')
        self.restoreState()


class FlujogramaFlowable(Flowable):
    """Dibuja vectorialmente el flujograma dentro de la columna SECUENCIA DEL PROCESO."""

    def __init__(self, flujograma, width=192.0, max_height=430.0, font_map=None):
        super().__init__()
        self.flujograma = flujograma or {'sections': [], 'nodes': [], 'edges': []}
        self.width = float(width)
        self.max_height = float(max_height)
        self.font_map = font_map or {}
        self._prep = self._prepare_geometry()
        self.height = self._prep['draw_height']

    def _prepare_geometry(self):
        nodes = self.flujograma.get('nodes') or []
        edges = self.flujograma.get('edges') or []
        if not nodes:
            return {'empty': True, 'draw_height': 48.0}

        routes = enrutar_todas_aristas(self.flujograma, mostrar_marcos=False)
        min_x = min(float(n['x']) for n in nodes)
        min_y = min(float(n['y']) for n in nodes)
        max_x = max(float(n['x']) + float(n['w']) for n in nodes)
        max_y = max(float(n['y']) + float(n['h']) for n in nodes)

        for r in routes.values():
            for px, py in r.get('points') or []:
                min_x = min(min_x, float(px))
                min_y = min(min_y, float(py))
                max_x = max(max_x, float(px))
                max_y = max(max_y, float(py))

        content_w = max(40.0, max_x - min_x)
        content_h = max(40.0, max_y - min_y)
        pad = 6.0
        avail_w = max(40.0, self.width - 2 * pad)
        avail_h = max(40.0, self.max_height - 2 * pad)
        scale = min(avail_w / content_w, avail_h / content_h, 0.85)
        draw_h = max(56.0, content_h * scale + 2 * pad)
        offset_x = (self.width - content_w * scale) / 2.0
        offset_y = (draw_h - content_h * scale) / 2.0

        return {
            'empty': False,
            'nodes': nodes,
            'edges': edges,
            'routes': routes,
            'min_x': min_x,
            'max_y': max_y,
            'scale': scale,
            'offset_x': offset_x,
            'offset_y': offset_y,
            'draw_height': draw_h,
        }

    def _pt(self, px, py):
        g = self._prep
        s = g['scale']
        return (
            g['offset_x'] + (float(px) - g['min_x']) * s,
            g['offset_y'] + (g['max_y'] - float(py)) * s,
        )

    def draw(self):
        c = self.canv
        g = self._prep
        font_reg = self.font_map.get((False, False), 'Helvetica')
        font_bold = self.font_map.get((True, False), 'Helvetica-Bold')

        c.saveState()
        if g.get('empty'):
            c.setFillColor(_MUTED_TEXT)
            c.setFont(font_reg, 7.5)
            c.drawCentredString(self.width / 2.0, self.height / 2.0, 'Sin secuencia definida')
            c.restoreState()
            return

        s = g['scale']
        # 1. Aristas ortogonales
        for edge in g['edges']:
            r = g['routes'].get(edge['id'])
            pts_raw = (r or {}).get('points') or []
            if len(pts_raw) < 2:
                continue
            pts_poly = _primitivas_a_polyline(
                pts_raw, crossings=(r or {}).get('crossings'),
                scale=1.0, oy=0.0, corner_r=6.0, jump_r=5.0,
            )
            pts_rl = [self._pt(px, py) for px, py in pts_poly]
            color_hex = edge.get('color') or '#334155'
            if color_hex in ('auto', 'transparent'):
                color_hex = '#334155'
            lw = max(0.7, float(edge.get('width', 2)) * max(0.45, s))
            c.saveState()
            c.setStrokeColor(_hex_to_rl_color(color_hex))
            c.setLineWidth(lw)
            c.setLineCap(1)
            c.setLineJoin(1)
            if edge.get('style') == 'dashed':
                c.setDash(3, 2)
            elif edge.get('style') == 'dotted':
                c.setDash(1.2, 2)
            path = c.beginPath()
            path.moveTo(pts_rl[0][0], pts_rl[0][1])
            for x, y in pts_rl[1:]:
                path.lineTo(x, y)
            c.drawPath(path, stroke=1, fill=0)
            c.setDash()
            if edge.get('arrowEnd', True) and len(pts_rl) >= 2:
                _draw_pdf_arrow(c, pts_rl[-2], pts_rl[-1], max(3.5, 5.5 * max(0.55, s)), color_hex)

            label = (edge.get('label') or '').strip()
            if label:
                mid = pts_rl[len(pts_rl) // 2]
                prev = pts_rl[max(0, len(pts_rl) // 2 - 1)]
                lx = (prev[0] + mid[0]) / 2.0
                ly = (prev[1] + mid[1]) / 2.0
                lbl_fs = max(5.2, 6.5 * max(0.65, s))
                tw = c.stringWidth(label[:20], font_bold, lbl_fs) + 5
                lh = lbl_fs + 4
                c.setFillColor(colors.white)
                c.setStrokeColor(colors.HexColor('#CBD5E1'))
                c.setLineWidth(0.4)
                c.roundRect(lx - tw / 2.0, ly - lh / 2.0, tw, lh, 2, stroke=1, fill=1)
                c.setFillColor(_TEXT_DARK)
                c.setFont(font_bold, lbl_fs)
                c.drawCentredString(lx, ly - lbl_fs * 0.35, label[:20])
            c.restoreState()

        # 2. Nodos vectoriales (pill / rounded / rect / diamond)
        for node in g['nodes']:
            nx = float(node['x'])
            ny = float(node['y'])
            nw = float(node['w'])
            nh = float(node['h'])
            rx0, ry0 = self._pt(nx, ny + nh)
            rw = nw * s
            rh = nh * s
            st = node.get('style') or {}
            bg = st.get('bgColor', 'auto')
            bd = st.get('borderColor', 'auto')
            tc = st.get('textColor', 'auto')
            if bg in ('auto', '', None):
                bg = '#FFFFFF'
            if bd in ('auto', 'transparent', '', None):
                bd = '#334155'
            if tc in ('auto', 'transparent', '', None):
                tc = '#0F172A'

            shape = node.get('shape', 'rounded')
            c.saveState()
            if bg != 'transparent':
                c.setFillColor(_hex_to_rl_color(bg))
            c.setStrokeColor(_hex_to_rl_color(bd))
            c.setLineWidth(max(0.6, float(st.get('borderWidth', 2)) * max(0.45, s)))

            fill_flag = 0 if bg == 'transparent' else 1
            stroke_flag = 0 if shape == 'text' else 1

            if shape == 'diamond':
                p = c.beginPath()
                p.moveTo(rx0 + rw / 2.0, ry0 + rh)
                p.lineTo(rx0 + rw, ry0 + rh / 2.0)
                p.lineTo(rx0 + rw / 2.0, ry0)
                p.lineTo(rx0, ry0 + rh / 2.0)
                p.close()
                c.drawPath(p, stroke=stroke_flag, fill=fill_flag)
            elif shape == 'pill':
                c.roundRect(
                    rx0, ry0, rw, rh, min(rw, rh) / 2.0,
                    stroke=stroke_flag, fill=fill_flag,
                )
            elif shape == 'rounded':
                rad = min(max(2.0, float(st.get('borderRadius', 8)) * s), min(rw, rh) / 2.0)
                c.roundRect(rx0, ry0, rw, rh, rad, stroke=stroke_flag, fill=fill_flag)
            elif shape != 'text':
                c.rect(rx0, ry0, rw, rh, stroke=stroke_flag, fill=fill_flag)

            text = (node.get('text') or '').strip()
            if text:
                bold = st.get('fontWeight') == 'bold'
                italic = st.get('fontStyle') == 'italic'
                f_name = self.font_map.get((bold, italic), font_bold if bold else font_reg)
                fs = max(5.2, min(8.2, float(st.get('fontSize', 12)) * max(0.48, s)))
                text_w = rw * (0.64 if shape == 'diamond' else 0.88)
                lines = _wrap_text(
                    text,
                    max(18.0, text_w),
                    fs,
                    width_fn=lambda t, _f=f_name, _fs=fs: c.stringWidth(t, _f, _fs),
                )
                line_h = fs * 1.18
                max_lines = max(1, int((rh - 3.0) // line_h))
                lines = lines[:max_lines]
                total_th = len(lines) * line_h
                y_top = ry0 + (rh + total_th) / 2.0 - fs * 0.85
                c.setFillColor(_hex_to_rl_color(tc))
                c.setFont(f_name, fs)
                for idx_l, line in enumerate(lines):
                    c.drawCentredString(rx0 + rw / 2.0, y_top - idx_l * line_h, line)
            c.restoreState()

        c.restoreState()


class FormulaFlowable(Flowable):
    """Dibuja la fórmula del indicador con barra de fracción cuando corresponde."""

    def __init__(self, ind, width=160.0, font_map=None):
        super().__init__()
        self.ind = ind
        self.width = float(width)
        self.font_map = font_map or {}
        self.tipo = ind.get('tipo_calculo', 'porcentaje')
        self.num = (ind.get('etiqueta_numerador') or '').strip()
        self.den = (ind.get('etiqueta_denominador') or '').strip()
        self.libre = (ind.get('formula_texto') or ind.get('formula_legible') or '').strip()
        self.es_fraccion = self.tipo in ('porcentaje', 'ratio') and bool(self.num and self.den)
        self.font_reg = self.font_map.get((False, False), 'Helvetica')
        self.font_bold = self.font_map.get((True, False), 'Helvetica-Bold')
        self._prep = self._prepare()
        self.height = self._prep['height']

    def _wrap(self, txt, max_w, fs):
        words = (txt or '').split()
        if not words:
            return []
        lines, cur = [], words[0]
        from reportlab.pdfbase.pdfmetrics import stringWidth
        for w in words[1:]:
            cand = f'{cur} {w}'
            if stringWidth(cand, self.font_reg, fs) <= max_w:
                cur = cand
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
        return lines

    def _prepare(self):
        fs = 6.8
        if not self.es_fraccion:
            lines = self._wrap(self.libre, self.width - 8.0, fs) or ['—']
            return {'lines': lines, 'fs': fs, 'height': max(22.0, len(lines) * 9.5 + 8.0)}

        sufijo_w = 24.0 if self.tipo == 'porcentaje' else 4.0
        frac_w = max(50.0, self.width - sufijo_w - 8.0)
        num_lines = self._wrap(self.num, frac_w, fs)
        den_lines = self._wrap(self.den, frac_w, fs)
        h = max(28.0, (len(num_lines) + len(den_lines)) * 8.8 + 12.0)
        return {
            'fs': fs,
            'frac_w': frac_w,
            'sufijo_w': sufijo_w,
            'num_lines': num_lines,
            'den_lines': den_lines,
            'height': h,
        }

    def draw(self):
        c = self.canv
        p = self._prep
        fs = p['fs']
        c.saveState()
        c.setFillColor(_TEXT_DARK)
        if not self.es_fraccion:
            c.setFont(self.font_reg, fs)
            lh = 9.2
            total_h = len(p['lines']) * lh
            y = (self.height + total_h) / 2.0 - fs
            for idx, ln in enumerate(p['lines']):
                c.drawCentredString(self.width / 2.0, y - idx * lh, ln)
            c.restoreState()
            return

        frac_cx = 4.0 + p['frac_w'] / 2.0
        line_y = self.height * 0.48
        c.setFont(self.font_reg, fs)
        num_lines = p['num_lines']
        den_lines = p['den_lines']
        lh = 8.4
        for idx, ln in enumerate(reversed(num_lines)):
            c.drawCentredString(frac_cx, line_y + 4.0 + idx * lh, ln)
        for idx, ln in enumerate(den_lines):
            c.drawCentredString(frac_cx, line_y - 9.0 - idx * lh, ln)

        c.setStrokeColor(_BORDER_COLOR)
        c.setLineWidth(0.75)
        c.line(6.0, line_y, 6.0 + p['frac_w'] - 4.0, line_y)
        if self.tipo == 'porcentaje':
            c.setFont(self.font_bold, 7.2)
            c.drawString(4.0 + p['frac_w'] + 2.0, line_y - 2.5, '× 100')
        c.restoreState()


def _p(text, style):
    safe = escape(str(text or '')).replace('\n', '<br/>')
    return Paragraph(safe or '&nbsp;', style)


def _pl(text, style):
    """Construye un Paragraph con markup ReportLab (valores ya escapados)."""
    markup = str(text or '').replace('\n', '<br/>')
    return Paragraph(markup or '&nbsp;', style)


def generar_pdf_dpr(ctx):
    """Genera los bytes del PDF oficial SGC-FOR-017 para una Descripción de Procesos."""
    font_map = _ensure_pdf_fonts()
    f_reg = font_map.get((False, False), 'Helvetica')
    f_bold = font_map.get((True, False), 'Helvetica-Bold')

    st_lbl = ParagraphStyle('dpr_lbl', fontName=f_bold, fontSize=7.2, leading=9.2, textColor=_TEXT_DARK, alignment=TA_CENTER)
    st_lbl_left = ParagraphStyle('dpr_lbl_l', fontName=f_bold, fontSize=7.2, leading=9.2, textColor=_TEXT_DARK, alignment=TA_LEFT)
    st_val = ParagraphStyle('dpr_val', fontName=f_reg, fontSize=7.4, leading=9.6, textColor=_TEXT_DARK, alignment=TA_LEFT)
    st_val_c = ParagraphStyle('dpr_val_c', fontName=f_reg, fontSize=7.4, leading=9.6, textColor=_TEXT_DARK, alignment=TA_CENTER)
    st_small = ParagraphStyle('dpr_small', fontName=f_reg, fontSize=6.8, leading=8.8, textColor=_TEXT_DARK, alignment=TA_LEFT)

    buf = io.BytesIO()
    margin = 26.0
    content_w = letter[0] - 2 * margin  # 560 pt

    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=margin + 74.0,
        bottomMargin=margin + 22.0,
        title=f"{ctx.get('codigo_proceso', 'DPR')} - {ctx.get('nombre_proceso', '')}",
        author='POLIDOC SGC',
    )

    story = []
    grid_style = [
        ('GRID', (0, 0), (-1, -1), 0.75, _BORDER_COLOR),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
        ('TOPPADDING', (0, 0), (-1, -1), 3.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3.5),
    ]

    # 1. Identificación + Tipo de proceso + Dueño/Participa/Cliente + Objetivo + Alcance
    tipo_p = ctx.get('tipo_proceso', 'no_contratado')
    x_c = 'X' if tipo_p == 'contratado' else ''
    x_nc = 'X' if tipo_p == 'no_contratado' else ''
    x_m = 'X' if tipo_p == 'mixto' else ''

    participa_txt = '\n'.join(ctx.get('participa') or []) or '—'
    ident_rows = [
        [_p('CÓDIGO DEL PROCESO', st_lbl), _p('NOMBRE DEL PROCESO:', st_lbl), _p('TIPO DE PROCESO', st_lbl), '', ''],
        ['', '', _p('CONTRATADO', st_lbl), _p('NO CONTRATADO', st_lbl), _p('MIXTO', st_lbl)],
        [
            _p(ctx.get('codigo_proceso'), st_val_c),
            _p(ctx.get('nombre_proceso'), st_val_c),
            _p(x_c, st_lbl),
            _p(x_nc, st_lbl),
            _p(x_m, st_lbl),
        ],
        [_p('DUEÑO (LÍDER) DEL PROCESO', st_lbl), _p('PARTICIPA', st_lbl), _p('CLIENTE', st_lbl), '', ''],
        [
            _p(ctx.get('dueno_proceso') or '—', st_val),
            _p(participa_txt, st_val),
            _p(ctx.get('cliente') or '—', st_val), '', '',
        ],
        [
            _pl(f"<b>OBJETIVO GENERAL</b><br/>{escape(ctx.get('objetivo_general') or '—').replace(chr(10), '<br/>')}", st_val),
            '', '', '', '',
        ],
        [
            _pl(f"<b>ALCANCE</b><br/>{escape(ctx.get('alcance') or '—').replace(chr(10), '<br/>')}", st_val),
            '', '', '', '',
        ],
    ]
    t_ident = Table(ident_rows, colWidths=[135, 215, 70, 80, 60])
    t_ident.setStyle(TableStyle(grid_style + [
        ('SPAN', (2, 0), (4, 0)),
        ('SPAN', (0, 0), (0, 1)),
        ('SPAN', (1, 0), (1, 1)),
        ('SPAN', (2, 3), (4, 3)),
        ('SPAN', (2, 4), (4, 4)),
        ('SPAN', (0, 5), (4, 5)),
        ('SPAN', (0, 6), (4, 6)),
        ('BACKGROUND', (0, 0), (-1, 1), _HEADER_FILL),
        ('BACKGROUND', (0, 3), (-1, 3), _HEADER_FILL),
        ('VALIGN', (0, 4), (-1, 4), 'TOP'),
    ]))
    story.append(t_ident)
    story.append(Spacer(1, 5))

    # 2. Matriz SIPOC con Flujograma Vectorial
    entradas_list = ctx.get('entradas_sipoc') or []
    if entradas_list:
        sub_ent = Table(
            [[_p(e.get('fuente', ''), st_small), _p(e.get('entrada', ''), st_small)] for e in entradas_list],
            colWidths=[78, 82],
        )
        sub_ent.setStyle(TableStyle([
            ('LINEAFTER', (0, 0), (0, -1), 0.5, colors.HexColor('#CBD5E1')),
            ('LINEBELOW', (0, 0), (-1, -2), 0.4, colors.HexColor('#E2E8F0')),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (-1, -1), 3),
            ('RIGHTPADDING', (0, 0), (-1, -1), 3),
            ('TOPPADDING', (0, 0), (-1, -1), 3),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ]))
        entradas_cell = sub_ent
    else:
        entradas_cell = _p('—', st_small)

    flujo_flowable = FlujogramaFlowable(
        ctx.get('flujograma'), width=194.0, max_height=420.0, font_map=font_map,
    )
    resp_txt = '\n\n'.join(ctx.get('responsables_proceso') or []) or '—'

    sipoc_rows = [
        [
            _p('FUENTES DE LA ENTRADA', st_lbl),
            _p('ENTRADAS DEL PROCESO', st_lbl),
            _p('SECUENCIA DEL PROCESO', st_lbl),
            _p('RESPONSABLES', st_lbl),
            _p('SALIDAS DEL PROCESO', st_lbl),
            _p('RECEPTORES DEL PROCESO', st_lbl),
        ],
        [
            entradas_cell,
            '',
            flujo_flowable,
            _p(resp_txt, st_small),
            _p(ctx.get('salidas_proceso') or '—', st_small),
            _p(ctx.get('receptores_proceso') or '—', st_small),
        ],
    ]
    t_sipoc = Table(sipoc_rows, colWidths=[78, 82, 200, 78, 60, 62])
    t_sipoc.setStyle(TableStyle(grid_style + [
        ('BACKGROUND', (0, 0), (-1, 0), _HEADER_FILL),
        ('SPAN', (0, 1), (1, 1)),
        ('VALIGN', (0, 1), (-1, 1), 'TOP'),
        ('LEFTPADDING', (0, 1), (1, 1), 0),
        ('RIGHTPADDING', (0, 1), (1, 1), 0),
        ('TOPPADDING', (0, 1), (1, 1), 0),
        ('BOTTOMPADDING', (0, 1), (1, 1), 0),
        ('LEFTPADDING', (2, 1), (2, 1), 3),
        ('RIGHTPADDING', (2, 1), (2, 1), 3),
        ('ALIGN', (2, 1), (2, 1), 'CENTER'),
    ]))
    story.append(t_sipoc)
    story.append(Spacer(1, 5))

    # 3. Recursos, Información Documentada (2 columnas) e Interacción
    docs_inf = ctx.get('informacion_documentada') or []
    if docs_inf:
        pares = []
        for idx in range(0, len(docs_inf), 2):
            c1 = f'• {docs_inf[idx]}'
            c2 = f'• {docs_inf[idx + 1]}' if idx + 1 < len(docs_inf) else ''
            pares.append([_p(c1, st_small), _p(c2, st_small)])
        sub_docs = Table(pares, colWidths=[(content_w - 10) / 2.0, (content_w - 10) / 2.0])
        sub_docs.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (-1, -1), 0),
            ('RIGHTPADDING', (0, 0), (-1, -1), 4),
            ('TOPPADDING', (0, 0), (-1, -1), 1.5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 1.5),
        ]))
        docs_block = [_p('INFORMACIÓN DOCUMENTADA:', st_lbl_left), sub_docs]
    else:
        docs_block = _pl('<b>INFORMACIÓN DOCUMENTADA:</b><br/>—', st_val)

    meta_proc_rows = [
        [_pl(f"<b>RECURSOS NECESARIOS PARA EL PROCESO:</b><br/>{escape(ctx.get('recursos') or '—').replace(chr(10), '<br/>')}", st_val)],
        [docs_block],
        [_pl(f"<b>INTERACCIÓN DE ESTOS PROCESOS:</b><br/>{escape(ctx.get('interaccion_procesos') or 'Todos los procesos interactúan').replace(chr(10), '<br/>')}", st_val)],
    ]
    t_meta_proc = Table(meta_proc_rows, colWidths=[content_w])
    t_meta_proc.setStyle(TableStyle(grid_style + [('VALIGN', (0, 0), (-1, -1), 'TOP')]))
    story.append(t_meta_proc)
    story.append(Spacer(1, 5))

    # 4. Indicadores de Gestión (dinámico, N filas)
    inds = ctx.get('indicadores') or []
    ind_rows = [
        [_p('INDICADORES DE GESTIÓN', st_lbl_left), '', '', '', ''],
        [
            _p('NOMBRE DEL INDICADOR', st_lbl),
            _p('OBJETIVO DEL INDICADOR', st_lbl),
            _p('FÓRMULA DEL INDICADOR', st_lbl),
            _p('FRECUENCIA DEL INDICADOR', st_lbl),
            _p('RESPONSABLE', st_lbl),
        ],
    ]
    if inds:
        for ind in inds:
            nombre_txt = ind.get('nombre', '')
            if ind.get('meta_display'):
                nombre_txt = f"{nombre_txt}\n(Meta: {ind['meta_display']})"
            ind_rows.append([
                _p(nombre_txt, st_small),
                _p(ind.get('objetivo', ''), st_small),
                FormulaFlowable(ind, width=162.0, font_map=font_map),
                _p(ind.get('frecuencia', ''), st_val_c),
                _p(ind.get('responsable', ''), st_small),
            ])
    else:
        ind_rows.append([_p('Sin indicadores asociados.', st_small), '', '', '', ''])

    t_ind = Table(ind_rows, colWidths=[105, 135, 170, 65, 85], repeatRows=2)
    ind_style = list(grid_style) + [
        ('SPAN', (0, 0), (4, 0)),
        ('BACKGROUND', (0, 0), (4, 1), _BAND_FILL),
        ('ALIGN', (2, 2), (2, -1), 'CENTER'),
    ]
    if not inds:
        ind_style.append(('SPAN', (0, 2), (4, 2)))
    t_ind.setStyle(TableStyle(ind_style))
    story.append(t_ind)
    story.append(Spacer(1, 6))

    # 5. Bloque de Firmas (Elaborado / Revisado / Aprobado)
    firmas = ctx.get('firmas') or {}
    col_f = content_w / 3.0
    firmas_rows = [
        [_p('Elaborado por:', st_lbl_left), _p('Revisado por:', st_lbl_left), _p('Aprobado por:', st_lbl_left)],
        [
            _pl(f"<b>Nombre y Apellido:</b> {escape(firmas.get('elaborado_nombre') or '')}", st_small),
            _pl(f"<b>Nombre y Apellido:</b> {escape(firmas.get('revisado_nombre') or '')}", st_small),
            _pl(f"<b>Nombre y Apellido:</b> {escape(firmas.get('aprobado_nombre') or '')}", st_small),
        ],
        [
            _pl(f"<b>Cargo:</b> {escape(firmas.get('elaborado_cargo') or '')}", st_small),
            _pl(f"<b>Cargo:</b> {escape(firmas.get('revisado_cargo') or '')}", st_small),
            _pl(f"<b>Cargo:</b> {escape(firmas.get('aprobado_cargo') or '')}", st_small),
        ],
        [
            _pl("<b>Firma:</b>", st_small),
            _pl(f"<b>Firma:</b> {escape(firmas.get('revisado_firma') or '')}", st_small),
            _pl(f"<b>Firma:</b> {escape(firmas.get('aprobado_firma') or '')}", st_small),
        ],
        [
            _pl(f"<b>Fecha:</b> {escape(firmas.get('elaborado_fecha') or '')}", st_small),
            _pl(f"<b>Fecha:</b> {escape(firmas.get('revisado_fecha') or '')}", st_small),
            _pl(f"<b>Fecha:</b> {escape(firmas.get('aprobado_fecha') or '')}", st_small),
        ],
    ]
    t_firmas = Table(firmas_rows, colWidths=[col_f, col_f, col_f])
    t_firmas.setStyle(TableStyle(grid_style + [
        ('BACKGROUND', (0, 0), (-1, 0), _HEADER_FILL),
        ('TOPPADDING', (0, 3), (-1, 3), 8),
        ('BOTTOMPADDING', (0, 3), (-1, 3), 8),
    ]))
    story.append(KeepTogether([t_firmas]))

    meta_header = {
        'codigo_formato': ctx.get('codigo_formato', 'SGC-FOR-017'),
        'version': ctx.get('version', '1'),
        'edicion': ctx.get('edicion', '1'),
        'fecha_vigencia': ctx.get('fecha_vigencia', 'Pendiente'),
        'es_obsoleto': bool(ctx.get('es_obsoleto')),
    }
    doc.build(
        story,
        canvasmaker=lambda *args, **kw: _NumberedCanvas(
            *args, meta_header=meta_header, font_map=font_map, **kw,
        ),
    )
    return buf.getvalue()
