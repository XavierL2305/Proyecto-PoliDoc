"""Tests de Fase 3: Catálogo oficial de 38 formularios XLSX y flujo compartido FS ↔ SNd."""
from datetime import timedelta
import io
from io import BytesIO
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
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone
import openpyxl

from autenticacion.models import PerfilUsuario
from documentos.models import (
    DelegacionJefatura, Departamento, Documento, Formato,
    RegistroFormato, TipoDocumento,
)
from documentos.services import acceso_formato as svc_acceso
from documentos.services import for_006, registros as svc_reg
from documentos.services.formatos_oficiales import (
    CODIGOS_CONTEXTO_ANUAL,
    FORMATOS_OFICIALES,
)
from documentos.tests_sgc_utils import crear_plantilla_for_006
from tests_base import BaseDocumentosTest, MONGO_PATCH_TARGET

TEST_MEDIA = tempfile.mkdtemp(prefix='polidoc_media_fmt_fase3_')


def _xlsx_bytes(etiqueta='PLANTILLA'):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws['A1'] = etiqueta
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _pdf_bytes():
    return b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n'


def _crear_fuente_xlsx_sintetica(root_dir):
    for item in FORMATOS_OFICIALES:
        destino = Path(root_dir) / item['archivo_relativo']
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(_xlsx_bytes(item['codigo']))
    return str(root_dir)


def _dir_documentacion_real():
    base = Path(settings.BASE_DIR)
    for cand in (base / 'documentacion', base.parent / 'documentacion'):
        if cand.is_dir():
            return str(cand)
    return ''


_REAL_DOC_DIR = _dir_documentacion_real()


@override_settings(MEDIA_ROOT=TEST_MEDIA)
class CargarFormatosOficialesTest(BaseDocumentosTest):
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
            nombre='Sistema de Gestión de la Calidad', codigo='SGC', activo=True,
        )
        self.depto_fs = Departamento.objects.create(
            nombre='Fuente de Soda Policlínica Táchira, C.A.', codigo='FS', activo=True,
        )
        self.depto_snd = Departamento.objects.create(
            nombre='Servicio de Nutrición y Dietética', codigo='SNd', activo=True,
        )
        self.user_jefe_sgc = User.objects.create(
            username='jefe_sgc', password=make_password('testpass123'),
            first_name='Jefe', last_name='SGC',
        )
        PerfilUsuario.objects.create(
            usuario=self.user_jefe_sgc, rol='jefe_departamento',
            grupo_ldap='doc_jefes', departamento=self.depto_sgc,
        )
        self.user_jefe_fs = User.objects.create(
            username='jefe_fs', password=make_password('testpass123'),
            first_name='Jefe', last_name='FS',
        )
        PerfilUsuario.objects.create(
            usuario=self.user_jefe_fs, rol='jefe_departamento',
            grupo_ldap='doc_jefes', departamento=self.depto_fs,
        )
        self.user_jefe_snd = User.objects.create(
            username='jefe_snd', password=make_password('testpass123'),
            first_name='Jefe', last_name='SNd',
        )
        PerfilUsuario.objects.create(
            usuario=self.user_jefe_snd, rol='jefe_departamento',
            grupo_ldap='doc_jefes', departamento=self.depto_snd,
        )
        self.user_fs_trab = User.objects.create(
            username='fs_trab', password=make_password('testpass123'),
            first_name='Operador', last_name='FS',
        )
        PerfilUsuario.objects.create(
            usuario=self.user_fs_trab, rol='trabajador',
            grupo_ldap='doc_trabajador', departamento=self.depto_fs,
        )
        self.depto_sgc.jefe = self.user_jefe_sgc
        self.depto_sgc.save(update_fields=['jefe'])
        self.depto_fs.jefe = self.user_jefe_fs
        self.depto_fs.save(update_fields=['jefe'])
        self.depto_snd.jefe = self.user_jefe_snd
        self.depto_snd.save(update_fields=['jefe'])

        self.tipo_pre, _ = TipoDocumento.objects.get_or_create(
            key='procedimientos_especificos',
            defaults={'nombre': 'Procedimientos Específicos', 'codigo': 'PRE', 'activo': True},
        )
        self.tipo_dpr, _ = TipoDocumento.objects.get_or_create(
            key='descripcion_procesos',
            defaults={'nombre': 'Descripción de Procesos', 'codigo': 'DPR', 'activo': True},
        )

        # Documentos padre mínimos requeridos por el catálogo
        self.docs_padre = {}
        for cod in ('FS-DPR-001',):
            self.docs_padre[cod] = Documento.objects.create(
                tipo=self.tipo_dpr,
                nombre='Planificación Estratégica',
                codigo=cod,
                estado='activo',
                empresa='FS',
                departamento=self.depto_fs,
                clasificacion='publico',
                version_actual='1',
                propietario=self.user_admin,
            )
        for num in range(1, 16):
            cod = f'FS-PRE-{num:03d}'
            self.docs_padre[cod] = Documento.objects.create(
                tipo=self.tipo_pre,
                nombre=f'Procedimiento {cod}',
                codigo=cod,
                estado='activo',
                empresa='FS',
                departamento=self.depto_fs,
                clasificacion='publico',
                version_actual='1',
                propietario=self.user_admin,
            )
        for num in range(1, 5):
            cod = f'SNd-PRE-{num:03d}'
            self.docs_padre[cod] = Documento.objects.create(
                tipo=self.tipo_pre,
                nombre=f'Procedimiento {cod}',
                codigo=cod,
                estado='activo',
                empresa='',
                departamento=self.depto_snd,
                clasificacion='publico',
                version_actual='1',
                propietario=self.user_admin,
            )

        self.fuente_dir = tempfile.mkdtemp(prefix='polidoc_fuente_fmt3_')
        self.addCleanup(lambda: shutil.rmtree(self.fuente_dir, ignore_errors=True))
        _crear_fuente_xlsx_sintetica(self.fuente_dir)

    def _integrar_for_006(self):
        plantilla = crear_plantilla_for_006(
            os.path.join(self.fuente_dir, 'for006_sintetica.xlsx'),
        )
        call_command(
            'integrar_formatos_sgc', solo='006', apply=True, verbosity=0,
            plantilla=plantilla, stdout=io.StringIO(),
        )
        return for_006.registro_lista_maestra(crear=True, responsable=self.user_admin)

    def test_dry_run_no_crea_formatos_ni_archivos(self):
        out = io.StringIO()
        call_command(
            'cargar_formatos_oficiales',
            fuente=self.fuente_dir,
            dry_run=True,
            stdout=out,
        )
        self.assertIn('[DRY-RUN] 38 formularios válidos', out.getvalue())
        self.assertEqual(Formato.objects.filter(codigo__startswith='FS-FOR-').count(), 0)
        self.assertEqual(Formato.objects.filter(codigo__startswith='SNd-FOR-').count(), 0)

    def test_carga_completa_sin_conversion_pdf_for006_y_correlativo(self):
        self._integrar_for_006()
        out = io.StringIO()
        with patch(
            'documentos.tasks.convertir_formato_a_pdf.delay',
            side_effect=AssertionError('No debe encolar LibreOffice en modo archivo'),
        ), patch(
            'documentos.tasks.convertir_formato_a_pdf_sync',
            side_effect=AssertionError('No debe convertir PDF sync en modo archivo'),
        ):
            call_command(
                'cargar_formatos_oficiales',
                fuente=self.fuente_dir,
                stdout=out,
            )

        self.assertIn('38 creados, 0 actualizados, 0 omitidos', out.getvalue())
        codigos = [x['codigo'] for x in FORMATOS_OFICIALES]
        fmts = {f.codigo: f for f in Formato.objects.filter(codigo__in=codigos)}
        self.assertEqual(len(fmts), 38)

        for f in fmts.values():
            self.assertTrue(f.activo)
            self.assertEqual(f.modo_registro, 'archivo')
            self.assertFalse(bool(f.plantilla_pdf))
            self.assertTrue(f.plantilla_xlsx and f.plantilla_xlsx.storage.exists(f.plantilla_xlsx.name))
            self.assertFalse(f.aplica_creacion)
            self.assertFalse(f.aplica_modificacion)
            self.assertFalse(f.aplica_eliminacion)
            self.assertFalse(f.requiere_contexto_documento)

        # Nombres diferenciados 012/013 y enlaces clave
        self.assertIn('Refrigerador', fmts['FS-FOR-012'].nombre)
        self.assertIn('Congelador', fmts['FS-FOR-013'].nombre)
        self.assertEqual(fmts['FS-FOR-014'].documento_procedimiento.codigo, 'FS-PRE-008')
        self.assertEqual(fmts['SNd-FOR-002'].documento_procedimiento.codigo, 'SNd-PRE-002')
        self.assertEqual(fmts['FS-FOR-003'].documento_procedimiento.codigo, 'FS-PRE-013')
        self.assertEqual(fmts['FS-FOR-007'].documento_procedimiento.codigo, 'FS-DPR-001')
        self.assertIsNone(fmts['FS-FOR-030'].documento_procedimiento)

        # FS-FOR-022..025: sin registros duplicados, accesibles a GG/SGC para descarga
        for cod_ctx in CODIGOS_CONTEXTO_ANUAL:
            fmt_ctx = fmts[cod_ctx]
            self.assertFalse(fmt_ctx.permite_registros)
            self.assertEqual(fmt_ctx.visibilidad, 'jefaturas')
            self.assertTrue(svc_acceso.puede_usar_formato(self.user_jefe_gg, fmt_ctx, para_crear=False))
            self.assertTrue(svc_acceso.puede_usar_formato(self.user_jefe_sgc, fmt_ctx, para_crear=False))
            self.assertFalse(svc_acceso.puede_usar_formato(self.user_jefe_gg, fmt_ctx, para_crear=True))

        # SNd compartidos con FS
        for num in range(1, 6):
            snd_f = fmts[f'SNd-FOR-{num:03d}']
            self.assertEqual(snd_f.departamento, self.depto_snd)
            self.assertTrue(snd_f.departamentos_compartidos.filter(pk=self.depto_fs.pk).exists())

        # Lista Maestra SGC-FOR-006
        reg_m = for_006.registro_lista_maestra()
        filas = {f.get('_clave'): f for f in for_006.filas(reg_m)}
        for cod in codigos:
            clave_fmt = for_006.clave_formato(fmts[cod])
            self.assertIn(clave_fmt, filas)
        self.assertEqual(for_006._empresa_formato(fmts['FS-FOR-001']), 'Fuente de Soda')
        self.assertEqual(for_006._empresa_formato(fmts['SNd-FOR-001']), 'Empresas del Grupo')

        # Correlativo dual
        self.assertEqual(svc_acceso.sugerir_siguiente_codigo_formato(self.depto_fs), 'FS-FOR-034')
        self.assertEqual(svc_acceso.sugerir_siguiente_codigo_formato(self.depto_snd), 'SNd-FOR-006')

    def test_flujo_compartido_snd_fs_delegacion_firma_y_detalle_xlsx_vs_pdf(self):
        call_command(
            'cargar_formatos_oficiales',
            fuente=self.fuente_dir,
            solo='SNd-FOR-001,FS-FOR-004',
            stdout=io.StringIO(),
        )
        snd_001 = Formato.objects.get(codigo='SNd-FOR-001')
        fs_004 = Formato.objects.get(codigo='FS-FOR-004')

        client = Client()
        # 1) Trabajador de FS descarga plantilla SNd-FOR-001 y crea registro XLSX
        client.force_login(self.user_fs_trab)
        r_tpl = client.get(reverse(
            'documentos:formato_descargar_plantilla', args=[snd_001.id, 'xlsx'],
        ))
        self.assertEqual(r_tpl.status_code, 200)

        r_post_xlsx = client.post(reverse('documentos:registro_crear'), {
            'formato': snd_001.id,
            'titulo': 'Plan Dietas Hoy',
            'fecha': '2026-11-27',
            'archivo': SimpleUploadedFile('plan_dietas.xlsx', _xlsx_bytes('Llenado')),
            'cerrar_directo': '1',
        })
        self.assertEqual(r_post_xlsx.status_code, 302)
        reg_xlsx = RegistroFormato.objects.get(formato=snd_001)
        self.assertEqual(reg_xlsx.estado, 'aprobado')

        # El botón XLSX SÍ aparece cuando se subió .xlsx
        r_det_xlsx = client.get(reverse(
            'documentos:registro_detalle', args=[reg_xlsx.uuid],
        ))
        self.assertContains(
            r_det_xlsx, reverse('documentos:registro_xlsx', args=[reg_xlsx.uuid]),
        )

        # El jefe de FS SÍ ve el registro SNd-FOR-001 creado por su trabajador de FS
        self.assertTrue(
            svc_reg.registros_visibles(self.user_jefe_fs).filter(pk=reg_xlsx.pk).exists(),
        )

        # 2) Registro con adjunto .pdf NO muestra el botón XLSX
        r_post_pdf = client.post(reverse('documentos:registro_crear'), {
            'formato': fs_004.id,
            'titulo': 'Informe Proveedor PDF',
            'fecha': '2026-11-27',
            'archivo': SimpleUploadedFile('informe.pdf', _pdf_bytes()),
        })
        self.assertEqual(r_post_pdf.status_code, 302)
        reg_pdf = RegistroFormato.objects.get(formato=fs_004)
        r_det_pdf = client.get(reverse(
            'documentos:registro_detalle', args=[reg_pdf.uuid],
        ))
        self.assertNotContains(
            r_det_pdf, reverse('documentos:registro_xlsx', args=[reg_pdf.uuid]),
        )

        # 3) Delegado vigente de jefe_snd puede ver y firmar con PIN un registro SNd en revisión
        reg_rev = RegistroFormato.objects.create(
            formato=snd_001,
            formato_codigo=snd_001.codigo,
            contexto_tipo='operativo',
            contexto_id=snd_001.codigo,
            titulo='Dieta pendiente firma delegado',
            responsable=self.user_fs_trab,
            aprobador=self.user_jefe_snd,
            estado='en_revision',
        )
        hoy = timezone.localdate()
        DelegacionJefatura.objects.create(
            jefe=self.user_jefe_snd,
            delegado=self.user_coordinador,
            departamento=self.depto_snd,
            fecha_inicio=hoy - timedelta(days=1),
            fecha_fin=hoy + timedelta(days=3),
            activa=True,
            creada_por=self.user_jefe_snd,
        )
        self.assertTrue(svc_reg.puede_ver_registro(self.user_coordinador, reg_rev))
        self.assertTrue(svc_reg.puede_aprobar_registro(self.user_coordinador, reg_rev))
        self.crear_pin_firma(self.user_coordinador)
        client.force_login(self.user_coordinador)
        r_aprob = client.post(
            reverse('documentos:registro_aprobar', args=[reg_rev.uuid]),
            {'pin': '1234', 'observaciones': 'Conforme por delegación'},
        )
        self.assertEqual(r_aprob.status_code, 302)
        reg_rev.refresh_from_db()
        self.assertEqual(reg_rev.estado, 'aprobado')

    def test_detalle_documento_y_contexto_anual_para_usuarios_no_editores(self):
        call_command(
            'cargar_formatos_oficiales',
            fuente=self.fuente_dir,
            solo='FS-FOR-011,FS-FOR-022',
            stdout=io.StringIO(),
        )
        doc_pre8 = self.docs_padre['FS-PRE-008']
        doc_dpr1 = self.docs_padre['FS-DPR-001']
        fmt_011 = Formato.objects.get(codigo='FS-FOR-011')

        client = Client()
        # Trabajador FS no es propietario/editor de FS-PRE-008, pero ve sus formatos
        # y puede abrir el enlace de creación ?formato=<id> sin context_id bloqueante.
        client.force_login(self.user_fs_trab)
        r_det = client.get(reverse(
            'documentos:detalle', args=[doc_pre8.tipo_id, doc_pre8.uuid],
        ))
        self.assertEqual(r_det.status_code, 200)
        self.assertContains(r_det, 'Formularios asociados a este procedimiento')
        self.assertContains(r_det, 'FS-FOR-011')
        url_nuevo = reverse('documentos:registro_crear') + f'?formato={fmt_011.id}'
        self.assertContains(r_det, url_nuevo)
        r_form = client.get(url_nuevo)
        self.assertEqual(r_form.status_code, 200)

        # Jefe GG abre FS-DPR-001 y ve FS-FOR-022 enlazando a Contexto Anual
        client.force_login(self.user_jefe_gg)
        r_dpr = client.get(reverse(
            'documentos:detalle', args=[doc_dpr1.tipo_id, doc_dpr1.uuid],
        ))
        self.assertEqual(r_dpr.status_code, 200)
        self.assertContains(r_dpr, 'FS-FOR-022')
        self.assertContains(r_dpr, reverse('documentos:contexto_lista'))

    def test_idempotencia_forzar_y_filtros_cli(self):
        call_command(
            'cargar_formatos_oficiales',
            fuente=self.fuente_dir,
            departamento='SNd',
            stdout=io.StringIO(),
        )
        self.assertEqual(Formato.objects.filter(codigo__startswith='SNd-FOR-').count(), 5)
        self.assertEqual(Formato.objects.filter(codigo__startswith='FS-FOR-').count(), 0)

        out_idem = io.StringIO()
        call_command(
            'cargar_formatos_oficiales',
            fuente=self.fuente_dir,
            departamento='SNd',
            stdout=out_idem,
        )
        self.assertIn('0 creados, 0 actualizados, 5 omitidos', out_idem.getvalue())

        # --forzar sin cambiar archivo conserva nombre; cambiando archivo limpia el previo
        # y borra plantilla_pdf residual si el formato venía con preview PDF.
        fmt1 = Formato.objects.get(codigo='SNd-FOR-001')
        fmt1.plantilla_pdf.save(
            'residual.pdf', SimpleUploadedFile('residual.pdf', _pdf_bytes()), save=False,
        )
        fmt1.save()
        nombre_xlsx_orig = fmt1.plantilla_xlsx.name
        nombre_pdf_resid = fmt1.plantilla_pdf.name

        xlsx_path = Path(self.fuente_dir) / 'Servicio de Dietetica/SNd-FOR-001 Plan de Dietas.xlsx'
        xlsx_path.write_bytes(_xlsx_bytes('SNd-FOR-001-V2'))
        with self.captureOnCommitCallbacks(execute=True):
            call_command(
                'cargar_formatos_oficiales',
                fuente=self.fuente_dir,
                solo='snd-for-001',
                forzar=True,
                stdout=io.StringIO(),
            )
        fmt1.refresh_from_db()
        self.assertNotEqual(fmt1.plantilla_xlsx.name, nombre_xlsx_orig)
        self.assertFalse(fmt1.plantilla_xlsx.storage.exists(nombre_xlsx_orig))
        self.assertFalse(bool(fmt1.plantilla_pdf))
        self.assertFalse(fmt1.plantilla_xlsx.storage.exists(nombre_pdf_resid))

        with self.assertRaises(CommandError):
            call_command(
                'cargar_formatos_oficiales',
                fuente=self.fuente_dir,
                solo='FS-FOR-999',
            )
        with self.assertRaises(CommandError):
            call_command(
                'cargar_formatos_oficiales',
                fuente=self.fuente_dir,
                departamento='INEXISTENTE',
            )

    @unittest.skipUnless(bool(_REAL_DOC_DIR), 'documentacion/ no disponible en este entorno')
    def test_dry_run_sobre_xlsx_reales(self):
        out = io.StringIO()
        call_command(
            'cargar_formatos_oficiales',
            fuente=_REAL_DOC_DIR,
            dry_run=True,
            stdout=out,
        )
        self.assertIn('[DRY-RUN] 38 formularios válidos', out.getvalue())
