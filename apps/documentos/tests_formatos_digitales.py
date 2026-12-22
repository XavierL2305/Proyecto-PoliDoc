"""Tests de Fase 4: Digitalización web interactiva (Lote 1, Lote 2 y Lote 3)."""
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.http import QueryDict
from django.test import Client, override_settings
from django.urls import reverse
from lxml import etree
import openpyxl

from autenticacion.models import PerfilUsuario
from documentos.forms import validar_respuestas, validar_respuestas_guardadas
from documentos.models import (
    CampoFormato, Departamento, Documento, Formato, RegistroFormato,
    SeccionFormato, TipoDocumento,
)
from documentos.services import registros as svc_reg
from documentos.services.exportacion import (
    _ancho_columna_span,
    _anchos_columnas,
    exportar_xlsx_formato,
)
from documentos.services.formatos_digitales import (
    DEFINICIONES_DIGITALES,
    aplicar_estructura_digital,
)
from documentos.services.validadores_campos import (
    ContextoValidacion,
    REGISTRO_VALIDADORES,
    ValidadorNumerico,
    extraer_numero_banda,
    sugerencias_recientes_formato,
)
from documentos.services.formatos_oficiales import (
    FORMATOS_OFICIALES,
    resolver_ruta_xlsx,
)
from documentos.templatetags.formato_extras import (
    etiqueta_celda_tabla,
    etiqueta_opcion,
    to_json,
)
from tests_base import BaseDocumentosTest, MONGO_PATCH_TARGET

TEST_MEDIA = tempfile.mkdtemp(prefix='polidoc_media_fmt_fase4_')


def _dir_documentacion_real():
    base = Path(settings.BASE_DIR)
    for cand in (base / 'documentacion', base.parent / 'documentacion'):
        if cand.is_dir():
            return str(cand)
    return ''


_REAL_DOC_DIR = _dir_documentacion_real()


def _xlsx_bytes_custom(builder_fn):
    wb = openpyxl.Workbook()
    ws = wb.active
    builder_fn(ws)
    buf = BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def _pdf_bytes():
    return b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n'


class _BaseFase4Test(BaseDocumentosTest):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(TEST_MEDIA, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self._mongo = patch(MONGO_PATCH_TARGET, return_value=MagicMock())
        self._mongo.start()
        self.addCleanup(self._mongo.stop)

        self.depto_sgc = Departamento.objects.create(
            nombre='SGC', codigo='SGC', activo=True,
        )
        self.depto_fs = Departamento.objects.create(
            nombre='Fuente de Soda', codigo='FS', activo=True,
        )
        self.depto_snd = Departamento.objects.create(
            nombre='Nutrición y Dietética', codigo='SNd', activo=True,
        )
        self.user_fs = User.objects.create(
            username='fs_oper', password=make_password('testpass123'),
            first_name='Operador', last_name='FS',
        )
        PerfilUsuario.objects.create(
            usuario=self.user_fs, rol='trabajador',
            grupo_ldap='doc_trabajadores', departamento=self.depto_fs,
        )
        self.user_admin = User.objects.create(
            username='admin_f4', password=make_password('testpass123'),
            first_name='Admin', last_name='F4',
        )
        PerfilUsuario.objects.create(
            usuario=self.user_admin, rol='administrador',
            grupo_ldap='doc_admins', departamento=self.depto_sgc,
        )

    def _crear_formato_con_xlsx(self, codigo, builder_fn, *, modo='hibrido',
                                departamento=None, requiere_aprobacion=False,
                                permite_registros=True):
        fmt = Formato(
            codigo=codigo,
            nombre=f'Formato {codigo}',
            departamento=departamento or self.depto_fs,
            visibilidad='departamento',
            modo_registro=modo,
            permite_registros=permite_registros,
            requiere_contexto_documento=False,
            requiere_aprobacion=requiere_aprobacion,
            frecuencia='evento',
            activo=True,
        )
        fmt._omitir_preview_pdf = True
        fmt._omitir_lista_maestra = True
        fmt.plantilla_xlsx.save(
            f'{codigo}.xlsx',
            SimpleUploadedFile(f'{codigo}.xlsx', _xlsx_bytes_custom(builder_fn)),
            save=False,
        )
        fmt.save()
        return fmt


@override_settings(MEDIA_ROOT=TEST_MEDIA)
class ValidacionTablaTiposTest(_BaseFase4Test):
    def setUp(self):
        super().setUp()
        self.formato = Formato.objects.create(
            codigo='FS-FOR-990', nombre='Test Tipos',
            departamento=self.depto_fs, modo_registro='hibrido',
            requiere_contexto_documento=False, activo=True,
        )
        sec = SeccionFormato.objects.create(formato=self.formato, titulo='General', orden=1)
        CampoFormato.objects.create(
            seccion=sec, clave='fecha_doc', etiqueta='Fecha del evento',
            tipo='fecha', requerido=True, orden=1,
        )
        CampoFormato.objects.create(
            seccion=sec, clave='filas', etiqueta='Detalle',
            tipo='tabla', requerido=True, orden=2,
            config_tabla={
                'fila_inicio': 9, 'fila_fin': 15, 'max_filas': 7,
                'columnas': [
                    {'clave': 'tipo', 'etiqueta': 'Tipo', 'tipo': 'select',
                     'opciones': ['CRITICO', 'NO CRITICO']},
                    {'clave': 'ok', 'etiqueta': 'Conforme', 'tipo': 'si_no'},
                    {'clave': 'nota', 'etiqueta': 'Nota', 'tipo': 'marca_opciones',
                     'opciones': [{'valor': '5', 'etiqueta': 'Máximo (5)'},
                                  {'valor': '1', 'etiqueta': 'Mínimo (1)'}],
                     'celdas_marca': {'5': 'E', '1': 'F'}},
                    {'clave': 'fecha', 'etiqueta': 'Vence', 'tipo': 'fecha'},
                    {'clave': 'hora', 'etiqueta': 'Hora', 'tipo': 'hora'},
                    {'clave': 'cantidad', 'etiqueta': 'Cantidad', 'tipo': 'entero'},
                    {'clave': 'peso', 'etiqueta': 'Peso', 'tipo': 'numero'},
                    {'clave': 'obs', 'etiqueta': 'Obs', 'tipo': 'combo',
                     'opciones': ['CONFORME', 'PENDIENTE']},
                ],
            },
        )

    def test_validacion_y_normalizacion_de_todos_los_tipos(self):
        filas = [{
            'tipo': 'critico',
            'ok': 'Sí',
            'nota': '5',
            'fecha': '27/11/2026',
            'hora': '08:30:00',
            'cantidad': '0',
            'peso': '12,5',
            'obs': 'Texto libre fuera de opciones',
        }]
        qd = QueryDict('', mutable=True)
        qd.update({
            'campo_fecha_doc': '27/11/2026',
            'campo_filas': json.dumps(filas),
        })
        resp, errores = validar_respuestas(self.formato, qd)
        self.assertEqual(errores, [])
        self.assertEqual(resp['fecha_doc'], '2026-11-27')
        fila = resp['filas'][0]
        self.assertEqual(fila['tipo'], 'CRITICO')
        self.assertEqual(fila['ok'], 'si')
        self.assertEqual(fila['nota'], '5')
        self.assertEqual(fila['fecha'], '2026-11-27')
        self.assertEqual(fila['hora'], '08:30')
        self.assertEqual(fila['cantidad'], 0)
        self.assertEqual(fila['peso'], 12.5)
        self.assertEqual(fila['obs'], 'Texto libre fuera de opciones')
        self.assertEqual(validar_respuestas_guardadas(self.formato, resp), [])

    def test_rechaza_valores_invalidos_por_tipo(self):
        filas = [{
            'tipo': 'OTRO',
            'ok': 'quizas',
            'nota': '9',
            'fecha': '2026-02-30',
            'hora': '25:99',
            'cantidad': '1.5',
            'peso': '-2',
            'obs': 'Libre sigue valido',
        }]
        qd = QueryDict('', mutable=True)
        qd.update({
            'campo_fecha_doc': 'fecha-mala',
            'campo_filas': json.dumps(filas),
        })
        _, errores = validar_respuestas(self.formato, qd)
        self.assertEqual(len(errores), 8, errores)

    def test_rechaza_nan_e_inf_en_entero_y_numero(self):
        for val_bad in ('nan', 'NaN', 'inf', '-inf', 'Infinity'):
            filas = [{'cantidad': val_bad, 'peso': val_bad}]
            qd = QueryDict('', mutable=True)
            qd.update({
                'campo_fecha_doc': '2026-11-27',
                'campo_filas': json.dumps(filas),
            })
            _, errores = validar_respuestas(self.formato, qd)
            self.assertEqual(len(errores), 2, (val_bad, errores))


@override_settings(MEDIA_ROOT=TEST_MEDIA)
class ExportacionMotorLote1Test(_BaseFase4Test):
    def test_ancho_columna_span_usa_indice_1_based(self):
        xml = (
            b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            b'<cols>'
            b'<col min="1" max="1" width="15" customWidth="1"/>'
            b'<col min="2" max="2" width="30" customWidth="1"/>'
            b'<col min="3" max="4" width="20" customWidth="1"/>'
            b'</cols><sheetData/></worksheet>'
        )
        anchos = _anchos_columnas(etree.fromstring(xml))
        self.assertEqual(_ancho_columna_span(anchos, {'celda': 'A'}), 15.0)
        self.assertEqual(_ancho_columna_span(anchos, {'celda': 'B'}), 30.0)
        self.assertEqual(_ancho_columna_span(anchos, {'merge': 'B:D'}), 70.0)

    def test_estilo_fila_forzar_cubre_hasta_col_M_y_marca_opciones(self):
        def build(ws):
            ws.title = 'FS-FOR-005'
            from openpyxl.styles import Border, Side
            borde = Border(
                left=Side(style='thin'), right=Side(style='thin'),
                top=Side(style='thin'), bottom=Side(style='thin'),
            )
            for col in range(1, 14):  # A..M en fila 9 con borde
                c = ws.cell(9, col)
                c.border = borde
            ws['F9'] = '25/11/205'
            ws['G9'] = '=IF(TODAY()<F9,"NO","SI")'
            # Fila 10..11 con celda existente sin bordes
            ws['A10'] = 'viejo'
            ws['J11'] = 'basura'

        # Usar código FS-FOR-005 registrado en AJUSTES_FORMATO (fecha_dma=True)
        fmt = self._crear_formato_con_xlsx('FS-FOR-005', build)
        sec = SeccionFormato.objects.create(formato=fmt, titulo='Tabla', orden=1)
        CampoFormato.objects.create(
            seccion=sec, clave='proveedores', etiqueta='Proveedores',
            tipo='tabla', requerido=True, orden=1,
            config_tabla={
                'fila_inicio': 9, 'fila_fin': 12, 'max_filas': 4,
                'limpiar_filas': True, 'estilo_fila': 9, 'estilo_fila_forzar': True,
                'columnas': [
                    {'clave': 'razon', 'etiqueta': 'Razón', 'celda': 'A'},
                    {'clave': 'vence', 'etiqueta': 'Vence', 'celda': 'F', 'tipo': 'fecha'},
                    {'clave': 'act_g', 'etiqueta': 'Actualizar G', 'celda': 'G',
                     'tipo': 'select', 'opciones': ['SI', 'NO']},
                    {'clave': 'vence_j', 'etiqueta': 'Vence J', 'celda': 'J', 'tipo': 'fecha'},
                    {'clave': 'act', 'etiqueta': 'Act', 'tipo': 'marca_opciones',
                     'celdas_marca': {'SI': 'I', 'NO': 'M'}},
                ],
            },
        )
        xlsx = exportar_xlsx_formato(fmt, {
            'proveedores': [
                {'razon': 'Prov Uno', 'vence': '2026-12-31', 'act': 'SI'},
                {'razon': 'Prov Dos', 'vence': '2027-01-15', 'act': 'NO'},
            ],
        })
        wb = openpyxl.load_workbook(BytesIO(xlsx), data_only=False)
        ws = wb.active
        self.assertEqual(ws['A9'].value, 'Prov Uno')
        self.assertEqual(ws['F9'].value, '31/12/2026')
        self.assertEqual(ws['I9'].value, 'X')
        self.assertIsNone(ws['G9'].value)
        self.assertEqual(ws['A10'].value, 'Prov Dos')
        self.assertEqual(ws['M10'].value, 'X')
        self.assertIsNone(ws['J11'].value)
        # Bordes copiados y forzados incluso en filas existentes e I..M
        self.assertEqual(ws['M10'].border.left.style, 'thin')
        self.assertEqual(ws['A10'].border.left.style, 'thin')
        self.assertEqual(ws['M12'].border.bottom.style, 'thin')
        wb.close()

    def test_select_celda_marca_limpia_residual_y_bloque_conserva_rotulo(self):
        def build(ws):
            ws.title = 'FS-FOR-004'
            ws['H11'] = '                 '
            ws['A31'] = 'Relacione:'
            ws.merge_cells('A33:H33')
            ws.row_dimensions[33].height = 30.0

        fmt = self._crear_formato_con_xlsx('FS-FOR-004', build)
        sec = SeccionFormato.objects.create(formato=fmt, titulo='Sec', orden=1)
        CampoFormato.objects.create(
            seccion=sec, clave='resp', etiqueta='Resp', tipo='select',
            celda_excel='', orden=1,
            opciones=[
                {'valor': 'si', 'etiqueta': 'Sí', 'celda_marca': 'G11'},
                {'valor': 'no', 'etiqueta': 'No', 'celda_marca': 'H11'},
            ],
        )
        CampoFormato.objects.create(
            seccion=sec, clave='prod', etiqueta='Productos', tipo='textarea',
            celda_excel='A31:H31', orden=2,
        )
        CampoFormato.objects.create(
            seccion=sec, clave='ctrl', etiqueta='Control', tipo='textarea',
            celda_excel='A33:H33', orden=3,
        )
        xlsx = exportar_xlsx_formato(fmt, {
            'resp': 'si',
            'prod': 'Harina de trigo, azúcar refinada.',
            'ctrl': 'Línea 1\nLínea 2',
        })
        wb = openpyxl.load_workbook(BytesIO(xlsx), data_only=False)
        ws = wb.active
        self.assertEqual(ws['G11'].value, 'X')
        self.assertIsNone(ws['H11'].value)
        self.assertEqual(ws['A31'].value, 'Relacione: Harina de trigo, azúcar refinada.')
        self.assertGreaterEqual(ws.row_dimensions[33].height, 30.0)
        wb.close()

    def test_pdf_rango_dinamico_poda_filas_y_quita_scale(self):
        def build(ws):
            ws.title = 'FS-FOR-028'
            ws['A1'] = 'REGISTRO DE LLAMADAS'
            ws['A8'] = 'FECHA'
            ws.page_setup.scale = 75
            for r in range(9, 120):
                ws.cell(r, 1).value = None
                ws.cell(r, 6).number_format = '@'

        fmt = self._crear_formato_con_xlsx('FS-FOR-028', build)
        sec = SeccionFormato.objects.create(formato=fmt, titulo='Llamadas', orden=1)
        CampoFormato.objects.create(
            seccion=sec, clave='llamadas', etiqueta='Llamadas',
            tipo='tabla', orden=1,
            config_tabla={
                'fila_inicio': 9, 'fila_fin': 58, 'max_filas': 50,
                'columnas': [{'clave': 'fecha', 'etiqueta': 'Fecha', 'celda': 'A', 'tipo': 'fecha'}],
            },
        )
        respuestas = {'llamadas': [{'fecha': '2026-11-27'}]}
        xlsx_normal = exportar_xlsx_formato(fmt, respuestas, para_pdf=False)
        wb_norm = openpyxl.load_workbook(BytesIO(xlsx_normal), data_only=False)
        self.assertGreater(wb_norm.active.max_row, 50)
        wb_norm.close()

        xlsx_pdf = exportar_xlsx_formato(fmt, respuestas, para_pdf=True)
        wb_pdf = openpyxl.load_workbook(BytesIO(xlsx_pdf), data_only=False)
        ws_pdf = wb_pdf.active
        self.assertEqual(ws_pdf.dimensions, 'A1:F20')
        self.assertEqual(ws_pdf.max_row, 20)
        self.assertIsNone(ws_pdf.page_setup.scale)
        self.assertEqual(ws_pdf.print_area, "'FS-FOR-028'!$A$1:$F$20")
        wb_pdf.close()

    def test_pdf_rango_dinamico_no_recorta_dimension_compacta(self):
        fmt_comp = self._crear_formato_con_xlsx('FS-FOR-028', lambda ws: ws.__setitem__('A1', 'H'))
        sec2 = SeccionFormato.objects.create(formato=fmt_comp, titulo='L', orden=1)
        CampoFormato.objects.create(
            seccion=sec2, clave='llamadas', etiqueta='Llamadas', tipo='tabla', orden=1,
            config_tabla={
                'fila_inicio': 9, 'fila_fin': 35, 'max_filas': 30,
                'columnas': [{'clave': 'fecha', 'etiqueta': 'Fecha', 'celda': 'A', 'tipo': 'fecha'}],
            },
        )
        filas_25 = [{'fecha': '2026-11-27'} for _ in range(25)]  # llega a fila 33
        wb_c = openpyxl.load_workbook(
            BytesIO(exportar_xlsx_formato(fmt_comp, {'llamadas': filas_25}, para_pdf=True)),
        )
        self.assertGreaterEqual(wb_c.active.max_row, 33)
        self.assertEqual(wb_c.active['A33'].value, '27/11/2026')
        wb_c.close()


@override_settings(MEDIA_ROOT=TEST_MEDIA)
class HibridoFlujoYCompatibilidadTest(_BaseFase4Test):
    def test_formato_extras_y_render_cero(self):
        opciones = [{'valor': '5', 'etiqueta': 'Totalmente Satisfecho (5)'}]
        self.assertEqual(etiqueta_opcion('5', opciones), 'Totalmente Satisfecho (5)')
        self.assertEqual(etiqueta_opcion(0, []), '0')
        self.assertEqual(etiqueta_opcion('', []), '—')
        self.assertEqual(
            etiqueta_celda_tabla({'sobrante': 0}, {'clave': 'sobrante', 'tipo': 'numero'}),
            '0',
        )
        self.assertEqual(
            etiqueta_celda_tabla({'ok': 'si'}, {'clave': 'ok', 'tipo': 'si_no'}),
            'Sí',
        )
        self.assertEqual(
            etiqueta_celda_tabla({'cal': '5'}, {
                'clave': 'cal', 'tipo': 'marca_opciones', 'opciones': opciones,
            }),
            'Totalmente Satisfecho (5)',
        )
        serial = to_json({'txt': '</script><!-- & >'})
        self.assertNotIn('<', serial)
        self.assertNotIn('>', serial)
        self.assertNotIn('&', serial)

    def test_via_archivo_rechaza_docx_y_hibrido_vacio_no_muestra_archivo(self):
        fmt = self._crear_formato_con_xlsx(
            'FS-FOR-993', lambda ws: ws.__setitem__('A8', 'Opt'), modo='hibrido',
        )
        sec = SeccionFormato.objects.create(formato=fmt, titulo='S', orden=1)
        CampoFormato.objects.create(
            seccion=sec, clave='opt', etiqueta='Opcional', tipo='texto',
            celda_excel='A8', requerido=False, orden=1,
        )
        client = Client()
        client.force_login(self.user_fs)

        resp_docx = client.post(reverse('documentos:registro_crear'), {
            'formato': fmt.id,
            'via_registro': 'archivo',
            'titulo': 'Docx no admitido',
            'fecha': '2026-11-27',
            'archivo': SimpleUploadedFile('doc.docx', b'PK\x03\x04docx'),
        })
        self.assertEqual(resp_docx.status_code, 200)
        self.assertFalse(RegistroFormato.objects.filter(formato=fmt).exists())

        resp_vacio = client.post(reverse('documentos:registro_crear'), {
            'formato': fmt.id,
            'via_registro': 'web',
            'titulo': 'Hibrido opcional vacio',
            'fecha': '2026-11-27',
        })
        self.assertEqual(resp_vacio.status_code, 302)
        reg = RegistroFormato.objects.get(formato=fmt)
        det = client.get(reverse('documentos:registro_detalle', args=[reg.uuid]))
        self.assertNotContains(det, 'Registro respaldado mediante archivo adjunto.')
        self.assertContains(det, f'/registros/{reg.uuid}/xlsx/')

    def test_cambio_via_archivo_a_web_y_web_a_archivo_en_registro_editar(self):
        fmt = self._crear_formato_con_xlsx(
            'FS-FOR-991', lambda ws: ws.__setitem__('A8', 'Nota'), modo='hibrido',
        )
        sec = SeccionFormato.objects.create(formato=fmt, titulo='S', orden=1)
        CampoFormato.objects.create(
            seccion=sec, clave='nota', etiqueta='Nota', tipo='texto',
            celda_excel='A8', requerido=True, orden=1,
        )
        client = Client()
        client.force_login(self.user_fs)

        # 1) Crear en vía archivo con PDF
        resp = client.post(reverse('documentos:registro_crear'), {
            'formato': fmt.id,
            'via_registro': 'archivo',
            'titulo': 'Reg Archivo PDF',
            'fecha': '2026-11-27',
            'archivo': SimpleUploadedFile('llenado.pdf', _pdf_bytes()),
        })
        self.assertEqual(resp.status_code, 302)
        reg = RegistroFormato.objects.get(formato=fmt)
        self.assertEqual(reg.respuestas, {})
        self.assertTrue(reg.archivo.name.endswith('.pdf'))
        self.assertFalse(svc_reg.puede_exportar_xlsx_registro(reg))
        with self.assertRaises(ValueError):
            svc_reg.exportar_registro_xlsx(reg)

        # Vista detalle muestra respaldo por archivo y oculta XLSX
        det_arch = client.get(
            reverse('documentos:registro_detalle', args=[reg.uuid]),
        )
        self.assertContains(det_arch, 'Registro respaldado mediante archivo adjunto.')
        self.assertNotContains(det_arch, f'/registros/{reg.uuid}/xlsx/')

        # Formulario edición envuelto en fieldset para deshabilitar controles ocultos
        edit_get = client.get(
            reverse('documentos:registro_editar', args=[reg.uuid]),
        )
        self.assertContains(edit_get, 'id="fieldset-formulario-web"')

        # 2) Error de validación en vía web conserva texto enviado
        ruta_pdf_viejo = reg.archivo.path
        self.assertTrue(os.path.exists(ruta_pdf_viejo))
        resp_err = client.post(
            reverse('documentos:registro_editar', args=[reg.uuid]),
            {
                'formato': fmt.id,
                'via_registro': 'web',
                'titulo': '',  # requerido de RegistroFormatoForm falta
                'fecha': '2026-11-27',
                'campo_nota': 'Texto preservado ante error',
            },
        )
        self.assertEqual(resp_err.status_code, 200)
        self.assertContains(resp_err, 'Texto preservado ante error')

        # 3) Editar cambiando a vía web borra el PDF previo y habilita XLSX
        resp_web = client.post(
            reverse('documentos:registro_editar', args=[reg.uuid]),
            {
                'formato': fmt.id,
                'via_registro': 'web',
                'titulo': 'Ahora Web',
                'fecha': '2026-11-27',
                'campo_nota': 'Llenado digitalmente',
            },
        )
        self.assertEqual(resp_web.status_code, 302)
        reg.refresh_from_db()
        self.assertEqual(reg.respuestas, {'nota': 'Llenado digitalmente'})
        self.assertFalse(bool(reg.archivo))
        self.assertFalse(os.path.exists(ruta_pdf_viejo))
        self.assertTrue(svc_reg.puede_exportar_xlsx_registro(reg))
        wb = openpyxl.load_workbook(BytesIO(svc_reg.exportar_registro_xlsx(reg)))
        self.assertEqual(wb.active['A8'].value, 'Llenado digitalmente')
        wb.close()

        # 4) Volver de vía web a archivo (.pdf) limpia respuestas previas
        resp_back = client.post(
            reverse('documentos:registro_editar', args=[reg.uuid]),
            {
                'formato': fmt.id,
                'via_registro': 'archivo',
                'titulo': 'Vuelve a PDF',
                'fecha': '2026-11-27',
                'archivo': SimpleUploadedFile('nuevo.pdf', _pdf_bytes()),
            },
        )
        self.assertEqual(resp_back.status_code, 302)
        reg.refresh_from_db()
        self.assertEqual(reg.respuestas, {})
        self.assertTrue(reg.archivo.name.endswith('.pdf'))
        self.assertFalse(svc_reg.puede_exportar_xlsx_registro(reg))

    def test_formato_save_on_commit_y_cargar_forzar_preserva_hibrido(self):
        # 1) Con CELERY_TASK_ALWAYS_EAGER=False y sin _omitir_preview_pdf, usa on_commit
        with override_settings(CELERY_TASK_ALWAYS_EAGER=False):
            with patch('documentos.tasks.convertir_formato_a_pdf.delay') as m_delay:
                f = Formato(
                    codigo='FS-FOR-992', nombre='Commit Test',
                    departamento=self.depto_fs, modo_registro='hibrido',
                    activo=True,
                )
                f.plantilla_xlsx.save(
                    'f992.xlsx',
                    SimpleUploadedFile('f992.xlsx', _xlsx_bytes_custom(lambda ws: None)),
                    save=False,
                )
                with patch('django.db.transaction.on_commit') as m_commit:
                    f.save()
                    self.assertTrue(m_commit.called)
                    self.assertFalse(m_delay.called)

        # 2) cargar_formatos_oficiales --forzar conserva 'hibrido' e invalida PDF si cambió XLSX
        tipo_pre, _ = TipoDocumento.objects.get_or_create(
            key='procedimientos_especificos',
            defaults={'nombre': 'Procedimientos Específicos', 'codigo': 'PRE', 'activo': True},
        )
        Documento.objects.create(
            tipo=tipo_pre, nombre='Almacenamiento', codigo='FS-PRE-008',
            estado='activo', empresa='FS', departamento=self.depto_fs,
            clasificacion='publico', version_actual='1', propietario=self.user_admin,
        )
        tmp = tempfile.mkdtemp(prefix='polidoc_f4_fuente_')
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        item = next(x for x in FORMATOS_OFICIALES if x['codigo'] == 'FS-FOR-001')
        ruta_xlsx = Path(tmp) / item['archivo_relativo']
        ruta_xlsx.parent.mkdir(parents=True, exist_ok=True)
        ruta_xlsx.write_bytes(_xlsx_bytes_custom(lambda ws: ws.__setitem__('A1', 'V1')))

        fmt_001 = self._crear_formato_con_xlsx(
            'FS-FOR-001', lambda ws: ws.__setitem__('A1', 'V0'), modo='hibrido',
        )
        fmt_001.plantilla_pdf.save(
            'prev_001.pdf', SimpleUploadedFile('prev_001.pdf', _pdf_bytes()), save=False,
        )
        fmt_001._omitir_preview_pdf = True
        fmt_001._omitir_lista_maestra = True
        fmt_001.save()
        ruta_pdf_prev = fmt_001.plantilla_pdf.path

        with self.captureOnCommitCallbacks(execute=True):
            call_command(
                'cargar_formatos_oficiales',
                solo='FS-FOR-001', fuente=tmp, forzar=True, verbosity=0,
            )
        fmt_001.refresh_from_db()
        self.assertEqual(fmt_001.modo_registro, 'hibrido')
        self.assertFalse(bool(fmt_001.plantilla_pdf))
        self.assertFalse(os.path.exists(ruta_pdf_prev))


class _BaseConRealMixin:
    def _cargar_reales(self, codigos):
        tipo_pre, _ = TipoDocumento.objects.get_or_create(
            key='procedimientos_especificos',
            defaults={'nombre': 'Procedimientos Específicos', 'codigo': 'PRE', 'activo': True},
        )
        tipo_dpr, _ = TipoDocumento.objects.get_or_create(
            key='descripcion_procesos',
            defaults={'nombre': 'Descripción de Procesos', 'codigo': 'DPR', 'activo': True},
        )
        Departamento.objects.get_or_create(
            codigo='GG', defaults={'nombre': 'Gerencia General', 'activo': True},
        )
        by_code = {x['codigo']: x for x in FORMATOS_OFICIALES}
        fuente = Path(_REAL_DOC_DIR)
        for cod in codigos:
            item = by_code[cod]
            parent_cod = item['documento_procedimiento_codigo']
            if parent_cod and not Documento.objects.filter(codigo=parent_cod).exists():
                tipo = tipo_dpr if 'DPR' in parent_cod else tipo_pre
                Documento.objects.create(
                    tipo=tipo, nombre=parent_cod, codigo=parent_cod,
                    estado='activo', empresa=item['departamento_codigo'],
                    departamento=self.depto_snd if item['departamento_codigo'] == 'SNd' else self.depto_fs,
                    clasificacion='publico', version_actual='1',
                    propietario=self.user_admin,
                )
        call_command(
            'cargar_formatos_oficiales',
            solo=','.join(codigos), fuente=_REAL_DOC_DIR, verbosity=0,
        )


@unittest.skipUnless(_REAL_DOC_DIR, 'Carpeta documentacion/ no disponible')
@override_settings(MEDIA_ROOT=TEST_MEDIA)
class Lote2DigitalizacionYRoundTripTest(_BaseConRealMixin, _BaseFase4Test):
    CODIGOS_LOTE2 = (
        'SNd-FOR-001', 'SNd-FOR-005',
        'FS-FOR-001', 'FS-FOR-002', 'FS-FOR-030', 'FS-FOR-032',
    )

    def test_comando_digitalizar_lote2_idempotente_y_respeta_constructor(self):
        # Falla rápido si no se han cargado formatos en BD
        with self.assertRaises(CommandError):
            call_command('digitalizar_formatos_oficiales', lote=2, dry_run=True, verbosity=0)

        self._cargar_reales(self.CODIGOS_LOTE2)

        out_dry = tempfile.SpooledTemporaryFile(mode='w+', encoding='utf-8')
        call_command('digitalizar_formatos_oficiales', lote=2, dry_run=True, stdout=out_dry)
        out_dry.seek(0)
        self.assertIn('[DRY-RUN] 6 formatos listos', out_dry.read())
        self.assertTrue(all(
            f.modo_registro == 'archivo'
            for f in Formato.objects.filter(codigo__in=self.CODIGOS_LOTE2)
        ))

        call_command('digitalizar_formatos_oficiales', lote=2, verbosity=0)
        self.assertEqual(
            Formato.objects.filter(codigo__in=self.CODIGOS_LOTE2, modo_registro='hibrido').count(),
            6,
        )

        # Editar un campo simulando Constructor; 2da pasada conserva edición
        fmt_30 = Formato.objects.get(codigo='FS-FOR-030')
        cmp_tbl = CampoFormato.objects.get(seccion__formato=fmt_30, clave='comunicaciones')
        cmp_tbl.ayuda = 'Editado en Constructor'
        cmp_tbl.save(update_fields=['ayuda'])

        call_command('digitalizar_formatos_oficiales', lote=2, verbosity=0)
        cmp_tbl.refresh_from_db()
        self.assertEqual(cmp_tbl.ayuda, 'Editado en Constructor')

        # Con --forzar-estructura sí recrea
        call_command(
            'digitalizar_formatos_oficiales', solo='FS-FOR-030',
            forzar_estructura=True, verbosity=0,
        )
        cmp_tbl_new = CampoFormato.objects.get(seccion__formato=fmt_30, clave='comunicaciones')
        self.assertNotEqual(cmp_tbl_new.ayuda, 'Editado en Constructor')

        # Validaciones CLI: case-insensitive, transición hibrido->digital conservando
        # estructura y rechazo ante códigos/lotes inválidos
        call_command(
            'digitalizar_formatos_oficiales', solo='snd-for-001',
            modo='digital', verbosity=0,
        )
        self.assertEqual(
            Formato.objects.get(codigo='SNd-FOR-001').modo_registro, 'digital',
        )
        with self.assertRaises(CommandError):
            call_command('digitalizar_formatos_oficiales', solo='NO-EXISTE', verbosity=0)
        with self.assertRaises(CommandError):
            call_command('digitalizar_formatos_oficiales', lote=99, verbosity=0)

    def _crear_y_exportar_via_post(self, codigo, post_campos, via='web', archivo=None):
        client = Client()
        client.force_login(self.user_admin)
        fmt = Formato.objects.get(codigo=codigo)
        payload = {
            'formato': fmt.id,
            'via_registro': via,
            'titulo': f'Prueba {codigo}',
            'fecha': '2026-11-27',
        }
        payload.update(post_campos)
        if archivo is not None:
            payload['archivo'] = archivo
        resp = client.post(reverse('documentos:registro_crear'), payload)
        self.assertEqual(resp.status_code, 302, f'{codigo} no redirigió: {resp.status_code}')
        reg = RegistroFormato.objects.filter(formato=fmt).order_by('-creado').first()
        return reg, svc_reg.exportar_registro_xlsx(reg)

    def test_roundtrip_xlsx_reales_lote2(self):
        self._cargar_reales(self.CODIGOS_LOTE2)
        call_command('digitalizar_formatos_oficiales', lote=2, verbosity=0)

        # 1) SNd-FOR-001
        _, xlsx_snd1 = self._crear_y_exportar_via_post('SNd-FOR-001', {
            'campo_mes': 'Noviembre',
            'campo_semana': 'IV',
            'campo_fecha': '2026-11-27',
            'campo_desayuno': json.dumps([{
                'completa': 'Avena con fruta',
                'hiposodica': 'Arepa sin sal',
                'liq_licuada': 'Crema licuada',
            }]),
            'campo_almuerzo': json.dumps([{'completa': 'Pollo horneado'}]),
            'campo_merienda': json.dumps([]),
            'campo_cena': json.dumps([{'blanda': 'Sopa de vegetales'}]),
            'campo_elaborado_por': 'Lic. María Pérez',
            'campo_aprobado_por': 'Admin SNd',
        })
        wb1 = openpyxl.load_workbook(BytesIO(xlsx_snd1))
        ws1 = wb1.worksheets[0]
        self.assertEqual(ws1['B8'].value, 'Noviembre')
        self.assertEqual(ws1['D8'].value, 'IV')
        self.assertEqual(ws1['F8'].value, '27/11/2026')
        self.assertEqual(ws1['B12'].value, 'Avena con fruta')
        self.assertEqual(ws1['N12'].value, 'Crema licuada')
        self.assertEqual(ws1['B21'].value, 'Pollo horneado')
        self.assertEqual(ws1['E33'].value, 'Sopa de vegetales')
        self.assertEqual(ws1['C40'].value, 'Lic. María Pérez')
        self.assertEqual(ws1['I40'].value, 'Admin SNd')
        wb1.close()

        # 2) SNd-FOR-005
        _, xlsx_snd5 = self._crear_y_exportar_via_post('SNd-FOR-005', {
            'campo_fecha': '2026-11-27',
            'campo_desayuno_almuerzo': json.dumps([{
                'habitacion': '415',
                'paciente': 'Carlos Gómez',
                'hora_1': '07:30',
                'firma_1': 'Familiar',
                'obs_1': 'Dieta completa entregada a tiempo',
                'hora_2': '12:15',
                'firma_2': 'Paciente',
                'obs_2': 'Sin novedad',
            }]),
            'campo_merienda_cena': json.dumps([{
                'habitacion': 'UCI 1',
                'paciente': 'Ana Ruiz',
                'hora_1': '15:30',
                'hora_2': '18:45',
            }]),
        })
        wb5 = openpyxl.load_workbook(BytesIO(xlsx_snd5))
        ws5 = wb5.worksheets[0]
        self.assertEqual(ws5['L9'].value, '27/11/2026')
        self.assertEqual(ws5['A13'].value, '415')
        self.assertEqual(ws5['C13'].value, 'Carlos Gómez')
        self.assertEqual(ws5['E13'].value, '07:30')
        self.assertEqual(ws5['R13'].value, 'Sin novedad')
        self.assertEqual(ws5['A37'].value, 'UCI 1')
        self.assertEqual(ws5['E37'].value, '15:30')
        self.assertEqual(ws5['M37'].value, '18:45')
        wb5.close()

        # 3) FS-FOR-001 (salto de fila 16 + limpieza espacios H11 + rotulo Fecha)
        _, xlsx_fs1 = self._crear_y_exportar_via_post('FS-FOR-001', {
            'campo_fecha': '2026-11-27',
            'campo_nc_01': 'si',
            'campo_nc_02': 'no',
            'campo_nc_03': 'no',
            'campo_nc_04': 'no',
            'campo_nc_05': 'no',
            'campo_nc_06': 'si',
            'campo_nc_07': 'no',
            'campo_nc_08': 'no',
            'campo_nc_09': 'no',
            'campo_nc_10': 'no',
            'campo_cargo_inventario': 'Asistente',
            'campo_firma_inventario': 'J. Méndez',
            'campo_cargo_verificacion': 'Coordinador',
            'campo_firma_verificacion': 'L. Díaz',
        })
        wb_fs1 = openpyxl.load_workbook(BytesIO(xlsx_fs1))
        ws_fs1 = wb_fs1.worksheets[0]
        self.assertTrue(str(ws_fs1['A8'].value).startswith('Fecha:'))
        self.assertIn('27/11/2026', str(ws_fs1['A8'].value))
        self.assertEqual(ws_fs1['G11'].value, 'X')
        self.assertIsNone(ws_fs1['H11'].value)
        self.assertEqual(ws_fs1['H15'].value, 'X')
        self.assertEqual(ws_fs1['G17'].value, 'X')
        self.assertEqual(ws_fs1['B24'].value, 'Asistente')
        self.assertEqual(ws_fs1['F25'].value, 'L. Díaz')
        wb_fs1.close()

        # 4) FS-FOR-002 (preserva 0 en peso/sobrante)
        _, xlsx_fs2 = self._crear_y_exportar_via_post('FS-FOR-002', {
            'campo_fecha': '2026-11-27',
            'campo_almuerzos': json.dumps([{
                'menu': 'Arroz con pollo',
                'peso_total': '15.5',
                'menos_molde': '1.5',
                'peso_neto': '14',
                'sobrante': '0',
                'observaciones': 'Sin sobrante en turno mediodía',
            }]),
            'campo_total_comida_pesada': '14 kg',
            'campo_coordinador': 'Coord. FS',
            'campo_asistente': 'Asist. FS',
        })
        wb_fs2 = openpyxl.load_workbook(BytesIO(xlsx_fs2))
        ws_fs2 = wb_fs2.worksheets[0]
        self.assertEqual(ws_fs2['D8'].value, '27/11/2026')
        self.assertEqual(ws_fs2['A11'].value, 'Arroz con pollo')
        self.assertEqual(ws_fs2['B11'].value, 15.5)
        self.assertEqual(ws_fs2['E11'].value, 0)
        self.assertEqual(ws_fs2['F11'].value, 'Sin sobrante en turno mediodía')
        self.assertEqual(ws_fs2['D23'].value, '14 kg')
        self.assertEqual(ws_fs2['B26'].value, 'Coord. FS')
        self.assertEqual(ws_fs2['F26'].value, 'Asist. FS')
        wb_fs2.close()

        # 5) FS-FOR-030 (wrap + estilos)
        _, xlsx_fs30 = self._crear_y_exportar_via_post('FS-FOR-030', {
            'campo_comunicaciones': json.dumps([{
                'parte_interesada': 'Clientes internos',
                'necesidad_expectativa': 'Menú diario publicado',
                'requisito_especifico': 'Actualización matutina',
                'responsable': 'Coordinador FS',
                'que_comunicar': 'Menú del día y horarios de atención en piso',
                'canal_medio': 'Cartelera y PoliDoc',
                'frecuencia': 'Diaria',
            }]),
        })
        wb_fs30 = openpyxl.load_workbook(BytesIO(xlsx_fs30))
        ws_fs30 = wb_fs30.worksheets[0]
        self.assertEqual(ws_fs30['A9'].value, 'Clientes internos')
        self.assertTrue(ws_fs30['E9'].alignment.wrapText)
        wb_fs30.close()

        # 6) FS-FOR-032 (rotulo en A16/D16/G16/A30 + marca_opciones + select F20)
        _, xlsx_fs32 = self._crear_y_exportar_via_post('FS-FOR-032', {
            'campo_nombre': 'Pedro Salas',
            'campo_telefono': '0414-5550101',
            'campo_email': 'pedro@ejemplo.com',
            'campo_motivo_seleccion': 'Por Referencia',
            'campo_evaluacion': json.dumps([
                {'item': 'Calidad de los alimentos', 'calificacion': '5'},
                {'item': 'Rapidez en atención', 'calificacion': '1'},
            ]),
            'campo_observaciones': 'Excelente temperatura y trato.',
        })
        wb_fs32 = openpyxl.load_workbook(BytesIO(xlsx_fs32))
        ws_fs32 = wb_fs32.worksheets[0]
        self.assertTrue(str(ws_fs32['A16'].value).startswith('Nombre:'))
        self.assertIn('Pedro Salas', str(ws_fs32['A16'].value))
        self.assertIn('0414-5550101', str(ws_fs32['D16'].value))
        self.assertIn('pedro@ejemplo.com', str(ws_fs32['G16'].value))
        self.assertTrue(ws_fs32['A16'].alignment.wrapText)
        self.assertTrue(ws_fs32['G16'].alignment.wrapText)
        self.assertEqual(ws_fs32['F20'].value, 'Por Referencia')
        self.assertEqual(ws_fs32['A24'].value, 'Calidad de los alimentos')
        self.assertEqual(ws_fs32['E24'].value, 'X')
        self.assertIsNone(ws_fs32['F24'].value)
        self.assertEqual(ws_fs32['I25'].value, 'X')
        self.assertTrue(str(ws_fs32['A30'].value).startswith('Observaciones y Sugerencias'))
        self.assertIn('Excelente temperatura y trato.', str(ws_fs32['A30'].value))
        wb_fs32.close()

        # Verificar exportación para_pdf=True limpia (fitToWidth=1, sin scale, hojas válidas) en los 6 formatos
        for cod in self.CODIGOS_LOTE2:
            fmt_p = Formato.objects.get(codigo=cod)
            reg_p = RegistroFormato.objects.filter(formato=fmt_p).order_by('-creado').first()
            xlsx_pdf = svc_reg.exportar_registro_xlsx(reg_p, para_pdf=True)
            wb_p = openpyxl.load_workbook(BytesIO(xlsx_pdf))
            ws_p = wb_p.worksheets[0]
            self.assertEqual(ws_p.page_setup.fitToWidth, 1, cod)
            self.assertIsNone(ws_p.page_setup.scale, cod)
            wb_p.close()

        # Vía híbrida archivo (.xlsx) también admitida en Lote 2
        real_xlsx = resolver_ruta_xlsx(Path(_REAL_DOC_DIR), next(
            x for x in FORMATOS_OFICIALES if x['codigo'] == 'FS-FOR-001'
        )).read_bytes()
        reg_arch, xlsx_sub = self._crear_y_exportar_via_post(
            'FS-FOR-001', {}, via='archivo',
            archivo=SimpleUploadedFile('fs1_lleno.xlsx', real_xlsx),
        )
        self.assertEqual(reg_arch.respuestas, {})
        self.assertEqual(xlsx_sub[:2], b'PK')


@unittest.skipUnless(_REAL_DOC_DIR, 'Carpeta documentacion/ no disponible')
@override_settings(MEDIA_ROOT=TEST_MEDIA)
class Lote3DigitalizacionYRoundTripTest(_BaseConRealMixin, _BaseFase4Test):
    CODIGOS_LOTE3 = ('FS-FOR-004', 'FS-FOR-005', 'FS-FOR-028')
    TODOS_FASE4 = (
        'SNd-FOR-001', 'SNd-FOR-005',
        'FS-FOR-001', 'FS-FOR-002', 'FS-FOR-030', 'FS-FOR-032',
        'FS-FOR-004', 'FS-FOR-005', 'FS-FOR-028',
    )

    def _crear_y_exportar_via_post(self, codigo, post_campos):
        client = Client()
        client.force_login(self.user_admin)
        fmt = Formato.objects.get(codigo=codigo)
        payload = {
            'formato': fmt.id,
            'via_registro': 'web',
            'titulo': f'Prueba {codigo}',
            'fecha': '2026-11-27',
        }
        payload.update(post_campos)
        resp = client.post(reverse('documentos:registro_crear'), payload)
        self.assertEqual(resp.status_code, 302, f'{codigo} no redirigió: {resp.status_code}')
        reg = RegistroFormato.objects.filter(formato=fmt).order_by('-creado').first()
        return reg, svc_reg.exportar_registro_xlsx(reg), svc_reg.exportar_registro_xlsx(reg, para_pdf=True)

    def test_catalogo_completo_lotes1_a_3_y_carga_forzar_no_degrada(self):
        self.assertTrue(set(self.TODOS_FASE4).issubset(DEFINICIONES_DIGITALES))
        self._cargar_reales(self.TODOS_FASE4)
        call_command('digitalizar_formatos_oficiales', solo=','.join(self.TODOS_FASE4), verbosity=0)

        self.assertEqual(
            Formato.objects.filter(codigo__in=self.TODOS_FASE4, modo_registro='hibrido').count(),
            9,
        )
        # Re-correr cargar_formatos_oficiales --forzar conserva 'hibrido' en todos los 9
        call_command(
            'cargar_formatos_oficiales',
            solo=','.join(self.TODOS_FASE4),
            fuente=_REAL_DOC_DIR,
            forzar=True,
            verbosity=0,
        )
        self.assertEqual(
            Formato.objects.filter(codigo__in=self.TODOS_FASE4, modo_registro='hibrido').count(),
            9,
        )

    def test_roundtrip_xlsx_reales_lote3(self):
        self._cargar_reales(self.CODIGOS_LOTE3)
        call_command('digitalizar_formatos_oficiales', lote=3, verbosity=0)

        # 1) FS-FOR-004 (País G12/G16/G19 largos con wrap, merges R23, Relacione en A31, D53/D59, A62/E61)
        _, xlsx4, xlsx4_pdf = self._crear_y_exportar_via_post('FS-FOR-004', {
            'campo_razon_social': 'Distribuidora Andina C.A.',
            'campo_direccion': 'Av. Principal Las Lomas',
            'campo_rif': 'J-30123456-7',
            'campo_nit': '00998877',
            'campo_ciudad': 'San Cristóbal',
            'campo_estado': 'Táchira',
            'campo_pais': 'Republica Bolivariana de Venezuela',
            'campo_telefono': '0276-3410000',
            'campo_fax': '0276-3410001',
            'campo_email': 'administracion.compras@distribuidoraandina.com.ve',
            'campo_suc1_direccion': 'Calle 5 Centro',
            'campo_suc1_ciudad': 'Rubio',
            'campo_suc1_estado': 'Táchira',
            'campo_suc1_pais': 'Venezuela',
            'campo_suc2_pais': 'Colombia',
            'campo_representantes': json.dumps([
                {'nombre': 'Luis Mora', 'ci': 'V-12345678', 'nacionalidad': 'Venezolana', 'cargo': 'Director'},
                {'nombre': 'Ana Ríos', 'ci': 'V-87654321', 'nacionalidad': 'Venezolana', 'cargo': 'Gerente'},
            ]),
            'campo_contactos_ventas': json.dumps([
                {'nombre': 'Carlos Peña', 'telefono_ext': '0414-7001122 ext 12'},
            ]),
            'campo_productos': 'HARINAS DE TRIGO PANADERA, ACEITES VEGETALES REFINADOS, AZUCAR REFINADA BLANCA.',
            'campo_control_fabricante': 'Control microbiológico por lote.',
            'campo_control_no_fabricante': 'Verificación de cadena de frío en recepción.',
            'campo_certificacion_calidad': 'ISO 9001:2015',
            'campo_capacidad_reclamos': 'Reposición inmediata en menos de 24 horas.',
            'campo_tiempo_entrega': '8_14',
            'campo_obs_tiempo_entrega': 'ENTREGAS LUNES A VIERNES DE 8AM A 4PM MUELLE 2',
            'campo_condiciones_pago': 'contado',
            'campo_obs_condiciones_pago': 'Transferencia inmediata.',
            'campo_suministrado_nombre': 'Luis Mora',
            'campo_suministrado_firma': 'Firmado Digitalmente',
        })
        wb4 = openpyxl.load_workbook(BytesIO(xlsx4))
        ws4 = wb4.worksheets[0]
        self.assertIn('Distribuidora Andina C.A.', str(ws4['A9'].value))
        self.assertIn('Republica Bolivariana de Venezuela', str(ws4['G12'].value))
        self.assertTrue(ws4['G12'].alignment.wrapText)
        self.assertGreater(ws4.row_dimensions[12].height, 20.1)
        self.assertTrue(ws4['F13'].alignment.wrapText)
        self.assertGreater(ws4.row_dimensions[13].height, 20.1)
        self.assertIn('Venezuela', str(ws4['G16'].value))
        self.assertIn('Colombia', str(ws4['G19'].value))
        self.assertEqual(ws4['A23'].value, 'Luis Mora')
        self.assertEqual(ws4['G24'].value, 'Gerente')
        merges4 = {str(r) for r in ws4.merged_cells.ranges}
        for ref in ('A23:B23', 'C23:D23', 'E23:F23', 'G23:H23'):
            self.assertIn(ref, merges4)
        self.assertEqual(ws4['A27'].value, 'Carlos Peña')
        self.assertTrue(str(ws4['A31'].value).startswith('Relacione: HARINAS DE TRIGO'))
        self.assertTrue(ws4['A31'].alignment.wrapText)
        self.assertGreater(ws4.row_dimensions[31].height, 15.0)
        self.assertIn('ISO 9001:2015', str(ws4['A36'].value))
        self.assertEqual(ws4['D53'].value, 'X')
        self.assertIsNone(ws4['D52'].value)
        self.assertEqual(ws4['D59'].value, 'X')
        self.assertIsNone(ws4['D56'].value)
        self.assertTrue(ws4['E52'].alignment.wrapText)
        self.assertEqual(ws4['A62'].value, 'Luis Mora')
        self.assertEqual(ws4['E61'].value, 'Firmado Digitalmente')
        wb4.close()
        wb4_p = openpyxl.load_workbook(BytesIO(xlsx4_pdf))
        self.assertEqual(wb4_p.worksheets[0].page_setup.fitToWidth, 1)
        self.assertEqual(wb4_p.worksheets[0].page_setup.fitToHeight, 2)
        wb4_p.close()

        # Opcionales vacíos en FS-FOR-004 conservan rótulos intactos y celdas libres en None
        _, xlsx4_min, _ = self._crear_y_exportar_via_post('FS-FOR-004', {
            'campo_razon_social': 'Empresa Mínima S.A.',
            'campo_direccion': 'Centro',
            'campo_rif': 'J-00000000-0',
        })
        wb4_m = openpyxl.load_workbook(BytesIO(xlsx4_min))
        ws4_m = wb4_m.worksheets[0]
        self.assertIn('Posee alguna certificaciòn', str(ws4_m['A36'].value))
        self.assertEqual(str(ws4_m['A31'].value).strip(), 'Relacione:')
        for ref_vacio in ('A33', 'A35', 'A41', 'E52', 'E56', 'A62', 'E61'):
            self.assertIsNone(ws4_m[ref_vacio].value, ref_vacio)
        wb4_m.close()

        # 2) FS-FOR-005 (tope 19 filas R9..R27, bordes en A..M filas 15..27, limpieza basura/fórmulas R9)
        filas_prov = [
            {
                'razon_social': f'Proveedor {i:02d}',
                'tipo_proveedor': 'CRITICO' if i % 2 else 'NO CRITICO',
                'direccion': f'Av. {i} Industrial',
                'telefono': f'0276-0000{i:02d}',
                'persona_contacto': f'Contacto {i}',
                'venc_registro_mercantil': '2027-03-15',
                'actualizar_rm': 'NO',
                'venc_rif': '2026-12-20',
                'actualizar_rif': 'SI',
                'venc_permiso_sanitario': '2027-06-01',
                'actualizar_ps': 'NO',
                'venc_junta_directiva': '2028-01-10',
                'actualizar_jd': 'NO',
            }
            for i in range(1, 20)
        ]
        _, xlsx5, xlsx5_pdf = self._crear_y_exportar_via_post('FS-FOR-005', {
            'campo_proveedores': json.dumps(filas_prov),
        })
        wb5 = openpyxl.load_workbook(BytesIO(xlsx5), data_only=False)
        ws5 = wb5.worksheets[0]
        self.assertEqual(ws5['A9'].value, 'Proveedor 01')
        self.assertEqual(ws5['F9'].value, '15/03/2027')
        self.assertEqual(ws5['G9'].value, 'NO')
        self.assertEqual(ws5['I9'].value, 'SI')
        self.assertEqual(ws5['A27'].value, 'Proveedor 19')
        for row_idx in (15, 22, 26, 27):
            for col_idx in range(1, 14):  # A..M con borde completo
                self.assertEqual(
                    ws5.cell(row_idx, col_idx).border.top.style,
                    'thin',
                    f'R{row_idx}C{col_idx}',
                )
        wb5.close()
        wb5_p = openpyxl.load_workbook(BytesIO(xlsx5_pdf))
        self.assertEqual(wb5_p.worksheets[0].page_setup.fitToWidth, 1)
        wb5_p.close()

        # 3) FS-FOR-028 (llamadas + poda dinámica en para_pdf=True incl. dataValidations/tableParts)
        _, xlsx28, xlsx28_pdf = self._crear_y_exportar_via_post('FS-FOR-028', {
            'campo_llamadas': json.dumps([
                {
                    'fecha_llamada': '2026-11-27',
                    'hora_llamada': '09:15',
                    'correo_cliente': 'cliente@correo.test',
                    'telefono_cliente': '0414-1234567',
                    'responsable': 'ADMINISTRADOR',
                    'observaciones': 'CLIENTE CONFORME',
                },
                {
                    'fecha_llamada': '2026-11-27',
                    'hora_llamada': '10:40',
                    'correo_cliente': 'otro@correo.test',
                    'telefono_cliente': '0424-7654321',
                    'responsable': 'Coordinadora Atención',
                    'observaciones': 'Solicitó menú hiposódico para la tarde',
                },
            ]),
        })
        wb28 = openpyxl.load_workbook(BytesIO(xlsx28))
        ws28 = wb28.worksheets[0]
        self.assertEqual(ws28.title, 'FS-FOR-029')
        self.assertEqual(ws28['A9'].value, '27/11/2026')
        self.assertEqual(ws28['B9'].value, '09:15')
        self.assertEqual(ws28['E10'].value, 'Coordinadora Atención')
        self.assertTrue(ws28['F10'].alignment.wrapText)
        self.assertGreater(ws28.max_row, 1000)
        wb28.close()

        wb28_p = openpyxl.load_workbook(BytesIO(xlsx28_pdf))
        ws28_p = wb28_p.worksheets[0]
        self.assertEqual(ws28_p.dimensions, 'A1:F20')
        self.assertEqual(ws28_p.max_row, 20)
        self.assertIsNone(ws28_p.page_setup.scale)
        self.assertEqual(ws28_p.page_setup.fitToWidth, 1)
        self.assertEqual(ws28_p.print_area, "'FS-FOR-029'!$A$1:$F$20")
        self.assertEqual(len(ws28_p.tables), 0)
        for dv in ws28_p.data_validations.dataValidation:
            self.assertNotIn('3196', str(dv.sqref))
        wb28_p.close()

        # Si LibreOffice está disponible en el contenedor, verifica 2 páginas exactas en FS-FOR-004
        if shutil.which('soffice'):
            from documentos.services.xlsx_comun import xlsx_bytes_a_pdf
            import pypdf
            pdf4 = xlsx_bytes_a_pdf(xlsx4_pdf)
            if pdf4:
                self.assertEqual(len(pypdf.PdfReader(BytesIO(pdf4)).pages), 2)



@override_settings(MEDIA_ROOT=TEST_MEDIA)
class Lote4AMotorYValidacionTest(_BaseFase4Test):
    """Pruebas de las extensiones Lote 4A sobre modelos, validación, export y UI."""

    def test_escalares_numericos_cero_y_select_valor_numerico(self):
        def build(ws):
            ws.title = 'Datos'
            ws['B8'] = 99
            ws['C8'] = 99.5
            ws['H12'] = ''
            ws['H17'] = '=SUM(H12:H13)'

        fmt = self._crear_formato_con_xlsx('FS-FOR-940', build, modo='hibrido')
        sec = SeccionFormato.objects.create(formato=fmt, titulo='S', orden=1)
        CampoFormato.objects.create(
            seccion=sec, clave='conteo', etiqueta='Conteo', tipo='entero',
            requerido=True, orden=1, celda_excel='B8',
        )
        CampoFormato.objects.create(
            seccion=sec, clave='peso', etiqueta='Peso', tipo='numero',
            requerido=True, orden=2, celda_excel='C8',
        )
        CampoFormato.objects.create(
            seccion=sec, clave='puntaje', etiqueta='Puntaje', tipo='select',
            requerido=True, orden=3, celda_excel='H12',
            opciones=[
                {'valor': '2', 'etiqueta': '2 (Cumple)', 'valor_numerico': 2},
                {'valor': '0', 'etiqueta': '0 (No cumple)', 'valor_numerico': 0},
                {'valor': '-', 'etiqueta': '- (No aplica)'},
            ],
        )

        qd = QueryDict('', mutable=True)
        qd.update({'campo_conteo': '0', 'campo_peso': '0', 'campo_puntaje': '0'})
        resp, errores = validar_respuestas(fmt, qd)
        self.assertEqual(errores, [])
        self.assertEqual(resp['conteo'], 0)
        self.assertEqual(resp['peso'], 0)
        self.assertEqual(resp['puntaje'], '0')
        self.assertEqual(validar_respuestas_guardadas(fmt, resp), [])

        # Verifica render de 0 en creación, edición y solo lectura
        client = Client()
        client.force_login(self.user_fs)
        post_resp = client.post(reverse('documentos:registro_crear'), {
            'formato': fmt.id,
            'via_registro': 'web',
            'titulo': 'Reg 0',
            'fecha': '2026-11-30',
            'campo_conteo': '0',
            'campo_peso': '0',
            'campo_puntaje': '0',
        })
        self.assertEqual(post_resp.status_code, 302)
        reg = RegistroFormato.objects.get(formato=fmt)
        det = client.get(reverse('documentos:registro_detalle', args=[reg.uuid]))
        self.assertContains(det, '0 (No cumple)')
        self.assertNotContains(det, '<div class="formato-readonly-value">—</div>')
        edit_get = client.get(reverse('documentos:registro_editar', args=[reg.uuid]))
        self.assertContains(edit_get, 'value="0" selected')

        xlsx = exportar_xlsx_formato(fmt, resp, para_pdf=False)
        wb = openpyxl.load_workbook(BytesIO(xlsx), data_only=False)
        ws = wb.active
        self.assertIsInstance(ws['B8'].value, int)
        self.assertEqual(ws['B8'].value, 0)
        self.assertEqual(ws['C8'].value, 0)
        self.assertIsInstance(ws['H12'].value, int)
        self.assertEqual(ws['H12'].value, 0)
        self.assertTrue(wb.calculation.fullCalcOnLoad)
        wb.close()

        # Respuesta '-' en select mixto se escribe como texto y mantiene fórmula H17
        resp_txt = {'conteo': 4, 'peso': '1.25', 'puntaje': '-'}
        xlsx_txt = exportar_xlsx_formato(fmt, resp_txt)
        wb_t = openpyxl.load_workbook(BytesIO(xlsx_txt), data_only=False)
        self.assertEqual(wb_t.active['H12'].value, '-')
        self.assertEqual(wb_t.active['H17'].value, '=SUM(H12:H13)')
        wb_t.close()

    def test_hoja_datos_por_nombre_pdf_area_fija_y_limpieza_formulas(self):
        import zipfile

        wb_in = openpyxl.Workbook()
        ws_idl = wb_in.active
        ws_idl.title = 'FS-IDL-941'
        for r in range(1, 110):
            ws_idl[f'A{r}'] = f'IDL {r}'
        ws_datos = wb_in.create_sheet('DATOS REALES')
        ws_datos['A1'] = 'ENCABEZADO'
        ws_datos['B8'] = 'Viejo'
        ws_datos['C8'] = 'Sucio'
        ws_datos['D10'] = '=A1'
        ws_datos['D11'] = '=SUM(B11:B12)'
        ws_datos['P5'] = 'AUXILIAR FUERA AREA'
        ws_extra = wb_in.create_sheet('EXTRA')
        ws_extra['A1'] = 'X'
        buf = BytesIO()
        wb_in.save(buf)
        wb_in.close()

        fmt = Formato.objects.create(
            codigo='FS-FOR-941', nombre='Multihoja Test',
            departamento=self.depto_fs, modo_registro='hibrido', activo=True,
        )
        fmt.plantilla_xlsx.save(
            'f941.xlsx', SimpleUploadedFile('f941.xlsx', buf.getvalue()), save=False,
        )
        fmt._omitir_preview_pdf = True
        fmt._omitir_lista_maestra = True
        fmt.save()
        sec = SeccionFormato.objects.create(formato=fmt, titulo='S', orden=1)
        CampoFormato.objects.create(
            seccion=sec, clave='dato', etiqueta='Dato', tipo='texto',
            celda_excel='B8', orden=1,
        )
        CampoFormato.objects.create(
            seccion=sec, clave='etq_formula', etiqueta='Formula', tipo='texto',
            celda_excel='D10', orden=2,
        )

        # Añade caché viejo al XML de D10 y D11 en sheet2.xml dentro del ZIP
        with zipfile.ZipFile(fmt.plantilla_xlsx.path, 'r') as zf:
            xml2 = etree.fromstring(zf.read('xl/worksheets/sheet2.xml'))
            ns_s = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
            for c in xml2.iter(f'{{{ns_s}}}c'):
                if c.get('r') == 'D10':
                    c.set('t', 'str')
                    v = c.find(f'{{{ns_s}}}v')
                    if v is None:
                        v = etree.SubElement(c, f'{{{ns_s}}}v')
                    v.text = 'CACHE_VIEJO'
                elif c.get('r') == 'D11':
                    v = c.find(f'{{{ns_s}}}v')
                    if v is None:
                        v = etree.SubElement(c, f'{{{ns_s}}}v')
                    v.text = '999'
            nuevo_xml2 = etree.tostring(xml2, xml_declaration=True, encoding='UTF-8', standalone=True)
            out_buf = BytesIO()
            with zipfile.ZipFile(out_buf, 'w', zipfile.ZIP_DEFLATED) as zout:
                for it in zf.infolist():
                    zout.writestr(it, nuevo_xml2 if it.filename == 'xl/worksheets/sheet2.xml' else zf.read(it.filename))
        Path(fmt.plantilla_xlsx.path).write_bytes(out_buf.getvalue())

        ajustes = {
            'FS-FOR-941': {
                'hoja_datos': 'DATOS REALES',
                'pdf_area_fija': 'A1:H25',
                'limpiar_celdas': ['C8'],
                'rotulo_en_celda': True,
            },
        }
        with patch.dict('documentos.services.exportacion.AJUSTES_FORMATO', ajustes):
            xlsx_pdf = exportar_xlsx_formato(
                fmt, {'dato': 'Nuevo', 'etq_formula': 'ValorManual'}, para_pdf=True,
            )

        wb_out = openpyxl.load_workbook(BytesIO(xlsx_pdf), data_only=False)
        self.assertEqual(wb_out.worksheets[0].sheet_state, 'hidden')
        self.assertEqual(wb_out.worksheets[1].sheet_state, 'visible')
        self.assertEqual(wb_out.worksheets[2].sheet_state, 'hidden')
        self.assertEqual(wb_out.worksheets[1]['B8'].value, 'Viejo Nuevo')
        self.assertIsNone(wb_out.worksheets[1]['C8'].value)
        # _get_existing_label ignoró <f> y no concatenó CACHE_VIEJO
        self.assertEqual(wb_out.worksheets[1]['D10'].value, 'ValorManual')
        self.assertEqual(wb_out.worksheets[1]['D11'].value, '=SUM(B11:B12)')
        self.assertEqual(wb_out.worksheets[1].print_area, "'DATOS REALES'!$A$1:$H$25")
        self.assertTrue(wb_out.calculation.fullCalcOnLoad)
        wb_out.close()

        # Verifica que caché <v> de D11 se eliminó y activeTab = 1
        with zipfile.ZipFile(BytesIO(xlsx_pdf)) as zout:
            s2 = etree.fromstring(zout.read('xl/worksheets/sheet2.xml'))
            ns_s = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
            d11 = next(c for c in s2.iter(f'{{{ns_s}}}c') if c.get('r') == 'D11')
            self.assertIsNotNone(d11.find(f'{{{ns_s}}}f'))
            self.assertIsNone(d11.find(f'{{{ns_s}}}v'))
            wb_xml = etree.fromstring(zout.read('xl/workbook.xml'))
            view = wb_xml.find(f'.//{{{ns_s}}}workbookView')
            self.assertEqual(view.get('activeTab'), '1')

    def test_permitir_negativos_filas_fijas_matriz_puntos_y_bloques_columnas(self):
        # 1) filas_fijas + permitir_negativos
        def build_fijas(ws):
            ws['B10'] = 'ENERO'
            ws['B11'] = 'FEBRERO'
            ws['B12'] = 'MARZO'
            ws['F10'] = '=C10-D10'

        fmt_f = self._crear_formato_con_xlsx('FS-FOR-942', build_fijas, modo='hibrido')
        sec_f = SeccionFormato.objects.create(formato=fmt_f, titulo='S', orden=1)
        CampoFormato.objects.create(
            seccion=sec_f, clave='meses', etiqueta='Meses', tipo='tabla',
            requerido=True, orden=1,
            config_tabla={
                'fila_inicio': 10, 'fila_fin': 12, 'max_filas': 3,
                'limpiar_filas': True,
                'filas_fijas': ['ENERO', 'FEBRERO', 'MARZO'],
                'columna_fija': 'mes',
                'columnas': [
                    {'clave': 'mes', 'etiqueta': 'Mes', 'celda': 'B', 'solo_lectura': True},
                    {'clave': 'diff', 'etiqueta': 'Diferencia', 'celda': 'C',
                     'tipo': 'numero', 'permitir_negativos': True},
                    {'clave': 'f_col', 'etiqueta': 'F', 'celda': 'F', 'preservar': True},
                ],
            },
        )
        # Requerido falla si todas las columnas editables están vacías
        qd_vacia = QueryDict('', mutable=True)
        qd_vacia.update({'campo_meses': json.dumps([
            {'mes': 'ENERO', 'diff': ''},
            {'mes': 'FEBRERO', 'diff': ''},
            {'mes': 'MARZO', 'diff': ''},
        ])})
        _, errs_vacia = validar_respuestas(fmt_f, qd_vacia)
        self.assertTrue(any('obligatorio' in e for e in errs_vacia))

        qd_f = QueryDict('', mutable=True)
        qd_f.update({'campo_meses': json.dumps([
            {'mes': 'X', 'diff': ''},
            {'mes': 'Y', 'diff': '-3.5'},
            {'mes': 'Z', 'diff': '0'},
        ])})
        resp_f, errs_f = validar_respuestas(fmt_f, qd_f)
        self.assertEqual(errs_f, [])
        self.assertEqual(resp_f['meses'][0]['mes'], 'ENERO')
        self.assertEqual(resp_f['meses'][1]['diff'], -3.5)
        xlsx_f = exportar_xlsx_formato(fmt_f, resp_f)
        wb_f = openpyxl.load_workbook(BytesIO(xlsx_f), data_only=False)
        ws_f = wb_f.active
        self.assertEqual(ws_f['B10'].value, 'ENERO')
        self.assertIsNone(ws_f['C10'].value)
        self.assertEqual(ws_f['C11'].value, -3.5)
        self.assertEqual(ws_f['C12'].value, 0)
        self.assertEqual(ws_f['F10'].value, '=C10-D10')
        wb_f.close()

        # 2) matriz_puntos
        def build_mat(ws):
            ws['B12'] = '•'  # punto viejo a limpiar
            ws['D14'] = 'viejo'

        fmt_m = self._crear_formato_con_xlsx('FS-FOR-943', build_mat, modo='hibrido')
        sec_m = SeccionFormato.objects.create(formato=fmt_m, titulo='S', orden=1)
        CampoFormato.objects.create(
            seccion=sec_m, clave='lecturas', etiqueta='Lecturas', tipo='tabla',
            requerido=True, orden=1,
            config_tabla={
                'max_filas': 31,
                'matriz_puntos': {
                    'col_inicio': 'B',
                    'dias_max': 5,
                    'mapa_filas': {'20': 12, '15': 14},
                },
                'columnas': [
                    {'clave': 'dia', 'etiqueta': 'Día', 'tipo': 'entero'},
                    {'clave': 'banda', 'etiqueta': 'Banda', 'tipo': 'select',
                     'opciones': ['20', '15']},
                ],
            },
        )
        # Rechaza 1.5, día duplicado y banda inválida
        qd_mbad = QueryDict('', mutable=True)
        qd_mbad.update({'campo_lecturas': json.dumps([
            {'dia': '1.5', 'banda': '99'},
            {'dia': '2', 'banda': '20'},
            {'dia': '2', 'banda': '15'},
        ])})
        _, errs_mbad = validar_respuestas(fmt_m, qd_mbad)
        self.assertGreaterEqual(len(errs_mbad), 3)

        qd_mok = QueryDict('', mutable=True)
        qd_mok.update({'campo_lecturas': json.dumps([
            {'dia': '2', 'banda': '20'},
            {'dia': '4', 'banda': '15'},
        ])})
        resp_mok, errs_mok = validar_respuestas(fmt_m, qd_mok)
        self.assertEqual(errs_mok, [])
        wb_m = openpyxl.load_workbook(BytesIO(exportar_xlsx_formato(fmt_m, resp_mok)))
        ws_m = wb_m.active
        self.assertIsNone(ws_m['B12'].value)
        self.assertIsNone(ws_m['D14'].value)
        self.assertEqual(ws_m['C12'].value, '•')
        self.assertEqual(ws_m['E14'].value, '•')
        wb_m.close()

        # 3) bloques_columnas
        fmt_b = self._crear_formato_con_xlsx('FS-FOR-944', lambda ws: ws.__setitem__('A11', 'VIEJO'), modo='hibrido')
        sec_b = SeccionFormato.objects.create(formato=fmt_b, titulo='S', orden=1)
        CampoFormato.objects.create(
            seccion=sec_b, clave='items', etiqueta='Items', tipo='tabla',
            requerido=True, orden=1,
            config_tabla={
                'max_filas': 4,
                'bloques_columnas': [
                    {
                        'fila_inicio': 11, 'max_filas': 2, 'limpiar_filas': True,
                        'columnas': [{'clave': 'cod', 'etiqueta': 'Cod', 'celda': 'A'}],
                    },
                    {
                        'fila_inicio': 11, 'max_filas': 2, 'limpiar_filas': True,
                        'columnas': [{'clave': 'cod', 'etiqueta': 'Cod', 'celda': 'F'}],
                    },
                ],
                'columnas': [{'clave': 'cod', 'etiqueta': 'Cod'}],
            },
        )
        wb_b = openpyxl.load_workbook(BytesIO(exportar_xlsx_formato(
            fmt_b, {'items': [{'cod': 'C1'}, {'cod': 'C2'}, {'cod': 'C3'}]},
        )))
        ws_b = wb_b.active
        self.assertEqual(ws_b['A11'].value, 'C1')
        self.assertEqual(ws_b['A12'].value, 'C2')
        self.assertEqual(ws_b['F11'].value, 'C3')
        self.assertIsNone(ws_b['F12'].value)
        wb_b.close()

        # 4) Rechaza JSON corrupto en tabla, filas_fijas con cardinalidad distinta y soporta banda=0 entero
        qd_bad_json = QueryDict('', mutable=True)
        qd_bad_json.update({'campo_items': '{no-json'})
        _, errs_json = validar_respuestas(fmt_b, qd_bad_json)
        self.assertTrue(any('inválidos' in e for e in errs_json))

        qd_fijas_corto = QueryDict('', mutable=True)
        qd_fijas_corto.update({'campo_meses': json.dumps([{'mes': 'ENERO', 'diff': '1'}])})
        _, errs_corto = validar_respuestas(fmt_f, qd_fijas_corto)
        self.assertTrue(any('fijas' in e for e in errs_corto))

        wb_m0 = openpyxl.load_workbook(BytesIO(exportar_xlsx_formato(
            fmt_m, {'lecturas': [{'dia': 3.0, 'banda': '20'}]},
        )))
        # Si _numero(3.0) normaliza a int 3, marca D12 aun con float 3.0
        self.assertEqual(wb_m0.active['D12'].value, '•')
        wb_m0.close()


class _BaseLoteDigitalMixin(_BaseConRealMixin, _BaseFase4Test):
    """Helpers compartidos para pruebas E2E de Lotes 4, 5 y 6."""

    def _crear_y_exportar_lote(self, codigo, post_campos, *, via='web'):
        client = Client()
        client.force_login(self.user_admin)
        fmt = Formato.objects.get(codigo=codigo)
        payload = {
            'formato': fmt.id,
            'via_registro': via,
            'titulo': f'Prueba {codigo}',
            'fecha': '2026-11-28',
        }
        payload.update({
            (k if k.startswith('campo_') else f'campo_{k}'): v
            for k, v in post_campos.items()
        })
        resp = client.post(reverse('documentos:registro_crear'), payload)
        self.assertEqual(
            resp.status_code,
            302,
            f'{codigo} no redirigió (errores formulario): {resp.status_code}',
        )
        reg = RegistroFormato.objects.filter(formato=fmt).order_by('-creado').first()
        xlsx_bytes = svc_reg.exportar_registro_xlsx(reg)
        pdf_xlsx_bytes = svc_reg.exportar_registro_xlsx(reg, para_pdf=True)
        return reg, xlsx_bytes, pdf_xlsx_bytes

    def _libreoffice_convertir(self, xlsx_bytes, ext):
        import subprocess
        soffice = shutil.which('soffice')
        if not soffice:
            return None
        with tempfile.TemporaryDirectory() as tmp:
            in_path = os.path.join(tmp, 'prueba.xlsx')
            with open(in_path, 'wb') as fh:
                fh.write(xlsx_bytes)
            out_dir = os.path.join(tmp, 'out')
            os.makedirs(out_dir, exist_ok=True)
            subprocess.run(
                [soffice, '--headless', '--convert-to', ext, '--outdir', out_dir, in_path],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=60,
            )
            out_path = os.path.join(out_dir, f'prueba.{ext}')
            self.assertTrue(os.path.exists(out_path), f'LibreOffice no generó prueba.{ext}')
            with open(out_path, 'rb') as fh:
                return fh.read()

    def _libreoffice_pdf_texto(self, xlsx_bytes):
        if not shutil.which('soffice'):
            return None
        from pypdf import PdfReader
        from documentos.services.xlsx_comun import xlsx_bytes_a_pdf

        pdf_bytes = xlsx_bytes_a_pdf(xlsx_bytes)
        self.assertIsNotNone(pdf_bytes, 'xlsx_bytes_a_pdf devolvió None')
        reader = PdfReader(BytesIO(pdf_bytes))
        return [' '.join((p.extract_text() or '').split()) for p in reader.pages]

    def _libreoffice_recalcular_xlsx(self, xlsx_bytes):
        return self._libreoffice_convertir(xlsx_bytes, 'xlsx')

    def _assert_sin_errores_formula(self, texto, contexto=''):
        for err in ('#N/A', '#REF!', '#VALUE!', '#DIV/0!', '#NAME?', 'Err:'):
            self.assertNotIn(err, texto, f'{contexto} contiene error de fórmula {err}')


class Lote4DigitalizacionYRoundTripTest(_BaseLoteDigitalMixin):
    CODIGOS_LOTE4 = ('FS-FOR-014', 'FS-FOR-021', 'FS-FOR-027', 'FS-FOR-010', 'FS-FOR-007')

    def test_digitalizar_lote4_idempotente_y_exacto(self):
        self.assertEqual(
            sum(1 for d in DEFINICIONES_DIGITALES.values() if d.get('lote') == 4),
            5,
        )
        self._cargar_reales(self.CODIGOS_LOTE4)
        call_command('digitalizar_formatos_oficiales', lote=4, verbosity=0)
        self.assertEqual(
            Formato.objects.filter(codigo__in=self.CODIGOS_LOTE4, modo_registro='hibrido').count(),
            5,
        )
        # Segunda corrida debe omitir los 5 sin duplicar secciones ni campos
        from io import StringIO
        out = StringIO()
        call_command('digitalizar_formatos_oficiales', lote=4, stdout=out)
        self.assertIn('0 digitalizados, 0 conservados (solo modo), 5 omitidos', out.getvalue())

    def test_validaciones_negativas_lote4(self):
        self._cargar_reales(self.CODIGOS_LOTE4)
        call_command('digitalizar_formatos_oficiales', lote=4, verbosity=0)

        fmt14 = Formato.objects.get(codigo='FS-FOR-014')
        _, err_anio = validar_respuestas(fmt14, {
            'campo_anio': 'abc',
            'campo_proveedores': json.dumps([{'proveedor': 'Bio', 'ene': 'X'}]),
        })
        self.assertTrue(any('Año' in e for e in err_anio), err_anio)

        _, err_neg_anio = validar_respuestas(fmt14, {
            'campo_anio': '-2026',
            'campo_proveedores': json.dumps([{'proveedor': 'Bio', 'ene': 'X'}]),
        })
        self.assertTrue(any('Año' in e for e in err_neg_anio), err_neg_anio)

        _, err_mes = validar_respuestas(fmt14, {
            'campo_anio': '2026',
            'campo_proveedores': json.dumps([{'proveedor': 'Bio', 'ene': 'Z'}]),
        })
        self.assertTrue(any('Z' in e for e in err_mes), err_mes)

        fmt10 = Formato.objects.get(codigo='FS-FOR-010')
        _, err_neg = validar_respuestas(fmt10, {
            'campo_fecha': '2026-11-20',
            'campo_requerimientos': json.dumps([
                {'item': '1', 'codigo': 'C1', 'descripcion': 'Azúcar', 'cantidad': '-3'},
            ]),
            'campo_realizado_por': 'Ana',
        })
        self.assertTrue(any('Cantidad' in e for e in err_neg), err_neg)

        fmt7 = Formato.objects.get(codigo='FS-FOR-007')
        _, err_max = validar_respuestas(fmt7, {
            'campo_politica_calidad': 'Política vigente',
            'campo_objetivos': json.dumps([{'objetivo_general': f'Obj {i}'} for i in range(5)]),
        })
        self.assertTrue(any('4' in e for e in err_max), err_max)

        _, err_mes_num = validar_respuestas(fmt7, {
            'campo_politica_calidad': 'Política vigente',
            'campo_objetivos': json.dumps([{'objetivo_general': 'Obj', 'ene': 'abc'}]),
        })
        self.assertTrue(any('Ene' in e for e in err_mes_num), err_mes_num)

        fmt21 = Formato.objects.get(codigo='FS-FOR-021')
        _, err_21 = validar_respuestas(fmt21, {
            'campo_registros': json.dumps([{'dia': '2026-11-15', 'turno': 'X', 'secado': 'TALVEZ'}]),
        })
        self.assertTrue(any('Turno' in e for e in err_21), err_21)
        self.assertTrue(any('Secado' in e for e in err_21), err_21)

        fmt27 = Formato.objects.get(codigo='FS-FOR-027')
        _, err_27 = validar_respuestas(fmt27, {
            'campo_requisitos': json.dumps([{'partes_interesadas': f'P{i}'} for i in range(16)]),
        })
        self.assertTrue(any('15' in e for e in err_27), err_27)

    def test_motor_reemplazos_formulas_y_rotulo_numerico(self):
        from lxml import etree
        from documentos.services.exportacion import _aplicar_reemplazos_formulas

        xml_hoja = (
            b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            b'<sheetData>'
            b'<row r="12">'
            b'<c r="A12" t="str"><f>VLOOKUP($D$10,anexo!A1:B7,2,TRUE)</f><v>Old</v></c>'
            b'<c r="B12"><f t="shared" ref="B12:B15" si="0">A12*2</f><v>10</v></c>'
            b'</row>'
            b'</sheetData></worksheet>'
        )
        root = etree.fromstring(xml_hoja)
        estado = {}
        _aplicar_reemplazos_formulas(root, 'no_dict', estado)
        self.assertFalse(estado)
        _aplicar_reemplazos_formulas(root, {
            'a12': ('anexo!A1:B7,2,TRUE', 'anexo!A3:B12,2,FALSE'),
            'B12': ('A12*2', 'A12*3'),
            'C12': ('', 'X'),
            'D12': 'solo_uno',
        }, estado)
        self.assertTrue(estado.get('recalcular'))
        ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
        c_a12 = root.find(f'.//{{{ns}}}c[@r="A12"]')
        c_b12 = root.find(f'.//{{{ns}}}c[@r="B12"]')
        self.assertEqual(
            c_a12.find(f'{{{ns}}}f').text,
            'VLOOKUP($D$10,anexo!A3:B12,2,FALSE)',
        )
        self.assertIsNone(c_a12.find(f'{{{ns}}}v'))
        self.assertIsNone(c_a12.get('t'))
        # Formula compartida no debe ser alterada
        self.assertEqual(c_b12.find(f'{{{ns}}}f').text, 'A12*2')

        # Un numero de ejemplo previo en plantilla no contamina un entero con rotulo_en_celda=True
        fmt_num = self._crear_formato_con_xlsx(
            'FS-FOR-014',
            lambda ws: (
                ws.__setitem__('B9', 2025),
                ws.__setitem__('A11', 'Prov'),
            ),
        )
        SeccionFormato.objects.create(formato=fmt_num, titulo='S', orden=1)
        sec_n = fmt_num.secciones.first()
        CampoFormato.objects.create(
            seccion=sec_n, clave='anio', etiqueta='Año', tipo='entero',
            requerido=True, orden=1, celda_excel='B9',
        )
        xlsx_n = exportar_xlsx_formato(fmt_num, {'anio': 2026})
        wb_n = openpyxl.load_workbook(BytesIO(xlsx_n), data_only=False)
        self.assertEqual(wb_n.active['B9'].value, 2026)
        wb_n.close()

    def test_roundtrip_xlsx_reales_lote4(self):
        import zipfile
        self._cargar_reales(self.CODIGOS_LOTE4)
        call_command('digitalizar_formatos_oficiales', lote=4, verbosity=0)

        # 1) FS-FOR-014: año en rotulo B9, limpieza D11='x', 5 filas corrigen ht='5.1'
        _, x14, p14 = self._crear_y_exportar_lote('FS-FOR-014', {
            'anio': '2026',
            'proveedores': json.dumps([
                {'proveedor': 'Fumigaciones Central', 'ene': 'X', 'jul': 'X'},
                {'proveedor': 'BioControl S.A.', 'mar': 'X', 'oct': 'X'},
                {'proveedor': 'Prov3 EcoPlagas', 'feb': 'X'},
                {'proveedor': 'Prov4 Sanidad Total', 'ago': 'X'},
                {'proveedor': 'Prov5 PestFree', 'dic': 'X'},
            ]),
        })
        wb14 = openpyxl.load_workbook(BytesIO(x14), data_only=False)
        ws14 = wb14['FS-FOR-014']
        self.assertEqual(ws14['B9'].value, 'AÑO: 2026')
        self.assertEqual(ws14['B11'].value, 'X')
        self.assertIsNone(ws14['D11'].value)
        self.assertEqual(ws14['H11'].value, 'X')
        self.assertEqual(ws14['A12'].value, 'BioControl S.A.')
        self.assertEqual(ws14['A13'].value, 'Prov3 EcoPlagas')
        self.assertEqual(ws14['A15'].value, 'Prov5 PestFree')
        self.assertEqual(ws14['A12'].border.bottom.style, 'thin')
        for r_impar in (13, 15):
            ht = ws14.row_dimensions[r_impar].height
            self.assertTrue(ht is None or ht >= 15.0, f'Fila {r_impar} quedó aplastada: ht={ht}')
        wb14.close()
        wb14p = openpyxl.load_workbook(BytesIO(p14), data_only=False)
        self.assertIn('$A$1:$M$17', str(wb14p['FS-FOR-014'].print_area))
        self.assertEqual(wb14p['FS-IDL-014'].sheet_state, 'hidden')
        wb14p.close()
        pdf14 = self._libreoffice_pdf_texto(p14)
        if pdf14 is not None:
            txt14 = ' '.join(pdf14)
            self.assertIn('Fumigaciones Central', txt14)
            self.assertIn('Prov3 EcoPlagas', txt14)
            self.assertIn('Prov5 PestFree', txt14)
            self.assertIn('2026', txt14)

        # 2) FS-FOR-021: turno marca_opciones (B/C), secado si_no (L/M), merges, wrap, PDF O41
        _, x21, p21 = self._crear_y_exportar_lote('FS-FOR-021', {
            'registros': json.dumps([
                {
                    'dia': '2026-11-15',
                    'turno': 'M',
                    'temp_c': '82°C (Maq)',
                    'metodo': 'MAQUINA',
                    'quimico': 'N/A',
                    'secado': 'SI',
                    'firma': 'J. Pérez',
                },
                {
                    'dia': '2026-11-16',
                    'turno': 'T',
                    'temp_c': 'N/A',
                    'metodo': 'MANUAL',
                    'quimico': 'CLORO',
                    'secado': 'NO',
                    'firma': 'M. Gómez',
                },
            ]),
        })
        wb21 = openpyxl.load_workbook(BytesIO(x21), data_only=False)
        ws21 = wb21['FS-FOR-021']
        self.assertEqual(ws21['A11'].value, '15/11/2026')
        self.assertEqual(ws21['B11'].value, 'X')
        self.assertIsNone(ws21['C11'].value)
        self.assertEqual(ws21['D11'].value, '82°C (Maq)')
        self.assertTrue(ws21['D11'].alignment.wrap_text)
        self.assertTrue(ws21['N11'].alignment.wrap_text)
        self.assertEqual(ws21['E11'].value, 'MAQUINA')
        self.assertEqual(ws21['J11'].value, 'N/A')
        self.assertEqual(ws21['L11'].value, 'X')
        self.assertIsNone(ws21['M11'].value)
        self.assertEqual(ws21['N11'].value, 'J. Pérez')
        self.assertEqual(ws21['C12'].value, 'X')
        self.assertEqual(ws21['M12'].value, 'X')
        merges21 = {str(m) for m in ws21.merged_cells.ranges}
        for rg in ('E11:I11', 'J11:K11', 'N11:O11'):
            self.assertIn(rg, merges21)
        wb21.close()
        wb21p = openpyxl.load_workbook(BytesIO(p21), data_only=False)
        self.assertEqual(str(wb21p['FS-FOR-021'].print_area), "'FS-FOR-021'!$A$1:$O$41")
        self.assertEqual(wb21p['FS-IDL-021'].sheet_state, 'hidden')
        wb21p.close()
        pdf21 = self._libreoffice_pdf_texto(p21)
        if pdf21 is not None:
            txt21 = ' '.join(pdf21)
            self.assertIn('15/11/2026', txt21)
            self.assertIn('MAQUINA', txt21)
            self.assertIn('CLORO', txt21)

        # 3) FS-FOR-027: hoja_datos secundaria, oculta SGC-IDL-006 y activeTab=1
        _, x27, p27 = self._crear_y_exportar_lote('FS-FOR-027', {
            'requisitos': json.dumps([
                {
                    'partes_interesadas': 'Clientes Hospitalizados',
                    'necesidades_expectativas': 'Alimentación inocua y puntual',
                    'requisitos': 'Cumplir BPM e ISO 9001',
                    'responsable': 'Jefe de Fuente de Soda',
                },
            ]),
        })
        wb27 = openpyxl.load_workbook(BytesIO(x27), data_only=False)
        ws27 = wb27['REQUISITOS DE LAS PARTES INTERE']
        self.assertEqual(ws27['A11'].value, 'Clientes Hospitalizados')
        self.assertEqual(ws27['B11'].value, 'Alimentación inocua y puntual')
        self.assertEqual(ws27['D11'].value, 'Cumplir BPM e ISO 9001')
        self.assertEqual(ws27['G11'].value, 'Jefe de Fuente de Soda')
        wb27.close()
        wb27p = openpyxl.load_workbook(BytesIO(p27), data_only=False)
        self.assertEqual(wb27p['SGC-IDL-006'].sheet_state, 'hidden')
        self.assertEqual(wb27p.active.title, 'REQUISITOS DE LAS PARTES INTERE')
        wb27p.close()
        pdf27 = self._libreoffice_pdf_texto(p27)
        if pdf27 is not None:
            self.assertIn('Clientes Hospitalizados', ' '.join(pdf27))

        # 4) FS-FOR-010: limpia VLOOKUP y calcChain.xml, 8 filas (cubre R17), B29/E29/F8
        filas_10 = [
            {
                'item': str(i),
                'codigo': f'P-{i:03d}',
                'descripcion': f'Producto de prueba {i}',
                'cantidad': str(i * 1.5),
                'observacion': f'Obs fila {i}',
            }
            for i in range(1, 9)
        ]
        _, x10, p10 = self._crear_y_exportar_lote('FS-FOR-010', {
            'fecha': '2026-11-20',
            'requerimientos': json.dumps(filas_10),
            'realizado_por': 'Ana Ruiz',
            'revisado_por': 'Luis Díaz',
        })
        wb10 = openpyxl.load_workbook(BytesIO(x10), data_only=False)
        ws10 = wb10['FS-FOR-010']
        self.assertEqual(ws10['F8'].value, '20/11/2026')
        self.assertEqual(ws10['A11'].value, 1)
        self.assertEqual(ws10['C11'].value, 'Producto de prueba 1')
        self.assertEqual(ws10['E11'].value, 1.5)
        self.assertEqual(ws10['F17'].value, 'Obs fila 7')
        self.assertIn('F17:G17', {str(m) for m in ws10.merged_cells.ranges})
        self.assertIsNone(ws10['C19'].value)
        self.assertEqual(ws10['B29'].value, 'Ana Ruiz')
        self.assertEqual(ws10['E29'].value, 'Luis Díaz')
        wb10.close()
        with zipfile.ZipFile(BytesIO(x10)) as z10:
            nombres10 = set(z10.namelist())
            self.assertNotIn('xl/calcChain.xml', nombres10)
            self.assertNotIn('calcChain.xml', z10.read('[Content_Types].xml').decode())
            self.assertNotIn('calcChain.xml', z10.read('xl/_rels/workbook.xml.rels').decode())
        wb10p = openpyxl.load_workbook(BytesIO(p10), data_only=False)
        self.assertEqual(wb10p['FS-IDL-010'].sheet_state, 'hidden')
        wb10p.close()
        pdf10 = self._libreoffice_pdf_texto(p10)
        if pdf10 is not None:
            txt10 = ' '.join(pdf10)
            self.assertIn('Producto de prueba 1', txt10)
            self.assertIn('Obs fila 7', txt10)

        # 5) FS-FOR-007: política en bloque A11:B14 con anexo si desborda, wrap O/P y sparklines
        politica_larga = ' '.join(['Garantizar inocuidad y servicio oportuno continuo.'] * 16)
        _, x7, p7 = self._crear_y_exportar_lote('FS-FOR-007', {
            'politica_calidad': politica_larga,
            'objetivos': json.dumps([
                {
                    'objetivo_general': 'Elevar satisfacción',
                    'objetivo_especifico': 'Reducir demoras',
                    'procesos': 'Operaciones',
                    'responsable': 'Jefe FS',
                    'nombre_indicador': '% Pedidos a tiempo',
                    'formula_indicador': '(A tiempo / Total) * 100',
                    'meta': '>= 95% puntualidad',
                    'frecuencia': 'Mensual continuo',
                    'ene': '92', 'feb': '94.5', 'mar': '96',
                },
            ]),
        })
        wb7 = openpyxl.load_workbook(BytesIO(x7), data_only=False)
        ws7 = wb7['FS-FOR-007']
        self.assertIn('Garantizar inocuidad', ' '.join(str(ws7['A11'].value or '').split()))
        self.assertIn('ver anexo', str(ws7['A11'].value or ''))
        self.assertIn('FS-FOR-007 (Anexo)', wb7.sheetnames)
        self.assertTrue(ws7['O11'].alignment.wrap_text)
        self.assertTrue(ws7['P11'].alignment.wrap_text)
        self.assertEqual(ws7['Q11'].value, 92)
        self.assertEqual(ws7['R11'].value, 94.5)
        self.assertEqual(ws7['S11'].value, 96)
        self.assertIn('M11:N11', {str(m) for m in ws7.merged_cells.ranges})
        wb7.close()
        with zipfile.ZipFile(BytesIO(x7)) as z7:
            s7_xml = z7.read('xl/worksheets/sheet1.xml').decode('utf-8', 'ignore')
            self.assertIn('sparklineGroups', s7_xml)
        wb7p = openpyxl.load_workbook(BytesIO(p7), data_only=False)
        self.assertEqual(str(wb7p['FS-FOR-007'].print_area), "'FS-FOR-007'!$A$1:$AD$14")
        self.assertEqual(wb7p['SGC-IDL-025'].sheet_state, 'hidden')
        wb7p.close()
        pdf7 = self._libreoffice_pdf_texto(p7)
        if pdf7 is not None:
            txt7 = ' '.join(pdf7)
            self.assertIn('Elevar satisfacción', txt7)
            self.assertIn('Garantizar inocuidad', txt7)


class Lote5DigitalizacionYRoundTripTest(_BaseLoteDigitalMixin):
    CODIGOS_LOTE5 = (
        'FS-FOR-003', 'FS-FOR-031', 'FS-FOR-006',
        'FS-FOR-008', 'FS-FOR-009', 'FS-FOR-019',
    )

    def test_digitalizar_lote5_idempotente_y_exacto(self):
        self.assertEqual(
            sum(1 for d in DEFINICIONES_DIGITALES.values() if d.get('lote') == 5),
            6,
        )
        self._cargar_reales(self.CODIGOS_LOTE5)
        call_command('digitalizar_formatos_oficiales', lote=5, verbosity=0)
        self.assertEqual(
            Formato.objects.filter(codigo__in=self.CODIGOS_LOTE5, modo_registro='hibrido').count(),
            6,
        )
        from io import StringIO
        out = StringIO()
        call_command('digitalizar_formatos_oficiales', lote=5, stdout=out)
        self.assertIn('0 digitalizados, 0 conservados (solo modo), 6 omitidos', out.getvalue())

    def test_validaciones_negativas_lote5(self):
        self._cargar_reales(self.CODIGOS_LOTE5)
        call_command('digitalizar_formatos_oficiales', lote=5, verbosity=0)

        fmt3 = Formato.objects.get(codigo='FS-FOR-003')
        _, err3 = validar_respuestas(fmt3, {
            'campo_consulta_coincidencia': json.dumps([{'mes': 'ENERO', 'si': '1.5'}]),
        })
        self.assertTrue(len(err3) > 0)

        fmt31 = Formato.objects.get(codigo='FS-FOR-031')
        _, err31 = validar_respuestas(fmt31, {
            'campo_anio': '-2026',
            'campo_muestra_mensual': json.dumps([{'mes': 'OCTUBRE', 'clientes_atendidos': '100'}]),
        })
        self.assertTrue(any('Año' in e for e in err31), err31)

        fmt6 = Formato.objects.get(codigo='FS-FOR-006')
        _, err6 = validar_respuestas(fmt6, {
            'campo_razon_social': 'Prov X',
            'campo_rif': 'J-123',
            'campo_categoria': 'CategoriaInvalida',
            'campo_criterio_1': '-',
            'campo_criterio_2': '2',
            'campo_evaluador_nombre': 'Ana',
            'campo_fecha_evaluacion': '2026-11-28',
        })
        self.assertTrue(any('Categoría' in e for e in err6), err6)
        self.assertTrue(any('Criterio 1' in e for e in err6), err6)

        _, err6_pap = validar_respuestas(fmt6, {
            'campo_razon_social': 'Prov Papel',
            'campo_rif': 'J-123',
            'campo_categoria': 'Papeleria',
            'campo_criterio_1': '2',
            'campo_criterio_2': '2',
            'campo_criterio_3': '2',
            'campo_criterio_4': '2',
            'campo_criterio_5': '2',
            'campo_evaluador_nombre': 'Ana',
            'campo_fecha_evaluacion': '2026-11-28',
        })
        self.assertTrue(any('Criterio 5' in e for e in err6_pap), err6_pap)

        _, err6_inf = validar_respuestas(fmt6, {
            'campo_razon_social': 'Prov Infra',
            'campo_rif': 'J-123',
            'campo_categoria': 'Provision de Infraestructura',
            'campo_criterio_1': '2',
            'campo_criterio_2': '2',
            'campo_criterio_3': '1',
            'campo_evaluador_nombre': 'Ana',
            'campo_fecha_evaluacion': '2026-11-28',
        })
        self.assertTrue(any('Criterio 3' in e for e in err6_inf), err6_inf)

        _, err6_fruv = validar_respuestas(fmt6, {
            'campo_razon_social': 'Prov Fruv',
            'campo_rif': 'J-123',
            'campo_categoria': 'Fruver',
            'campo_criterio_1': '2',
            'campo_criterio_2': '2',
            'campo_criterio_3': '2',
            'campo_criterio_4': '2',
            'campo_criterio_5': '-',
            'campo_evaluador_nombre': 'Ana',
            'campo_fecha_evaluacion': '2026-11-28',
        })
        self.assertTrue(any('Criterio 5' in e for e in err6_fruv), err6_fruv)

        err6_guardado = validar_respuestas_guardadas(fmt6, {
            'razon_social': 'Prov Papel',
            'rif': 'J-123',
            'categoria': 'Papeleria',
            'criterio_1': '2',
            'criterio_2': '2',
            'criterio_3': '2',
            'criterio_4': '2',
            'criterio_5': '2',
            'evaluador_nombre': 'Ana',
            'fecha_evaluacion': '2026-11-28',
        })
        self.assertTrue(any('Criterio 5' in e for e in err6_guardado), err6_guardado)

        fmt8 = Formato.objects.get(codigo='FS-FOR-008')
        _, err8 = validar_respuestas(fmt8, {
            'campo_fecha': '2026-11-28',
            'campo_num_presupuesto': 'P-1',
            'campo_cliente': 'Cliente A',
            'campo_articulos': json.dumps([{'articulo': f'A{i}'} for i in range(22)]),
        })
        self.assertTrue(any('21' in e for e in err8), err8)

        fmt9 = Formato.objects.get(codigo='FS-FOR-009')
        _, err9 = validar_respuestas(fmt9, {
            'campo_fecha': '2026-11-28',
            'campo_num_orden': 'OC-1',
            'campo_empresa_proveedora': 'Prov A',
            'campo_productos': json.dumps([{'item': str(i)} for i in range(1, 10)]),
            'campo_realizado_por': 'Ana',
        })
        self.assertTrue(any('8' in e for e in err9), err9)

        fmt19 = Formato.objects.get(codigo='FS-FOR-019')
        _, err19 = validar_respuestas(fmt19, {
            'campo_fecha': '2026-11-28',
            'campo_num_requisicion': 'REQ-1',
            'campo_unidad_solicitante': 'Cocina',
            'campo_persona_entrega': 'Pedro',
            'campo_insumos': json.dumps([{'item': '1', 'entregado': 'QUIZAS'}]),
        })
        self.assertTrue(any('Entregado' in e for e in err19), err19)

    def test_roundtrip_xlsx_y_formulas_reales_lote5(self):
        from documentos.services.formatos_digitales import MESES_ES
        self._cargar_reales(self.CODIGOS_LOTE5)
        call_command('digitalizar_formatos_oficiales', lote=5, verbosity=0)

        # 1) FS-FOR-003: filas fijas Enero..Diciembre y fórmulas estadísticas F10/G10
        filas_03 = [{'mes': m.upper()} for m in MESES_ES]
        filas_03[0].update({'si': '70', 'no': '10', 'clientes_atendidos': '100'})
        _, x3, p3 = self._crear_y_exportar_lote('FS-FOR-003', {
            'consulta_coincidencia': json.dumps(filas_03),
        })
        wb3 = openpyxl.load_workbook(BytesIO(x3), data_only=False)
        ws3 = wb3['FS-FOR-003']
        self.assertEqual(ws3['B10'].value, 'ENERO')
        self.assertEqual(ws3['C10'].value, 70)
        self.assertEqual(ws3['E10'].value, 100)
        self.assertTrue(str(ws3['F10'].value).startswith('='))
        self.assertTrue(str(ws3['G10'].value).startswith('='))
        wb3.close()
        rec3 = self._libreoffice_recalcular_xlsx(x3)
        if rec3 is not None:
            wb3r = openpyxl.load_workbook(BytesIO(rec3), data_only=True)
            ws3r = wb3r['FS-FOR-003']
            self.assertAlmostEqual(float(ws3r['F10'].value), 79.51, places=1)
            self.assertAlmostEqual(float(ws3r['G10'].value), 0.88, places=2)
            self.assertEqual(ws3r['G11'].value, 0)
            wb3r.close()
        pdf3 = self._libreoffice_pdf_texto(p3)
        if pdf3 is not None:
            self.assertEqual(len(pdf3), 1)
            txt3 = ' '.join(pdf3)
            self._assert_sin_errores_formula(txt3, 'FS-FOR-003')
            self.assertIn('ENERO', txt3)
            self.assertIn('100', txt3)

        # 2) FS-FOR-031: año en rotulo A31 y muestra Octubre..Septiembre H32
        meses_31 = [m.upper() for m in (MESES_ES[9:] + MESES_ES[:9])]
        filas_31 = [{'mes': m} for m in meses_31]
        filas_31[0]['clientes_atendidos'] = '100'
        _, x31, p31 = self._crear_y_exportar_lote('FS-FOR-031', {
            'anio': '2026',
            'muestra_mensual': json.dumps(filas_31),
        })
        wb31 = openpyxl.load_workbook(BytesIO(x31), data_only=False)
        ws31 = wb31['FS-FOR-031']
        self.assertEqual(ws31['A31'].value, 'Año: 2026')
        self.assertEqual(ws31['A32'].value, 'OCTUBRE')
        self.assertEqual(ws31['B32'].value, 100)
        self.assertTrue(str(ws31['H32'].value).startswith('='))
        wb31.close()
        rec31 = self._libreoffice_recalcular_xlsx(x31)
        if rec31 is not None:
            wb31r = openpyxl.load_workbook(BytesIO(rec31), data_only=True)
            self.assertAlmostEqual(float(wb31r['FS-FOR-031']['H32'].value), 79.51, places=1)
            wb31r.close()
        pdf31 = self._libreoffice_pdf_texto(p31)
        if pdf31 is not None:
            self.assertEqual(len(pdf31), 1)
            txt31 = ' '.join(pdf31)
            self._assert_sin_errores_formula(txt31, 'FS-FOR-031')
            self.assertIn('2026', txt31)
            self.assertIn('OCTUBRE', txt31)

        # 3) FS-FOR-006: las 11 categorías exactas, merges A31:C31/E31:F31, fit=1 y Anexo
        casos_006 = [
            ('Fruver', '2', '2', '2', '2', '2', 'Cantidades solicitadas', 10, 100),
            ('Carnicos', '2', '2', '2', '2', '2', 'Cantidades solicitadas', 10, 100),
            ('Lacteos y embutidos', '2', '2', '2', '2', '2', 'Cantidades solicitadas', 10, 100),
            ('Panaderia y Pasteleria', '2', '2', '2', '2', '2', 'Cantidades solicitadas', 10, 100),
            ('Viveres', '2', '2', '2', '2', '2', 'Cantidades solicitadas', 10, 100),
            ('Desechable', '2', '2', '2', '2', '2', 'Cantidades solicitadas', 10, 100),
            ('Confiteria y Bebidas', '2', '2', '2', '2', '2', 'Cantidades solicitadas', 10, 100),
            ('Papeleria', '2', '2', '2', '2', '-', 'Cantidades solicitadas', 8, 100),
            ('Provision de ambiente para las operaciones', '2', '2', '2', '2', '-', 'Cantidades solicitadas', 8, 100),
            ('Servicio de compras de PTH', '2', '2', '2', '2', '-', 'Cantidades solicitadas', 8, 100),
            ('Provision de Infraestructura', '2', '0', '-', '-', '-', 'Plazos de entrega', 4, 50),
        ]
        for cat, c1, c2, c3, c4, c5, esp_a12, esp_g17, esp_d20 in casos_006:
            _, x6, p6 = self._crear_y_exportar_lote('FS-FOR-006', {
                'razon_social': f'Proveedor {cat}',
                'rif': 'J-30312318-0',
                'categoria': cat,
                'criterio_1': c1,
                'criterio_2': c2,
                'criterio_3': c3,
                'criterio_4': c4,
                'criterio_5': c5,
                'observaciones': 'Sin novedades relevantes.',
                'evaluador_nombre': 'Karem Torrealba',
                'evaluador_firma': 'KT',
                'fecha_evaluacion': '2026-11-28',
            })
            wb6 = openpyxl.load_workbook(BytesIO(x6), data_only=False)
            ws6 = wb6['FS-FOR-006']
            self.assertIn('anexo!A3:B12,2,FALSE', str(ws6['A12'].value))
            self.assertEqual(ws6['D10'].value, cat)
            self.assertEqual(ws6['G30'].value, 'FECHA: 28/11/2026')
            merges6 = {str(m) for m in ws6.merged_cells.ranges}
            self.assertIn('A31:C31', merges6)
            self.assertIn('E31:F31', merges6)
            if c2 == '0':
                self.assertEqual(ws6['H13'].value, 0)
            wb6.close()
            rec6 = self._libreoffice_recalcular_xlsx(x6)
            if rec6 is not None:
                wb6r = openpyxl.load_workbook(BytesIO(rec6), data_only=True)
                ws6r = wb6r['FS-FOR-006']
                self.assertEqual(ws6r['A12'].value, esp_a12, f'{cat} A12')
                self.assertEqual(ws6r['G17'].value, esp_g17, f'{cat} G17')
                self.assertEqual(float(ws6r['D20'].value), float(esp_d20), f'{cat} D20')
                self.assertNotIn('#N/A', str(ws6r['A20'].value), f'{cat} A20')
                self.assertNotIn('#N/A', str(ws6r['F20'].value), f'{cat} F20')
                wb6r.close()
            wb6p = openpyxl.load_workbook(BytesIO(p6), data_only=False)
            self.assertEqual(str(wb6p['FS-FOR-006'].print_area), "'FS-FOR-006'!$A$1:$H$32")
            self.assertEqual(wb6p['anexo'].sheet_state, 'hidden')
            wb6p.close()
            if cat in ('Carnicos', 'Desechable', 'Papeleria', 'Provision de Infraestructura'):
                pdf6 = self._libreoffice_pdf_texto(p6)
                if pdf6 is not None:
                    self.assertEqual(len(pdf6), 1, f'FS-FOR-006 {cat} excedió 1 página')
                    txt6 = ' '.join(pdf6)
                    self._assert_sin_errores_formula(txt6, f'FS-FOR-006 {cat}')
                    self.assertIn(cat, txt6)

        # FS-FOR-006 caso largo en observaciones -> pág. 1 formulario + pág. 2 Anexo
        obs_larga = ' '.join(['Seguimiento detallado de calidad y entregas.'] * 25)
        _, x6_anx, p6_anx = self._crear_y_exportar_lote('FS-FOR-006', {
            'razon_social': 'Proveedor Anexo SA',
            'rif': 'J-30312318-0',
            'categoria': 'Carnicos',
            'criterio_1': '2', 'criterio_2': '2', 'criterio_3': '2',
            'criterio_4': '2', 'criterio_5': '2',
            'observaciones': obs_larga,
            'evaluador_nombre': 'Karem Torrealba',
            'fecha_evaluacion': '2026-11-28',
        })
        wb6a = openpyxl.load_workbook(BytesIO(x6_anx), data_only=False)
        self.assertIn('FS-FOR-006 (Anexo)', wb6a.sheetnames)
        self.assertIn('ver anexo', str(wb6a['FS-FOR-006']['A23'].value))
        wb6a.close()
        pdf6_anx = self._libreoffice_pdf_texto(p6_anx)
        if pdf6_anx is not None:
            self.assertEqual(len(pdf6_anx), 2)
            self._assert_sin_errores_formula(' '.join(pdf6_anx), 'FS-FOR-006 anexo')

        # 4) FS-FOR-008: totales H20/G42/H43/G44, fit=1 (1 pág.) y bloque A48:H53 con anexo limpio
        _, x8, p8 = self._crear_y_exportar_lote('FS-FOR-008', {
            'fecha': '2026-11-28',
            'num_presupuesto': 'PRE-2026-01',
            'codigo_cliente': 'CL-10',
            'cliente': 'Clinica Táchira',
            'rif_cliente': 'J-00011122-3',
            'correo_cliente': 'compras@ejemplo.com',
            'direccion_cliente': 'Av. Principal',
            'telefono_cliente': '0276-3400000',
            'articulos': json.dumps([
                {'articulo': 'ART-1', 'unidades': '2', 'descripcion': 'Almuerzo Ejecutivo', 'precio': '15.5'},
                {'articulo': 'ART-2', 'unidades': '3', 'descripcion': 'Refrigerio', 'precio': '10'},
            ]),
            'observaciones': 'Validez 15 días hábiles.',
        })
        wb8 = openpyxl.load_workbook(BytesIO(x8), data_only=False)
        ws8 = wb8['FS-FOR-008']
        self.assertEqual(ws8['E9'].value, 'FECHA: 28/11/2026')
        self.assertEqual(ws8['E12'].value, 'Clinica Táchira')
        self.assertEqual(ws8['C20'].value, 'Almuerzo Ejecutivo')
        self.assertIn('Observaciones:', str(ws8['A48'].value))
        wb8.close()
        rec8 = self._libreoffice_recalcular_xlsx(x8)
        if rec8 is not None:
            wb8r = openpyxl.load_workbook(BytesIO(rec8), data_only=True)
            ws8r = wb8r['FS-FOR-008']
            self.assertAlmostEqual(float(ws8r['H20'].value), 31.0, places=2)
            self.assertAlmostEqual(float(ws8r['G42'].value), 61.0, places=2)
            self.assertAlmostEqual(float(ws8r['H43'].value), 9.76, places=2)
            self.assertAlmostEqual(float(ws8r['G44'].value), 70.76, places=2)
            wb8r.close()
        pdf8 = self._libreoffice_pdf_texto(p8)
        if pdf8 is not None:
            self.assertEqual(len(pdf8), 1)
            txt8 = ' '.join(pdf8)
            self._assert_sin_errores_formula(txt8, 'FS-FOR-008')
            self.assertIn('Clinica Táchira', txt8)

        _, x8_anx, p8_anx = self._crear_y_exportar_lote('FS-FOR-008', {
            'fecha': '2026-11-28',
            'num_presupuesto': 'PRE-2026-02',
            'cliente': 'Clinica Táchira',
            'articulos': json.dumps([
                {'articulo': 'ART-1', 'unidades': '1', 'descripcion': 'Servicio', 'precio': '50'},
            ]),
            'observaciones': obs_larga,
        })
        wb8a = openpyxl.load_workbook(BytesIO(x8_anx), data_only=False)
        self.assertIn('FS-FOR-008 (Anexo)', wb8a.sheetnames)
        self.assertLessEqual(wb8a['FS-FOR-008'].row_dimensions[48].height or 15.0, 30.0)
        wb8a.close()
        pdf8_anx = self._libreoffice_pdf_texto(p8_anx)
        if pdf8_anx is not None:
            self.assertEqual(len(pdf8_anx), 2)
            self.assertIn('ver anexo', pdf8_anx[0])
            self.assertIn('Seguimiento detallado', pdf8_anx[1])

        # 5) FS-FOR-009: hoja_datos FS-FOR-009, G23..G34, R47 completa sin cortar "Realizado Por:", 1 pág.
        obs9_multi = '\n'.join(f'Condición logística línea {i}' for i in range(1, 8))
        _, x9, p9 = self._crear_y_exportar_lote('FS-FOR-009', {
            'fecha': '2026-11-28',
            'num_orden': '112026-001',
            'codigo_empresa': 'PR-05',
            'empresa_proveedora': 'Distribuidora Andina',
            'direccion_proveedor': 'Zona Industrial',
            'condiciones_compra': 'Crédito 15 días',
            'productos': json.dumps([
                {'item': '1', 'codigo': 'P-01', 'descripcion': 'Harina Pan', 'cantidad': '4', 'costo_unitario': '25'},
                {'item': '2', 'codigo': 'P-02', 'descripcion': 'Aceite 1L', 'cantidad': '2', 'costo_unitario': '10'},
            ]),
            'observaciones': obs9_multi,
            'realizado_por': 'Ana Ruiz',
            'revisado_por': 'Luis Díaz',
        })
        wb9 = openpyxl.load_workbook(BytesIO(x9), data_only=False)
        ws9 = wb9['FS-FOR-009']
        self.assertEqual(ws9['F10'].value, '28/11/2026')
        self.assertEqual(ws9['C16'].value, 'Distribuidora Andina')
        self.assertEqual(ws9['C23'].value, 'Harina Pan')
        self.assertIsNone(ws9['B31'].value)
        self.assertEqual(ws9['A38'].value, 'Condición logística línea 1')
        self.assertEqual(ws9['A44'].value, 'Condición logística línea 7')
        self.assertEqual(ws9['B47'].value, 'Ana Ruiz')
        self.assertTrue(ws9['A47'].alignment.wrap_text)
        merges9 = {str(m) for m in ws9.merged_cells.ranges}
        self.assertIn('B47:C47', merges9)
        self.assertIn('E47:G47', merges9)
        wb9.close()
        rec9 = self._libreoffice_recalcular_xlsx(x9)
        if rec9 is not None:
            wb9r = openpyxl.load_workbook(BytesIO(rec9), data_only=True)
            ws9r = wb9r['FS-FOR-009']
            self.assertIn(ws9r['C31'].value, (None, ''))
            self.assertAlmostEqual(float(ws9r['G23'].value), 100.0, places=2)
            self.assertAlmostEqual(float(ws9r['G32'].value), 120.0, places=2)
            self.assertAlmostEqual(float(ws9r['G33'].value), 19.2, places=2)
            self.assertAlmostEqual(float(ws9r['G34'].value), 139.2, places=2)
            wb9r.close()
        wb9p = openpyxl.load_workbook(BytesIO(p9), data_only=False)
        self.assertEqual(wb9p.active.title, 'FS-FOR-009')
        self.assertEqual(wb9p['FS-IDL-009'].sheet_state, 'hidden')
        self.assertEqual(str(wb9p['FS-FOR-009'].print_area), "'FS-FOR-009'!$A$1:$G$47")
        wb9p.close()
        pdf9 = self._libreoffice_pdf_texto(p9)
        if pdf9 is not None:
            self.assertEqual(len(pdf9), 1)
            txt9 = ' '.join(pdf9)
            self._assert_sin_errores_formula(txt9, 'FS-FOR-009')
            self.assertIn('Distribuidora Andina', txt9)
            self.assertNotIn('Realizado PoAna', txt9)
            self.assertIn('Por:', txt9)
            self.assertIn('Ana Ruiz', txt9)
            self.assertIn('Luis Díaz', txt9)

        # 6) FS-FOR-019: limpia #REF! en C14/C16, boleta única A1:G29, F21/G22 y merges A29:C29/D29:G29
        _, x19, p19 = self._crear_y_exportar_lote('FS-FOR-019', {
            'fecha': '2026-11-28',
            'num_requisicion': 'REQ-010',
            'unidad_solicitante': 'Fuente de Soda',
            'persona_entrega': 'Carlos Méndez',
            'insumos': json.dumps([
                {'item': '1', 'codigo': 'LIM-1', 'descripcion': 'Desinfectante 5L', 'cantidad': '2', 'entregado': 'SI'},
                {'item': '2', 'codigo': 'LIM-2', 'descripcion': 'Guantes talla M', 'cantidad': '5', 'entregado': 'NO'},
            ]),
            'fecha_autorizado': '2026-11-28',
            'fecha_entregado': '2026-11-29',
        })
        wb19 = openpyxl.load_workbook(BytesIO(x19), data_only=False)
        ws19 = wb19['FS-FOR-019']
        self.assertEqual(ws19['C14'].value, 'Fuente de Soda')
        self.assertEqual(ws19['C16'].value, 'Carlos Méndez')
        self.assertEqual(ws19['C21'].value, 'Desinfectante 5L')
        self.assertEqual(ws19['F21'].value, 'X')
        self.assertIsNone(ws19['G21'].value)
        self.assertEqual(ws19['G22'].value, 'X')
        self.assertEqual(ws19['A29'].value, 'Fecha: 28/11/2026')
        self.assertEqual(ws19['D29'].value, 'Fecha: 29/11/2026')
        merges19 = {str(m) for m in ws19.merged_cells.ranges}
        self.assertIn('A29:C29', merges19)
        self.assertIn('D29:G29', merges19)
        wb19.close()
        wb19p = openpyxl.load_workbook(BytesIO(p19), data_only=False)
        self.assertEqual(str(wb19p['FS-FOR-019'].print_area), "'FS-FOR-019'!$A$1:$G$29")
        self.assertEqual(wb19p['FS-IDL-019'].sheet_state, 'hidden')
        wb19p.close()
        pdf19 = self._libreoffice_pdf_texto(p19)
        if pdf19 is not None:
            self.assertEqual(len(pdf19), 1)
            txt19 = ' '.join(pdf19)
            self._assert_sin_errores_formula(txt19, 'FS-FOR-019')
            self.assertIn('Fuente de Soda', txt19)
            self.assertIn('Desinfectante 5L', txt19)
            self.assertIn('Fecha: 28/11/2026', txt19)


@unittest.skipUnless(_REAL_DOC_DIR, 'Carpeta documentacion/ no disponible')
@override_settings(MEDIA_ROOT=TEST_MEDIA)
class Lote6DigitalizacionYRoundTripTest(_BaseLoteDigitalMixin):
    CODIGOS_LOTE6 = (
        'FS-FOR-011', 'FS-FOR-012', 'FS-FOR-013',
        'FS-FOR-015', 'FS-FOR-017', 'FS-FOR-018',
    )

    def test_digitalizar_lote6_idempotente_y_catalogo_final_26(self):
        self.assertEqual(len(DEFINICIONES_DIGITALES), 26)
        self.assertEqual(
            sum(1 for d in DEFINICIONES_DIGITALES.values() if d.get('lote') == 6),
            6,
        )
        self._cargar_reales(self.CODIGOS_LOTE6)
        call_command('digitalizar_formatos_oficiales', lote=6, verbosity=0)
        self.assertEqual(
            Formato.objects.filter(codigo__in=self.CODIGOS_LOTE6, modo_registro='hibrido').count(),
            6,
        )
        from io import StringIO
        out = StringIO()
        call_command('digitalizar_formatos_oficiales', lote=6, stdout=out)
        self.assertIn('0 digitalizados, 0 conservados (solo modo), 6 omitidos', out.getvalue())

    def test_validaciones_negativas_lote6(self):
        self._cargar_reales(self.CODIGOS_LOTE6)
        call_command('digitalizar_formatos_oficiales', lote=6, verbosity=0)

        fmt11 = Formato.objects.get(codigo='FS-FOR-011')
        _, err11 = validar_respuestas(fmt11, {
            'campo_area': 'Despensa',
            'campo_turno': 'Mañana',
            'campo_mes_temp': 'Marzo',
            'campo_temp_registros': json.dumps([
                {'dia': '5', 'banda': '20'},
                {'dia': '5', 'banda': '25'},
                {'dia': '32', 'banda': '99'},
                {'dia': '0', 'banda': '25'},
                {'dia': '-1', 'banda': '20'},
                {'dia': '7', 'banda': ''},
            ]),
            'campo_mes_hum': 'Marzo',
            'campo_hum_registros': json.dumps([{'dia': '1', 'banda': '60'}]),
        })
        self.assertTrue(any('repetido' in e.lower() for e in err11), err11)
        self.assertTrue(any('fila 3' in e and '1 y 31' in e for e in err11), err11)
        self.assertTrue(any('fila 3' in e and '99' in e for e in err11), err11)
        self.assertTrue(any('fila 4' in e and '1 y 31' in e for e in err11), err11)
        self.assertTrue(any('fila 5' in e and '1 y 31' in e for e in err11), err11)
        self.assertTrue(any('fila 6' in e and 'día y valor' in e for e in err11), err11)

        fmt15 = Formato.objects.get(codigo='FS-FOR-015')
        _, err15 = validar_respuestas(fmt15, {
            'campo_fecha': '2026-11-28',
            'campo_items': json.dumps([{'codigo': f'C{i}'} for i in range(97)]),
            'campo_solicitado_por': 'Ana',
        })
        self.assertTrue(any('96' in e for e in err15), err15)

        fmt17 = Formato.objects.get(codigo='FS-FOR-017')
        _, err17 = validar_respuestas(fmt17, {
            'campo_fecha': '2026-11-28',
            'campo_area': 'LONCHERIA',
            'campo_conteo': json.dumps([
                {'codigo': 'A1', 'descripcion': 'Arepa', 'manana_conteo': '-2'},
            ]),
        })
        self.assertTrue(any('Mañana Conteo' in e for e in err17), err17)

        # Diferencias en FS-FOR-017 SÍ aceptan números negativos
        _, ok17 = validar_respuestas(fmt17, {
            'campo_fecha': '2026-11-28',
            'campo_area': 'LONCHERIA',
            'campo_conteo': json.dumps([
                {'codigo': 'A1', 'descripcion': 'Arepa', 'manana_diferencia': '-2.5', 'cierre_diferencia': '-1'},
            ]),
        })
        self.assertEqual(ok17, [], ok17)

        fmt18 = Formato.objects.get(codigo='FS-FOR-018')
        _, err18 = validar_respuestas(fmt18, {
            'campo_fecha': '2026-11-28',
            'campo_area': 'COCINA_INVALIDA',
            'campo_existencias': json.dumps([{'codigo': 'C1', 'descripcion': 'Croqueta'}]),
        })
        self.assertTrue(any('Área' in e for e in err18), err18)

    def test_roundtrip_xlsx_y_pdf_reales_lote6(self):
        import zipfile
        self._cargar_reales(self.CODIGOS_LOTE6)
        call_command('digitalizar_formatos_oficiales', lote=6, verbosity=0)

        # 1) FS-FOR-011: matriz temperatura + humedad, Q10/Q23 limpios (sin 'Enero ') y TURNO
        _, x11, p11 = self._crear_y_exportar_lote('FS-FOR-011', {
            'area': 'Despensa',
            'turno': 'Mañana',
            'mes_temp': 'Marzo',
            'temp_registros': json.dumps([
                {'dia': '1', 'banda': '25'},
                {'dia': '15', 'banda': '20'},
            ]),
            'mes_hum': 'Marzo',
            'hum_registros': json.dumps([
                {'dia': '1', 'banda': '60'},
                {'dia': '15', 'banda': '55'},
            ]),
        })
        wb11 = openpyxl.load_workbook(BytesIO(x11), data_only=False)
        ws11 = wb11['FS-FOR-011']
        self.assertEqual(ws11['B8'].value, 'Despensa')
        self.assertEqual(ws11['A9'].value, 'TURNO: Mañana')
        self.assertEqual(ws11['Q10'].value, 'Marzo')
        self.assertEqual(ws11['Q23'].value, 'Marzo')
        self.assertEqual(ws11['B15'].value, '•')   # dia 1 (col B), 25 (fila 15)
        self.assertEqual(ws11['P16'].value, '•')   # dia 15 (col P), 20 (fila 16)
        self.assertEqual(ws11['B29'].value, '•')   # dia 1 (col B), 60 (fila 29)
        self.assertEqual(ws11['P30'].value, '•')   # dia 15 (col P), 55 (fila 30)
        wb11.close()
        pdf11 = self._libreoffice_pdf_texto(p11)
        if pdf11 is not None:
            self.assertEqual(len(pdf11), 1)
            txt11 = ' '.join(pdf11)
            self._assert_sin_errores_formula(txt11, 'FS-FOR-011')
            self.assertIn('Despensa', txt11)
            self.assertIn('TURNO: Mañana', txt11)
            self.assertNotIn('Enero Marzo', txt11)

        # 2) FS-FOR-012: Refrigerador B8:F8, Turno 1 + Turno 2 (filas 12..19 y 26..33)
        _, x12, p12 = self._crear_y_exportar_lote('FS-FOR-012', {
            'refrigerador': 'Refrigerador 2',
            'turno_1': 'Mañana',
            'mes_1': 'Abril',
            'registros_1': json.dumps([{'dia': '2', 'banda': '4°'}]),
            'turno_2': 'Tarde',
            'mes_2': 'Abril',
            'registros_2': json.dumps([{'dia': '2', 'banda': '2°'}]),
        })
        wb12 = openpyxl.load_workbook(BytesIO(x12), data_only=False)
        ws12 = wb12['FS-FOR-012']
        self.assertEqual(ws12['B8'].value, 'Refrigerador 2')
        self.assertEqual(ws12['A9'].value, 'TURNO: Mañana')
        self.assertEqual(ws12['A22'].value, 'TURNO: Tarde')
        self.assertEqual(ws12['Q10'].value, 'Abril')
        self.assertEqual(ws12['Q24'].value, 'Abril')
        self.assertEqual(ws12['C16'].value, '•')   # dia 2 (C), 4° (fila 16)
        self.assertEqual(ws12['C31'].value, '•')   # dia 2 (C), 2° (fila 31)
        wb12.close()
        pdf12 = self._libreoffice_pdf_texto(p12)
        if pdf12 is not None:
            self.assertEqual(len(pdf12), 1)
            txt12 = ' '.join(pdf12)
            self._assert_sin_errores_formula(txt12, 'FS-FOR-012')
            self.assertIn('Refrigerador 2', txt12)
            self.assertNotIn('Enero Abril', txt12)

        # Turno 2 vacío en FS-FOR-012 debe limpiar Q24 ('Enero')
        _, x12_sin_t2, _ = self._crear_y_exportar_lote('FS-FOR-012', {
            'refrigerador': 'Refrigerador 1',
            'turno_1': 'Mañana',
            'mes_1': 'Junio',
            'registros_1': json.dumps([{'dia': '1', 'banda': '4°'}]),
        })
        wb12_sin_t2 = openpyxl.load_workbook(BytesIO(x12_sin_t2), data_only=False)
        self.assertEqual(wb12_sin_t2['FS-FOR-012']['Q10'].value, 'Junio')
        self.assertIsNone(wb12_sin_t2['FS-FOR-012']['Q24'].value)
        wb12_sin_t2.close()

        # 3) FS-FOR-013: Congelador B8:F8, (-15°C) y (-20°C) en Turno 1/Turno 2
        _, x13, p13 = self._crear_y_exportar_lote('FS-FOR-013', {
            'congelador': 'Congelador 1',
            'turno_1': 'Mañana',
            'mes_1': 'Mayo',
            'registros_1': json.dumps([{'dia': '3', 'banda': '(-15°C)'}]),
            'turno_2': 'Tarde',
            'mes_2': 'Mayo',
            'registros_2': json.dumps([{'dia': '3', 'banda': '(-20°C)'}]),
        })
        wb13 = openpyxl.load_workbook(BytesIO(x13), data_only=False)
        ws13 = wb13['FS-FOR-013']
        self.assertEqual(ws13['B8'].value, 'Congelador 1')
        self.assertEqual(ws13['A9'].value, 'TURNO: Mañana')
        self.assertEqual(ws13['A23'].value, 'TURNO: Tarde')
        self.assertEqual(ws13['Q10'].value, 'Mayo')
        self.assertEqual(ws13['Q24'].value, 'Mayo')
        self.assertEqual(ws13['D16'].value, '•')   # dia 3 (D), (-15°C) (fila 16)
        self.assertEqual(ws13['D31'].value, '•')   # dia 3 (D), (-20°C) (fila 31)
        wb13.close()
        pdf13 = self._libreoffice_pdf_texto(p13)
        if pdf13 is not None:
            self.assertEqual(len(pdf13), 1)
            txt13 = ' '.join(pdf13)
            self._assert_sin_errores_formula(txt13, 'FS-FOR-013')
            self.assertIn('Congelador 1', txt13)

        # 4) FS-FOR-015: 50 filas en bloques_columnas (A11:D58 y F11:I12), limpia VLOOKUP
        items_50 = [
            {
                'codigo': f'INS-{i:03d}',
                'descripcion': f'Insumo {i}',
                'stock': '10 und',
                'cantidad': str(i),
            }
            for i in range(1, 51)
        ]
        _, x15, p15 = self._crear_y_exportar_lote('FS-FOR-015', {
            'fecha': '2026-11-28',
            'items': json.dumps(items_50),
            'solicitado_por': 'Ana Ruiz',
            'recibido_por': 'Pedro Gómez',
        })
        wb15 = openpyxl.load_workbook(BytesIO(x15), data_only=False)
        ws15 = wb15['FS-FOR-015']
        self.assertEqual(ws15['B8'].value, '28/11/2026')
        self.assertEqual(ws15['A11'].value, 'INS-001')
        self.assertEqual(ws15['B11'].value, 'Insumo 1')
        self.assertEqual(ws15['A58'].value, 'INS-048')
        self.assertEqual(ws15['B58'].value, 'Insumo 48')
        self.assertEqual(ws15['F11'].value, 'INS-049')
        self.assertEqual(ws15['G11'].value, 'Insumo 49')
        self.assertEqual(ws15['F12'].value, 'INS-050')
        self.assertEqual(ws15['I12'].value, 50)
        self.assertIsNone(ws15['G13'].value)
        self.assertEqual(ws15['A65'].value, 'Ana Ruiz')
        self.assertEqual(ws15['F65'].value, 'Pedro Gómez')
        wb15.close()
        with zipfile.ZipFile(BytesIO(x15)) as z15:
            self.assertNotIn('xl/calcChain.xml', set(z15.namelist()))
        pdf15 = self._libreoffice_pdf_texto(p15)
        if pdf15 is not None:
            self.assertEqual(len(pdf15), 1)
            txt15 = ' '.join(pdf15)
            self._assert_sin_errores_formula(txt15, 'FS-FOR-015')
            self.assertIn('INS-050', txt15)
            self.assertIn('Ana Ruiz', txt15)

        # FS-FOR-015 al tope de 96 ítems con texto envuelto cabe en 1 página PDF
        items_96 = [
            {
                'codigo': f'INS-{i:03d}',
                'descripcion': (
                    'Descripción extensa con wrap ' if i in (1, 96) else 'Insumo '
                ) + str(i),
                'stock': '10 und',
                'cantidad': str(i),
            }
            for i in range(1, 97)
        ]
        _, x15_96, p15_96 = self._crear_y_exportar_lote('FS-FOR-015', {
            'fecha': '2026-11-28',
            'items': json.dumps(items_96),
            'solicitado_por': 'Ana Ruiz',
            'recibido_por': 'Pedro Gómez',
        })
        wb15_96 = openpyxl.load_workbook(BytesIO(x15_96), data_only=False)
        ws15_96 = wb15_96['FS-FOR-015']
        self.assertEqual(ws15_96['F58'].value, 'INS-096')
        self.assertEqual(ws15_96['I58'].value, 96)
        wb15_96.close()
        pdf15_96 = self._libreoffice_pdf_texto(p15_96)
        if pdf15_96 is not None:
            self.assertEqual(len(pdf15_96), 1)
            txt15_96 = ' '.join(pdf15_96)
            self._assert_sin_errores_formula(txt15_96, 'FS-FOR-015 (96)')
            self.assertIn('INS-096', txt15_96)
            self.assertIn('Ana Ruiz', txt15_96)

        # 5) FS-FOR-017: hoja secundaria 'FS-FOR-017', negativos E/H/K y OBSERVACIONES A35:K37
        _, x17, p17 = self._crear_y_exportar_lote('FS-FOR-017', {
            'fecha': '2026-11-28',
            'area': 'LONCHERIA',
            'conteo': json.dumps([
                {
                    'codigo': 'P-01',
                    'descripcion': 'Arepa Integral',
                    'manana_conteo': '10',
                    'manana_sistema': '13',
                    'manana_diferencia': '-3',
                    'cierre_conteo': '8.5',
                    'cierre_sistema': '10',
                    'cierre_diferencia': '-1.5',
                },
            ]),
            'observaciones': 'Merma línea 1.\nReposición verificada.\nCierre conforme.',
            'cargo_manana': 'Cajero',
            'firma_manana': 'JP',
            'cargo_verificador': 'Supervisor',
            'firma_verificador': 'KT',
        })
        wb17 = openpyxl.load_workbook(BytesIO(x17), data_only=False)
        ws17 = wb17['FS-FOR-017']
        self.assertEqual(ws17['B8'].value, '28/11/2026')
        self.assertEqual(ws17['I8'].value, 'LONCHERIA')
        self.assertEqual(ws17['E12'].value, -3)
        self.assertEqual(ws17['K12'].value, -1.5)
        self.assertEqual(ws17['A35'].value, 'OBSERVACIONES: Merma línea 1.')
        self.assertEqual(ws17['A36'].value, 'Reposición verificada.')
        self.assertEqual(ws17['A37'].value, 'Cierre conforme.')
        self.assertEqual(ws17['D40'].value, 'Cajero')
        self.assertEqual(ws17['J45'].value, 'Supervisor')
        wb17.close()
        wb17p = openpyxl.load_workbook(BytesIO(p17), data_only=False)
        self.assertEqual(wb17p.active.title, 'FS-FOR-017')
        self.assertEqual(wb17p['FS-IDL-017'].sheet_state, 'hidden')
        wb17p.close()
        pdf17 = self._libreoffice_pdf_texto(p17)
        if pdf17 is not None:
            self.assertEqual(len(pdf17), 1)
            txt17 = ' '.join(pdf17)
            self._assert_sin_errores_formula(txt17, 'FS-FOR-017')
            self.assertIn('Arepa Integral', txt17)
            self.assertIn('Cierre conforme.', txt17)
            self.assertIn('-3', txt17)

        # 6) FS-FOR-018: I8='CAJA' sobrescribe LONCHERIA, salta col G, wrap en firmas/rótulos y Print_Area A1:J57
        _, x18, p18 = self._crear_y_exportar_lote('FS-FOR-018', {
            'fecha': '2026-11-28',
            'area': 'CAJA',
            'existencias': json.dumps([
                {
                    'codigo': 'PR-10',
                    'descripcion': 'Croqueta 100 gr',
                    'stock': '5 und',
                    'manana_inicial': '5',
                    'manana_reposicion': '10',
                    'manana_final': '3',
                    'tarde_inicial': '3',
                    'tarde_reposicion': '4',
                    'tarde_final': '2',
                },
            ]),
            'traslado_manana': 'TR-001',
            'consumo_manana': 'CS-002',
            'cargo_tarde': 'Coordinador General de Operaciones',
            'firma_tarde': 'María Alejandra Torrealba Gómez',
        })
        wb18 = openpyxl.load_workbook(BytesIO(x18), data_only=False)
        ws18 = wb18['FS-FOR-018']
        self.assertEqual(ws18['B8'].value, '28/11/2026')
        self.assertEqual(ws18['I8'].value, 'CAJA')
        self.assertEqual(ws18['D12'].value, 5)
        self.assertIsNone(ws18['G12'].value)
        self.assertEqual(ws18['H12'].value, 3)
        self.assertEqual(ws18['J12'].value, 2)
        self.assertEqual(ws18['E52'].value, 'TR-001')
        self.assertEqual(ws18['I56'].value, 'Coordinador General de Operaciones')
        self.assertEqual(ws18['I57'].value, 'María Alejandra Torrealba Gómez')
        wb18.close()
        wb18p = openpyxl.load_workbook(BytesIO(p18), data_only=False)
        self.assertEqual(str(wb18p['FS-FOR-018'].print_area), "'FS-FOR-018'!$A$1:$J$57")
        self.assertEqual(wb18p['FS-IDL-018'].sheet_state, 'hidden')
        wb18p.close()
        pdf18 = self._libreoffice_pdf_texto(p18)
        if pdf18 is not None:
            self.assertEqual(len(pdf18), 1)
            txt18 = ' '.join(pdf18)
            self._assert_sin_errores_formula(txt18, 'FS-FOR-018')
            self.assertIn('CAJA', txt18)
            self.assertIn('Croqueta 100 gr', txt18)
            self.assertIn('N° de Traslado:', txt18)
            self.assertIn('N° de Consumo:', txt18)
            self.assertIn('TR-001', txt18)
            self.assertIn('CS-002', txt18)
            self.assertIn('Coordinador General de Operaciones', txt18)
            self.assertIn('María Alejandra Torrealba Gómez', txt18)


@override_settings(MEDIA_ROOT=TEST_MEDIA)
class ValidadoresCamposYMatrizNumericaTest(_BaseFase4Test):
    """Pruebas del motor OOP de validación, sugerencias recientes y matriz dual."""

    def _crear_matriz_temp_y_congelador(self):
        fmt_t = self._crear_formato_con_xlsx(
            'FS-FOR-011',
            lambda ws: ws.__setitem__('B15', 'viejo'),
            modo='hibrido',
            departamento=self.depto_fs,
        )
        fmt_t.nombre = 'Control Temperatura Almacenamiento'
        fmt_t.save(update_fields=['nombre'])
        aplicar_estructura_digital(fmt_t, DEFINICIONES_DIGITALES['FS-FOR-011'])

        fmt_c = self._crear_formato_con_xlsx(
            'FS-FOR-013',
            lambda ws: ws.__setitem__('E17', 'viejo'),
            modo='hibrido',
            departamento=self.depto_fs,
        )
        fmt_c.nombre = 'Control Congelador'
        fmt_c.save(update_fields=['nombre'])
        aplicar_estructura_digital(fmt_c, DEFINICIONES_DIGITALES['FS-FOR-013'])
        return fmt_t, fmt_c

    def test_motor_oop_registro_y_validador_numerico(self):
        self.assertIsInstance(REGISTRO_VALIDADORES.obtener('numero'), ValidadorNumerico)
        self.assertEqual(str(extraer_numero_banda('(-20°C)')), '-20')
        self.assertEqual(str(extraer_numero_banda('12°')), '12')

        val_num = ValidadorNumerico(solo_entero=False)
        ctx = ContextoValidacion(etiqueta='Temperatura', fila=1, es_columna=True)
        defin = {
            'tipo': 'numero',
            'min_valor': -30,
            'max_valor': 5,
            'permitir_negativos': True,
            'etiquetas_permitidas': ['5°C', '0°C', '(-20°C)', '(-30°C)'],
        }
        v_ok, e_ok = val_num.validar_valor('-18,5', defin, ctx)
        self.assertEqual(e_ok, [])
        self.assertEqual(v_ok, -18.5)

        v_leg, e_leg = val_num.validar_valor('(-20°C)', defin, ctx)
        self.assertEqual(e_leg, [])
        self.assertEqual(v_leg, '(-20°C)')

        for malo in ('abc', '20grados', 'NaN', 'Infinity', '99', '-40'):
            _, errs = val_num.validar_valor(malo, defin, ctx)
            self.assertTrue(errs, f'Debió rechazar {malo!r}')

    def test_matriz_manual_numerica_y_exportacion_dual_punto_y_valor(self):
        fmt_t, fmt_c = self._crear_matriz_temp_y_congelador()

        # 1) Valores intermedios manuales válidos y valores fuera de rango / texto rechazados
        _, errs_bad = validar_respuestas(fmt_t, {
            'campo_area': 'Despensa',
            'campo_turno': 'Mañana',
            'campo_mes_temp': 'Marzo',
            'campo_temp_registros': json.dumps([
                {'dia': '1', 'banda': '99'},
                {'dia': '2', 'banda': 'tibio'},
            ]),
            'campo_mes_hum': 'Marzo',
            'campo_hum_registros': json.dumps([{'dia': '1', 'banda': '60'}]),
        })
        self.assertTrue(any('fila 1' in e and '99' in e for e in errs_bad), errs_bad)
        self.assertTrue(any('fila 2' in e and 'tibio' in e for e in errs_bad), errs_bad)

        # 2) Modo 'punto' (default): mapea 22.5 -> banda más cercana 25 (fila 15) y 21 -> 20 (fila 16)
        resp_punto, errs_p = validar_respuestas(fmt_t, {
            'campo_area': 'Despensa',
            'campo_turno': 'Mañana',
            'campo_mes_temp': 'Marzo',
            'campo_temp_registros': json.dumps([
                {'dia': '1', 'banda': '22.5'},
                {'dia': '2', 'banda': '21'},
            ]),
            'campo_mes_hum': 'Marzo',
            'campo_hum_registros': json.dumps([{'dia': '1', 'banda': '57.5'}]),
        })
        self.assertEqual(errs_p, [])
        self.assertNotIn('temp_registros__modo_excel', resp_punto)
        wb_p = openpyxl.load_workbook(BytesIO(exportar_xlsx_formato(fmt_t, resp_punto)))
        ws_p = wb_p['FS-FOR-011'] if 'FS-FOR-011' in wb_p.sheetnames else wb_p.active
        self.assertEqual(ws_p['B15'].value, '•')   # dia 1, 22.5 -> fila 15 (banda 25)
        self.assertEqual(ws_p['C16'].value, '•')   # dia 2, 21 -> fila 16 (banda 20)
        wb_p.close()

        # 3) Modo 'valor': escribe el número exacto en la celda de la banda más cercana
        resp_val, errs_v = validar_respuestas(fmt_t, {
            'campo_area': 'Despensa',
            'campo_turno': 'Mañana',
            'campo_mes_temp': 'Marzo',
            'campo_temp_registros__modo_excel': 'valor',
            'campo_temp_registros': json.dumps([
                {'dia': '1', 'banda': '22.5'},
                {'dia': '2', 'banda': '21'},
            ]),
            'campo_mes_hum': 'Marzo',
            'campo_hum_registros__modo_excel': 'valor',
            'campo_hum_registros': json.dumps([{'dia': '1', 'banda': '57.5'}]),
        })
        self.assertEqual(errs_v, [])
        self.assertEqual(resp_val.get('temp_registros__modo_excel'), 'valor')
        wb_v = openpyxl.load_workbook(BytesIO(exportar_xlsx_formato(fmt_t, resp_val)))
        ws_v = wb_v['FS-FOR-011'] if 'FS-FOR-011' in wb_v.sheetnames else wb_v.active
        self.assertEqual(ws_v['B15'].value, 22.5)
        self.assertEqual(ws_v['C16'].value, 21)
        wb_v.close()

        # 4) Negativos en FS-FOR-013 (congelador): -18.5 -> fila 17 ((-20°C)) en día 4 (col E)
        resp_c, errs_c = validar_respuestas(fmt_c, {
            'campo_congelador': 'Congelador 1',
            'campo_turno_1': 'Mañana',
            'campo_mes_1': 'Abril',
            'campo_registros_1': json.dumps([
                {'dia': '4', 'banda': '-18.5'},
                {'dia': '5', 'banda': '(-15°C)'},
            ]),
        })
        self.assertEqual(errs_c, [])
        wb_c = openpyxl.load_workbook(BytesIO(exportar_xlsx_formato(fmt_c, resp_c)))
        ws_c = wb_c['FS-FOR-013'] if 'FS-FOR-013' in wb_c.sheetnames else wb_c.active
        self.assertEqual(ws_c['E17'].value, '•')   # dia 4 (E), -18.5 -> fila 17 (-20°C)
        self.assertEqual(ws_c['F16'].value, '•')   # dia 5 (F), (-15°C) -> fila 16
        wb_c.close()

    def test_sugerencias_recientes_aislamiento_y_vista_web(self):
        fmt_t, _ = self._crear_matriz_temp_y_congelador()
        otro_user = User.objects.create(
            username='otro_snd', password=make_password('testpass123'),
            first_name='Otro', last_name='Usuario',
        )
        PerfilUsuario.objects.create(
            usuario=otro_user, rol='trabajador',
            grupo_ldap='doc_trabajadores', departamento=self.depto_snd,
        )

        # Registro creado por otro_user en formato departamental FS (no visible para user_fs)
        RegistroFormato.objects.create(
            formato=fmt_t,
            formato_codigo=fmt_t.codigo,
            formato_version=fmt_t.version,
            formato_edicion=fmt_t.edicion,
            titulo='Lectura privada ajena',
            contexto_tipo='operativo',
            contexto_id=fmt_t.codigo,
            responsable=otro_user,
            respuestas={
                'temp_registros': [{'dia': '1', 'banda': 37.5}],
            },
        )
        # Registro propio de user_fs sí debe aparecer
        RegistroFormato.objects.create(
            formato=fmt_t,
            formato_codigo=fmt_t.codigo,
            formato_version=fmt_t.version,
            formato_edicion=fmt_t.edicion,
            titulo='Lectura propia FS',
            contexto_tipo='operativo',
            contexto_id=fmt_t.codigo,
            responsable=self.user_fs,
            respuestas={
                'temp_registros': [
                    {'dia': '1', 'banda': 22.5},
                    {'dia': '2', 'banda': 24},
                ],
                'hum_registros': [{'dia': '1', 'banda': 58}],
            },
        )

        sugs_fs = sugerencias_recientes_formato(fmt_t, self.user_fs)
        temps_fs = sugs_fs.get('temp_registros', {}).get('banda', [])
        self.assertIn('24', temps_fs)
        self.assertIn('22.5', temps_fs)
        self.assertNotIn('37.5', temps_fs)

        # La vista registro_crear y registro_editar exponen combobox, sugerencias y modo Excel
        self.client.force_login(self.user_fs)
        url_nuevo = reverse('documentos:registro_crear') + f'?formato={fmt_t.pk}'
        resp_get = self.client.get(url_nuevo)
        self.assertEqual(resp_get.status_code, 200)
        self.assertContains(resp_get, 'formato_dinamico.js')
        self.assertContains(resp_get, 'campo_temp_registros__modo_excel')
        self.assertContains(resp_get, '"sugerencias_recientes": true')
        self.assertContains(resp_get, '"24"')
        self.assertNotContains(resp_get, '"37.5"')

        resp_post = self.client.post(url_nuevo, {
            'formato': str(fmt_t.pk),
            'contexto_tipo': 'operativo',
            'contexto_id': fmt_t.codigo,
            'via_registro': 'web',
            'titulo': 'Control Marzo Diario',
            'fecha': '2026-12-03',
            'campo_area': 'Despensa',
            'campo_turno': 'Mañana',
            'campo_mes_temp': 'Marzo',
            'campo_temp_registros__modo_excel': 'valor',
            'campo_temp_registros': json.dumps([{'dia': '3', 'banda': '22.5'}]),
            'campo_mes_hum': 'Marzo',
            'campo_hum_registros': json.dumps([{'dia': '3', 'banda': '60'}]),
        })
        self.assertEqual(resp_post.status_code, 302)
        creado = RegistroFormato.objects.get(titulo='Control Marzo Diario')
        self.assertEqual(creado.respuestas.get('temp_registros__modo_excel'), 'valor')
        self.assertEqual(creado.respuestas['temp_registros'][0]['banda'], 22.5)

        url_editar = reverse(
            'documentos:registro_editar', kwargs={'registro_uuid': creado.uuid},
        )
        resp_edit = self.client.get(url_editar)
        self.assertEqual(resp_edit.status_code, 200)
        self.assertContains(resp_edit, 'value="valor" checked')

    def test_explicaciones_contextuales_archivos_y_campos(self):
        fmt_t, _ = self._crear_matriz_temp_y_congelador()
        fmt_arch = self._crear_formato_con_xlsx(
            'FS-FOR-991',
            lambda ws: ws.__setitem__('A1', 'Plantilla'),
            modo='archivo',
            departamento=self.depto_fs,
        )

        self.client.force_login(self.user_fs)
        # 1) Formato híbrido: ambas descripciones + tooltips + ayuda de matriz_puntos
        resp_hib = self.client.get(
            reverse('documentos:registro_crear') + f'?formato={fmt_t.pk}',
        )
        self.assertEqual(resp_hib.status_code, 200)
        self.assertContains(resp_hib, 'id="desc-archivo-web"')
        self.assertContains(resp_hib, 'id="desc-archivo-adjunto"')
        self.assertContains(resp_hib, 'PDF, XLSX, XLS, DOC, DOCX, JPG, PNG — Máximo 10MB')
        self.assertContains(resp_hib, 'Nombre breve que identifica este registro')
        self.assertContains(resp_hib, 'Indica el día del mes (1–31)')

        # 2) Formato solo-archivo: hint estricto .xlsx/.pdf desde carga inicial
        resp_arch = self.client.get(
            reverse('documentos:registro_crear') + f'?formato={fmt_arch.pk}',
        )
        self.assertEqual(resp_arch.status_code, 200)
        self.assertContains(resp_arch, 'Solo XLSX o PDF — Máximo 10MB')
        self.assertContains(resp_arch, 'Obligatorio.')

        # 3) Repositorio personal (sin código)
        with override_settings(PERSONAL_DOCS_ENABLED=True):
            resp_pers = self.client.get(
                reverse('documentos:documento_sin_codigo_crear', kwargs={'ambito': 'personal'}),
            )
        self.assertEqual(resp_pers.status_code, 200)
        self.assertContains(resp_pers, 'repositorio personal privado')

        # 4) Vistas administrativas: soporte SGC sin código, plantilla y formato
        self.client.force_login(self.user_admin)
        resp_sgc = self.client.get(
            reverse('documentos:documento_sin_codigo_crear', kwargs={'ambito': 'sgc'}),
        )
        self.assertEqual(resp_sgc.status_code, 200)
        self.assertContains(resp_sgc, 'documento externo o soporte institucional')
        self.assertContains(resp_sgc, 'Código, número de factura, ticket u oficio')

        tipo_doc = TipoDocumento.objects.filter(activo=True).first()
        if tipo_doc is None:
            tipo_doc = TipoDocumento.objects.create(
                key='DPR', nombre='Procedimiento', activo=True,
            )
        resp_tpl = self.client.get(
            reverse('documentos:crear_plantilla', kwargs={'tipo': tipo_doc.key}),
        )
        self.assertEqual(resp_tpl.status_code, 200)
        self.assertContains(resp_tpl, 'formato en blanco (sin datos de un caso particular)')

        resp_fmt = self.client.get(reverse('documentos:formato_crear'))
        self.assertEqual(resp_fmt.status_code, 200)
        self.assertContains(resp_fmt, 'Archivo Excel oficial en blanco (.xlsx)')

    def test_matriz_autoordena_por_dia_y_renderiza_boton_ordenar(self):
        fmt_t, _ = self._crear_matriz_temp_y_congelador()
        resp, errs = validar_respuestas(fmt_t, {
            'campo_area': 'Despensa',
            'campo_turno': 'Mañana',
            'campo_mes_temp': 'Marzo',
            'campo_temp_registros': json.dumps([
                {'dia': '10', 'banda': '25'},
                {'dia': '2', 'banda': '20'},
                {'dia': '5', 'banda': '30'},
            ]),
            'campo_mes_hum': 'Marzo',
            'campo_hum_registros': json.dumps([
                {'dia': '15', 'banda': '60'},
                {'dia': '1', 'banda': '55'},
            ]),
        })
        self.assertEqual(errs, [])
        self.assertEqual([r['dia'] for r in resp['temp_registros']], [2, 5, 10])
        self.assertEqual([r['dia'] for r in resp['hum_registros']], [1, 15])

        wb = openpyxl.load_workbook(BytesIO(exportar_xlsx_formato(fmt_t, resp)))
        ws = wb['FS-FOR-011'] if 'FS-FOR-011' in wb.sheetnames else wb.active
        self.assertEqual(ws['C16'].value, '•')   # dia 2 (col C), 20 (fila 16)
        self.assertEqual(ws['F14'].value, '•')   # dia 5 (col F), 30 (fila 14)
        self.assertEqual(ws['K15'].value, '•')   # dia 10 (col K), 25 (fila 15)
        wb.close()

        self.client.force_login(self.user_fs)
        resp_get = self.client.get(
            reverse('documentos:registro_crear') + f'?formato={fmt_t.pk}',
        )
        self.assertEqual(resp_get.status_code, 200)
        self.assertContains(resp_get, 'tabla-sort-btn')
        self.assertContains(resp_get, 'Ordenar por día')
