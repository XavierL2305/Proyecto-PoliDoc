"""Tests de Fase 1: Hub Operativo de Formularios y Registros (3 niveles).

Cubre visibilidad y compartición entre departamentos, modos digital/archivo/híbrido,
cierre directo sin firma, resolución de aprobador sin Documento, fix de firma con
aprobador vacío, descargas protegidas, correlativo dual Admin/Documento, gestión
nominal de AccesoFormato, navegación del Hub (Niveles 1-3) y Lista Maestra fmt:.
"""
from datetime import date, timedelta
import io
from io import BytesIO
import os
import re
import shutil
import tempfile
from unittest.mock import MagicMock, patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone
import openpyxl

from tests_base import BaseDocumentosTest, MONGO_PATCH_TARGET
from documentos.tests_sgc_utils import crear_plantilla_for_006
from documentos.models import (
    AccesoFormato, CampoFormato, DelegacionJefatura, Documento, Formato,
    RegistroFormato, SeccionFormato,
)
from documentos.services import acceso_formato as svc_acceso
from documentos.services import for_006, registros as svc_reg
from documentos.services.firmas import ErrorFirma, firmar

TEST_MEDIA = tempfile.mkdtemp(prefix='polidoc_media_hub_')


def _xlsx_bytes(texto='Plantilla prueba'):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws['A1'] = texto
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _pdf_bytes():
    return (
        b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n'
    )


@override_settings(MEDIA_ROOT=TEST_MEDIA)
class HubFormatosTestBase(BaseDocumentosTest):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(TEST_MEDIA, ignore_errors=True)
        super().tearDownClass()

    def _crear_formato(self, codigo, *, departamento=None, visibilidad='restringido',
                       modo_registro='digital', frecuencia='evento',
                       requiere_contexto_documento=False,
                       requiere_aprobacion=True, permite_registros=True,
                       documento_procedimiento=None, compartidos=None,
                       con_plantilla=True, campo_requerido=True):
        with patch('documentos.tasks.convertir_formato_a_pdf.delay', return_value=None), \
             patch('documentos.tasks.convertir_formato_a_pdf_sync', return_value=None):
            fmt = Formato.objects.create(
                codigo=codigo,
                nombre=f'Formato {codigo}',
                version='1',
                edicion='1',
                activo=True,
                permite_registros=permite_registros,
                departamento=departamento,
                visibilidad=visibilidad,
                modo_registro=modo_registro,
                frecuencia=frecuencia,
                requiere_contexto_documento=requiere_contexto_documento,
                requiere_aprobacion=requiere_aprobacion,
                documento_procedimiento=documento_procedimiento,
            )
            if con_plantilla:
                fmt.plantilla_xlsx.save(
                    f'{codigo.lower()}.xlsx',
                    SimpleUploadedFile(f'{codigo.lower()}.xlsx', _xlsx_bytes(codigo)),
                    save=True,
                )
        if compartidos:
            fmt.departamentos_compartidos.set(compartidos)
        secc = SeccionFormato.objects.create(formato=fmt, titulo='General', orden=1)
        CampoFormato.objects.create(
            seccion=secc,
            clave='observacion',
            etiqueta='Observación',
            tipo='texto',
            origen='usuario',
            celda_excel='A1',
            requerido=campo_requerido,
            orden=1,
        )
        return fmt


class PermisosVisibilidadFormatoTest(HubFormatosTestBase):
    def test_visibilidades_y_compartidos(self):
        fmt_todos = self._crear_formato('SGC-FOR-101', visibilidad='todos')
        fmt_ti_comp = self._crear_formato(
            'TI-FOR-101', departamento=self.depto_ti, visibilidad='departamento',
            compartidos=[self.depto_th],
        )
        fmt_jefes = self._crear_formato(
            'TI-FOR-102', departamento=self.depto_ti, visibilidad='jefaturas',
        )
        fmt_restr = self._crear_formato(
            'TI-FOR-103', departamento=self.depto_ti, visibilidad='restringido',
        )

        # todos
        self.assertTrue(svc_acceso.puede_usar_formato(self.user_trabajador_otro, fmt_todos))

        # departamento + compartidos (TI y TH entran; GG no)
        self.assertTrue(svc_acceso.puede_usar_formato(self.user_trabajador, fmt_ti_comp))
        self.assertTrue(svc_acceso.puede_usar_formato(self.user_trabajador_otro, fmt_ti_comp))
        self.assertFalse(svc_acceso.puede_usar_formato(self.user_jefe_gg, fmt_ti_comp))

        # jefaturas + delegación
        self.assertTrue(svc_acceso.puede_usar_formato(self.user_jefe_ti, fmt_jefes))
        self.assertFalse(svc_acceso.puede_usar_formato(self.user_trabajador, fmt_jefes))
        hoy = timezone.localdate()
        DelegacionJefatura.objects.create(
            jefe=self.user_jefe_ti,
            delegado=self.user_coordinador,
            departamento=self.depto_ti,
            fecha_inicio=hoy - timedelta(days=1),
            fecha_fin=hoy + timedelta(days=5),
            activa=True,
            creada_por=self.user_jefe_ti,
        )
        self.assertTrue(svc_acceso.puede_usar_formato(self.user_coordinador, fmt_jefes))

        # restringido + AccesoFormato ver vs editar
        self.assertFalse(svc_acceso.puede_usar_formato(self.user_trabajador_otro, fmt_restr, para_crear=False))
        svc_acceso.otorgar(self.user_trabajador_otro, fmt_restr, nivel='ver', otorgado_por=self.user_admin)
        self.assertTrue(svc_acceso.puede_usar_formato(self.user_trabajador_otro, fmt_restr, para_crear=False))
        self.assertFalse(svc_acceso.puede_usar_formato(self.user_trabajador_otro, fmt_restr, para_crear=True))
        svc_acceso.otorgar(self.user_trabajador_otro, fmt_restr, nivel='editar', otorgado_por=self.user_admin)
        self.assertTrue(svc_acceso.puede_usar_formato(self.user_trabajador_otro, fmt_restr, para_crear=True))


class ModosRegistroYSeguridadTest(HubFormatosTestBase):
    def test_crear_archivo_e_hibrido_y_bloqueo_malicioso(self):
        fmt_archivo = self._crear_formato(
            'TI-FOR-201', departamento=self.depto_ti, visibilidad='departamento',
            modo_registro='archivo', requiere_contexto_documento=False,
            campo_requerido=True,
        )
        fmt_hibrido = self._crear_formato(
            'TI-FOR-202', departamento=self.depto_ti, visibilidad='departamento',
            modo_registro='hibrido', requiere_contexto_documento=False,
            campo_requerido=True,
        )
        client = Client()
        client.force_login(self.user_trabajador)

        # Sin archivo falla en modo='archivo'
        resp_fail = client.post(reverse('documentos:registro_crear'), {
            'formato': fmt_archivo.id,
            'titulo': 'Sin adjunto',
            'fecha': '2026-11-18',
        })
        self.assertEqual(resp_fail.status_code, 200)
        self.assertFalse(RegistroFormato.objects.filter(formato=fmt_archivo).exists())

        # Archivo falso (.html renombrado a .xlsx) es rechazado por magic bytes
        fake_xlsx = SimpleUploadedFile('xss.xlsx', b'<html><script>alert(1)</script></html>')
        resp_xss = client.post(reverse('documentos:registro_crear'), {
            'formato': fmt_archivo.id,
            'titulo': 'Intento XSS',
            'fecha': '2026-11-18',
            'archivo': fake_xlsx,
        })
        self.assertEqual(resp_xss.status_code, 200)
        self.assertFalse(RegistroFormato.objects.filter(formato=fmt_archivo).exists())

        # Archivo XLSX válido se guarda sin requerir campo web 'observacion'
        real_xlsx = SimpleUploadedFile('planilla.xlsx', _xlsx_bytes('Llenado real'))
        resp_ok = client.post(reverse('documentos:registro_crear'), {
            'formato': fmt_archivo.id,
            'titulo': 'Registro archivo válido',
            'fecha': '2026-11-18',
            'archivo': real_xlsx,
        })
        self.assertEqual(resp_ok.status_code, 302)
        reg = RegistroFormato.objects.get(formato=fmt_archivo)
        self.assertEqual(reg.contexto_tipo, 'operativo')
        self.assertEqual(reg.contexto_id, fmt_archivo.codigo)
        self.assertEqual(svc_reg.exportar_registro_xlsx(reg)[:2], b'PK')

        # Híbrido vía archivo omite campos web requeridos
        resp_hib = client.post(reverse('documentos:registro_crear'), {
            'formato': fmt_hibrido.id,
            'via_registro': 'archivo',
            'titulo': 'Registro híbrido por Excel',
            'fecha': '2026-11-18',
            'archivo': SimpleUploadedFile('hib.xlsx', _xlsx_bytes('Hibrido')),
        })
        self.assertEqual(resp_hib.status_code, 302)
        self.assertTrue(RegistroFormato.objects.filter(formato=fmt_hibrido).exists())

    def test_bloquea_vista_exclusiva_requiere_contexto_y_permiso(self):
        fmt_for009 = self._crear_formato(
            'SGC-FOR-009', visibilidad='todos', requiere_contexto_documento=False,
        )
        fmt_dpr = self._crear_formato(
            'TI-FOR-203', departamento=self.depto_ti, visibilidad='departamento',
            requiere_contexto_documento=True,
        )
        fmt_privado = self._crear_formato(
            'TH-FOR-204', departamento=self.depto_th, visibilidad='departamento',
            requiere_contexto_documento=False,
        )

        client = Client()
        client.force_login(self.user_trabajador)

        # Vista exclusiva rechazada
        resp_009 = client.post(reverse('documentos:registro_crear'), {
            'formato': fmt_for009.id, 'titulo': 'Hack 009', 'fecha': '2026-11-18',
        })
        self.assertEqual(resp_009.status_code, 302)
        self.assertFalse(RegistroFormato.objects.filter(formato=fmt_for009).exists())

        # Sin contexto de documento cuando es obligatorio -> bloqueado
        resp_no_doc = client.post(reverse('documentos:registro_crear'), {
            'formato': fmt_dpr.id, 'titulo': 'Sin DPR', 'fecha': '2026-11-18',
        })
        self.assertEqual(resp_no_doc.status_code, 302)
        self.assertFalse(RegistroFormato.objects.filter(formato=fmt_dpr).exists())

        # Otro departamento sin acceso -> bloqueado
        resp_priv = client.post(reverse('documentos:registro_crear'), {
            'formato': fmt_privado.id, 'titulo': 'Ajeno', 'fecha': '2026-11-18',
        })
        self.assertEqual(resp_priv.status_code, 302)
        self.assertFalse(RegistroFormato.objects.filter(formato=fmt_privado).exists())


class AprobacionYFirmaRegistrosTest(HubFormatosTestBase):
    def test_resuelve_aprobador_operativo_y_bloquea_firma_sin_aprobador(self):
        fmt = self._crear_formato(
            'TI-FOR-301', departamento=self.depto_ti, visibilidad='departamento',
            requiere_contexto_documento=False, requiere_aprobacion=True,
            campo_requerido=False,
        )
        reg = RegistroFormato.objects.create(
            formato=fmt, formato_codigo=fmt.codigo,
            contexto_tipo='operativo', contexto_id=fmt.codigo,
            titulo='Control operativo', responsable=self.user_trabajador,
            estado='en_revision', aprobador=None,
        )
        # Fix de seguridad: si aprobador es None, jefe NO puede firmar
        self.crear_pin_firma(self.user_jefe_ti)
        with self.assertRaises(ErrorFirma):
            firmar(
                reg, usuario=self.user_jefe_ti, pin='1234',
                metodo='pin', crear=True, datos={'aprobada': True},
            )

        # Enviar a revisión resuelve al jefe del departamento del formato
        reg.estado = 'borrador'
        reg.save(update_fields=['estado'])
        with patch(MONGO_PATCH_TARGET, return_value=MagicMock()):
            svc_reg.enviar_a_revision(reg, self.user_trabajador)
        reg.refresh_from_db()
        self.assertEqual(reg.estado, 'en_revision')
        self.assertEqual(reg.aprobador_id, self.user_jefe_ti.id)

        # Ahora el jefe sí puede firmar y aprobar
        with patch(MONGO_PATCH_TARGET, return_value=MagicMock()):
            firmar(
                reg, usuario=self.user_jefe_ti, pin='1234',
                metodo='pin', crear=True, datos={'aprobada': True},
            )
        reg.refresh_from_db()
        self.assertEqual(reg.estado, 'aprobado')

    def test_cierre_directo_sin_requiere_aprobacion(self):
        fmt = self._crear_formato(
            'TI-FOR-302', departamento=self.depto_ti, visibilidad='departamento',
            modo_registro='archivo', requiere_contexto_documento=False,
            requiere_aprobacion=False,
        )
        client = Client()
        client.force_login(self.user_trabajador)
        with patch(MONGO_PATCH_TARGET, return_value=MagicMock()):
            resp = client.post(reverse('documentos:registro_crear'), {
                'formato': fmt.id,
                'titulo': 'Bitácora diaria cerrada',
                'fecha': '2026-11-18',
                'archivo': SimpleUploadedFile('bitacora.pdf', _pdf_bytes()),
                'cerrar_directo': '1',
            })
        self.assertEqual(resp.status_code, 302)
        reg = RegistroFormato.objects.get(formato=fmt)
        self.assertEqual(reg.estado, 'aprobado')
        self.assertEqual(reg.aprobador_id, self.user_trabajador.id)


class AdminDescargasYCorrelativoTest(HubFormatosTestBase):
    def test_api_correlativo_dual_formato_y_documento(self):
        # BaseDocumentosTest ya creó Documento TI-FOR-003 -> siguiente libre es TI-FOR-004
        client = Client()
        client.force_login(self.user_admin)
        resp = client.get(
            reverse('documentos:api_formato_siguiente_codigo')
            + f'?departamento_id={self.depto_ti.id}',
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['codigo'], 'TI-FOR-004')

        # Si existe Formato TI-FOR-008 -> siguiente libre pasa a TI-FOR-009
        self._crear_formato('TI-FOR-008', departamento=self.depto_ti)
        resp2 = client.get(
            reverse('documentos:api_formato_siguiente_codigo')
            + f'?departamento_id={self.depto_ti.id}',
        )
        self.assertEqual(resp2.json()['codigo'], 'TI-FOR-009')

        # Un jefe o trabajador recibe 403 en API de correlativo
        client.force_login(self.user_jefe_ti)
        resp_jefe = client.get(reverse('documentos:api_formato_siguiente_codigo'))
        self.assertEqual(resp_jefe.status_code, 403)

    def test_admin_accesos_redirige_modo_archivo_y_scope_jefe(self):
        fmt_th = self._crear_formato(
            'TH-FOR-401', departamento=self.depto_th, visibilidad='restringido',
        )
        client = Client()
        client.force_login(self.user_admin)

        # formato_crear en modo archivo redirige a formatos_lista (no al constructor)
        resp_create = client.post(reverse('documentos:formato_crear'), {
            'codigo': 'TI-FOR-499',
            'nombre': 'Formato solo archivo',
            'version': '1',
            'edicion': '1',
            'departamento': self.depto_ti.id,
            'visibilidad': 'departamento',
            'modo_registro': 'archivo',
            'frecuencia': 'mensual',
            'permite_registros': 'on',
            'activo': 'on',
            'requiere_aprobacion_presente': '1',
        })
        self.assertRedirects(
            resp_create, reverse('documentos:formatos_lista'),
            fetch_redirect_response=False,
        )
        fmt_new = Formato.objects.get(codigo='TI-FOR-499')
        self.assertFalse(fmt_new.requiere_aprobacion)

        # Gestión de AccesoFormato
        resp_acc = client.post(
            reverse('documentos:formato_accesos', args=[fmt_th.id]),
            {'usuario_id': self.user_trabajador.id, 'nivel': 'editar'},
        )
        self.assertEqual(resp_acc.status_code, 302)
        self.assertTrue(
            AccesoFormato.objects.filter(
                formato=fmt_th, usuario=self.user_trabajador, activo=True, nivel='editar',
            ).exists()
        )
        resp_rev = client.post(reverse(
            'documentos:formato_acceso_revocar',
            args=[fmt_th.id, self.user_trabajador.id],
        ))
        self.assertEqual(resp_rev.status_code, 302)
        self.assertFalse(
            AccesoFormato.objects.filter(
                formato=fmt_th, usuario=self.user_trabajador, activo=True,
            ).exists()
        )

        # Jefe de TI NO ve formato restringido de TH en formatos_lista
        client.force_login(self.user_jefe_ti)
        resp_jefe = client.get(reverse('documentos:formatos_lista'))
        self.assertEqual(resp_jefe.status_code, 200)
        self.assertContains(resp_jefe, 'TI-FOR-499')
        self.assertNotContains(resp_jefe, 'TH-FOR-401')

    def test_descargas_protegidas_con_permisos_y_cabeceras(self):
        fmt_th = self._crear_formato(
            'TH-FOR-501', departamento=self.depto_th, visibilidad='departamento',
            modo_registro='archivo', requiere_contexto_documento=False,
        )
        reg_th = RegistroFormato.objects.create(
            formato=fmt_th, formato_codigo=fmt_th.codigo,
            contexto_tipo='operativo', contexto_id=fmt_th.codigo,
            titulo='Evidencia TH', responsable=self.user_trabajador_otro,
            archivo=SimpleUploadedFile('th.xlsx', _xlsx_bytes('TH secreto')),
        )

        client = Client()
        # Usuario de TI no puede descargar ni plantilla ni archivo adjunto de TH
        client.force_login(self.user_trabajador)
        self.assertEqual(
            client.get(reverse(
                'documentos:formato_descargar_plantilla', args=[fmt_th.id, 'xlsx'],
            )).status_code,
            404,
        )
        self.assertEqual(
            client.get(reverse(
                'documentos:registro_descargar_archivo', args=[reg_th.uuid],
            )).status_code,
            404,
        )

        # Usuario de TH sí descarga con headers seguros y auditoría
        client.force_login(self.user_trabajador_otro)
        with patch(MONGO_PATCH_TARGET, return_value=MagicMock()):
            r_tpl = client.get(reverse(
                'documentos:formato_descargar_plantilla', args=[fmt_th.id, 'xlsx'],
            ))
            r_reg = client.get(reverse(
                'documentos:registro_descargar_archivo', args=[reg_th.uuid],
            ))
        self.assertEqual(r_tpl.status_code, 200)
        self.assertEqual(r_tpl['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(r_tpl['Cache-Control'], 'no-store')
        self.assertEqual(r_reg.status_code, 200)
        self.assertEqual(r_reg['X-Content-Type-Options'], 'nosniff')


class HubTresNivelesYListaMaestraTest(HubFormatosTestBase):
    def test_hub_niveles_1_2_3_y_procedimiento_confidencial(self):
        doc_conf = Documento.objects.create(
            tipo=self.tipo_procedimiento,
            nombre='Procedimiento Confidencial Secreto',
            codigo='TH-PRG-CONF',
            estado='activo',
            propietario=self.user_jefe_th,
            departamento=self.depto_th,
            clasificacion='confidencial',
            version_actual='1.0',
        )
        self._crear_formato(
            'SGC-FOR-601', visibilidad='todos',
            documento_procedimiento=self.doc_activo,
        )
        fmt_ti = self._crear_formato(
            'TI-FOR-602', departamento=self.depto_ti, visibilidad='departamento',
            documento_procedimiento=self.doc_activo,
            compartidos=[self.depto_th],
        )
        fmt_th_conf = self._crear_formato(
            'TH-FOR-603', departamento=self.depto_th, visibilidad='restringido',
            documento_procedimiento=doc_conf,
            requiere_contexto_documento=False, campo_requerido=False,
        )
        svc_acceso.otorgar(
            self.user_trabajador, fmt_th_conf, nivel='editar',
            otorgado_por=self.user_admin,
        )
        RegistroFormato.objects.create(
            formato=fmt_ti, formato_codigo=fmt_ti.codigo,
            contexto_tipo='operativo', contexto_id=fmt_ti.codigo,
            titulo='Registro Enero TI', responsable=self.user_trabajador,
            fecha=date(2026, 1, 15),
        )
        RegistroFormato.objects.create(
            formato=fmt_ti, formato_codigo=fmt_ti.codigo,
            contexto_tipo='operativo', contexto_id=fmt_ti.codigo,
            titulo='Registro Febrero TI', responsable=self.user_jefe_ti,
            fecha=date(2026, 2, 20),
        )

        client = Client()
        # Trabajador TI: Nivel 1 & 2 generales + su depto TI
        client.force_login(self.user_trabajador)
        r_gen = client.get(reverse('documentos:registros_lista') + '?apartado=generales')
        self.assertEqual(r_gen.status_code, 200)
        self.assertContains(r_gen, 'SGC-FOR-601')
        self.assertContains(r_gen, 'TI-PRG-001')

        r_depto = client.get(
            reverse('documentos:registros_lista') + f'?apartado=depto:{self.depto_ti.id}',
        )
        self.assertEqual(r_depto.status_code, 200)
        self.assertContains(r_depto, 'TI-FOR-602')

        # Trabajador TH ve tab del depto TI porque TI-FOR-602 fue compartido con TH
        client.force_login(self.user_trabajador_otro)
        r_th = client.get(
            reverse('documentos:registros_lista') + f'?apartado=depto:{self.depto_ti.id}',
        )
        self.assertEqual(r_th.status_code, 200)
        self.assertContains(r_th, 'TI-FOR-602')

        # Trabajador TI en Nivel 3 solo ve sus propios registros (no borradores del jefe)
        client.force_login(self.user_trabajador)
        r_l3_trab = client.get(
            reverse('documentos:registro_formato_lista', args=[fmt_ti.codigo]),
        )
        self.assertEqual(r_l3_trab.status_code, 200)
        self.assertContains(r_l3_trab, 'Registro Enero TI')
        self.assertNotContains(r_l3_trab, 'Registro Febrero TI')

        # Jefe de TI ve todos los registros del depto y filtra por fecha/búsqueda
        client.force_login(self.user_jefe_ti)
        r_l3 = client.get(
            reverse('documentos:registro_formato_lista', args=[fmt_ti.codigo])
            + '?fecha_desde=2026-02-01&q=Febrero',
        )
        self.assertEqual(r_l3.status_code, 200)
        self.assertContains(r_l3, 'Registro Febrero TI')
        self.assertNotContains(r_l3, 'Registro Enero TI')

        client.force_login(self.user_trabajador)
        r_conf = client.get(
            reverse('documentos:registro_formato_lista', args=[fmt_th_conf.codigo]),
        )
        self.assertEqual(r_conf.status_code, 200)
        self.assertNotContains(r_conf, 'Procedimiento Confidencial Secreto')

    def test_detalle_documento_filtra_formatos_elegibles_y_lista_maestra_namespace(self):
        self._crear_formato(
            'TI-FOR-701', departamento=self.depto_ti, visibilidad='departamento',
            requiere_contexto_documento=True,
        )
        self._crear_formato(
            'TI-FOR-702', departamento=self.depto_ti, visibilidad='departamento',
            requiere_contexto_documento=False,
        )
        self._crear_formato(
            'TH-FOR-703', departamento=self.depto_th, visibilidad='departamento',
            requiere_contexto_documento=True,
        )

        client = Client()
        client.force_login(self.user_jefe_ti)
        resp = client.get(reverse(
            'documentos:detalle',
            args=[self.doc_activo.tipo_id, self.doc_activo.uuid],
        ))
        self.assertEqual(resp.status_code, 200)
        codigos = [f.codigo for f in resp.context['formatos_registro']]
        self.assertIn('TI-FOR-701', codigos)
        self.assertNotIn('TI-FOR-702', codigos)
        self.assertNotIn('TH-FOR-703', codigos)

        # Namespace fmt: en Lista Maestra SGC-FOR-006 no colisiona con Documento SGC-FOR-007
        with patch(MONGO_PATCH_TARGET, return_value=MagicMock()):
            plantilla_006 = crear_plantilla_for_006(
                os.path.join(TEST_MEDIA, 'for006_hub_sintetica.xlsx'),
            )
            call_command(
                'integrar_formatos_sgc', solo='006', apply=True, verbosity=0,
                plantilla=plantilla_006, stdout=io.StringIO(),
            )
            doc_007 = Documento.objects.create(
                tipo=self.tipo_formulario,
                nombre='Programa Anual Controlado',
                codigo='SGC-FOR-007',
                estado='activo',
                es_plantilla=False,
                propietario=self.user_admin,
                version_actual='1.0',
            )
            fmt_007 = self._crear_formato(
                'SGC-FOR-007', visibilidad='todos',
                requiere_contexto_documento=False, permite_registros=False,
            )
            registro_maestra = for_006.registro_lista_maestra(
                crear=True, responsable=self.user_admin,
            )
            for_006.sincronizar(
                registro=registro_maestra, usuario=self.user_admin,
            )
        filas = for_006.filas(registro_maestra)
        claves = {f.get('_clave') for f in filas}
        self.assertIn(for_006.clave_documento(doc_007), claves)
        self.assertIn(for_006.clave_formato(fmt_007), claves)

    def test_endurecimientos_descarga_constructor_y_uuid_invalido(self):
        fmt_sgc_restr = self._crear_formato(
            'SGC-FOR-801', departamento=None, visibilidad='restringido',
        )
        fmt_archivo = self._crear_formato(
            'TI-FOR-802', departamento=self.depto_ti, visibilidad='departamento',
            modo_registro='archivo', requiere_contexto_documento=True,
        )

        client = Client()
        # 1) Jefe de TI NO puede descargar plantilla transversal restringida sin concesión
        client.force_login(self.user_jefe_ti)
        resp_tpl = client.get(reverse(
            'documentos:formato_descargar_plantilla', args=[fmt_sgc_restr.id, 'xlsx'],
        ))
        self.assertEqual(resp_tpl.status_code, 404)

        # 2) Constructor sobre formato modo='archivo' redirige a formatos_lista
        client.force_login(self.user_admin)
        resp_ctor = client.get(
            reverse('documentos:formato_constructor', args=[fmt_archivo.id]),
        )
        self.assertRedirects(
            resp_ctor, reverse('documentos:formatos_lista'),
            fetch_redirect_response=False,
        )

        # 3) UUID inválido en contexto_id redirige sin HTTP 500
        resp_uuid = client.get(
            reverse('documentos:registro_crear')
            + f'?formato={fmt_archivo.id}&contexto_tipo=documento&contexto_id=no-es-uuid',
        )
        self.assertRedirects(
            resp_uuid, reverse('documentos:registros_lista'),
            fetch_redirect_response=False,
        )


class HubFiltrosAreaColapsablesTest(HubFormatosTestBase):
    """Filtros, búsqueda segura y grupos colapsables de las áreas del Hub."""

    def setUp(self):
        super().setUp()
        self.doc_conf = Documento.objects.create(
            tipo=self.tipo_procedimiento,
            nombre='Procedimiento Confidencial Secreto',
            codigo='TH-PRG-CONF',
            estado='activo',
            propietario=self.user_jefe_th,
            departamento=self.depto_th,
            clasificacion='confidencial',
            version_actual='1.0',
        )
        self.fmt_a = self._crear_formato(
            'TI-FOR-801', departamento=self.depto_ti, visibilidad='departamento',
            modo_registro='digital', frecuencia='mensual',
            documento_procedimiento=self.doc_activo,
        )
        self.fmt_b = self._crear_formato(
            'TI-FOR-802', departamento=self.depto_ti, visibilidad='departamento',
            modo_registro='archivo', frecuencia='diaria',
            documento_procedimiento=self.doc_conf,
        )
        self.fmt_c = self._crear_formato(
            'TI-FOR-803', departamento=self.depto_ti, visibilidad='departamento',
            modo_registro='hibrido', frecuencia='anual',
        )
        self.fmt_d = self._crear_formato(
            'TI-FOR-804', departamento=self.depto_ti, visibilidad='departamento',
            modo_registro='digital', frecuencia='mensual',
        )
        Formato.objects.filter(pk=self.fmt_c.pk).update(procedimiento='Proceso Texto Libre')
        RegistroFormato.objects.create(
            formato=self.fmt_a, formato_codigo=self.fmt_a.codigo,
            contexto_tipo='operativo', contexto_id=self.fmt_a.codigo,
            titulo='Registro propio A', responsable=self.user_trabajador,
            fecha=date(2026, 3, 1),
        )
        self.client = Client()
        self.client.force_login(self.user_trabajador)
        self.url = reverse('documentos:registros_lista')
        self.area = f'depto:{self.depto_ti.id}'

    def _get(self, **params):
        params = {'apartado': self.area, **params}
        return self.client.get(self.url, params)

    def test_filtros_busqueda_modo_frecuencia_y_registros(self):
        r_base = self._get()
        self.assertEqual(r_base.status_code, 200)
        self.assertEqual(r_base.context['total_formatos_area'], 4)
        self.assertEqual(r_base.context['total_formatos_filtrados'], 4)
        self.assertContains(r_base, 'id="id_hub_q"')
        self.assertContains(r_base, 'id="btn-hub-expand-all"')
        self.assertContains(r_base, 'id="btn-hub-collapse-all"')
        self.assertNotContains(r_base, 'Quitar filtros')

        # Búsqueda por código, nombre y procedimiento (visible o texto libre)
        self.assertEqual(self._get(q='TI-FOR-802').context['total_formatos_filtrados'], 1)
        self.assertEqual(self._get(q='formato ti-for-803').context['total_formatos_filtrados'], 1)
        self.assertEqual(self._get(q='TI-PRG-001').context['total_formatos_filtrados'], 1)
        r_txt = self._get(q='texto libre')
        self.assertEqual(r_txt.context['total_formatos_filtrados'], 1)
        self.assertContains(r_txt, 'TI-FOR-803')
        self.assertContains(r_txt, 'Quitar filtros')

        # Modo, frecuencia y registros
        self.assertEqual(self._get(modo='archivo').context['total_formatos_filtrados'], 1)
        self.assertEqual(self._get(modo='digital').context['total_formatos_filtrados'], 2)
        self.assertEqual(self._get(frecuencia='anual').context['total_formatos_filtrados'], 1)
        self.assertEqual(self._get(frecuencia='mensual').context['total_formatos_filtrados'], 2)
        self.assertEqual(self._get(con_registros='si').context['total_formatos_filtrados'], 1)
        self.assertEqual(self._get(con_registros='no').context['total_formatos_filtrados'], 3)

        # Valores inválidos se ignoran sin romper la vista
        r_bad = self._get(modo='hack', frecuencia='xx', con_registros='tal')
        self.assertEqual(r_bad.status_code, 200)
        self.assertEqual(r_bad.context['total_formatos_filtrados'], 4)

        # Estado vacío filtrado
        r_vacio = self._get(q='NO_EXISTE_XYZ_999')
        self.assertEqual(r_vacio.context['total_formatos_filtrados'], 0)
        self.assertContains(r_vacio, 'Ningún formulario coincide con los filtros seleccionados')
        self.assertContains(r_vacio, 'Quitar filtros')

    def test_busqueda_no_filtra_nombre_de_procedimiento_confidencial(self):
        r_secreto = self._get(q='Confidencial Secreto')
        self.assertEqual(r_secreto.status_code, 200)
        self.assertEqual(r_secreto.context['total_formatos_filtrados'], 0)
        self.assertNotContains(r_secreto, 'Procedimiento Confidencial Secreto')
        self.assertNotContains(r_secreto, 'TI-FOR-802')

        # Sin buscar, el grupo muestra solo el código (nunca el nombre restringido)
        r_base = self._get()
        self.assertContains(r_base, 'TH-PRG-CONF')
        self.assertNotContains(r_base, 'Procedimiento Confidencial Secreto')

    def test_grupos_colapsables_y_autoexpansion(self):
        patron = r'<details\b[^>]*class="hub-grupo-card"[^>]*>'

        r_base = self._get()
        grupos_base = re.findall(patron, r_base.content.decode('utf-8'))
        self.assertEqual(len(grupos_base), 4)
        self.assertFalse(r_base.context['auto_expandir_grupos'])
        self.assertFalse(any(re.search(r'\bopen\b', g) for g in grupos_base))

        r_filtrado = self._get(q='TI-FOR-801')
        grupos_filtrados = re.findall(patron, r_filtrado.content.decode('utf-8'))
        self.assertEqual(len(grupos_filtrados), 1)
        self.assertTrue(r_filtrado.context['auto_expandir_grupos'])
        self.assertTrue(re.search(r'\bopen\b', grupos_filtrados[0]))

    def test_compatibilidad_vista_todos_y_quitar_filtros(self):
        r_todos = self.client.get(self.url, {'apartado': 'todos'})
        self.assertEqual(r_todos.status_code, 200)
        self.assertEqual(r_todos.context['apartado_activo'], 'todos')
        self.assertNotContains(r_todos, 'Quitar filtros')

        r_todos_q = self.client.get(self.url, {'apartado': 'todos', 'q': 'propio'})
        self.assertContains(r_todos_q, 'Quitar filtros')
        self.assertContains(r_todos_q, 'Registro propio A')

        # q sin apartado conserva el comportamiento histórico (tabla global)
        r_q = self.client.get(self.url, {'q': 'propio'})
        self.assertEqual(r_q.context['apartado_activo'], 'todos')
        self.assertContains(r_q, 'Registro propio A')

    def test_area_omite_paginacion_global_y_todos_si_pagina(self):
        r_area = self._get()
        self.assertEqual(r_area.status_code, 200)
        self.assertNotEqual(r_area.context['apartado_activo'], 'todos')
        self.assertIsNone(r_area.context['page_obj'])
        self.assertEqual(r_area.context['formatos'].count(), 0)

        r_todos = self.client.get(self.url, {'apartado': 'todos'})
        self.assertEqual(r_todos.status_code, 200)
        self.assertIsNotNone(r_todos.context['page_obj'])
