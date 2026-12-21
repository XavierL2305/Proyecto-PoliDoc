#!/usr/bin/env python3
"""Genera el Manual de Usuario POLIDOC (Guía Piloto para Jefaturas v1.0) en .docx.

El PDF se genera convirtiendo este .docx con LibreOffice (`soffice --headless --convert-to pdf`).
Este script pertenece exclusivamente a documentación y no se importa desde Django.
"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from PIL import Image

BASE = Path(__file__).resolve().parent
RAIZ = BASE.parent.parent
IMG_DIR = BASE / "imagenes"
_LOGO_HOSPITAL = IMG_DIR / "logopoliclinicatachira.png"
_LOGO_APP = RAIZ / "polidoc" / "static" / "imagenes" / "apple-touch-icon.png"
LOGO_PATH = _LOGO_HOSPITAL if _LOGO_HOSPITAL.is_file() else _LOGO_APP
SALIDA_DOCX = BASE / "POLIDOC_Manual_Usuario_Piloto_Jefaturas_v1.0.docx"

# Paleta institucional Policlínica Táchira / POLIDOC
AZUL = RGBColor(0x00, 0x5A, 0x9C)
AZUL_OSCURO = RGBColor(0x0F, 0x2D, 0x4A)
ESMERALDA = RGBColor(0x05, 0x96, 0x69)
TEXTO = RGBColor(0x1E, 0x29, 0x3B)
MUTED = RGBColor(0x64, 0x74, 0x8B)
BLANCO = RGBColor(0xFF, 0xFF, 0xFF)

HEX_AZUL = "005A9C"
HEX_AZUL_OSCURO = "0F2D4A"
HEX_ESMERALDA = "10B981"
HEX_AMBAR = "D97706"
HEX_FONDO_AZUL = "EFF6FC"
HEX_FONDO_ESMERALDA = "ECFDF5"
HEX_FONDO_AMBAR = "FFFBEB"
HEX_FONDO_CABECERA = "E8F1F8"
HEX_FONDO_FILA_ALT = "F8FAFC"
HEX_BORDE = "CBD5E1"

VERSION = "1.0"
FECHA = "18/12/2026"
URL_PROD = "https://polidoc.policlinicatachira.com/"


def _set_cell_shading(cell, fill_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill_hex)
    tc_pr.append(shd)


def _set_cell_margins(cell, top=110, bottom=110, left=160, right=160) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        mar.append(node)
    tc_pr.append(mar)


def _set_cell_borders(cell, *, top=None, bottom=None, left=None, right=None) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    borders = OxmlElement("w:tcBorders")
    for side, spec in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side}")
        if spec is None:
            node.set(qn("w:val"), "none")
        else:
            color, sz = spec
            node.set(qn("w:val"), "single")
            node.set(qn("w:sz"), str(sz))
            node.set(qn("w:space"), "0")
            node.set(qn("w:color"), color)
        borders.append(node)
    tc_pr.append(borders)


def _prevent_row_split(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    tr_pr.append(OxmlElement("w:cantSplit"))


def _add_page_number_fields(paragraph) -> None:
    def _run(text: str):
        r = paragraph.add_run(text)
        r.font.name = "Calibri"
        r.font.size = Pt(8.5)
        r.font.color.rgb = MUTED
        return r

    def _field(name: str):
        r = paragraph.add_run()
        r.font.name = "Calibri"
        r.font.size = Pt(8.5)
        r.font.color.rgb = MUTED
        fld_begin = OxmlElement("w:fldChar")
        fld_begin.set(qn("w:fldCharType"), "begin")
        instr = OxmlElement("w:instrText")
        instr.set(qn("xml:space"), "preserve")
        instr.text = f" {name} "
        fld_sep = OxmlElement("w:fldChar")
        fld_sep.set(qn("w:fldCharType"), "separate")
        fld_end = OxmlElement("w:fldChar")
        fld_end.set(qn("w:fldCharType"), "end")
        r._r.extend([fld_begin, instr, fld_sep, fld_end])

    _run("Policlínica Táchira, C.A. · POLIDOC (Etapa Piloto Jefaturas)    |    Página ")
    _field("PAGE")
    _run(" de ")
    _field("NUMPAGES")


def _configurar_documento(doc: Document) -> None:
    sec = doc.sections[0]
    sec.page_width = Cm(21.0)
    sec.page_height = Cm(29.7)
    sec.top_margin = Cm(2.0)
    sec.bottom_margin = Cm(2.0)
    sec.left_margin = Cm(2.2)
    sec.right_margin = Cm(2.2)
    sec.different_first_page_header_footer = True

    # Cabecera (páginas 2+)
    hdr = sec.header.paragraphs[0]
    hdr.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r_hdr = hdr.add_run("POLIDOC · Manual de Usuario — Piloto para Jefaturas (v1.0)")
    r_hdr.font.name = "Calibri"
    r_hdr.font.size = Pt(8.5)
    r_hdr.font.color.rgb = MUTED
    p_pr = hdr._p.get_or_add_pPr()
    p_bdr = OxmlElement("w:pBdr")
    bot = OxmlElement("w:bottom")
    bot.set(qn("w:val"), "single")
    bot.set(qn("w:sz"), "4")
    bot.set(qn("w:space"), "4")
    bot.set(qn("w:color"), HEX_BORDE)
    p_bdr.append(bot)
    p_pr.append(p_bdr)

    # Pie (páginas 2+)
    ftr = sec.footer.paragraphs[0]
    ftr.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _add_page_number_fields(ftr)

    # Estilos tipográficos
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = TEXTO
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.15

    for style_name, size_pt, color, before_pt, after_pt in (
        ("Heading 1", 16, AZUL, 14, 6),
        ("Heading 2", 12.5, AZUL_OSCURO, 11, 4),
        ("Heading 3", 11, ESMERALDA, 8, 3),
    ):
        st = doc.styles[style_name]
        st.font.name = "Calibri"
        st.font.size = Pt(size_pt)
        st.font.bold = True
        st.font.color.rgb = color
        st.paragraph_format.space_before = Pt(before_pt)
        st.paragraph_format.space_after = Pt(after_pt)
        st.paragraph_format.keep_with_next = True


def _add_h1(doc: Document, text: str, *, page_break: bool = True):
    if page_break:
        doc.add_page_break()
    p = doc.add_heading(text, level=1)
    p_pr = p._p.get_or_add_pPr()
    p_bdr = OxmlElement("w:pBdr")
    bot = OxmlElement("w:bottom")
    bot.set(qn("w:val"), "single")
    bot.set(qn("w:sz"), "8")
    bot.set(qn("w:space"), "4")
    bot.set(qn("w:color"), HEX_AZUL)
    p_bdr.append(bot)
    p_pr.append(p_bdr)
    return p


def _add_p(doc: Document, text: str, *, bold_prefix: str = "", space_after: float = 6):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(space_after)
    if bold_prefix:
        rb = p.add_run(bold_prefix)
        rb.bold = True
        rb.font.color.rgb = TEXTO
    p.add_run(text)
    return p


def _add_bullet(doc: Document, bold_prefix: str, text: str):
    p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.line_spacing = 1.12
    if bold_prefix:
        rb = p.add_run(bold_prefix)
        rb.bold = True
        rb.font.color.rgb = TEXTO
    p.add_run(text)
    return p


def _add_step(doc: Document, num: int, title: str, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Cm(0.4)
    p.paragraph_format.space_before = Pt(3)
    p.paragraph_format.space_after = Pt(4)
    r_num = p.add_run(f"Paso {num}. {title}: ")
    r_num.bold = True
    r_num.font.color.rgb = AZUL
    p.add_run(text)
    return p


def _add_callout(doc: Document, title: str, paragraphs: list[str], *, kind: str = "info"):
    palettes = {
        "info": (HEX_AZUL, HEX_FONDO_AZUL, AZUL_OSCURO),
        "warn": (HEX_AMBAR, HEX_FONDO_AMBAR, RGBColor(0x92, 0x40, 0x0E)),
        "success": (HEX_ESMERALDA, HEX_FONDO_ESMERALDA, ESMERALDA),
    }
    border_hex, bg_hex, title_rgb = palettes.get(kind, palettes["info"])

    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    row = tbl.rows[0]
    _prevent_row_split(row)
    cell = row.cells[0]
    cell.width = Cm(16.6)
    _set_cell_shading(cell, bg_hex)
    _set_cell_margins(cell, top=140, bottom=140, left=220, right=180)
    _set_cell_borders(
        cell,
        top=(HEX_BORDE, 4),
        bottom=(HEX_BORDE, 4),
        right=(HEX_BORDE, 4),
        left=(border_hex, 24),
    )

    p0 = cell.paragraphs[0]
    p0.paragraph_format.space_after = Pt(4)
    rt = p0.add_run(title)
    rt.bold = True
    rt.font.size = Pt(10.5)
    rt.font.color.rgb = title_rgb

    for idx, body in enumerate(paragraphs):
        pb = cell.add_paragraph()
        pb.paragraph_format.space_after = Pt(0 if idx == len(paragraphs) - 1 else 4)
        pb.paragraph_format.line_spacing = 1.12
        rb = pb.add_run(body)
        rb.font.size = Pt(9.8)
        rb.font.color.rgb = TEXTO

    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_after = Pt(4)


def _add_table(
    doc: Document,
    headers: list[str],
    rows_data: list[list[str]],
    col_widths_cm: list[float],
    *,
    add_spacer: bool = True,
    cell_pad_v: int = 90,
):
    tbl = doc.add_table(rows=1 + len(rows_data), cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER

    hdr_row = tbl.rows[0]
    _prevent_row_split(hdr_row)
    for i, h in enumerate(headers):
        c = hdr_row.cells[i]
        c.width = Cm(col_widths_cm[i])
        c.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        _set_cell_shading(c, HEX_FONDO_CABECERA)
        _set_cell_margins(c, top=cell_pad_v, bottom=cell_pad_v, left=130, right=130)
        _set_cell_borders(
            c,
            top=(HEX_AZUL, 8),
            bottom=(HEX_AZUL, 8),
            left=(HEX_BORDE, 4),
            right=(HEX_BORDE, 4),
        )
        p = c.paragraphs[0]
        p.paragraph_format.space_after = Pt(0)
        r = p.add_run(h)
        r.bold = True
        r.font.size = Pt(9.5)
        r.font.color.rgb = AZUL_OSCURO

    for r_idx, row_vals in enumerate(rows_data):
        row = tbl.rows[r_idx + 1]
        _prevent_row_split(row)
        bg = HEX_FONDO_FILA_ALT if r_idx % 2 == 1 else "FFFFFF"
        for c_idx, val in enumerate(row_vals):
            c = row.cells[c_idx]
            c.width = Cm(col_widths_cm[c_idx])
            c.vertical_alignment = WD_ALIGN_VERTICAL.TOP
            _set_cell_shading(c, bg)
            _set_cell_margins(c, top=cell_pad_v, bottom=cell_pad_v, left=130, right=130)
            _set_cell_borders(
                c,
                top=(HEX_BORDE, 4),
                bottom=(HEX_BORDE, 4),
                left=(HEX_BORDE, 4),
                right=(HEX_BORDE, 4),
            )
            p = c.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.08
            r = p.add_run(val)
            r.font.size = Pt(9.2)
            if c_idx == 0:
                r.bold = True
                r.font.color.rgb = TEXTO

    if add_spacer:
        sp = doc.add_paragraph()
        sp.paragraph_format.space_after = Pt(4)


def _add_figure(doc: Document, filename: str, caption: str, *, width_cm: float = 15.6):
    img_path = IMG_DIR / filename
    if not img_path.is_file():
        raise FileNotFoundError(f"Falta la captura requerida: {img_path}")

    with Image.open(img_path) as im:
        w_px, h_px = im.size
    ratio = h_px / max(1, w_px)
    # Limitar altura para que siempre quepa con su pie en la misma página A4
    max_h_cm = 10.6
    final_w = width_cm
    if final_w * ratio > max_h_cm:
        final_w = max_h_cm / ratio

    tbl = doc.add_table(rows=2, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER

    row_img = tbl.rows[0]
    row_cap = tbl.rows[1]
    _prevent_row_split(row_img)
    _prevent_row_split(row_cap)

    c_img = row_img.cells[0]
    c_img.width = Cm(16.6)
    _set_cell_shading(c_img, "FFFFFF")
    _set_cell_margins(c_img, top=80, bottom=60, left=80, right=80)
    _set_cell_borders(
        c_img,
        top=(HEX_BORDE, 6),
        left=(HEX_BORDE, 6),
        right=(HEX_BORDE, 6),
        bottom=None,
    )
    p_img = c_img.paragraphs[0]
    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_img.paragraph_format.space_after = Pt(0)
    p_img.paragraph_format.keep_with_next = True
    p_img.add_run().add_picture(str(img_path), width=Cm(final_w))

    c_cap = row_cap.cells[0]
    c_cap.width = Cm(16.6)
    _set_cell_shading(c_cap, HEX_FONDO_FILA_ALT)
    _set_cell_margins(c_cap, top=60, bottom=80, left=120, right=120)
    _set_cell_borders(
        c_cap,
        top=(HEX_BORDE, 4),
        bottom=(HEX_BORDE, 6),
        left=(HEX_BORDE, 6),
        right=(HEX_BORDE, 6),
    )
    p_cap = c_cap.paragraphs[0]
    p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_cap.paragraph_format.space_after = Pt(0)
    rc = p_cap.add_run(caption)
    rc.italic = True
    rc.font.size = Pt(8.8)
    rc.font.color.rgb = MUTED

    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(5)


def _construir_portada(doc: Document) -> None:
    if LOGO_PATH.is_file():
        p_logo = doc.add_paragraph()
        p_logo.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_logo.paragraph_format.space_before = Pt(24)
        p_logo.paragraph_format.space_after = Pt(14)
        p_logo.add_run().add_picture(str(LOGO_PATH), width=Cm(3.2))

    p_inst = doc.add_paragraph()
    p_inst.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_inst.paragraph_format.space_after = Pt(4)
    r_inst = p_inst.add_run("POLICLÍNICA TÁCHIRA, C.A. · SISTEMA DE GESTIÓN DE LA CALIDAD")
    r_inst.bold = True
    r_inst.font.size = Pt(10.5)
    r_inst.font.color.rgb = ESMERALDA

    p_tit = doc.add_paragraph()
    p_tit.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_tit.paragraph_format.space_before = Pt(10)
    p_tit.paragraph_format.space_after = Pt(8)
    r_tit = p_tit.add_run("MANUAL DE USUARIO\nPOLIDOC")
    r_tit.bold = True
    r_tit.font.size = Pt(26)
    r_tit.font.color.rgb = AZUL_OSCURO

    p_sub = doc.add_paragraph()
    p_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_sub.paragraph_format.space_after = Pt(18)
    r_sub = p_sub.add_run(
        "Guía Práctica de Lanzamiento (Etapa Piloto para Jefaturas)\n"
        "Inicio de Sesión · Carga de Descripciones de Procesos (SGC-FOR-017) · Indicadores de Gestión"
    )
    r_sub.font.size = Pt(12)
    r_sub.font.color.rgb = MUTED

    # Cuadro de URL oficial
    _add_callout(
        doc,
        "Dirección oficial de acceso en la plataforma",
        [
            f"Ingresa desde cualquier navegador actualizado en: {URL_PROD}",
            "El acceso en esta etapa está habilitado para Jefaturas de Departamento, Gerencia General, "
            "Sistema de Gestión de la Calidad (SGC), Auditoría Interna y Delegados de Jefatura vigentes.",
        ],
        kind="info",
    )

    # Tabla de control documental
    p_ctrl = doc.add_paragraph()
    p_ctrl.paragraph_format.space_before = Pt(14)
    p_ctrl.paragraph_format.space_after = Pt(4)
    rc = p_ctrl.add_run("CONTROL DEL DOCUMENTO")
    rc.bold = True
    rc.font.size = Pt(9.5)
    rc.font.color.rgb = AZUL_OSCURO

    _add_table(
        doc,
        ["Atributo", "Detalle"],
        [
            ["Sistema", "POLIDOC — Plataforma de Gestión Documental e Indicadores SGC"],
            ["Versión y fecha", f"Versión {VERSION} · Emitida el {FECHA}"],
            ["Alcance del documento", "Etapa 1 (Piloto Jefaturas): Acceso, Carga de DPR (SGC-FOR-017) y Catálogo de Indicadores"],
            ["Normas de referencia", "ISO 9001:2015 (§4.4, §7.5, §9.1, §9.3) · ISO 15489 · ISO 27001"],
            ["Soporte técnico y SGC", "Departamento de Tecnología de la Información (TI) y Sistema de Gestión de la Calidad (SGC)"],
        ],
        [4.8, 11.8],
    )

    # Índice de contenidos
    _add_h1(doc, "Contenido de esta Guía", page_break=True)
    _add_table(
        doc,
        ["Sección", "Descripción"],
        [
            ["1. Acceso e Inicio de Sesión", "Ingreso por Active Directory, aceptación de términos, reglas de bloqueo, Mi Perfil y recorrido por el Panel Principal."],
            ["2. Carga de Descripciones de Procesos (DPR)", "Llenado completo del formato digital SGC-FOR-017: identificación, flujograma, riesgos/oportunidades, documentos, indicadores y envío a revisión."],
            ["3. Módulo de Indicadores de Gestión", "Orden metodológico obligatorio (primero DPRs, luego mediciones), uso actual del catálogo en Etapa 1 y habilitación progresiva de Etapa 2."],
            ["4. Próximamente en POLIDOC", "Visión de los módulos Contexto Estratégico Anual (FODA) y Asesor IA ISO 9001 para lograr una documentación SGC impecable."],
            ["5. Preguntas Frecuentes y Soporte", "Solución rápida a incidencias comunes y canales de contacto entre SGC y Tecnología de la Información."],
        ],
        [5.6, 11.0],
    )


def _capitulo_1_acceso(doc: Document) -> None:
    _add_h1(doc, "1. Acceso e Inicio de Sesión", page_break=False)
    _add_p(
        doc,
        "POLIDOC utiliza tus mismas credenciales corporativas de red (Active Directory), por lo que "
        "no necesitas crear ni memorizar una contraseña adicional para usar la plataforma.",
    )

    doc.add_heading("1.1 Portada institucional e ingreso", level=2)
    _add_step(
        doc,
        1,
        "Abrir la plataforma",
        f"Ingresa en tu navegador (Chrome o Edge) a {URL_PROD}. Se mostrará la portada institucional con el "
        "resumen del ciclo SGC y los módulos habilitados en la etapa actual.",
    )
    _add_step(
        doc,
        2,
        "Ir al formulario de acceso",
        "Haz clic en el botón principal «Ingresar con usuario institucional» (o en «Iniciar sesión» en la esquina superior derecha).",
    )
    _add_figure(
        doc,
        "01_portada.png",
        "Figura 1.1 — Portada institucional de POLIDOC al acceder a la dirección principal.",
    )

    doc.add_heading("1.2 Credenciales de red y Términos de Uso", level=2)
    _add_step(
        doc,
        3,
        "Ingresar usuario y clave",
        "Escribe tu Usuario de red (ej. jsmith, sin dominio) y tu Contraseña habitual de Windows.",
    )
    _add_step(
        doc,
        4,
        "Aceptar términos y entrar",
        "Marca la casilla «Acepto los Términos y Condiciones de Uso» (obligatoria en tu primer ingreso o al actualizarse la versión de términos) y presiona «Iniciar Sesión».",
    )
    _add_figure(
        doc,
        "02_login.png",
        "Figura 1.2 — Pantalla de autenticación vinculada a Active Directory y aceptación de Términos.",
        width_cm=13.5,
    )

    _add_callout(
        doc,
        "Importante — Política de intentos fallidos y bloqueo de cuenta",
        [
            "Por seguridad informática, POLIDOC bloquea temporalmente el acceso durante 5 minutos tras 3 intentos fallidos consecutivos.",
            "Además, como la validación consulta directamente al servidor de Active Directory, insistir con una clave errónea puede bloquear tu usuario corporativo de Windows. Si olvidaste tu clave, contacta a Soporte TI antes de seguir intentando.",
        ],
        kind="warn",
    )

    doc.add_heading("1.3 Primer vistazo: Panel Principal y Mi Perfil", level=2)
    _add_p(
        doc,
        "Al iniciar sesión accederás al Panel Principal («Inicio»). Desde aquí visualizas el resumen de tus "
        "documentos, borradores pendientes de envío y accesos rápidos hacia la creación de DPRs y el catálogo "
        "de Indicadores.",
    )
    _add_figure(
        doc,
        "03_inicio.png",
        "Figura 1.3 — Panel Principal (Centro de Operaciones SGC) de una Jefatura de Departamento.",
    )

    _add_p(
        doc,
        "En tu primer ingreso, entra a tu nombre en la esquina superior derecha → «Mi Perfil» y verifica tu "
        "Cédula de identidad para enlazar automáticamente tus nombres oficiales y tu cargo desde Recursos "
        "Humanos (estos datos aparecen luego en las firmas de los documentos SGC).",
    )
    _add_figure(
        doc,
        "04_perfil.png",
        "Figura 1.4 — Vista Mi Perfil para verificar datos corporativos, cédula y preferencias.",
    )


def _capitulo_2_dpr(doc: Document) -> None:
    _add_h1(doc, "2. Carga de Descripciones de Procesos (DPR · SGC-FOR-017)", page_break=True)
    _add_p(
        doc,
        "En POLIDOC las Descripciones de Procesos se redactan de manera digital directamente sobre el formato "
        "oficial SGC-FOR-017. Al finalizar, el sistema genera automáticamente el PDF oficial maquetado con "
        "código único, tabla de control, flujograma vectorial e indicadores vinculados.",
    )

    doc.add_heading("2.1 Cómo iniciar un nuevo DPR", level=2)
    _add_step(
        doc,
        1,
        "Ir a Nuevo Documento",
        "En el menú lateral izquierdo haz clic en «+ Nuevo Documento» (o desde el botón «+ Nuevo Documento» del Panel Principal).",
    )
    _add_step(
        doc,
        2,
        "Elegir Descripción de Procesos",
        "Selecciona la tarjeta «Descripción de Procesos (DPR)» para abrir el editor guiado SGC-FOR-017.",
    )
    _add_figure(
        doc,
        "05_seleccionar_tipo.png",
        "Figura 2.1 — Selección del tipo documental «Descripción de Procesos (DPR)».",
    )

    doc.add_heading("2.2 Llenado paso a paso del formulario SGC-FOR-017", level=2)

    doc.add_heading("Sección 1 — Identificación del Proceso", level=3)
    _add_p(
        doc,
        "Completa la ficha base que identifica el proceso dentro de la estructura organizativa:",
    )
    _add_bullet(doc, "Empresa y Secuencia: ", "elige la empresa correspondiente (PTCA, PTH, FP o FS); el código preliminar (ej. PTCA-DPR-001) se calcula automáticamente.")
    _add_bullet(doc, "Nombre, Tipo y Clasificación ISO: ", "asigna un nombre claro al proceso, indica si es No Contratado, Contratado o Mixto y conserva la clasificación recomendada (Interno).")
    _add_bullet(doc, "Dueño, Cliente y Participantes: ", "registra al líder responsable del proceso, el cliente interno o externo que recibe el resultado y agrega los cargos que participan.")
    _add_bullet(doc, "Objetivo general y Alcance: ", "redacta el propósito del proceso (valor que aporta al SGC) y dónde inicia y finaliza su aplicación.")
    _add_figure(
        doc,
        "06_dpr_s1_identificacion.png",
        "Figura 2.2 — Sección 1 del formulario DPR: identificación, actores, objetivo y alcance.",
    )

    doc.add_heading("Sección 2 — Entradas, Secuencia (Flujograma) y Salidas", level=3)
    _add_p(
        doc,
        "Documenta qué dispara el proceso y dibuja su secuencia lógica directamente en el lienzo interactivo:",
    )
    _add_bullet(doc, "Entradas SIPOC: ", "agrega las fuentes proveedoras y los insumos/entradas del proceso.")
    _add_bullet(doc, "Constructor de Flujograma: ", "usa los botones superiores (Inicio, Actividad, Decisión, Fin) para añadir bloques; haz doble clic sobre una figura para editar su texto y arrastra desde sus puntos de anclaje azules usando «Conectar» para trazar flechas (p. ej. Sí / No). El botón «Autoajustar» ordena el diagrama y se plasma limpio dentro del PDF.")
    _add_figure(
        doc,
        "07_dpr_s2_flujograma.png",
        "Figura 2.3 — Sección 2: entradas del proceso y constructor visual de flujograma SGC-FOR-017.",
    )

    doc.add_heading("Sección 3 — Recursos, Riesgos, Oportunidades e Información Documentada", level=3)
    _add_p(
        doc,
        "Registra los elementos de soporte y control exigidos por ISO 9001:2015:",
    )
    _add_bullet(doc, "Recursos necesarios: ", "talento humano, infraestructura, sistemas o insumos requeridos.")
    _add_bullet(doc, "Riesgos y Oportunidades del proceso: ", "indica el nivel de severidad (Bajo, Mediano, Alto o Extremo) en cada riesgo y lista las oportunidades de mejora. Estos registros alimentarán posteriormente el análisis FODA anual.")
    _add_bullet(doc, "Documentos SGC referenciados y Normativa externa: ", "busca y enlaza procedimientos, formularios o manuales internos (o escribe el código manual si aún está en carga) y agrega leyes o reglamentos externos aplicables.")
    _add_bullet(doc, "Distribución por cargos afectados: ", "selecciona o escribe los cargos a los que aplica o se distribuye el proceso.")
    _add_figure(
        doc,
        "08_dpr_s3_riesgos.png",
        "Figura 2.4 — Sección 3: recursos, riesgos con nivel de severidad, oportunidades y referencias documentales.",
    )

    doc.add_heading("Sección 4 — Indicadores de Gestión, Firma y Envío", level=3)
    _add_p(
        doc,
        "En esta última sección vinculas directamente los indicadores con los que se medirá la eficacia del proceso:",
    )
    _add_bullet(doc, "Vincular o crear indicadores: ", "si el indicador ya existe en tu departamento, búscalo por nombre en el campo superior para reutilizarlo; si es nuevo, presiona «+ Crear nuevo indicador» para definir su nombre, objetivo, fórmula (numerador/denominador), meta, frecuencia y cargo responsable.")
    _add_bullet(doc, "Guardar borrador vs. Enviar a revisión: ", "si aún estás recopilando información, haz clic en «Guardar borrador» para conservar el avance sin bloquear nada y retomarlo luego con «Editar borrador» desde «Mis Documentos». Cuando esté completo y verificado, haz clic en «Generar PDF SGC-FOR-017 y Enviar a Aprobación».")
    _add_figure(
        doc,
        "09_dpr_s4_indicadores.png",
        "Figura 2.5 — Sección 4: definición de indicadores del DPR, firma de elaboración y botones de guardado/envío.",
    )

    doc.add_heading("2.3 Revisión del PDF oficial generado", level=2)
    _add_p(
        doc,
        "Una vez guardado o enviado, puedes entrar a la ficha del documento desde «Mis Documentos» o «Departamento» "
        "para revisar el PDF oficial SGC-FOR-017 página por página, verificar su flujograma e indicadores "
        "o descargarlo cuando corresponda.",
    )
    _add_figure(
        doc,
        "10_dpr_detalle_pdf.png",
        "Figura 2.6 — Vista detalle de un DPR con previsualización del formato oficial SGC-FOR-017 en PDF.",
    )


def _capitulo_3_indicadores(doc: Document) -> None:
    _add_h1(doc, "3. Módulo de Indicadores de Gestión (Orden de Uso en Etapa Piloto)", page_break=True)

    _add_callout(
        doc,
        "Regla metodológica obligatoria — Primero cargar TODOS los DPRs, luego medir",
        [
            "En el Sistema de Gestión de la Calidad (ISO 9001:2015 §4.4 y §9.1), todo indicador nace del proceso que mide. Por esta razón, la puesta en marcha de Indicadores se ejecuta en DOS etapas ordenadas:",
            "• Etapa 1 (Actual): cada Jefatura debe cargar, revisar y completar primero TODOS los DPR (SGC-FOR-017) de su departamento, registrando los indicadores dentro de la Sección 4 de cada DPR.",
            "• Etapa 2 (Siguiente habilitación): una vez que los departamentos cierren la carga de sus DPRs, se activará el registro periódico de mediciones reales, el cálculo automático de cumplimiento y los tableros de seguimiento.",
        ],
        kind="warn",
    )

    doc.add_heading("3.1 Qué se realiza hoy en el módulo de Indicadores (Etapa 1)", level=2)
    _add_p(
        doc,
        "Actualmente el apartado «Indicadores» funciona como catálogo técnico de verificación. Cada vez que "
        "creas o actualizas un indicador dentro de un DPR, aparece automáticamente organizado por Empresa y "
        "Departamento:",
    )
    _add_bullet(doc, "Consultar tu departamento: ", "entra a «Indicadores» en el menú lateral y despliega tu Empresa y Departamento (o filtra por nombre, frecuencia o estado).")
    _add_bullet(doc, "Validar fórmulas y metas: ", "revisa que la redacción del objetivo, la fórmula (numerador y denominador), la meta (ej. >= 95 %) y el responsable coincidan exactamente con lo aprobado en el DPR.")
    _add_bullet(doc, "Completar brechas antes de Etapa 2: ", "si detectas un proceso sin indicador o un indicador faltante, edita el DPR correspondiente (o el indicador desde su ficha) hasta dejar completo el mapa de indicadores de tu área.")
    _add_figure(
        doc,
        "11_indicadores_catalogo.png",
        "Figura 3.1 — Catálogo de Indicadores de Gestión agrupado por Empresa y Departamento.",
    )

    doc.add_heading("3.2 Ficha técnica del indicador y enlace al DPR", level=2)
    _add_p(
        doc,
        "Al hacer clic sobre el nombre de cualquier indicador se abre su ficha técnica. Allí puedes inspeccionar "
        "la fórmula matemática renderizada y confirmar exactamente qué DPRs lo utilizan:",
    )
    _add_figure(
        doc,
        "12_indicador_ficha.png",
        "Figura 3.2 — Ficha de un indicador mostrando su fórmula, meta, frecuencia y DPR vinculado.",
    )

    _add_callout(
        doc,
        "Qué se habilitará al pasar a la Etapa 2 de Indicadores",
        [
            "Cuando todas las jefaturas concluyan la carga de sus DPRs base, este mismo módulo habilitará el formulario de carga de mediciones (numerador/denominador o valor directo por período), el semáforo automático frente a la meta («En meta» vs. «En alerta») y los resúmenes consolidados para la Revisión por la Dirección.",
        ],
        kind="success",
    )


def _capitulo_4_proximamente(doc: Document) -> None:
    _add_h1(doc, "4. Próximamente en POLIDOC: Contexto Anual y Asesor IA ISO", page_break=True)
    _add_p(
        doc,
        "Una vez consolidada la base de Descripciones de Procesos (DPR) e Indicadores de cada departamento, "
        "se activarán progresivamente dos módulos de alto valor diseñados para elevar la calidad técnica y "
        "estratégica del Sistema de Gestión de la Calidad:",
    )

    doc.add_heading("4.1 Contexto Estratégico Anual (FODA, Riesgos y Planes PTR / PAO)", level=2)
    _add_bullet(doc, "Integración automática desde tus DPRs: ", "los riesgos y oportunidades que registraste en la Sección 3 de tus DPRs se sincronizarán directamente hacia la Matriz FODA anual de tu departamento, evitando doble transcripción.")
    _add_bullet(doc, "Trazabilidad y consolidado directivo: ", "permitirá gestionar planes de tratamiento de riesgos (PTR) y planes de acción (PAO) con autoría verificable y consolidación directa por Gerencia General.")

    doc.add_heading("4.2 Asesor IA ISO 9001", level=2)
    _add_bullet(doc, "Recomendaciones para una documentación SGC impecable: ", "asistente inteligente contextual entrenado bajo ISO 9001:2015 que analizará tus DPRs e indicadores para sugerir mejoras de redacción, coherencia entre objetivos/indicadores/riesgos y detección temprana de brechas antes de auditorías.")
    _add_bullet(doc, "Apoyo en Revisión por la Dirección (§9.3): ", "generará resúmenes ejecutivos estructurados a partir del estado real de procesos, riesgos e indicadores del período.")

    _add_callout(
        doc,
        "Por qué importa cargar bien tus DPRs desde hoy",
        [
            "Tanto el módulo de Contexto Anual como las recomendaciones del Asesor IA ISO se alimentan directamente de la calidad y completitud de los DPRs que cargues en esta etapa piloto. Un DPR claro, con riesgos bien clasificados e indicadores precisos garantiza resultados impecables en las siguientes fases.",
        ],
        kind="info",
    )


def _capitulo_5_faq_soporte(doc: Document) -> None:
    _add_h1(doc, "5. Preguntas Frecuentes y Soporte", page_break=False)
    _add_table(
        doc,
        ["Situación o duda frecuente", "Qué debes hacer"],
        [
            [
                "No puedo entrar y me dice «PoliDoc está en etapa de lanzamiento controlada»",
                "En esta etapa piloto solo ingresan Jefaturas, Gerencia General, SGC, Auditoría Interna y Delegados vigentes. Si ejerces jefatura y ves este mensaje, solicita verificación de rol a Soporte TI / SGC.",
            ],
            [
                "Fallé 3 veces mi clave de red",
                "Espera 5 minutos para el desbloqueo temporal en POLIDOC. Si no recuerdas tu contraseña de Windows, NO sigas intentando para evitar bloquear tu cuenta en Active Directory; escribe a Soporte TI.",
            ],
            [
                "No terminé de redactar un DPR completo",
                "Usa el botón «Guardar borrador». Podrás retomarlo cuando quieras desde «Mis Documentos» → «Editar borrador» antes de enviarlo a aprobación.",
            ],
            [
                "No puedo registrar mediciones numéricas en Indicadores todavía",
                "Es el comportamiento esperado de la Etapa 1. Primero deben cargarse y validarse todos los DPR del departamento con sus indicadores definidos; luego se habilitará la carga periódica de mediciones.",
            ],
            [
                "¿A quién acudo si tengo dudas de redacción o contenido ISO vs. un error del sistema?",
                "• Contenido SGC, codificación, alcance o indicadores: Sistema de Gestión de la Calidad (SGC).\n• Usuario de red, accesos, perfil o incidencias técnicas: Departamento de Tecnología de la Información (TI).",
            ],
        ],
        [6.4, 10.2],
        add_spacer=False,
        cell_pad_v=65,
    )


def generar_manual() -> Path:
    doc = Document()
    _configurar_documento(doc)
    _construir_portada(doc)
    _capitulo_1_acceso(doc)
    _capitulo_2_dpr(doc)
    _capitulo_3_indicadores(doc)
    _capitulo_4_proximamente(doc)
    _capitulo_5_faq_soporte(doc)
    doc.save(str(SALIDA_DOCX))
    return SALIDA_DOCX


if __name__ == "__main__":
    salida = generar_manual()
    print(f"Manual generado correctamente: {salida}")
