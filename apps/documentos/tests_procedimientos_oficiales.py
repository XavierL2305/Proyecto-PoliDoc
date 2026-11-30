"""Tests de Fase 2: Carga oficial de procedimientos PDF y referencias case-insensitive."""
import io
import os
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, override_settings
from django.urls import reverse

from autenticacion.models import PerfilUsuario
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from documentos.models import (
    Departamento, Documento, PlanillaCambios, ReferenciaDocumento,
    TipoDocumento, VersionDocumento,
)
from documentos.permissions import puede_descargar, puede_ver_documento
from documentos.services import for_006
from documentos.services.planillas import aplicar_planilla_al_documento
from documentos.services.procedimientos_oficiales import PROCEDIMIENTOS_OFICIALES
from documentos.tests_sgc_utils import crear_plantilla_for_006
from documentos.views import _procesar_referencias
from tests_base import BaseDocumentosTest, MONGO_PATCH_TARGET

TEST_MEDIA = tempfile.mkdtemp(prefix='polidoc_media_proc_fase2_')


def _pdf_sintetico(etiqueta='DOC'):
    return (
        f'%PDF-1.4\n% {etiqueta}\n'
        '1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n'
    ).encode('utf-8')


def _crear_fuente_sintetica(root_dir, contenido_fn=_pdf_sintetico):
    for item in PROCEDIMIENTOS_OFICIALES:
        destino = Path(root_dir) / item['archivo_relativo']
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(contenido_fn(item['codigo']))
    return str(root_dir)


def _dir_documentacion_real():
    base = Path(settings.BASE_DIR)
    for cand in (base / 'documentacion', base.parent / 'documentacion'):
        if cand.is_dir():
            return str(cand)
    return ''


_REAL_DOC_DIR = _dir_documentacion_real()


@override_settings(MEDIA_ROOT=TEST_MEDIA)
class CargarProcedimientosOficialesTest(BaseDocumentosTest):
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
        self.depto_fac = Departamento.objects.create(
            nombre='Facturación', codigo='FAC', activo=True,
        )
        self.depto_snd = Departamento.objects.create(
            nombre='Servicio de Nutrición y Dietética', codigo='SNd', activo=True,
        )
        self.tipo_prg = TipoDocumento.objects.get(key='procedimientos_generales')
        self.tipo_pre, _ = TipoDocumento.objects.get_or_create(
            key='procedimientos_especificos',
            defaults={'nombre': 'Procedimientos Específicos', 'codigo': 'PRE', 'activo': True},
        )

        self.fuente_dir = tempfile.mkdtemp(prefix='polidoc_fuente_proc_')
        self.addCleanup(lambda: shutil.rmtree(self.fuente_dir, ignore_errors=True))
        _crear_fuente_sintetica(self.fuente_dir)

    def _integrar_for_006(self):
        plantilla = crear_plantilla_for_006(
            os.path.join(self.fuente_dir, 'for006_sintetica.xlsx'),
        )
        call_command(
            'integrar_formatos_sgc', solo='006', apply=True, verbosity=0,
            plantilla=plantilla, stdout=io.StringIO(),
        )
        return for_006.registro_lista_maestra(crear=True, responsable=self.user_admin)

    def _crear_dpr(self, codigo, nombre, depto):
        return Documento.objects.create(
            tipo=TipoDocumento.objects.create(
                key=f't_{codigo.lower()}', nombre='DPR Test', codigo='DPR', activo=True,
            ) if not TipoDocumento.objects.filter(key='descripcion_procesos').exists()
            else TipoDocumento.objects.get(key='descripcion_procesos'),
            nombre=nombre,
            codigo=codigo,
            estado='activo',
            empresa='FS',
            departamento=depto,
            clasificacion='publico',
            version_actual='1',
            propietario=self.user_admin,
        )

    def test_dry_run_valida_y_no_escribe_en_bd(self):
        out = io.StringIO()
        call_command(
            'cargar_procedimientos_oficiales',
            fuente=self.fuente_dir,
            dry_run=True,
            stdout=out,
        )
        self.assertIn('[DRY-RUN] 21 procedimientos válidos', out.getvalue())
        self.assertEqual(Documento.objects.filter(codigo='SGC-PRG-001').count(), 0)
        self.assertEqual(Documento.objects.filter(codigo='FS-PRE-001').count(), 0)
        self.assertEqual(VersionDocumento.objects.filter(documento__codigo='FS-PRE-001').count(), 0)

    def test_carga_completa_refs_cruzadas_permisos_secuencias_y_for_006(self):
        self._integrar_for_006()
        TipoDocumento.objects.get_or_create(
            key='descripcion_procesos',
            defaults={'nombre': 'Descripción de Procesos', 'codigo': 'DPR', 'activo': True},
        )
        dpr_007 = self._crear_dpr('FS-DPR-007', 'Provisión Externa', self.depto_fs)
        dpr_008 = self._crear_dpr('FS-DPR-008', 'Almacenamiento', self.depto_fs)
        dpr_009 = self._crear_dpr('FS-DPR-009', 'Recepción Cliente', self.depto_fs)
        dpr_010 = self._crear_dpr('FS-DPR-010', 'Preparación', self.depto_fs)
        dpr_011 = self._crear_dpr('FS-DPR-011', 'Entrega', self.depto_fs)
        dpr_013 = self._crear_dpr('FS-DPR-013', 'Satisfacción', self.depto_fs)

        # Referencias pendientes previas iguales a las reales + caso mixto SND-PRE-001
        pendientes = [
            (dpr_007, 'FS-PRE-001'), (dpr_007, 'FS-PRE-002'),
            (dpr_007, 'SND-PRE-001'),
            (dpr_008, 'FS-PRE-007'), (dpr_008, 'FS-PRE-008'), (dpr_008, 'FS-PRE-009'),
            (dpr_009, 'FAC-PRE-004'), (dpr_009, 'FS-PRE-003'), (dpr_009, 'FS-PRE-004'),
            (dpr_009, 'FS-PRE-005'), (dpr_009, 'FS-PRE-006'),
            (dpr_010, 'FS-PRE-010'), (dpr_010, 'FS-PRE-011'), (dpr_010, 'FS-PRE-012'),
            (dpr_011, 'FS-PRE-013'),
            (dpr_013, 'FS-PRE-014'), (dpr_013, 'FS-PRE-015'),
        ]
        for doc_orig, cod_dest in pendientes:
            ReferenciaDocumento.objects.create(
                documento=doc_orig, codigo_destino=cod_dest, creado_por=self.user_admin,
            )

        out = io.StringIO()
        with self.captureOnCommitCallbacks(execute=True):
            call_command(
                'cargar_procedimientos_oficiales',
                fuente=self.fuente_dir,
                stdout=out,
            )
        self.assertIn('21 creados, 0 actualizados, 0 omitidos', out.getvalue())

        # 1) Los 21 documentos creados, con PDF, archivo_pdf vacío y sin fecha_vencimiento
        codigos_cargados = [x['codigo'] for x in PROCEDIMIENTOS_OFICIALES]
        docs = {
            d.codigo: d
            for d in Documento.objects.filter(codigo__in=codigos_cargados)
        }
        self.assertEqual(len(docs), 21)
        for doc in docs.values():
            self.assertEqual(doc.estado, 'activo')
            self.assertEqual(doc.tipo_archivo, 'pdf')
            self.assertFalse(bool(doc.archivo_pdf))
            self.assertIsNone(doc.fecha_vencimiento)
            self.assertIsNotNone(doc.fecha_vigencia)
            self.assertTrue(doc.archivo and doc.archivo.storage.exists(doc.archivo.name))
            v = VersionDocumento.objects.get(documento=doc, activa=True)
            self.assertEqual(v.archivo.name, doc.archivo.name)

        # 2) Clasificación, empresa y departamentos afectados específicos
        fac = docs['FAC-PRE-004']
        self.assertEqual(fac.clasificacion, 'interno')
        self.assertEqual(fac.empresa, 'FS')
        self.assertEqual(
            set(fac.departamentos_afectados.values_list('codigo', flat=True)),
            {'FAC', 'FS'},
        )
        snd1 = docs['SNd-PRE-001']
        self.assertEqual(snd1.clasificacion, 'publico')
        self.assertEqual(snd1.empresa, '')
        self.assertEqual(
            set(snd1.departamentos_afectados.values_list('codigo', flat=True)),
            {'SNd', 'FS'},
        )
        self.assertTrue(docs['SGC-PRG-001'].afecta_todos)

        # 3) Todas las 16 refs DPR->PRE + cross-depto FS->FAC + case mixto SND->SNd resueltas
        self.assertEqual(
            ReferenciaDocumento.objects.filter(documento_destino__isnull=True)
            .filter(codigo_destino__startswith='FS-PRE').count(),
            0,
        )
        self.assertTrue(dpr_009.documentos_relacionados.filter(codigo='FAC-PRE-004').exists())
        self.assertTrue(dpr_007.documentos_relacionados.filter(codigo='SNd-PRE-001').exists())

        # 4) Referencias salientes y ausencia de *-FOR-*, FP-PRE-* o FS-PRE-016
        fs1 = docs['FS-PRE-001']
        self.assertTrue(fs1.documentos_relacionados.filter(codigo='SGC-PRG-001').exists())
        self.assertTrue(fs1.documentos_relacionados.filter(codigo='FS-PRE-002').exists())
        fs14 = docs['FS-PRE-014']
        self.assertTrue(fs14.documentos_relacionados.filter(codigo='FS-DPR-013').exists())
        self.assertTrue(fs14.documentos_relacionados.filter(codigo='FS-PRE-015').exists())
        self.assertTrue(
            ReferenciaDocumento.objects.filter(
                documento=docs['FS-PRE-010'], codigo_destino='SG-IT-001',
                documento_destino__isnull=True,
            ).exists()
        )
        for bad_prefix in ('FS-FOR-', 'SNd-FOR-', 'FP-PRE-', 'SG-FOR-'):
            self.assertFalse(
                ReferenciaDocumento.objects.filter(codigo_destino__istartswith=bad_prefix).exists(),
            )
        self.assertFalse(
            ReferenciaDocumento.objects.filter(codigo_destino__iexact='FS-PRE-016').exists(),
        )

        # 5) Lista Maestra SGC-FOR-006
        reg_m = for_006.registro_lista_maestra()
        claves_m = {f.get('_clave') for f in for_006.filas(reg_m)}
        for cod in ('SGC-PRG-001', 'FAC-PRE-004', 'FS-PRE-001', 'SNd-PRE-001'):
            self.assertIn(cod, claves_m)

        # 6) SecuenciaCodigo / generar_codigo_secuencial
        self.assertEqual(
            Documento.generar_codigo_secuencial(self.depto_fs, self.tipo_pre.key),
            'FS-PRE-016',
        )
        self.assertEqual(
            Documento.generar_codigo_secuencial(self.depto_fac, self.tipo_pre.key),
            'FAC-PRE-005',
        )
        self.assertEqual(
            Documento.generar_codigo_secuencial(self.depto_snd, self.tipo_pre.key),
            'SNd-PRE-005',
        )
        self.assertEqual(
            Documento.generar_codigo_secuencial(self.depto_sgc, self.tipo_prg.key),
            'SGC-PRG-002',
        )

        # 7) Visor HTTP en FS-PRE-001 y control de descarga en FAC-PRE-004 ('interno')
        client = Client()
        client.force_login(self.user_trabajador_otro)  # depto TH
        r_ver = client.get(reverse(
            'documentos:ver_archivo', args=[fs1.tipo_id, fs1.uuid],
        ))
        self.assertEqual(r_ver.status_code, 200)
        self.assertFalse(puede_ver_documento(self.user_trabajador_otro, fac))
        self.assertFalse(puede_descargar(self.user_trabajador_otro, fac))

        user_fs = User.objects.create(
            username='fs_operador', password=make_password('testpass123'),
        )
        PerfilUsuario.objects.create(
            usuario=user_fs, rol='trabajador', grupo_ldap='doc_trabajador',
            departamento=self.depto_fs,
        )
        self.assertTrue(puede_ver_documento(user_fs, snd1))

        user_fac = User.objects.create(
            username='fac_operador', password=make_password('testpass123'),
        )
        PerfilUsuario.objects.create(
            usuario=user_fac, rol='trabajador', grupo_ldap='doc_trabajador',
            departamento=self.depto_fac,
        )
        self.assertTrue(puede_ver_documento(user_fac, fac))

    def test_idempotencia_y_forzar_conserva_o_limpia_segun_versiones(self):
        call_command(
            'cargar_procedimientos_oficiales',
            fuente=self.fuente_dir,
            solo='FS-PRE-001',
            stdout=io.StringIO(),
        )
        doc = Documento.objects.get(codigo='FS-PRE-001')
        nombre_original = doc.archivo.name

        # 2da corrida sin --forzar -> omitido
        out_idem = io.StringIO()
        call_command(
            'cargar_procedimientos_oficiales',
            fuente=self.fuente_dir,
            solo='FS-PRE-001',
            stdout=out_idem,
        )
        self.assertIn('0 creados, 0 actualizados, 1 omitidos', out_idem.getvalue())

        # --forzar con mismos bytes -> NO reescribe archivo ni crea sufijos
        with self.captureOnCommitCallbacks(execute=True):
            call_command(
                'cargar_procedimientos_oficiales',
                fuente=self.fuente_dir,
                solo='FS-PRE-001',
                forzar=True,
                stdout=io.StringIO(),
            )
        doc.refresh_from_db()
        self.assertEqual(doc.archivo.name, nombre_original)

        # --forzar con bytes distintos SIN otra versión -> reemplaza y borra archivo previo
        pdf_path = Path(self.fuente_dir) / 'Procedimientos Fuente de soda/FS-PRE-001 Provision Externa Fuente de Soda.pdf'
        pdf_path.write_bytes(_pdf_sintetico('FS-PRE-001-V2'))
        with self.captureOnCommitCallbacks(execute=True):
            call_command(
                'cargar_procedimientos_oficiales',
                fuente=self.fuente_dir,
                solo='FS-PRE-001',
                forzar=True,
                stdout=io.StringIO(),
            )
        doc.refresh_from_db()
        nombre_segundo = doc.archivo.name
        self.assertNotEqual(nombre_segundo, nombre_original)
        self.assertFalse(doc.archivo.storage.exists(nombre_original))
        self.assertTrue(doc.archivo.storage.exists(nombre_segundo))

        # Si otra VersionDocumento histórica comparte nombre_segundo, NO se borra al reemplazar
        VersionDocumento.objects.create(
            documento=doc,
            numero_version='0',
            archivo=nombre_segundo,
            cambios='Versión histórica compartida',
            creado_por=self.user_admin,
            activa=False,
        )
        pdf_path.write_bytes(_pdf_sintetico('FS-PRE-001-V3'))
        with self.captureOnCommitCallbacks(execute=True):
            call_command(
                'cargar_procedimientos_oficiales',
                fuente=self.fuente_dir,
                solo='FS-PRE-001',
                forzar=True,
                stdout=io.StringIO(),
            )
        doc.refresh_from_db()
        self.assertTrue(doc.archivo.storage.exists(nombre_segundo))
        self.assertTrue(doc.archivo.storage.exists(doc.archivo.name))

    def test_filtros_sin_sgc_y_solo_case_insensitive(self):
        call_command(
            'cargar_procedimientos_oficiales',
            fuente=self.fuente_dir,
            sin_sgc=True,
            stdout=io.StringIO(),
        )
        self.assertFalse(Documento.objects.filter(codigo='SGC-PRG-001').exists())
        self.assertEqual(Documento.objects.filter(codigo__startswith='FS-PRE-').count(), 15)

        Documento.objects.filter(codigo__in=['FS-PRE-001', 'SNd-PRE-001']).delete()
        call_command(
            'cargar_procedimientos_oficiales',
            fuente=self.fuente_dir,
            solo='fs-pre-001,snd-pre-001',
            stdout=io.StringIO(),
        )
        self.assertTrue(Documento.objects.filter(codigo='FS-PRE-001').exists())
        self.assertTrue(Documento.objects.filter(codigo='SNd-PRE-001').exists())

        with self.assertRaises(CommandError):
            call_command(
                'cargar_procedimientos_oficiales',
                fuente=self.fuente_dir,
                solo='NO-EXISTE-999',
            )
        with self.assertRaises(CommandError):
            call_command(
                'cargar_procedimientos_oficiales',
                fuente=self.fuente_dir,
                solo='SGC-PRG-001',
                sin_sgc=True,
            )

    def test_referencias_case_insensitive_views_y_planillas(self):
        snd_doc = Documento.objects.create(
            tipo=self.tipo_pre,
            nombre='Planificación de Dietas',
            codigo='SNd-PRE-001',
            estado='activo',
            departamento=self.depto_snd,
            clasificacion='publico',
            version_actual='1',
            propietario=self.user_admin,
        )
        doc_origen = Documento.objects.create(
            tipo=self.tipo_pre,
            nombre='Compras FS',
            codigo='FS-PRE-900',
            estado='activo',
            departamento=self.depto_fs,
            clasificacion='publico',
            version_actual='1',
            propietario=self.user_jefe_ti,
        )
        req = SimpleNamespace(POST={
            'referencias_pendientes_json': '["SND-PRE-001", "NO-EXISTE-Z"]',
        }, user=self.user_jefe_ti)
        _procesar_referencias(doc_origen, req, self.perfil_jefe_ti)
        self.assertTrue(doc_origen.documentos_relacionados.filter(pk=snd_doc.pk).exists())
        self.assertFalse(
            ReferenciaDocumento.objects.filter(
                documento=doc_origen, codigo_destino__iexact='SNd-PRE-001',
            ).exists()
        )
        self.assertTrue(
            ReferenciaDocumento.objects.filter(
                documento=doc_origen, codigo_destino='NO-EXISTE-Z',
            ).exists()
        )

        # En aplicar_planilla_al_documento también enlaza SNd-PRE-001 desde 'snd-pre-001'
        doc_plan = Documento.objects.create(
            tipo=self.tipo_pre,
            nombre='Doc Planilla',
            codigo='FS-PRE-901',
            estado='activo',
            departamento=self.depto_fs,
            clasificacion='publico',
            version_actual='1',
            propietario=self.user_jefe_ti,
        )
        planilla = PlanillaCambios.objects.create(
            documento=doc_plan,
            tipo_cambio='modificacion',
            justificacion='Prueba SNd',
            responsable=self.user_jefe_ti,
            version_destino='2',
            estado='borrador',
            referencias_pendientes=['snd-pre-001'],
        )
        aplicar_planilla_al_documento(planilla, usuario=self.user_jefe_ti)
        self.assertTrue(doc_plan.documentos_relacionados.filter(pk=snd_doc.pk).exists())

    def test_for_006_upsert_fila_reintenta_si_sqlite_locked(self):
        from django.db import OperationalError

        reg_m = self._integrar_for_006()
        guardar_real = for_006._guardar_filas
        llamadas = {'n': 0}

        def guardar_flaky(registro, nuevas):
            llamadas['n'] += 1
            if llamadas['n'] == 1:
                raise OperationalError('database is locked')
            return guardar_real(registro, nuevas)

        with patch('documentos.services.for_006._guardar_filas', side_effect=guardar_flaky), \
             patch('documentos.services.for_006.time.sleep') as sleep_mock:
            for_006.upsert_fila(
                reg_m, 'RETRY-PRE-001', for_006.ORIGEN_DOCUMENTO, {'codigo': 'RETRY-PRE-001'},
            )

        self.assertEqual(llamadas['n'], 2)
        sleep_mock.assert_called_once()
        claves = {f.get('_clave') for f in for_006.filas(reg_m)}
        self.assertIn('RETRY-PRE-001', claves)

    @unittest.skipUnless(bool(_REAL_DOC_DIR), 'documentacion/ no disponible en este entorno')
    def test_dry_run_sobre_pdfs_reales(self):
        out = io.StringIO()
        call_command(
            'cargar_procedimientos_oficiales',
            fuente=_REAL_DOC_DIR,
            dry_run=True,
            stdout=out,
        )
        self.assertIn('[DRY-RUN] 21 procedimientos válidos', out.getvalue())
