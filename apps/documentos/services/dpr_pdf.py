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
import math
import os
from xml.sax.saxutils import escape

from ..models import normalizar_texto_unicode_sgc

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
from .dpr import extraer_sigla_responsable
from .organigrama_router import enrutar_todas_aristas


def _texto_badge_nodo_pdf(node):
    """Construye la etiqueta compacta 'Paso · SIGLA1/SIGLA2/SIGLA3 (+N)' para el PDF."""
    step = normalizar_texto_unicode_sgc(node.get('step_num') or '').strip()[:16]
    siglas = []
    vistas = set()
    for raw_r in (node.get('responsables') or []):
        r_txt = normalizar_texto_unicode_sgc(raw_r or '').strip()
        if not r_txt:
            continue
        sg = extraer_sigla_responsable(r_txt)
        if sg and sg not in vistas:
            vistas.add(sg)
            siglas.append(sg)
    if len(siglas) > 3:
        siglas_txt = '/'.join(siglas[:3]) + f' +{len(siglas) - 3}'
    else:
        siglas_txt = '/'.join(siglas)
    if step and siglas_txt:
        return f'{step} · {siglas_txt}'
    return step or siglas_txt

logger = logging.getLogger(__name__)

_BORDER_COLOR = colors.HexColor('#1E293B')
_HEADER_FILL = colors.HexColor('#F8FAFC')
_BAND_FILL = colors.HexColor('#F1F5F9')
_MUTED_TEXT = colors.HexColor('#475569')
_TEXT_DARK = colors.HexColor('#0F172A')

_MIN_ESPACIO_FLUJO_P1 = 210.0
_MIN_SCALE_FLUJO_P1 = 0.34
_MAX_HEIGHT_FLUJO_P2 = 560.0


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
            ('FECHA DE VIGENCIA:', meta.get('fecha_vigencia', '—')),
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


def _compactar_flujograma_para_pdf(flujograma, font_map=None):
    """Ajusta cajas sobredimensionadas alrededor de su texto (~1 rem de margen) para el PDF."""
    import copy
    from reportlab.pdfbase.pdfmetrics import stringWidth

    raw = flujograma or {'sections': [], 'nodes': [], 'edges': []}
    nodes = raw.get('nodes') or []
    if not nodes:
        return raw

    cloned = copy.deepcopy(raw)
    nodes_c = cloned['nodes']
    edges_c = cloned.get('edges') or []
    sections_c = cloned.get('sections') or []
    fmap = font_map or {}
    font_reg = fmap.get((False, False), 'Helvetica')
    font_bold = fmap.get((True, False), 'Helvetica-Bold')

    ref_fs = 10.0
    ref_line_h = ref_fs * 1.18

    orig_bounds = {}
    for node in nodes_c:
        orig_x = float(node.get('x', 0.0))
        orig_y = float(node.get('y', 0.0))
        orig_w = float(node.get('w', 120.0))
        orig_h = float(node.get('h', 48.0))
        orig_bounds[node['id']] = (orig_y, orig_y + orig_h)

        text = normalizar_texto_unicode_sgc(node.get('text') or '').strip()
        shape = node.get('shape', 'rounded')
        if not text or shape == 'text':
            continue

        st = node.get('style') or {}
        bold = st.get('fontWeight') == 'bold'
        italic = st.get('fontStyle') == 'italic'
        f_name = fmap.get((bold, italic), font_bold if bold else font_reg)
        width_fn = lambda t, _f=f_name, _fs=ref_fs: stringWidth(t, _f, _fs)

        if shape == 'pill':
            pad_x, pad_y = 16.0, 9.0
            max_tw = max(36.0, min(orig_w - 2.0 * pad_x, 165.0))
            lines, _ = _wrap_sin_cortar_palabras(text, max_tw, width_fn)
            text_w = max((width_fn(ln) for ln in lines), default=24.0)
            text_h = len(lines) * ref_line_h
            new_w = max(62.0, min(orig_w, text_w + 2.0 * pad_x))
            new_h = max(26.0, min(orig_h, text_h + 2.0 * pad_y))
        elif shape == 'diamond':
            pad_x, pad_y = 14.0, 11.0
            max_tw = max(40.0, min(orig_w * 0.64, 150.0))
            lines, _ = _wrap_sin_cortar_palabras(text, max_tw, width_fn)
            text_w = max((width_fn(ln) for ln in lines), default=32.0)
            text_h = len(lines) * ref_line_h
            new_w = max(92.0, min(orig_w, text_w * 1.65 + 2.0 * pad_x))
            new_h = max(48.0, min(orig_h, text_h * 1.75 + 2.0 * pad_y))
        else:
            pad_x, pad_y = 14.0, 11.0
            max_tw = max(44.0, min(orig_w - 2.0 * pad_x, 165.0))
            lines, _ = _wrap_sin_cortar_palabras(text, max_tw, width_fn)
            text_w = max((width_fn(ln) for ln in lines), default=32.0)
            text_h = len(lines) * ref_line_h
            badge_txt = _texto_badge_nodo_pdf(node)
            if badge_txt:
                header_h_world = 18.0
                badge_w_world = stringWidth(badge_txt, font_bold, 8.2) + 18.0
                new_w = max(78.0, min(max(orig_w, badge_w_world), max(text_w + 2.0 * pad_x, badge_w_world)))
                new_h = max(46.0, text_h + 2.0 * pad_y + header_h_world)
            else:
                new_w = max(72.0, min(orig_w, text_w + 2.0 * pad_x))
                new_h = max(28.0, min(orig_h, text_h + 2.0 * pad_y))

        cx = orig_x + orig_w / 2.0
        cy = orig_y + orig_h / 2.0
        node['x'] = round(cx - new_w / 2.0, 2)
        node['y'] = round(cy - new_h / 2.0, 2)
        node['w'] = round(new_w, 2)
        node['h'] = round(new_h, 2)

    # Compactar espacios verticales excesivos entre bandas horizontales (cuando no hay secciones)
    if not sections_c and len(nodes_c) > 1:
        ordered = sorted(nodes_c, key=lambda n: (orig_bounds[n['id']][0], float(n['x'])))
        bands = []
        for n in ordered:
            oy0, oy1 = orig_bounds[n['id']]
            if not bands or oy0 >= bands[-1]['orig_max_y'] - 2.0:
                bands.append({'orig_max_y': oy1, 'nodes': [n]})
            else:
                bands[-1]['orig_max_y'] = max(bands[-1]['orig_max_y'], oy1)
                bands[-1]['nodes'].append(n)

        if len(bands) > 1:
            node_band_idx = {}
            for b_idx, band in enumerate(bands):
                for n in band['nodes']:
                    node_band_idx[n['id']] = b_idx

            labeled_counts = {}
            max_label_len = {}
            edge_counts = {}
            for edge in edges_c:
                b_from = node_band_idx.get(edge.get('from'))
                b_to = node_band_idx.get(edge.get('to'))
                if b_from is not None and b_to is not None and b_from != b_to:
                    pair = (min(b_from, b_to), max(b_from, b_to))
                    edge_counts[pair] = edge_counts.get(pair, 0) + 1
                    lbl_txt = (edge.get('label') or '').strip()
                    if lbl_txt:
                        labeled_counts[pair] = labeled_counts.get(pair, 0) + 1
                        max_label_len[pair] = max(max_label_len.get(pair, 0), len(lbl_txt))

            cumulative_shift = 0.0
            for b_idx in range(1, len(bands)):
                prev_band = bands[b_idx - 1]
                cur_band = bands[b_idx]
                prev_bottom = max(float(n['y']) + float(n['h']) for n in prev_band['nodes'])
                cur_top = min(float(n['y']) for n in cur_band['nodes']) - cumulative_shift
                actual_gap = cur_top - prev_bottom
                pair = (b_idx - 1, b_idx)
                n_lbl = labeled_counts.get(pair, 0)
                max_len = max_label_len.get(pair, 0)
                n_edges = edge_counts.get(pair, 0)
                if n_lbl >= 2 or (n_lbl >= 1 and max_len > 12):
                    target_gap = min(actual_gap, min(160.0, max(56.0, 38.0 + 28.0 * n_lbl)))
                elif n_lbl == 1 or n_edges >= 2:
                    target_gap = 36.0
                else:
                    target_gap = 28.0
                if actual_gap > target_gap:
                    cumulative_shift += actual_gap - target_gap
                if cumulative_shift > 0.0:
                    for n in cur_band['nodes']:
                        n['y'] = round(float(n['y']) - cumulative_shift, 2)

    return cloned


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
        compact = _compactar_flujograma_para_pdf(self.flujograma, self.font_map)
        nodes = compact.get('nodes') or []
        edges = compact.get('edges') or []
        if not nodes:
            return {'empty': True, 'draw_height': 48.0}

        routes = enrutar_todas_aristas(compact, mostrar_marcos=False)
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
        tiene_badges = any(
            bool(_texto_badge_nodo_pdf(n)) and (n.get('shape') in ('diamond', 'pill'))
            for n in nodes
        )
        if tiene_badges:
            pad_x = 4.0
            pad_bottom = 4.0
            pad_top = 8.5
            avail_w = max(40.0, self.width - 2 * pad_x)
            avail_h = max(40.0, self.max_height - pad_bottom - pad_top)
            scale = min(avail_w / content_w, avail_h / content_h, 0.78)
            draw_h = max(56.0, content_h * scale + pad_bottom + pad_top)
            offset_x = (self.width - content_w * scale) / 2.0
            offset_y = pad_bottom + (draw_h - pad_bottom - pad_top - content_h * scale) / 2.0
        else:
            pad = 4.0
            avail_w = max(40.0, self.width - 2 * pad)
            avail_h = max(40.0, self.max_height - 2 * pad)
            scale = min(avail_w / content_w, avail_h / content_h, 0.78)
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
        node_boxes = []
        for node in g['nodes']:
            nx = float(node['x'])
            ny = float(node['y'])
            nw = float(node['w'])
            nh = float(node['h'])
            rx0, ry0 = self._pt(nx, ny + nh)
            node_boxes.append((rx0, ry0, rx0 + nw * s, ry0 + nh * s))

        # 1. Aristas ortogonales (líneas + flechas; etiquetas diferidas para evitar choques)
        pending_labels = []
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
            lw = max(0.65, float(edge.get('width', 2)) * max(0.42, s))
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
                _draw_pdf_arrow(c, pts_rl[-2], pts_rl[-1], max(3.2, 5.2 * max(0.50, s)), color_hex)
            c.restoreState()

            label = normalizar_texto_unicode_sgc(edge.get('label') or '').strip()
            if label:
                pending_labels.append((label[:60], pts_raw, (r or {}).get('label_pos')))

        # 2. Nodos vectoriales (pill / rounded / rect / diamond) con autoajuste de texto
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
            badge_txt = _texto_badge_nodo_pdf(node)
            usa_header_integrado = bool(badge_txt) and shape in ('rounded', 'rect')
            header_h = max(5.2, min(18.0 * s, rh * 0.36)) if usa_header_integrado else 0.0

            c.saveState()
            if bg != 'transparent':
                c.setFillColor(_hex_to_rl_color(bg))
            c.setStrokeColor(_hex_to_rl_color(bd))
            c.setLineWidth(max(0.55, float(st.get('borderWidth', 2)) * max(0.42, s)))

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
                if usa_header_integrado:
                    c.roundRect(rx0, ry0, rw, rh, rad, stroke=0, fill=fill_flag)
                    c.saveState()
                    clip_p = c.beginPath()
                    clip_p.roundRect(rx0, ry0, rw, rh, rad)
                    c.clipPath(clip_p, stroke=0, fill=0)
                    c.setFillColor(colors.HexColor('#DBEAFE'))
                    c.rect(rx0, ry0 + rh - header_h, rw, header_h, stroke=0, fill=1)
                    c.setStrokeColor(colors.HexColor('#93C5FD'))
                    c.setLineWidth(0.45)
                    c.line(rx0, ry0 + rh - header_h, rx0 + rw, ry0 + rh - header_h)
                    badge_fs = max(2.8, min(5.0, header_h * 0.66))
                    max_bw = max(8.0, rw - 3.6)
                    bw_cur = c.stringWidth(badge_txt, font_bold, badge_fs)
                    if bw_cur > max_bw and bw_cur > 0:
                        badge_fs = max(2.5, badge_fs * (max_bw / bw_cur))
                    c.setFillColor(colors.HexColor('#1E3A8A'))
                    c.setFont(font_bold, badge_fs)
                    c.drawCentredString(
                        rx0 + rw / 2.0,
                        ry0 + rh - header_h + (header_h - badge_fs) / 2.0 + badge_fs * 0.14,
                        badge_txt,
                    )
                    c.restoreState()
                    c.roundRect(rx0, ry0, rw, rh, rad, stroke=stroke_flag, fill=0)
                else:
                    c.roundRect(rx0, ry0, rw, rh, rad, stroke=stroke_flag, fill=fill_flag)
            elif shape != 'text':
                if usa_header_integrado:
                    c.rect(rx0, ry0, rw, rh, stroke=0, fill=fill_flag)
                    c.saveState()
                    clip_p = c.beginPath()
                    clip_p.rect(rx0, ry0, rw, rh)
                    c.clipPath(clip_p, stroke=0, fill=0)
                    c.setFillColor(colors.HexColor('#DBEAFE'))
                    c.rect(rx0, ry0 + rh - header_h, rw, header_h, stroke=0, fill=1)
                    c.setStrokeColor(colors.HexColor('#93C5FD'))
                    c.setLineWidth(0.45)
                    c.line(rx0, ry0 + rh - header_h, rx0 + rw, ry0 + rh - header_h)
                    badge_fs = max(2.8, min(5.0, header_h * 0.66))
                    max_bw = max(8.0, rw - 3.6)
                    bw_cur = c.stringWidth(badge_txt, font_bold, badge_fs)
                    if bw_cur > max_bw and bw_cur > 0:
                        badge_fs = max(2.5, badge_fs * (max_bw / bw_cur))
                    c.setFillColor(colors.HexColor('#1E3A8A'))
                    c.setFont(font_bold, badge_fs)
                    c.drawCentredString(
                        rx0 + rw / 2.0,
                        ry0 + rh - header_h + (header_h - badge_fs) / 2.0 + badge_fs * 0.14,
                        badge_txt,
                    )
                    c.restoreState()
                    c.rect(rx0, ry0, rw, rh, stroke=stroke_flag, fill=0)
                else:
                    c.rect(rx0, ry0, rw, rh, stroke=stroke_flag, fill=fill_flag)

            text = normalizar_texto_unicode_sgc(node.get('text') or '').strip()
            if text:
                bold = st.get('fontWeight') == 'bold'
                italic = st.get('fontStyle') == 'italic'
                f_name = self.font_map.get((bold, italic), font_bold if bold else font_reg)
                body_h = max(6.0, rh - header_h) if usa_header_integrado else rh
                fs, lines = _ajustar_texto_nodo_pdf(
                    c,
                    text,
                    shape,
                    rw,
                    body_h,
                    f_name,
                    float(st.get('fontSize', 12)),
                    s,
                )
                line_h = fs * 1.15
                total_th = len(lines) * line_h
                y_top = ry0 + (body_h + total_th) / 2.0 - fs * 0.82
                c.setFillColor(_hex_to_rl_color(tc))
                c.setFont(f_name, fs)
                for idx_l, line in enumerate(lines):
                    c.drawCentredString(rx0 + rw / 2.0, y_top - idx_l * line_h, line)
            if badge_txt and not usa_header_integrado:
                badge_fs = max(3.2, min(4.8, 7.2 * s))
                bw = c.stringWidth(badge_txt, font_bold, badge_fs) + 4.4
                bh = badge_fs + 2.6
                bx = rx0 + rw / 2.0 - bw / 2.0
                by = ry0 + rh + 0.8
                bx = max(1.0, min(self.width - bw - 1.0, bx))
                by = max(1.0, min(self.height - bh - 0.5, by))
                c.setFillColor(colors.HexColor('#EFF6FF'))
                c.setStrokeColor(colors.HexColor('#1D4ED8'))
                c.setLineWidth(0.5)
                c.roundRect(bx, by, bw, bh, bh / 2.0, stroke=1, fill=1)
                c.setFillColor(colors.HexColor('#1E3A8A'))
                c.setFont(font_bold, badge_fs)
                c.drawCentredString(
                    bx + bw / 2.0,
                    by + (bh - badge_fs) / 2.0 + badge_fs * 0.12,
                    badge_txt,
                )
            c.restoreState()

        # 3. Etiquetas de aristas (Sí/No y ramas largas) evitando colisión con nodos y otras etiquetas
        if pending_labels:
            lbl_fs = max(3.6, min(6.0, 11.0 * s))
            line_h = lbl_fs * 1.18
            max_lbl_w = max(46.0, min(92.0, self.width * 0.38))
            lbl_width_fn = lambda t, _f=font_bold, _fs=lbl_fs: c.stringWidth(t, _f, _fs)
            placed_rects = []
            for label_txt, pts_raw, route_lp in pending_labels:
                wrapped_lines, _ = _wrap_sin_cortar_palabras(label_txt, max_lbl_w, lbl_width_fn)
                if len(wrapped_lines) > 2:
                    second = ' '.join(wrapped_lines[1:])
                    while second and lbl_width_fn(second + '…') > max_lbl_w * 1.15:
                        second = second[:-1].rstrip()
                    lbl_lines = [wrapped_lines[0], (second + '…') if second else wrapped_lines[1]]
                else:
                    lbl_lines = wrapped_lines
                tw = max((lbl_width_fn(ln) for ln in lbl_lines), default=12.0) + 4.0
                lh = len(lbl_lines) * line_h + 2.4
                lx, ly = _elegir_pos_etiqueta_pdf(
                    pts_raw, route_lp, tw, lh, node_boxes, placed_rects, self._pt,
                )
                placed_rects.append((lx - tw / 2.0, ly - lh / 2.0, lx + tw / 2.0, ly + lh / 2.0))
                c.saveState()
                c.setFillColor(colors.white)
                c.setStrokeColor(colors.HexColor('#CBD5E1'))
                c.setLineWidth(0.4)
                c.roundRect(lx - tw / 2.0, ly - lh / 2.0, tw, lh, 1.8, stroke=1, fill=1)
                c.setFillColor(_TEXT_DARK)
                c.setFont(font_bold, lbl_fs)
                y_top = ly + (len(lbl_lines) - 1) * line_h / 2.0 - lbl_fs * 0.34
                for idx_l, ln in enumerate(lbl_lines):
                    c.drawCentredString(lx, y_top - idx_l * line_h, ln)
                c.restoreState()

        c.restoreState()


def _wrap_sin_cortar_palabras(text, max_w, width_fn):
    """Envuelve ``text`` por saltos y espacios sin partir palabras; retorna ``(lines, cabe)``."""
    raw_lines = str(text or '').split('\n')
    out = []
    cabe = True
    usable = max(4.0, float(max_w))
    for paragraph in raw_lines:
        clean_p = ' '.join(paragraph.split())
        if not clean_p:
            if out:
                out.append('')
            continue
        words = clean_p.split(' ')
        cur = ''
        for word in words:
            if width_fn(word) > usable:
                cabe = False
            cand = f'{cur} {word}' if cur else word
            if width_fn(cand) <= usable:
                cur = cand
            elif not cur:
                cur = word
            else:
                out.append(cur)
                cur = word
        if cur:
            out.append(cur)
    return (out or ['']), cabe


def _ajustar_texto_nodo_pdf(c, text, shape, rw, rh, f_name, base_font_size, scale):
    """Calcula el mayor tamaño de fuente que ajusta todo el texto sin truncar ni partir palabras."""
    fs_hi = min(8.0, max(3.6, float(base_font_size) * float(scale) * 1.25))
    fs_min = 2.6

    if shape == 'pill':
        pad_x = max(2.5, min(7.0, rh * 0.30))
        usable_w = max(8.0, rw - 2.0 * pad_x)
        usable_h = max(6.0, rh - 2.4)
    elif shape == 'diamond':
        usable_w = max(8.0, rw * 0.64)
        usable_h = max(6.0, rh * 0.72)
    else:
        pad_x = max(1.8, min(4.5, rw * 0.07))
        pad_y = max(1.4, min(3.5, rh * 0.09))
        usable_w = max(8.0, rw - 2.0 * pad_x)
        usable_h = max(6.0, rh - 2.0 * pad_y)

    steps = max(0, int(round((fs_hi - fs_min) / 0.2)))
    for step in range(steps + 1):
        fs = round(max(fs_min, fs_hi - step * 0.2), 2)
        line_h = fs * 1.15
        width_fn = lambda t, _f=f_name, _fs=fs: c.stringWidth(t, _f, _fs)

        ratios = (0.70, 0.62, 0.54) if shape == 'diamond' else (1.0,)
        for ratio in ratios:
            target_w = usable_w if shape != 'diamond' else max(8.0, rw * ratio)
            lines, cabe_words = _wrap_sin_cortar_palabras(text, target_w, width_fn)
            if not cabe_words:
                continue
            total_h = len(lines) * line_h
            if total_h > usable_h:
                continue
            if shape == 'diamond':
                n_lines = len(lines)
                diamond_ok = True
                for idx_l, ln in enumerate(lines):
                    dy = abs((idx_l + 0.5 - n_lines / 2.0) * line_h) + fs * 0.42
                    avail_at_y = max(4.0, rw * max(0.0, 1.0 - 2.0 * dy / max(1.0, rh)) * 0.90 - 2.0)
                    if width_fn(ln) > avail_at_y:
                        diamond_ok = False
                        break
                if not diamond_ok:
                    continue
            return fs, lines

    fs_fb = 2.4
    fb_w = max(8.0, rw * 0.68) if shape == 'diamond' else usable_w
    lines_fb = _wrap_text(
        text,
        fb_w,
        fs_fb,
        width_fn=lambda t, _f=f_name, _fs=fs_fb: c.stringWidth(t, _f, _fs),
    )
    return fs_fb, lines_fb


def _rect_gap_clearance(rect, boxes):
    """Retorna ``(hits, min_gap)`` entre ``rect`` y una lista de cajas ``(x0, y0, x1, y1)``."""
    rx0, ry0, rx1, ry1 = rect
    hits = 0
    min_gap = 999.0
    for bx0, by0, bx1, by1 in boxes:
        dx = max(bx0 - rx1, rx0 - bx1, 0.0)
        dy = max(by0 - ry1, ry0 - by1, 0.0)
        if dx == 0.0 and dy == 0.0:
            hits += 1
            overlap_pen = -min(min(rx1, bx1) - max(rx0, bx0), min(ry1, by1) - max(ry0, by0))
            min_gap = min(min_gap, overlap_pen)
        else:
            min_gap = min(min_gap, math.hypot(dx, dy))
    return hits, min_gap


def _elegir_pos_etiqueta_pdf(pts_raw, route_label_pos, tw, lh, node_boxes, placed_rects, pt_fn):
    """Elige el centro ``(cx, cy)`` en pts PDF para una etiqueta evitando nodos y otras etiquetas."""
    ref_pt = pt_fn(*route_label_pos) if route_label_pos else None
    candidates = []
    if ref_pt is not None:
        candidates.append(ref_pt)

    segments = []
    for idx in range(len(pts_raw) - 1):
        x0, y0 = float(pts_raw[idx][0]), float(pts_raw[idx][1])
        x1, y1 = float(pts_raw[idx + 1][0]), float(pts_raw[idx + 1][1])
        seg_len = math.hypot(x1 - x0, y1 - y0)
        if seg_len >= 6.0:
            segments.append((seg_len, x0, y0, x1, y1))
    segments.sort(key=lambda it: it[0], reverse=True)

    for _, x0, y0, x1, y1 in segments:
        for t in (0.5, 0.35, 0.65, 0.25, 0.75, 0.15, 0.85):
            candidates.append(pt_fn(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))

    if not candidates:
        candidates.append(pt_fn(float(pts_raw[0][0]), float(pts_raw[0][1])))

    if ref_pt is None:
        ref_pt = candidates[0]

    best_score = None
    best_pt = candidates[0]
    hw = tw / 2.0 + 1.0
    hh = lh / 2.0 + 1.0
    for cx, cy in candidates:
        rect = (cx - hw, cy - hh, cx + hw, cy + hh)
        hits_n, gap_n = _rect_gap_clearance(rect, node_boxes)
        hits_p, gap_p = _rect_gap_clearance(rect, placed_rects)
        clearance = min(8.0, gap_n, gap_p)
        dist_ref = math.hypot(cx - ref_pt[0], cy - ref_pt[1])
        score = (hits_n, hits_p, -round(clearance, 2), round(dist_ref, 2))
        if best_score is None or score < best_score:
            best_score = score
            best_pt = (cx, cy)
    return best_pt


class FormulaFlowable(Flowable):
    """Dibuja la fórmula del indicador con barra de fracción cuando corresponde."""

    def __init__(self, ind, width=160.0, font_map=None):
        super().__init__()
        self.ind = ind
        self.width = float(width)
        self.font_map = font_map or {}
        self.tipo = ind.get('tipo_calculo', 'porcentaje')
        self.num = normalizar_texto_unicode_sgc(ind.get('etiqueta_numerador') or '').strip()
        self.den = normalizar_texto_unicode_sgc(ind.get('etiqueta_denominador') or '').strip()
        self.es_compuesta = bool(ind.get('tiene_formula_compuesta'))
        self.libre = normalizar_texto_unicode_sgc(
            (ind.get('formula_legible') or ind.get('formula_texto') or '')
            if self.es_compuesta
            else (ind.get('formula_texto') or ind.get('formula_legible') or ''),
        ).strip()
        self.es_fraccion = (
            not self.es_compuesta
            and self.tipo in ('porcentaje', 'ratio')
            and bool(self.num and self.den)
        )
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
        num_h = len(num_lines) * 8.4 + 6.0
        den_h = len(den_lines) * 8.4 + 6.0
        h = max(28.0, num_h + den_h)
        line_y = den_h + (h - num_h - den_h) / 2.0
        return {
            'fs': fs,
            'frac_w': frac_w,
            'sufijo_w': sufijo_w,
            'num_lines': num_lines,
            'den_lines': den_lines,
            'line_y': line_y,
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
        line_y = p['line_y']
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
    safe = escape(normalizar_texto_unicode_sgc(str(text or ''))).replace('\n', '<br/>')
    return Paragraph(safe or '&nbsp;', style)


def _pl(text, style):
    """Construye un Paragraph con markup ReportLab (valores ya escapados)."""
    markup = normalizar_texto_unicode_sgc(str(text or '')).replace('\n', '<br/>')
    return Paragraph(markup or '&nbsp;', style)


def _calcular_anchos_dueno_participa_cliente(
    dueno_txt: str,
    participa_list: list[str] | tuple[str, ...],
    cliente_txt: str,
    content_w: float = 560.0,
) -> list[float]:
    """Calcula anchos `[w_dueno, w_participa, w_cliente]` aprovechando el texto real.

    Cuando hay 6 o más participantes compacta Dueño y Cliente al mínimo legible
    para ceder espacio horizontal a `PARTICIPA`. Con menos de 6 conserva la
    alineación original `[135.0, 215.0, 210.0]` con la cabecera superior.
    """
    if len(participa_list) < 6:
        return [135.0, 215.0, content_w - 350.0]

    len_d = len(' '.join(str(dueno_txt or '').split()))
    if len_d <= 28:
        w_dueno = 96.0
    elif len_d <= 55:
        w_dueno = 112.0
    else:
        w_dueno = 132.0

    len_c = len(' '.join(str(cliente_txt or '').split()))
    if len_c <= 15:
        w_cliente = 72.0
    elif len_c <= 35:
        w_cliente = 95.0
    elif len_c <= 70:
        w_cliente = 112.0
    else:
        w_cliente = 135.0

    w_participa = round(content_w - w_dueno - w_cliente, 2)
    return [w_dueno, w_participa, w_cliente]


def _construir_celda_participa(
    participa_list: list[str] | tuple[str, ...],
    ancho_col: float,
    st_val: ParagraphStyle,
    st_compact: ParagraphStyle,
):
    """Construye el contenido de `PARTICIPA`: lista simple si <6, o 2–3 subcolumnas con viñetas."""
    items = [str(x).strip() for x in (participa_list or ()) if str(x).strip()]
    if not items:
        return _p('—', st_val)
    if len(items) < 6:
        return _p('\n'.join(items), st_val)

    n_cols = 3 if (len(items) >= 12 and ancho_col >= 330.0) else 2
    sub_w = (ancho_col - 10.0) / n_cols
    rows = []
    for idx in range(0, len(items), n_cols):
        fila = []
        for offset in range(n_cols):
            if idx + offset < len(items):
                fila.append(_p(f'• {items[idx + offset]}', st_compact))
            else:
                fila.append(_p('', st_compact))
        rows.append(fila)

    sub_tbl = Table(rows, colWidths=[sub_w] * n_cols)
    sub_tbl.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ('TOPPADDING', (0, 0), (-1, -1), 0.8),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0.8),
    ]))
    return sub_tbl


def generar_pdf_dpr(ctx):
    """Genera los bytes del PDF oficial SGC-FOR-017 para una Descripción de Procesos."""
    font_map = _ensure_pdf_fonts()
    f_reg = font_map.get((False, False), 'Helvetica')
    f_bold = font_map.get((True, False), 'Helvetica-Bold')

    st_lbl = ParagraphStyle('dpr_lbl', fontName=f_bold, fontSize=7.2, leading=9.2, textColor=_TEXT_DARK, alignment=TA_CENTER)
    st_lbl_left = ParagraphStyle('dpr_lbl_l', fontName=f_bold, fontSize=7.2, leading=9.2, textColor=_TEXT_DARK, alignment=TA_LEFT)
    st_val = ParagraphStyle('dpr_val', fontName=f_reg, fontSize=7.4, leading=9.6, textColor=_TEXT_DARK, alignment=TA_LEFT)
    st_val_c = ParagraphStyle('dpr_val_c', fontName=f_reg, fontSize=7.4, leading=9.6, textColor=_TEXT_DARK, alignment=TA_CENTER)
    st_part_compact = ParagraphStyle('dpr_part_c', fontName=f_reg, fontSize=6.6, leading=8.2, textColor=_TEXT_DARK, alignment=TA_LEFT)
    st_small = ParagraphStyle('dpr_small', fontName=f_reg, fontSize=6.8, leading=8.8, textColor=_TEXT_DARK, alignment=TA_LEFT)
    st_sipoc = ParagraphStyle('dpr_sipoc', fontName=f_reg, fontSize=6.2, leading=7.8, textColor=_TEXT_DARK, alignment=TA_LEFT)
    st_sipoc_lbl = ParagraphStyle('dpr_sipoc_lbl', fontName=f_bold, fontSize=6.6, leading=8.4, textColor=_TEXT_DARK, alignment=TA_CENTER)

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

    seam_box = [
        ('INNERGRID', (0, 0), (-1, -1), 0.75, _BORDER_COLOR),
        ('LINEABOVE', (0, 0), (-1, 0), 0.75, _BORDER_COLOR),
        ('LINEBEFORE', (0, 0), (0, -1), 0.75, _BORDER_COLOR),
        ('LINEAFTER', (-1, 0), (-1, -1), 0.75, _BORDER_COLOR),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
        ('TOPPADDING', (0, 0), (-1, -1), 3.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3.5),
    ]

    ident_top_rows = [
        [_p('CÓDIGO DEL PROCESO', st_lbl), _p('NOMBRE DEL PROCESO:', st_lbl), _p('TIPO DE PROCESO', st_lbl), '', ''],
        ['', '', _p('CONTRATADO', st_lbl), _p('NO CONTRATADO', st_lbl), _p('MIXTO', st_lbl)],
        [
            _p(ctx.get('codigo_proceso'), st_val_c),
            _p(ctx.get('nombre_proceso'), st_val_c),
            _p(x_c, st_lbl),
            _p(x_nc, st_lbl),
            _p(x_m, st_lbl),
        ],
    ]
    t_ident_top = Table(ident_top_rows, colWidths=[135, 215, 70, 80, 60])
    t_ident_top.setStyle(TableStyle(seam_box + [
        ('SPAN', (2, 0), (4, 0)),
        ('SPAN', (0, 0), (0, 1)),
        ('SPAN', (1, 0), (1, 1)),
        ('BACKGROUND', (0, 0), (-1, 1), _HEADER_FILL),
    ]))

    dueno_txt = ctx.get('dueno_proceso') or '—'
    participa_items = [str(x).strip() for x in (ctx.get('participa') or []) if str(x).strip()]
    cliente_txt = ctx.get('cliente') or '—'
    w_dpc = _calcular_anchos_dueno_participa_cliente(
        dueno_txt, participa_items, cliente_txt, content_w=content_w,
    )
    participa_cell = _construir_celda_participa(
        participa_items, w_dpc[1], st_val, st_part_compact,
    )
    t_ident_part = Table(
        [
            [_p('DUEÑO (LÍDER) DEL PROCESO', st_lbl), _p('PARTICIPA', st_lbl), _p('CLIENTE', st_lbl)],
            [_p(dueno_txt, st_val), participa_cell, _p(cliente_txt, st_val)],
        ],
        colWidths=w_dpc,
    )
    t_ident_part.setStyle(TableStyle(seam_box + [
        ('BACKGROUND', (0, 0), (-1, 0), _HEADER_FILL),
        ('VALIGN', (0, 1), (-1, 1), 'TOP'),
    ]))

    t_ident_obj = Table(
        [
            [_pl(f"<b>OBJETIVO GENERAL</b><br/>{escape(ctx.get('objetivo_general') or '—').replace(chr(10), '<br/>')}", st_val)],
            [_pl(f"<b>ALCANCE</b><br/>{escape(ctx.get('alcance') or '—').replace(chr(10), '<br/>')}", st_val)],
        ],
        colWidths=[content_w],
    )
    t_ident_obj.setStyle(TableStyle(grid_style))

    spacer_ident = Spacer(1, 5)
    story.append(t_ident_top)
    story.append(t_ident_part)
    story.append(t_ident_obj)
    story.append(spacer_ident)

    # 2. Matriz SIPOC con Flujograma Vectorial
    entradas_list = ctx.get('entradas_sipoc') or []
    if entradas_list:
        sub_ent = Table(
            [[_p(e.get('fuente', ''), st_sipoc), _p(e.get('entrada', ''), st_sipoc)] for e in entradas_list],
            colWidths=[64, 62],
        )
        sub_ent.setStyle(TableStyle([
            ('LINEAFTER', (0, 0), (0, -1), 0.5, colors.HexColor('#CBD5E1')),
            ('LINEBELOW', (0, 0), (-1, -2), 0.4, colors.HexColor('#E2E8F0')),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (-1, -1), 3),
            ('RIGHTPADDING', (0, 0), (-1, -1), 3),
            ('TOPPADDING', (0, 0), (-1, -1), 2),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ]))
        entradas_cell = sub_ent
    else:
        entradas_cell = _p('—', st_sipoc)

    resps_vinc = ctx.get('responsables_vinculados') or []
    resps = [str(r).strip() for r in (ctx.get('responsables_proceso') or []) if str(r).strip()]
    if resps_vinc:
        lineas_resp = []
        for item in resps_vinc:
            nom = str(item.get('nombre') or '').strip()
            if not nom:
                continue
            rangos = str(item.get('rangos') or '').strip()
            if rangos:
                prefijo = 'paso' if len(item.get('pasos') or []) == 1 else 'pasos'
                lineas_resp.append(f"• <b>{escape(nom)}</b>: {prefijo} {escape(rangos)}")
            else:
                lineas_resp.append(f"• <b>{escape(nom)}</b>")
        resp_p = _pl('<br/>'.join(lineas_resp) if lineas_resp else '—', st_sipoc)
    else:
        if len(resps) >= 4:
            resp_txt = '\n'.join(f'• {r}' for r in resps)
        elif resps:
            resp_txt = '\n\n'.join(resps)
        else:
            resp_txt = '—'
        resp_p = _p(resp_txt, st_sipoc)
    salidas_p = _p(ctx.get('salidas_proceso') or '—', st_sipoc)
    receptores_p = _p(ctx.get('receptores_proceso') or '—', st_sipoc)

    sipoc_header_row = [
        _p('FUENTES DE LA ENTRADA', st_sipoc_lbl),
        _p('ENTRADAS DEL PROCESO', st_sipoc_lbl),
        _p('SECUENCIA DEL PROCESO', st_sipoc_lbl),
        _p('RESPONSABLES', st_sipoc_lbl),
        _p('SALIDAS DEL PROCESO', st_sipoc_lbl),
        _p('RECEPTORES DEL PROCESO', st_sipoc_lbl),
    ]
    sipoc_col_widths = [64, 62, 248, 74, 54, 58]

    h_bloque1 = sum(
        f.wrap(content_w, doc.height)[1]
        for f in (t_ident_top, t_ident_part, t_ident_obj, spacer_ident)
    )
    t_sipoc_hdr = Table([sipoc_header_row], colWidths=sipoc_col_widths)
    t_sipoc_hdr.setStyle(TableStyle(grid_style))
    h_sipoc_hdr = t_sipoc_hdr.wrap(content_w, doc.height)[1]

    h_laterales = max(
        entradas_cell.wrap(126.0, doc.height)[1],
        resp_p.wrap(64.0, doc.height)[1] + 7.0,
        salidas_p.wrap(44.0, doc.height)[1] + 7.0,
        receptores_p.wrap(48.0, doc.height)[1] + 7.0,
    )
    espacio_p1 = doc.height - h_bloque1 - h_sipoc_hdr - 12.0

    flujo_flowable = None
    if espacio_p1 >= _MIN_ESPACIO_FLUJO_P1 and h_laterales <= espacio_p1:
        cand_p1 = FlujogramaFlowable(
            ctx.get('flujograma'), width=242.0, max_height=espacio_p1, font_map=font_map,
        )
        if cand_p1._prep.get('empty') or cand_p1._prep.get('scale', 1.0) >= _MIN_SCALE_FLUJO_P1:
            flujo_flowable = cand_p1

    if flujo_flowable is None:
        max_h_p2 = max(200.0, min(_MAX_HEIGHT_FLUJO_P2, doc.height - h_sipoc_hdr - 16.0))
        flujo_flowable = FlujogramaFlowable(
            ctx.get('flujograma'), width=242.0, max_height=max_h_p2, font_map=font_map,
        )

    sipoc_rows = [
        sipoc_header_row,
        [
            entradas_cell,
            '',
            flujo_flowable,
            resp_p,
            salidas_p,
            receptores_p,
        ],
    ]
    t_sipoc = Table(sipoc_rows, colWidths=sipoc_col_widths, repeatRows=1)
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
    _, h_sipoc_total = t_sipoc.wrap(content_w, doc.height)
    if h_sipoc_total <= doc.height - 4.0:
        story.append(KeepTogether([t_sipoc]))
    else:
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

    riesgos_items = ctx.get('riesgos') or []
    oportunidades_items = ctx.get('oportunidades') or []
    if riesgos_items:
        from .dpr import NIVEL_RIESGO_LABELS, _normalizar_nivel_riesgo_dpr
        riesgos_html = '<br/>'.join(
            f"• [{escape(NIVEL_RIESGO_LABELS.get(_normalizar_nivel_riesgo_dpr(r.get('nivel')), 'Mediano'))}] "
            f"{escape(str(r.get('descripcion') or ''))}"
            for r in riesgos_items if r.get('descripcion')
        ) or '—'
    else:
        riesgos_html = '—'

    if oportunidades_items:
        oportunidades_html = '<br/>'.join(
            f"• [{escape(str(o.get('clasificacion') or 'O'))}] {escape(str(o.get('descripcion') or ''))}"
            for o in oportunidades_items if o.get('descripcion')
        ) or '—'
    else:
        oportunidades_html = '—'

    meta_proc_rows = [
        [_pl(f"<b>RECURSOS NECESARIOS PARA EL PROCESO:</b><br/>{escape(ctx.get('recursos') or '—').replace(chr(10), '<br/>')}", st_val)],
        [_pl(f"<b>RIESGOS DEL PROCESO:</b><br/>{riesgos_html}", st_val)],
        [_pl(f"<b>OPORTUNIDADES DEL PROCESO (O):</b><br/>{oportunidades_html}", st_val)],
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
        'fecha_vigencia': ctx.get('fecha_vigencia', '—'),
        'es_obsoleto': bool(ctx.get('es_obsoleto')),
    }
    doc.build(
        story,
        canvasmaker=lambda *args, **kw: _NumberedCanvas(
            *args, meta_header=meta_header, font_map=font_map, **kw,
        ),
    )
    return buf.getvalue()
