"""Tests del módulo DPR 100% digital (SGC-FOR-017) y Catálogo de Indicadores."""
import io
import json
import os
import re
import tempfile
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

import openpyxl
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import Client, override_settings
from django.urls import reverse
from pypdf import PdfReader

from tests_base import BaseDocumentosTest, MONGO_PATCH_TARGET

from documentos.cache_utils import invalidar_departamentos, invalidar_empresas
from documentos.models import (
    DelegacionJefatura,
    Documento,
    Empresa,
    Formato,
    Indicador,
    IndicadorDPR,
    MedicionIndicador,
    Periodo,
    PlanillaCambios,
    ReferenciaDocumento,
    SolicitudAprobacionDocumento,
    SolicitudCambio,
    TipoDocumento,
    VersionDocumento,
)
from documentos.services import for_006 as svc_for_006
from documentos.services.dpr import (
    construir_contexto_pdf_dpr,
    generar_archivo_pdf_dpr_bytes,
    sincronizar_indicadores_dpr,
    validar_datos_dpr,
)
from documentos.services.dpr_pdf import generar_pdf_dpr
from documentos.services.dprs_oficiales import construir_dprs_oficiales
from documentos.services.planillas import aplicar_planilla_al_documento
from documentos.tests_sgc_utils import crear_plantilla_for_006

TEST_MEDIA = tempfile.mkdtemp(prefix='polidoc_media_dpr_')


def _flujograma_con_decision():
    return {
        'schema_version': 1,
        'settings': {'gridSize': 20, 'snapToGrid': True},
        'sections': [],
        'nodes': [
            {
                'id': 'n_ini', 'section_id': None, 'shape': 'pill',
                'x': 120, 'y': 20, 'w': 140, 'h': 48, 'text': 'Inicio',
                'zIndex': 2,
                'style': {'bgColor': '#F8FAFC', 'borderColor': '#334155', 'textColor': '#0F172A', 'fontWeight': 'bold'},
            },
            {
                'id': 'n_dec', 'section_id': None, 'shape': 'diamond',
                'x': 100, 'y': 110, 'w': 180, 'h': 96, 'text': '¿Cumple calidad?',
                'zIndex': 2,
                'style': {'bgColor': '#FEFCE8', 'borderColor': '#CA8A04', 'textColor': '#0F172A', 'fontWeight': 'bold'},
            },
            {
                'id': 'n_ok', 'section_id': None, 'shape': 'rounded',
                'x': 20, 'y': 250, 'w': 160, 'h': 64, 'text': 'Almacenar en depósito',
                'step_num': '1',
                'responsables': ['Asistente de Fuente de Soda (AFS)'],
                'zIndex': 2,
                'style': {'bgColor': '#EFF6FF', 'borderColor': '#2563EB', 'textColor': '#0F172A'},
            },
            {
                'id': 'n_fin', 'section_id': None, 'shape': 'pill',
                'x': 120, 'y': 360, 'w': 140, 'h': 48, 'text': 'Fin',
                'zIndex': 2,
                'style': {'bgColor': '#F8FAFC', 'borderColor': '#334155', 'textColor': '#0F172A', 'fontWeight': 'bold'},
            },
        ],
        'edges': [
            {'id': 'e1', 'from': 'n_ini', 'to': 'n_dec', 'fromAnchor': 'bottom', 'toAnchor': 'top', 'routing': 'orthogonal', 'color': '#334155', 'width': 2, 'style': 'solid', 'arrowEnd': True, 'label': ''},
            {'id': 'e2', 'from': 'n_dec', 'to': 'n_ok', 'fromAnchor': 'left', 'toAnchor': 'top', 'routing': 'orthogonal', 'color': '#334155', 'width': 2, 'style': 'solid', 'arrowEnd': True, 'label': 'Sí'},
            {'id': 'e3', 'from': 'n_dec', 'to': 'n_fin', 'fromAnchor': 'right', 'toAnchor': 'right', 'routing': 'orthogonal', 'color': '#334155', 'width': 2, 'style': 'solid', 'arrowEnd': True, 'label': 'No'},
            {'id': 'e4', 'from': 'n_ok', 'to': 'n_fin', 'fromAnchor': 'bottom', 'toAnchor': 'left', 'routing': 'orthogonal', 'color': '#334155', 'width': 2, 'style': 'solid', 'arrowEnd': True, 'label': ''},
        ],
    }


def _payload_dpr_completo(indicador_ids=None):
    return {
        'schema_version': 1,
        'tipo_proceso': 'no_contratado',
        'dueno_proceso': 'Administrador (ADM)',
        'participa': ['Administrador (ADM)', 'Asistente de Fuente de Soda (AFS)'],
        'cliente': 'Toda la estructura de Fuente de Soda',
        'objetivo_general': 'Asegurar el abastecimiento continuo y oportuno de alimentos.',
        'alcance': 'Aplica a todos los productos comprados en Fuente de Soda.',
        'entradas_sipoc': [
            {'fuente': 'Departamento de Talento Humano', 'entrada': 'Personal Capacitado'},
            {'fuente': 'Proveedor Externo', 'entrada': 'Alimentos y Facturas'},
        ],
        'flujograma': _flujograma_con_decision(),
        'responsables_proceso': ['Asistente de Fuente de Soda', 'Coordinador de Fuente de Soda'],
        'salidas_proceso': 'Productos almacenados',
        'receptores_proceso': 'Áreas de preparación y atención al cliente',
        'recursos': 'Recursos humanos, financieros, materiales y tecnológicos',
        'riesgos': [
            {
                'id': 'r-dpr-1',
                'clasificacion': 'D',
                'nivel': 'MEDIANO',
                'descripcion': 'Falla puntual en cadena de suministro interno',
            },
            {
                'id': 'r-dpr-2',
                'clasificacion': 'A',
                'nivel': 'BAJO',
                'descripcion': 'Escasez de insumos importados en mercado local',
            },
        ],
        'oportunidades': [
            {
                'id': 'o-dpr-1',
                'clasificacion': 'O',
                'descripcion': 'Alianza estratégica con proveedores locales certificados',
            },
        ],
        'informacion_documentada_extra': ['LOTTT', 'LOPCYMAT'],
        'interaccion_procesos': 'Todos los procesos interactúan',
        'indicadores_vinc': [
            {
                'indicador_id': iid,
                'orden': idx,
                'frecuencia_override': '',
                'responsable_override': '',
                'meta_valor_override': None,
            }
            for idx, iid in enumerate(indicador_ids or [])
        ],
        'firmas': {},
    }


@override_settings(MEDIA_ROOT=TEST_MEDIA)
class IndicadoresCatalogoYMetricaTest(BaseDocumentosTest):
    """Pruebas del catálogo escalable de Indicadores, fórmulas, metas y APIs inline."""

    def setUp(self):
        super().setUp()
        self._mongo = patch(MONGO_PATCH_TARGET, return_value=MagicMock())
        self._mongo.start()
        self.addCleanup(self._mongo.stop)
        self.client = Client()

    def test_indicador_nombre_unico_formula_evaluacion_y_medicion(self):
        self.assertFalse(hasattr(Indicador, 'generar_codigo_siguiente'))
        self.assertNotIn('codigo', [f.name for f in Indicador._meta.fields])
        ind1 = Indicador.objects.create(
            nombre='% de Productos Vencidos por almacén',
            objetivo='Disminuir pérdidas por vencimiento',
            tipo_calculo='porcentaje',
            etiqueta_numerador='Total de productos vencidos por almacén',
            etiqueta_denominador='Total de productos',
            unidad='%',
            meta_operador='lte',
            meta_valor=Decimal('2.00'),
            frecuencia='mensual',
            responsable_cargo='Asistente de Fuente de Soda',
            creado_por=self.user_jefe_ti,
        )
        self.assertEqual(str(ind1), '% de Productos Vencidos por almacén')
        self.assertEqual(
            ind1.formula_legible(),
            '(Total de productos vencidos por almacén / Total de productos) × 100',
        )
        self.assertEqual(ind1.meta_display(), '≤ 2 %')

        val, cumple = ind1.evaluar(1, 100)
        self.assertEqual(val, Decimal('1.0000'))
        self.assertTrue(cumple)

        val_fail, cumple_fail = ind1.evaluar(5, 100)
        self.assertEqual(val_fail, Decimal('5.0000'))
        self.assertFalse(cumple_fail)

        # División entre 0 protegida
        self.assertEqual(ind1.evaluar(5, 0), (None, None))

        # MedicionIndicador calcula automáticamente al guardar
        med = MedicionIndicador.objects.create(
            indicador=ind1,
            empresa='FS',
            periodo_inicio=date(2026, 10, 1),
            periodo_fin=date(2026, 10, 31),
            valor_numerador=Decimal('2'),
            valor_denominador=Decimal('200'),
            registrado_por=self.user_jefe_ti,
        )
        self.assertEqual(med.valor_calculado, Decimal('1.0000'))
        self.assertTrue(med.cumple_meta)

    def test_apis_busqueda_creacion_inline_y_reutilizacion_entre_dprs(self):
        # Trabajador no puede crear indicador por API; jefe sí
        self.client.force_login(self.user_trabajador)
        r_403 = self.client.post(
            reverse('documentos:api_indicador_crear'),
            data=json.dumps({'nombre': 'Test', 'objetivo': 'Obj'}),
            content_type='application/json',
        )
        self.assertEqual(r_403.status_code, 403)

        self.client.force_login(self.user_jefe_ti)
        with patch('documentos.views_indicadores.registrar_log_iso') as mock_audit:
            r_201 = self.client.post(
                reverse('documentos:api_indicador_crear'),
                data=json.dumps({
                    'nombre': '% de Cumplimiento',
                    'objetivo': 'Medir eficacia de acciones',
                    'tipo_calculo': 'porcentaje',
                    'etiqueta_numerador': 'Acciones ejecutadas',
                    'etiqueta_denominador': 'Total de acciones',
                    'unidad': '%',
                    'meta_operador': 'gte',
                    'meta_valor': '90',
                    'frecuencia': 'trimestral',
                    'responsable_cargo': 'Gerencia General',
                }),
                content_type='application/json',
            )
        self.assertEqual(r_201.status_code, 201)
        mock_audit.assert_called_once()
        ind_data = r_201.json()['indicador']
        self.assertNotIn('codigo', ind_data)
        self.assertEqual(ind_data['nombre'], '% de Cumplimiento')

        # Rechazo case-insensitive de nombre + misma fórmula duplicados (API y vista HTML)
        r_dup_api = self.client.post(
            reverse('documentos:api_indicador_crear'),
            data=json.dumps({
                'nombre': '% de cumplimiento',
                'objetivo': 'Duplicado',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Acciones ejecutadas',
                'etiqueta_denominador': 'Total de acciones',
            }),
            content_type='application/json',
        )
        self.assertEqual(r_dup_api.status_code, 400)

        r_dup_html = self.client.post(
            reverse('documentos:indicador_crear'),
            {
                'nombre': '% DE CUMPLIMIENTO',
                'objetivo': 'Duplicado',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'acciones ejecutadas',
                'etiqueta_denominador': 'total de acciones',
            },
        )
        self.assertEqual(r_dup_html.status_code, 200)
        self.assertContains(r_dup_html, 'Ya existe otro indicador con el nombre')

        # Búsqueda sin filtro y con filtro devuelve el indicador
        r_busq = self.client.get(reverse('documentos:api_indicadores_buscar') + '?q=Cumplimiento')
        self.assertEqual(r_busq.status_code, 200)
        self.assertEqual(len(r_busq.json()['indicadores']), 1)

        # Reutilización del mismo Indicador en dos DPRs distintos + unicidad dentro de un DPR
        call_command('poblar_tipos_documento', stdout=io.StringIO())
        ind = Indicador.objects.get(id=ind_data['id'])
        dpr_a = Documento.objects.create(
            tipo_id='descripcion_procesos', nombre='Proceso A', codigo='FS-DPR-001',
            empresa='FS', estado='activo', propietario=self.user_jefe_ti, departamento=self.depto_ti,
        )
        dpr_b = Documento.objects.create(
            tipo_id='descripcion_procesos', nombre='Proceso B', codigo='FS-DPR-002',
            empresa='FS', estado='activo', propietario=self.user_jefe_ti, departamento=self.depto_ti,
        )
        sincronizar_indicadores_dpr(dpr_a, [{'indicador_id': ind.id, 'frecuencia_override': 'mensual'}])
        sincronizar_indicadores_dpr(dpr_b, [{'indicador_id': ind.id, 'responsable_override': 'Administrador'}])

        self.assertEqual(ind.usos_dpr.count(), 2)
        with self.assertRaises(IntegrityError), transaction.atomic():
            IndicadorDPR.objects.create(documento=dpr_a, indicador=ind)

        # Búsqueda por código de DPR en API y lista, y detalle muestra DPR sin IND-
        r_busq_dpr = self.client.get(reverse('documentos:api_indicadores_buscar') + '?q=FS-DPR-001')
        self.assertEqual(r_busq_dpr.status_code, 200)
        resultados_dpr = r_busq_dpr.json()['indicadores']
        self.assertEqual(len(resultados_dpr), 1)
        self.assertEqual(resultados_dpr[0]['dprs_codigos'], ['FS-DPR-001', 'FS-DPR-002'])

        r_lista = self.client.get(reverse('documentos:indicadores_lista') + '?q=FS-DPR-001')
        self.assertEqual(r_lista.status_code, 200)
        self.assertContains(r_lista, '% de Cumplimiento')
        self.assertContains(r_lista, 'FS-DPR-001')
        self.assertNotContains(r_lista, 'IND-')

        # Ficha detalle del indicador lista ambos DPRs donde se usa y sin IND-
        r_det = self.client.get(reverse('documentos:indicador_detalle', args=[ind.uuid]))
        self.assertEqual(r_det.status_code, 200)
        self.assertContains(r_det, 'FS-DPR-001')
        self.assertContains(r_det, 'FS-DPR-002')
        self.assertNotContains(r_det, 'IND-')

    def test_permisos_indicadores_exclusivo_jefes_propio_departamento(self):
        ind_ti = Indicador.objects.create(
            nombre='Indicador TI Exclusivo',
            objetivo='Medir disponibilidad TI',
            tipo_calculo='porcentaje',
            etiqueta_numerador='Horas arriba',
            etiqueta_denominador='Horas totales',
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        ind_th = Indicador.objects.create(
            nombre='Indicador TH Externo',
            objetivo='Medir rotación TH',
            tipo_calculo='porcentaje',
            etiqueta_numerador='Egresos',
            etiqueta_denominador='Promedio',
            departamento=self.depto_th,
            creado_por=self.user_jefe_th,
        )

        # 1. Trabajador y coordinador sin delegación no acceden ni ven en sidebar
        for usr in (self.user_trabajador, self.user_coordinador):
            self.client.force_login(usr)
            r_home = self.client.get(reverse('documentos:mis_documentos'))
            self.assertNotContains(r_home, reverse('documentos:indicadores_lista'))

            for url in (
                reverse('documentos:indicadores_lista'),
                reverse('documentos:indicador_crear'),
                reverse('documentos:indicador_detalle', args=[ind_ti.uuid]),
                reverse('documentos:indicador_editar', args=[ind_ti.uuid]),
            ):
                r = self.client.get(url)
                self.assertRedirects(
                    r, reverse('documentos:mis_documentos'), fetch_redirect_response=False,
                )

            self.assertEqual(
                self.client.get(reverse('documentos:api_indicadores_buscar')).status_code,
                403,
            )
            self.assertEqual(
                self.client.post(
                    reverse('documentos:api_indicador_crear'),
                    data=json.dumps({'nombre': 'No autorizado', 'objetivo': 'No'}),
                    content_type='application/json',
                ).status_code,
                403,
            )

        # 2. Jefe TI: ve solo su propio departamento (TI), no TH; no puede editar/crear para TH
        self.client.force_login(self.user_jefe_ti)
        r_lista_ti = self.client.get(reverse('documentos:indicadores_lista'))
        self.assertEqual(r_lista_ti.status_code, 200)
        self.assertContains(r_lista_ti, reverse('documentos:indicadores_lista'))
        self.assertContains(r_lista_ti, 'Indicador TI Exclusivo')
        self.assertNotContains(r_lista_ti, 'Indicador TH Externo')

        r_api_ti = self.client.get(reverse('documentos:api_indicadores_buscar'))
        self.assertEqual(r_api_ti.status_code, 200)
        nombres_ti = [x['nombre'] for x in r_api_ti.json()['indicadores']]
        self.assertIn('Indicador TI Exclusivo', nombres_ti)
        self.assertNotIn('Indicador TH Externo', nombres_ti)

        # Intento directo de ver o editar indicador de TH -> bloqueado
        self.assertRedirects(
            self.client.get(reverse('documentos:indicador_detalle', args=[ind_th.uuid])),
            reverse('documentos:indicadores_lista'),
            fetch_redirect_response=False,
        )
        self.assertRedirects(
            self.client.get(reverse('documentos:indicador_editar', args=[ind_th.uuid])),
            reverse('documentos:indicadores_lista'),
            fetch_redirect_response=False,
        )

        # Alta sin especificar depto asigna automáticamente depto_ti; intentar otro depto falla
        r_auto = self.client.post(
            reverse('documentos:api_indicador_crear'),
            data=json.dumps({
                'nombre': 'Indicador Auto TI',
                'objetivo': 'Auto asignar departamento del jefe',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'A',
                'etiqueta_denominador': 'B',
            }),
            content_type='application/json',
        )
        self.assertEqual(r_auto.status_code, 201)
        ind_auto = Indicador.objects.get(id=r_auto.json()['indicador']['id'])
        self.assertEqual(ind_auto.departamento_id, self.depto_ti.id)

        r_forbid_depto = self.client.post(
            reverse('documentos:api_indicador_crear'),
            data=json.dumps({
                'nombre': 'Indicador Cruzado TH',
                'objetivo': 'No debe permitirse',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'A',
                'etiqueta_denominador': 'B',
                'departamento': self.depto_th.id,
            }),
            content_type='application/json',
        )
        self.assertEqual(r_forbid_depto.status_code, 400)
        self.assertFalse(Indicador.objects.filter(nombre='Indicador Cruzado TH').exists())

        # 3. Delegación de jefatura vigente habilita acceso solo al departamento delegado
        hoy = date.today()
        DelegacionJefatura.objects.create(
            jefe=self.user_jefe_ti,
            delegado=self.user_coordinador,
            departamento=self.depto_ti,
            fecha_inicio=hoy - timedelta(days=1),
            fecha_fin=hoy + timedelta(days=2),
            activa=True,
        )
        self.client.force_login(self.user_coordinador)
        r_del = self.client.get(reverse('documentos:indicadores_lista'))
        self.assertEqual(r_del.status_code, 200)
        self.assertContains(r_del, 'Indicador TI Exclusivo')
        self.assertNotContains(r_del, 'Indicador TH Externo')

        # 4. Administrador conserva visibilidad y gestión completa
        self.client.force_login(self.user_admin)
        r_adm = self.client.get(reverse('documentos:indicadores_lista'))
        self.assertEqual(r_adm.status_code, 200)
        self.assertContains(r_adm, 'Indicador TI Exclusivo')
        self.assertContains(r_adm, 'Indicador TH Externo')


@override_settings(MEDIA_ROOT=TEST_MEDIA)
class DPRDigitalFlujoCompletoTest(BaseDocumentosTest):
    """Flujo E2E DPR: creación, PDF SGC-FOR-017 con N indicadores, FOR-001, aprobación y modificación."""

    @classmethod
    def setUpTestData(cls):
        with patch(MONGO_PATCH_TARGET, return_value=MagicMock()):
            super().setUpTestData()
        call_command('poblar_tipos_documento', stdout=io.StringIO())
        cls.for_001 = Formato.objects.create(
            codigo='SGC-FOR-001',
            nombre='Control de Información Documentada',
            version='1',
            edicion='1',
            aplica_creacion=True,
            aplica_modificacion=True,
            aplica_eliminacion=True,
            activo=True,
        )

    def setUp(self):
        super().setUp()
        self._mongo = patch(MONGO_PATCH_TARGET, return_value=MagicMock())
        self._mongo.start()
        self.addCleanup(self._mongo.stop)
        self.client = Client()
        self.indicadores = [
            Indicador.objects.create(
                nombre=f'Indicador Gestión {i}',
                objetivo=f'Objetivo medible número {i}',
                tipo_calculo='porcentaje',
                etiqueta_numerador=f'Numerador {i}',
                etiqueta_denominador=f'Denominador {i}',
                unidad='%',
                frecuencia='mensual',
                responsable_cargo='Asistente FS',
                creado_por=self.user_jefe_ti,
            )
            for i in range(1, 4)
        ]

    def test_generador_pdf_sgc_for_017_soporta_flujograma_y_tres_indicadores(self):
        doc_tmp = Documento(
            tipo_id='descripcion_procesos',
            nombre='Almacenamiento',
            codigo='FS-DPR-008',
            empresa='FS',
            version_actual='1',
            revision='1',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
        )
        datos, errores = validar_datos_dpr(
            _payload_dpr_completo([i.id for i in self.indicadores]),
            parcial=False,
        )
        self.assertEqual(errores, [])
        ctx = construir_contexto_pdf_dpr(doc_tmp, datos)
        pdf_bytes = generar_pdf_dpr(ctx)
        self.assertTrue(pdf_bytes.startswith(b'%PDF-'))

        reader = PdfReader(io.BytesIO(pdf_bytes))
        texto = '\n'.join(p.extract_text() or '' for p in reader.pages)
        self.assertIn('SGC-FOR-017', texto)
        self.assertIn('FS-DPR-008', texto)
        self.assertIn('Almacenar en depósito', texto)
        for i in range(1, 4):
            self.assertIn(f'Indicador Gestión {i}', texto)
        self.assertNotIn('IND-', texto)
        self.assertIn('COPIA NO CONTROLADA', texto)

    def test_generador_pdf_sgc_for_017_no_filtra_etiquetas_html_literales(self):
        doc_tmp = Documento(
            tipo_id='descripcion_procesos',
            nombre='Satisfacción & Mejora',
            codigo='FS-DPR-013',
            empresa='FS',
            version_actual='1',
            revision='1',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
        )
        datos, errores = validar_datos_dpr(
            _payload_dpr_completo([self.indicadores[0].id]),
            parcial=False,
        )
        self.assertEqual(errores, [])
        datos['objetivo_general'] = 'Garantizar calidad & trazabilidad <ISO>\nSegunda línea'
        datos['alcance'] = 'Desde A & B\nHasta Z'
        datos['recursos'] = 'Equipos & Software'
        datos['interaccion_procesos'] = 'Riesgos <2026> & SGC'
        datos['firmas'] = {
            'elaborado_nombre': 'Ana & Pérez',
            'elaborado_cargo': 'Coord <SGC>',
            'elaborado_fecha': '04/12/2026',
            'revisado_nombre': 'Luis Díaz',
            'revisado_cargo': 'Jefe',
            'revisado_firma': 'Firmado',
            'revisado_fecha': '04/12/2026',
            'aprobado_nombre': 'María Gómez',
            'aprobado_cargo': 'Gerente',
            'aprobado_firma': 'Firmado',
            'aprobado_fecha': '04/12/2026',
        }
        ctx = construir_contexto_pdf_dpr(doc_tmp, datos)
        pdf_bytes = generar_pdf_dpr(ctx)

        texto = '\n'.join(
            p.extract_text() or '' for p in PdfReader(io.BytesIO(pdf_bytes)).pages
        )
        for etiqueta in ('<b>', '</b>', '<br/>', '<br>'):
            self.assertNotIn(etiqueta, texto)
        self.assertIn('OBJETIVO GENERAL', texto)
        self.assertIn('Garantizar calidad & trazabilidad <ISO>', texto)
        self.assertIn('ALCANCE', texto)
        self.assertIn('Desde A & B', texto)
        self.assertIn('Nombre y Apellido: Ana & Pérez', texto)
        self.assertIn('Cargo: Coord <SGC>', texto)
        self.assertIn('Firma: Firmado', texto)
        self.assertIn('Fecha: 04/12/2026', texto)

    def test_flujo_completo_dpr_crear_aprobar_y_modificar_via_planilla(self):
        # Documento referenciado existente + referencia pendiente
        doc_ref = Documento.objects.create(
            tipo_id='procedimientos_especificos',
            nombre='Procedimiento de recepción en almacén',
            codigo='FS-PRE-007',
            empresa='FS',
            estado='activo',
            clasificacion='publico',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
        )

        self.client.force_login(self.user_jefe_ti)
        # 1. Crear como borrador
        r_draft = self.client.post(
            reverse('documentos:crear_documento', args=['descripcion_procesos']),
            {
                'empresa': 'FS',
                'secuencia': '008',
                'nombre': 'Almacenamiento FS',
                'descripcion': 'Control de almacenamiento en Fuente de Soda',
                'clasificacion': 'publico',
                'accion': 'borrador',
                'datos_dpr_json': json.dumps(_payload_dpr_completo([self.indicadores[0].id])),
                'documentos_relacionados': [str(doc_ref.id)],
                'referencias_pendientes_json': json.dumps(['FS-PRE-999']),
            },
        )
        self.assertEqual(r_draft.status_code, 302)
        doc = Documento.objects.get(codigo='FS-DPR-008')
        self.assertEqual(doc.estado, 'borrador')
        self.assertTrue(doc.archivo.name.endswith('.pdf'))
        self.assertEqual(doc.indicadores_dpr.count(), 1)
        self.assertTrue(doc.documentos_relacionados.filter(pk=doc_ref.pk).exists())
        self.assertTrue(ReferenciaDocumento.objects.filter(documento=doc, codigo_destino='FS-PRE-999').exists())
        self.assertTrue(SolicitudCambio.objects.filter(documento=doc, operacion='creacion').exists())

        # 2. Editar borrador añadiendo segundo indicador y enviar a aprobación
        r_send = self.client.post(
            reverse('documentos:editar_borrador', args=['descripcion_procesos', doc.uuid]),
            {
                'nombre': 'Almacenamiento FS Revisado',
                'descripcion': 'Control completo de almacenamiento',
                'clasificacion': 'publico',
                'accion': 'enviar',
                'datos_dpr_json': json.dumps(
                    _payload_dpr_completo([self.indicadores[0].id, self.indicadores[1].id])
                ),
                'documentos_relacionados': [str(doc_ref.id)],
                'referencias_pendientes_json': json.dumps(['FS-PRE-999']),
            },
        )
        self.assertEqual(r_send.status_code, 302)
        doc.refresh_from_db()
        self.assertEqual(doc.estado, 'en_revision')
        self.assertEqual(doc.indicadores_dpr.count(), 2)
        self.assertTrue(SolicitudAprobacionDocumento.objects.filter(documento=doc).exists())

        # 3. Aprobar creación -> pasa a activo, fija vigencia y regenera PDF con 2 indicadores
        solic_final = SolicitudAprobacionDocumento.objects.filter(
            documento=doc, es_final=True,
        ).first() or SolicitudAprobacionDocumento.objects.filter(documento=doc).first()
        solic_final.aprobador = self.user_admin
        solic_final.estado = 'aprobada'
        solic_final.save()
        solic_final.aplicar_cambio()

        doc.refresh_from_db()
        self.assertEqual(doc.estado, 'activo')
        self.assertIsNotNone(doc.fecha_vigencia)
        with doc.archivo.open('rb') as fh:
            txt_aprob = '\n'.join(p.extract_text() or '' for p in PdfReader(fh).pages)
        self.assertIn('Almacenamiento FS Revisado', txt_aprob)
        self.assertIn('Indicador Gestión 2', txt_aprob)

        # 4. Editar DPR activo redirige a /documentos/dpr/<uuid>/modificar/
        r_red = self.client.get(reverse('documentos:editar', args=['descripcion_procesos', doc.uuid]))
        self.assertRedirects(
            r_red,
            reverse('documentos:dpr_modificar', args=[doc.uuid]),
            fetch_redirect_response=False,
        )

        # 5. Enviar Planilla de Cambio digital agregando el 3er indicador
        r_mod = self.client.post(
            reverse('documentos:dpr_modificar', args=[doc.uuid]),
            {
                'nombre': 'Almacenamiento FS v2',
                'descripcion': 'Actualización con indicador 3',
                'clasificacion': 'publico',
                'justificacion': 'Se incorpora el tercer indicador de no conformidades',
                'accion': 'enviar',
                'datos_dpr_json': json.dumps(
                    _payload_dpr_completo([i.id for i in self.indicadores])
                ),
                'documentos_relacionados': [str(doc_ref.id)],
                'referencias_pendientes_json': json.dumps([]),
            },
        )
        self.assertEqual(r_mod.status_code, 302)
        doc.refresh_from_db()
        self.assertEqual(doc.estado, 'en_revision')
        planilla = PlanillaCambios.objects.get(documento=doc)
        self.assertEqual(planilla.version_destino, '2')
        self.assertTrue(planilla.archivo_propuesto.name.endswith('.pdf'))
        self.assertIsNotNone(planilla.datos_dpr_propuestos)

        # 6. Al aprobar la planilla, sube a v2, sincroniza los 3 indicadores y regenera PDF v2
        aplicar_planilla_al_documento(planilla, usuario=self.user_admin)
        doc.refresh_from_db()
        self.assertEqual(doc.version_actual, '2')
        self.assertEqual(doc.estado, 'activo')
        self.assertEqual(doc.indicadores_dpr.count(), 3)
        v2 = VersionDocumento.objects.get(documento=doc, numero_version='2')
        self.assertIsNotNone(v2.datos_dpr)
        with doc.archivo.open('rb') as fh:
            txt_v2 = '\n'.join(p.extract_text() or '' for p in PdfReader(fh).pages)
        self.assertIn('Almacenamiento FS v2', txt_v2)
        self.assertIn('Indicador Gestión 3', txt_v2)

    def test_dpr_digital_alimenta_lista_maestra_sgc_for_006(self):
        plantilla = crear_plantilla_for_006(
            os.path.join(TEST_MEDIA, 'for006_dpr_test.xlsx'),
        )
        call_command(
            'integrar_formatos_sgc', solo='006', apply=True, verbosity=0,
            plantilla=plantilla, stdout=io.StringIO(),
        )
        p_vig = Periodo.objects.create(nombre='2 años', meses=24, activo=True)
        p_ret = Periodo.objects.create(nombre='5 años', meses=60, activo=True)

        self.client.force_login(self.user_jefe_ti)

        # 1. Borrador y en_revision NO deben aparecer en SGC-FOR-006
        with self.captureOnCommitCallbacks(execute=True):
            r_draft = self.client.post(
                reverse('documentos:crear_documento', args=['descripcion_procesos']),
                {
                    'empresa': 'FS',
                    'secuencia': '008',
                    'nombre': 'Almacenamiento FS',
                    'descripcion': 'Control de almacenamiento',
                    'clasificacion': 'confidencial',
                    'periodo_vigencia': str(p_vig.id),
                    'periodo_retencion': str(p_ret.id),
                    'accion': 'enviar',
                    'datos_dpr_json': json.dumps(_payload_dpr_completo([self.indicadores[0].id])),
                    'departamentos_afectados': [str(self.depto_ti.id)],
                    'referencias_pendientes_json': json.dumps([]),
                },
            )
        self.assertEqual(r_draft.status_code, 302)
        doc = Documento.objects.get(codigo='FS-DPR-008')
        self.assertEqual(doc.estado, 'en_revision')
        self.assertEqual(doc.periodo_vigencia_id, p_vig.id)
        self.assertEqual(doc.periodo_retencion_id, p_ret.id)
        self.assertTrue(doc.departamentos_afectados.filter(pk=self.depto_ti.pk).exists())

        reg = svc_for_006.registro_lista_maestra()
        self.assertFalse(
            any(f.get('_clave') == 'FS-DPR-008' for f in svc_for_006.filas(reg))
        )

        # 2. Al aprobar el DPR, el signal lo inserta en la Lista Maestra con Dueño del proceso
        solic_final = SolicitudAprobacionDocumento.objects.filter(
            documento=doc, es_final=True,
        ).first() or SolicitudAprobacionDocumento.objects.filter(documento=doc).first()
        solic_final.aprobador = self.user_admin
        solic_final.estado = 'aprobada'
        solic_final.save()
        with self.captureOnCommitCallbacks(execute=True):
            solic_final.aplicar_cambio()

        reg = svc_for_006.registro_lista_maestra()
        filas = svc_for_006.filas(reg)
        fila = next((f for f in filas if f.get('_clave') == 'FS-DPR-008'), None)
        self.assertIsNotNone(fila)
        self.assertEqual(fila['codigo'], 'FS-DPR-008')
        self.assertEqual(fila['titulo'], 'Almacenamiento FS')
        self.assertEqual(fila['ext_int'], 'si')
        self.assertEqual(fila['uso'], 'Interno/Confidencial')
        self.assertEqual(fila['version'], '1')
        self.assertEqual(fila['edicion'], '1')
        self.assertTrue(fila['fecha'])
        self.assertEqual(fila['permanencia_activo'], '2 años')
        self.assertEqual(fila['permanencia_inactivo'], '5 años')
        self.assertEqual(fila['responsable'], 'Administrador (ADM)')
        self.assertEqual(fila['empresa'], 'Fuente de Soda')

        # 3. Campos manuales editados en Lista Maestra se conservan tras modificar DPR
        fila['forma_archivo'] = 'Digital/ Carpeta SGC'
        fila['distribucion'] = 'Fuente de Soda'
        fila['_manual'] = ['forma_archivo', 'distribucion']
        reg.respuestas = {**(reg.respuestas or {}), 'documentos': filas}
        reg.save(update_fields=['respuestas', 'actualizado'])

        payload_v2 = _payload_dpr_completo([self.indicadores[0].id, self.indicadores[1].id])
        payload_v2['dueno_proceso'] = 'Coordinador de Fuente de Soda'
        r_mod = self.client.post(
            reverse('documentos:dpr_modificar', args=[doc.uuid]),
            {
                'nombre': 'Almacenamiento FS v2',
                'descripcion': 'Actualización del proceso',
                'clasificacion': 'confidencial',
                'justificacion': 'Cambio de responsable y actualización v2',
                'accion': 'enviar',
                'datos_dpr_json': json.dumps(payload_v2),
                'referencias_pendientes_json': json.dumps([]),
            },
        )
        self.assertEqual(r_mod.status_code, 302)
        planilla = PlanillaCambios.objects.get(documento=doc)
        with self.captureOnCommitCallbacks(execute=True):
            aplicar_planilla_al_documento(planilla, usuario=self.user_admin)

        reg = svc_for_006.registro_lista_maestra()
        filas_v2 = svc_for_006.filas(reg)
        coincidencias = [f for f in filas_v2 if f.get('_clave') == 'FS-DPR-008']
        self.assertEqual(len(coincidencias), 1)
        fila_v2 = coincidencias[0]
        self.assertEqual(fila_v2['version'], '2')
        self.assertEqual(fila_v2['titulo'], 'Almacenamiento FS v2')
        self.assertEqual(fila_v2['responsable'], 'Coordinador de Fuente de Soda')
        self.assertEqual(fila_v2['forma_archivo'], 'Digital/ Carpeta SGC')
        self.assertEqual(fila_v2['distribucion'], 'Fuente de Soda')

        # 4. Exportar XLSX oficial SGC-FOR-006 incluye el DPR actualizado
        xlsx_bytes = svc_for_006.generar_xlsx(reg)
        wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
        hoja = wb[svc_for_006.HOJA_FOR_006]
        textos_celdas = {
            str(hoja.cell(row=r, column=c).value)
            for r in range(13, 36)
            for c in range(1, 15)
            if hoja.cell(row=r, column=c).value is not None
        }
        self.assertIn('FS-DPR-008', textos_celdas)
        self.assertIn('Almacenamiento FS v2', textos_celdas)
        self.assertIn('Coordinador de Fuente de Soda', textos_celdas)
        self.assertIn('Fuente de Soda', textos_celdas)


@override_settings(MEDIA_ROOT=TEST_MEDIA)
class DPRsOficialesFSTest(BaseDocumentosTest):
    """Pruebas del catálogo oficial FS-DPR-001..FS-DPR-013 y comando cargar_dprs_oficiales."""

    @classmethod
    def setUpTestData(cls):
        with patch(MONGO_PATCH_TARGET, return_value=MagicMock()):
            super().setUpTestData()
        call_command('poblar_tipos_documento', stdout=io.StringIO())

    def setUp(self):
        super().setUp()
        self._mongo = patch(MONGO_PATCH_TARGET, return_value=MagicMock())
        self._mongo.start()
        self.addCleanup(self._mongo.stop)

    def test_construccion_y_validacion_13_dprs_oficiales_fs(self):
        items = construir_dprs_oficiales('FS')
        self.assertEqual(len(items), 13)
        codigos = [it['codigo'] for it in items]
        self.assertEqual(codigos, [f'FS-DPR-{i:03d}' for i in range(1, 14)])
        nombres_ind = [ind['nombre'] for it in items for ind in it['indicadores']]
        self.assertEqual(len(nombres_ind), 31)
        self.assertEqual(len({n.lower() for n in nombres_ind}), 31)
        for it in items:
            self.assertGreaterEqual(len(it['datos_dpr']['flujograma']['nodes']), 5)
            self.assertGreaterEqual(len(it['indicadores']), 1)

    def test_comando_cargar_dprs_oficiales_dry_run_carga_idempotencia_y_lista_maestra(self):
        plantilla = crear_plantilla_for_006(
            os.path.join(TEST_MEDIA, 'for006_oficial_dprs.xlsx'),
        )
        call_command(
            'integrar_formatos_sgc', solo='006', apply=True, verbosity=0,
            plantilla=plantilla, stdout=io.StringIO(),
        )

        out_dry = io.StringIO()
        call_command('cargar_dprs_oficiales', empresa='FS', dry_run=True, stdout=out_dry)
        self.assertIn('[DRY-RUN] 13 DPRs FS válidos', out_dry.getvalue())
        self.assertEqual(Documento.objects.filter(codigo__startswith='FS-DPR-').count(), 0)

        out_load = io.StringIO()
        with self.captureOnCommitCallbacks(execute=True):
            call_command('cargar_dprs_oficiales', empresa='FS', stdout=out_load)
        self.assertIn('13 creados, 0 actualizados, 0 omitidos', out_load.getvalue())
        self.assertIn('31 creados, 0 reutilizados', out_load.getvalue())

        docs = Documento.objects.filter(codigo__startswith='FS-DPR-', estado='activo')
        self.assertEqual(docs.count(), 13)
        self.assertEqual(Indicador.objects.count(), 31)
        self.assertEqual(IndicadorDPR.objects.filter(documento__in=docs).count(), 31)
        self.assertGreater(ReferenciaDocumento.objects.filter(documento__in=docs).count(), 0)

        for doc in docs:
            self.assertTrue(doc.archivo.name.endswith('.pdf'))
            with doc.archivo.open('rb') as fh:
                txt = '\n'.join(p.extract_text() or '' for p in PdfReader(fh).pages)
            self.assertIn('SGC-FOR-017', txt)
            self.assertIn(doc.codigo, txt)

        reg = svc_for_006.registro_lista_maestra()
        filas_fs = [f for f in svc_for_006.filas(reg) if (f.get('_clave') or '').startswith('FS-DPR-')]
        self.assertEqual(len(filas_fs), 13)
        self.assertTrue(all(f.get('empresa') == 'Fuente de Soda' for f in filas_fs))

        # Segunda ejecución es idempotente
        out_idem = io.StringIO()
        call_command('cargar_dprs_oficiales', empresa='FS', stdout=out_idem)
        self.assertIn('0 creados, 0 actualizados, 13 omitidos', out_idem.getvalue())


@override_settings(MEDIA_ROOT=TEST_MEDIA)
class IndicadoresAgrupadosYAlcanceGGTest(BaseDocumentosTest):
    """Pruebas de agrupación Empresa -> Departamento, vista tabla y seguimiento global de GG."""

    def setUp(self):
        super().setUp()
        self._mongo = patch(MONGO_PATCH_TARGET, return_value=MagicMock())
        self._mongo.start()
        self.addCleanup(self._mongo.stop)
        self.addCleanup(invalidar_empresas)
        self.addCleanup(invalidar_departamentos)
        self.client = Client()

        self.emp_corp = Empresa.objects.get(codigo='CORP')
        self.emp_pth = Empresa.objects.get(codigo='PTH')
        self.emp_fs = Empresa.objects.get(codigo='FS')

        self.depto_gg.empresa = self.emp_corp
        self.depto_gg.save(update_fields=['empresa'])
        self.depto_ti.empresa = self.emp_pth
        self.depto_ti.save(update_fields=['empresa'])
        # self.depto_th permanece sin empresa asignada (huérfano) para probar el bloque fallback

        self.ind_gg = Indicador.objects.create(
            nombre='Indicador Estratégico GG',
            objetivo='Medir cumplimiento estratégico',
            tipo_calculo='porcentaje',
            etiqueta_numerador='Objetivos logrados',
            etiqueta_denominador='Total objetivos',
            departamento=self.depto_gg,
            creado_por=self.user_jefe_gg,
        )
        self.ind_ti = Indicador.objects.create(
            nombre='Indicador Disponibilidad TI',
            objetivo='Medir uptime infraestructura',
            tipo_calculo='porcentaje',
            etiqueta_numerador='Horas online',
            etiqueta_denominador='Horas totales',
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        self.ind_th_huerfano = Indicador.objects.create(
            nombre='Indicador Clima TH',
            objetivo='Medir clima laboral',
            tipo_calculo='valor_directo',
            etiqueta_numerador='Puntaje promedio',
            departamento=self.depto_th,
            creado_por=self.user_jefe_th,
        )

    @staticmethod
    def _tags_emp_group(html):
        return re.findall(r'<details\b[^>]*class="[^"]*ind-emp-group[^"]*"[^>]*>', html)

    def test_agrupacion_empresa_depto_acordeon_filtros_y_paginacion_tabla(self):
        # 1. Admin sin filtros: empresas colapsadas por defecto, bloques por empresa + huérfano
        self.client.force_login(self.user_admin)
        r_adm = self.client.get(reverse('documentos:indicadores_lista'))
        self.assertEqual(r_adm.status_code, 200)
        self.assertEqual(r_adm.context['vista'], 'agrupado')
        self.assertFalse(r_adm.context['auto_expandir'])
        self.assertTrue(r_adm.context['ve_todos_deptos'])

        tags_adm = self._tags_emp_group(r_adm.content.decode('utf-8'))
        self.assertEqual(len(tags_adm), 3)  # CORP (GG), PTH (TI), Sin empresa (TH)
        self.assertFalse(any(re.search(r'\bopen\b', t) for t in tags_adm))

        # Bloque huérfano visible para admin con enlace a asignar empresa
        self.assertContains(r_adm, 'Indicador Clima TH')
        self.assertContains(r_adm, 'Asignar empresa')
        self.assertContains(r_adm, reverse('documentos:empresas_lista'))

        # 2. Al filtrar o buscar (q, empresa, departamento) el acordeón auto-expande
        r_q = self.client.get(reverse('documentos:indicadores_lista') + '?q=PTH')
        self.assertEqual(r_q.status_code, 200)
        self.assertTrue(r_q.context['auto_expandir'])
        self.assertContains(r_q, 'Indicador Disponibilidad TI')
        self.assertNotContains(r_q, 'Indicador Estratégico GG')
        tags_q = self._tags_emp_group(r_q.content.decode('utf-8'))
        self.assertEqual(len(tags_q), 1)
        self.assertTrue(all(re.search(r'\bopen\b', t) for t in tags_q))

        r_emp = self.client.get(
            reverse('documentos:indicadores_lista') + f'?empresa={self.emp_corp.id}',
        )
        self.assertEqual(r_emp.status_code, 200)
        self.assertTrue(r_emp.context['auto_expandir'])
        self.assertContains(r_emp, 'Indicador Estratégico GG')
        self.assertNotContains(r_emp, 'Indicador Disponibilidad TI')

        r_huerf = self.client.get(reverse('documentos:indicadores_lista') + '?empresa=sin_empresa')
        self.assertEqual(r_huerf.status_code, 200)
        self.assertContains(r_huerf, 'Indicador Clima TH')
        self.assertNotContains(r_huerf, 'Indicador Disponibilidad TI')

        r_depto = self.client.get(
            reverse('documentos:indicadores_lista') + f'?departamento={self.depto_ti.id}',
        )
        self.assertEqual(r_depto.status_code, 200)
        self.assertContains(r_depto, 'Indicador Disponibilidad TI')
        self.assertNotContains(r_depto, 'Indicador Clima TH')

        # 3. Jefe TI solo ve su departamento -> acordeón abierto automáticamente, sin enlace "Asignar empresa"
        self.client.force_login(self.user_jefe_ti)
        r_ti = self.client.get(reverse('documentos:indicadores_lista'))
        self.assertEqual(r_ti.status_code, 200)
        self.assertFalse(r_ti.context['ve_todos_deptos'])
        self.assertTrue(r_ti.context['auto_expandir'])
        self.assertContains(r_ti, 'Indicador Disponibilidad TI')
        self.assertNotContains(r_ti, 'Indicador Estratégico GG')
        self.assertNotContains(r_ti, 'Asignar empresa')
        tags_ti = self._tags_emp_group(r_ti.content.decode('utf-8'))
        self.assertEqual(len(tags_ti), 1)
        self.assertTrue(re.search(r'\bopen\b', tags_ti[0]))

        # 4. Vista tabla con paginación conserva ?vista=tabla, empresa y departamento
        self.client.force_login(self.user_admin)
        for i in range(1, 25):
            Indicador.objects.create(
                nombre=f'Indicador Extra TI {i:02d}',
                objetivo='Volumen para paginación',
                tipo_calculo='valor_directo',
                etiqueta_numerador='Conteo',
                departamento=self.depto_ti,
                creado_por=self.user_admin,
            )

        url_tabla = (
            reverse('documentos:indicadores_lista')
            + f'?vista=tabla&empresa={self.emp_pth.id}&departamento={self.depto_ti.id}'
        )
        r_p1 = self.client.get(url_tabla)
        self.assertEqual(r_p1.status_code, 200)
        self.assertEqual(r_p1.context['vista'], 'tabla')
        self.assertGreater(r_p1.context['page_obj'].paginator.num_pages, 1)
        html_p1 = r_p1.content.decode('utf-8')
        self.assertIn('vista=tabla', html_p1)
        self.assertIn(f'empresa={self.emp_pth.id}', html_p1)
        self.assertIn(f'departamento={self.depto_ti.id}', html_p1)
        self.assertIn('page=2', html_p1)

        r_p2 = self.client.get(url_tabla + '&page=2')
        self.assertEqual(r_p2.status_code, 200)
        self.assertEqual(r_p2.context['page_obj'].number, 2)

    def test_jefe_gg_seguimiento_global_solo_lectura_y_delegacion_aislada(self):
        # 1. Jefe natural de GG ve todas las empresas/departamentos en lista, API y detalle
        self.client.force_login(self.user_jefe_gg)
        r_gg = self.client.get(reverse('documentos:indicadores_lista'))
        self.assertEqual(r_gg.status_code, 200)
        self.assertTrue(r_gg.context['ve_todos_deptos'])
        self.assertFalse(r_gg.context['auto_expandir'])
        self.assertContains(r_gg, 'Indicador Estratégico GG')
        self.assertContains(r_gg, 'Indicador Disponibilidad TI')
        self.assertContains(r_gg, 'Indicador Clima TH')
        # GG no ve link administrativo "Asignar empresa"
        self.assertNotContains(r_gg, 'Asignar empresa')

        # En grupos, solo el indicador propio (GG) es editable por jefe_gg
        grupos = r_gg.context['grupos_empresas']
        mapa_edit = {
            ind.id: getattr(ind, 'puede_editar_usuario', None)
            for grp in grupos
            for dep in grp['departamentos']
            for ind in dep['indicadores']
        }
        self.assertTrue(mapa_edit[self.ind_gg.id])
        self.assertFalse(mapa_edit[self.ind_ti.id])
        self.assertFalse(mapa_edit[self.ind_th_huerfano.id])

        # El botón de editar aparece para ind_gg y no para ind_ti
        html_gg = r_gg.content.decode('utf-8')
        self.assertIn(reverse('documentos:indicador_editar', args=[self.ind_gg.uuid]), html_gg)
        self.assertNotIn(reverse('documentos:indicador_editar', args=[self.ind_ti.uuid]), html_gg)

        # API de búsqueda devuelve los 3 indicadores para jefe_gg
        r_api_gg = self.client.get(reverse('documentos:api_indicadores_buscar'))
        self.assertEqual(r_api_gg.status_code, 200)
        ids_api = {item['id'] for item in r_api_gg.json()['indicadores']}
        self.assertEqual(ids_api, {self.ind_gg.id, self.ind_ti.id, self.ind_th_huerfano.id})

        # Detalle de indicador externo permitido en solo lectura
        r_det_ti = self.client.get(reverse('documentos:indicador_detalle', args=[self.ind_ti.uuid]))
        self.assertEqual(r_det_ti.status_code, 200)
        self.assertFalse(r_det_ti.context['puede_gestionar'])
        self.assertNotIn(
            reverse('documentos:indicador_editar', args=[self.ind_ti.uuid]),
            r_det_ti.content.decode('utf-8'),
        )

        # Edición o creación sobre departamento ajeno (TI) bloqueada para jefe_gg
        r_edit_ti_forbid = self.client.get(
            reverse('documentos:indicador_editar', args=[self.ind_ti.uuid]),
        )
        self.assertRedirects(
            r_edit_ti_forbid,
            reverse('documentos:indicadores_lista'),
            fetch_redirect_response=False,
        )

        r_api_crear_ti = self.client.post(
            reverse('documentos:api_indicador_crear'),
            data=json.dumps({
                'nombre': 'Intento Externo GG',
                'objetivo': 'No permitido fuera de GG',
                'tipo_calculo': 'valor_directo',
                'etiqueta_numerador': 'N',
                'departamento': self.depto_ti.id,
            }),
            content_type='application/json',
        )
        self.assertEqual(r_api_crear_ti.status_code, 400)
        self.assertFalse(Indicador.objects.filter(nombre='Intento Externo GG').exists())

        r_html_crear_ti = self.client.post(
            reverse('documentos:indicador_crear'),
            {
                'nombre': 'Intento HTML Externo GG',
                'objetivo': 'No permitido fuera de GG',
                'tipo_calculo': 'valor_directo',
                'etiqueta_numerador': 'N',
                'departamento': self.depto_ti.id,
            },
        )
        self.assertEqual(r_html_crear_ti.status_code, 200)
        self.assertFalse(Indicador.objects.filter(nombre='Intento HTML Externo GG').exists())

        # Creación y edición dentro de GG sí permitida para jefe_gg
        with patch('documentos.views_indicadores.registrar_log_iso'):
            r_api_crear_gg = self.client.post(
                reverse('documentos:api_indicador_crear'),
                data=json.dumps({
                    'nombre': 'Nuevo Indicador Propio GG',
                    'objetivo': 'Permitido en GG',
                    'tipo_calculo': 'valor_directo',
                    'etiqueta_numerador': 'N',
                }),
                content_type='application/json',
            )
        self.assertEqual(r_api_crear_gg.status_code, 201)
        ind_nuevo_gg = Indicador.objects.get(id=r_api_crear_gg.json()['indicador']['id'])
        self.assertEqual(ind_nuevo_gg.departamento_id, self.depto_gg.id)

        r_edit_gg = self.client.get(reverse('documentos:indicador_editar', args=[self.ind_gg.uuid]))
        self.assertEqual(r_edit_gg.status_code, 200)

        # 2. Delegado temporal de GG NO hereda visibilidad global de TI/TH
        hoy = date.today()
        DelegacionJefatura.objects.create(
            jefe=self.user_jefe_gg,
            delegado=self.user_coordinador,
            departamento=self.depto_gg,
            fecha_inicio=hoy - timedelta(days=1),
            fecha_fin=hoy + timedelta(days=2),
            activa=True,
        )
        self.client.force_login(self.user_coordinador)
        r_del = self.client.get(reverse('documentos:indicadores_lista'))
        self.assertEqual(r_del.status_code, 200)
        self.assertFalse(r_del.context['ve_todos_deptos'])
        self.assertTrue(r_del.context['auto_expandir'])
        self.assertContains(r_del, 'Indicador Estratégico GG')
        self.assertNotContains(r_del, 'Indicador Disponibilidad TI')
        self.assertNotContains(r_del, 'Indicador Clima TH')

        r_del_api = self.client.get(reverse('documentos:api_indicadores_buscar'))
        self.assertEqual(r_del_api.status_code, 200)
        ids_del = {item['id'] for item in r_del_api.json()['indicadores']}
        self.assertNotIn(self.ind_ti.id, ids_del)
        self.assertNotIn(self.ind_th_huerfano.id, ids_del)
        self.assertIn(self.ind_gg.id, ids_del)

        self.assertRedirects(
            self.client.get(reverse('documentos:indicador_detalle', args=[self.ind_ti.uuid])),
            reverse('documentos:indicadores_lista'),
            fetch_redirect_response=False,
        )


@override_settings(MEDIA_ROOT=TEST_MEDIA)
class DprRiesgosOportunidadesYFodaTest(BaseDocumentosTest):
    """Pruebas Lote 1: Riesgos y Oportunidades en DPR, PDF, adecuación y sincronización FODA."""

    def setUp(self):
        super().setUp()
        self._mongo = patch(MONGO_PATCH_TARGET, return_value=MagicMock())
        self._mongo.start()
        self.addCleanup(self._mongo.stop)
        self.client = Client()
        call_command('poblar_tipos_documento', stdout=io.StringIO())
        self.tipo_dpr = TipoDocumento.objects.get(key='descripcion_procesos')

    def test_validacion_y_pdf_riesgos_oportunidades(self):
        base = _payload_dpr_completo()
        base['riesgos'] = []
        base['oportunidades'] = []

        # En borrador (parcial=True) permite omitir R/O
        datos_parcial, err_parcial = validar_datos_dpr(base, parcial=True)
        self.assertEqual(err_parcial, [])
        self.assertEqual(datos_parcial['riesgos'], [])

        # En envío definitivo (parcial=False) exige ambos
        _, err_envio = validar_datos_dpr(base, parcial=False)
        self.assertEqual(len(err_envio), 2)

        # Con exigir_riesgos_oportunidades=False tolera DPRs baseline
        _, err_base = validar_datos_dpr(base, parcial=False, exigir_riesgos_oportunidades=False)
        self.assertEqual(err_base, [])

        completo = _payload_dpr_completo()
        completo['riesgos'] = [
            {
                'id': 'risk-keep-1',
                'clasificacion': 'A',
                'nivel': 'ALTO',
                'descripcion': 'Demora aduanera & <crítica>',
            },
        ]
        completo['oportunidades'] = [
            {'id': 'opp-keep-1', 'clasificacion': 'O', 'descripcion': 'Convenio regional & <nuevo>'},
        ]
        datos_ok, err_ok = validar_datos_dpr(completo, parcial=False)
        self.assertEqual(err_ok, [])
        self.assertEqual(datos_ok['riesgos'][0]['id'], 'risk-keep-1')
        self.assertEqual(datos_ok['riesgos'][0]['nivel'], 'ALTO')
        self.assertEqual(datos_ok['oportunidades'][0]['id'], 'opp-keep-1')

        doc_tmp = Documento(
            tipo=self.tipo_dpr,
            nombre='Proceso Prueba R/O',
            codigo='TI-DPR-099',
            empresa='FS',
            version_actual='1',
            revision='1',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
        )
        ctx = construir_contexto_pdf_dpr(doc_tmp, datos_ok)
        pdf_bytes = generar_pdf_dpr(ctx)
        reader = PdfReader(io.BytesIO(pdf_bytes))
        texto = '\n'.join(p.extract_text() or '' for p in reader.pages)
        self.assertIn('RIESGOS DEL PROCESO:', texto)
        self.assertIn('[Alto]', texto)
        self.assertIn('Demora aduanera & <crítica>', texto)
        self.assertIn('OPORTUNIDADES DEL PROCESO (O):', texto)
        self.assertIn('Convenio regional & <nuevo>', texto)
        self.assertNotIn('<b>', texto)

    def test_adecuar_dpr_existente_regenera_pdf_y_sincroniza_foda(self):
        from documentos.models import (
            AnalisisContextoAnual,
            EvaluacionRiesgo,
            FactorContexto,
            PlanTratamientoContexto,
            VersionDocumento,
        )
        from documentos.services.dpr import dpr_pendiente_riesgos_oportunidades, guardar_pdf_dpr

        datos_sin_ro = _payload_dpr_completo()
        datos_sin_ro['riesgos'] = []
        datos_sin_ro['oportunidades'] = []
        doc = Documento.objects.create(
            tipo=self.tipo_dpr,
            nombre='Operaciones Base',
            codigo='FS-DPR-090',
            empresa='FS',
            version_actual='1',
            revision='1',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            datos_dpr=datos_sin_ro,
        )
        ver = VersionDocumento.objects.create(
            documento=doc, numero_version='1', activa=True, creado_por=self.user_jefe_ti,
        )
        guardar_pdf_dpr(doc, datos_sin_ro, version_obj=ver)
        self.assertTrue(dpr_pendiente_riesgos_oportunidades(doc))

        self.client.force_login(self.user_jefe_ti)
        resp_det = self.client.get(reverse('documentos:detalle', args=['descripcion_procesos', doc.uuid]))
        self.assertEqual(resp_det.status_code, 200)
        self.assertContains(resp_det, 'Completar Riesgos y Oportunidades')

        url_adecuar = reverse('documentos:dpr_adecuar_riesgos_oportunidades', args=[doc.uuid])
        self.assertEqual(self.client.get(url_adecuar).status_code, 200)

        payload_ro = {
            'riesgos': [
                {
                    'id': 'fs-r-1',
                    'clasificacion': 'D',
                    'nivel': 'EXTREMO',
                    'descripcion': 'Falla de refrigeración principal',
                },
                {
                    'id': 'fs-r-2',
                    'clasificacion': 'A',
                    'nivel': 'BAJO',
                    'descripcion': 'Incremento estacional de precios',
                },
            ],
            'oportunidades': [
                {'id': 'fs-o-1', 'clasificacion': 'O', 'descripcion': 'Digitalización de comandas en barra'},
            ],
        }
        with patch('documentos.views_dpr.registrar_log_iso'):
            resp_post = self.client.post(
                url_adecuar,
                data={'riesgos_oportunidades_json': json.dumps(payload_ro)},
            )
        self.assertRedirects(
            resp_post,
            reverse('documentos:detalle', args=['descripcion_procesos', doc.uuid]),
        )
        doc.refresh_from_db()
        self.assertFalse(dpr_pendiente_riesgos_oportunidades(doc))
        self.assertEqual(len(doc.datos_dpr['riesgos']), 2)
        self.assertEqual(doc.datos_dpr['riesgos'][0]['id'], 'fs-r-1')
        self.assertEqual(doc.datos_dpr['riesgos'][0]['nivel'], 'EXTREMO')
        self.assertEqual(doc.datos_dpr['riesgos'][1]['nivel'], 'BAJO')

        # Verificar PDF regenerado contiene los nuevos riesgos y oportunidades
        doc.archivo.open('rb')
        try:
            pdf_txt = '\n'.join(p.extract_text() or '' for p in PdfReader(doc.archivo).pages)
        finally:
            doc.archivo.close()
        self.assertIn('[Extremo]', pdf_txt)
        self.assertIn('[Bajo]', pdf_txt)
        self.assertIn('Falla de refrigeración principal', pdf_txt)
        self.assertIn('Digitalización de comandas en barra', pdf_txt)

        # Verificar sincronización con FODA, Riesgos, severidad inicial, PTR y PAO
        analisis = AnalisisContextoAnual.objects.get(departamento=self.depto_ti, ambito='departamental')
        factores_dpr = list(FactorContexto.objects.filter(analisis=analisis, herramienta='dpr', origen_dpr=doc))
        self.assertEqual(len(factores_dpr), 3)
        self.assertEqual({f.clasificacion for f in factores_dpr}, {'D', 'A', 'O'})
        for f in factores_dpr:
            self.assertEqual(f.creado_por_id, self.user_jefe_ti.id)
            self.assertEqual(f.origen_departamento_id, self.depto_ti.id)
            self.assertIn('[FS-DPR-090]', f.descripcion)

        evs = {
            ev.factor.origen_dpr_item_id: ev.severidad
            for ev in EvaluacionRiesgo.objects.filter(analisis=analisis, activo=True).select_related('factor')
        }
        self.assertEqual(evs, {'fs-r-1': 'EXTREMO', 'fs-r-2': 'BAJO'})
        self.assertEqual(PlanTratamientoContexto.objects.filter(analisis=analisis, tipo='PTR', activo=True).count(), 1)
        self.assertEqual(PlanTratamientoContexto.objects.filter(analisis=analisis, tipo='PAO', activo=True).count(), 1)

    def test_bloqueo_envio_borrador_sin_ro_e_hidratacion_en_modificar(self):
        from documentos.models import PlanillaCambios
        from documentos.services.dpr import guardar_pdf_dpr

        # 1. Borrador sin riesgos/oportunidades no se puede enviar directo a revisión
        datos_borr = _payload_dpr_completo()
        datos_borr['riesgos'] = []
        datos_borr['oportunidades'] = []
        doc_borr = Documento.objects.create(
            tipo=self.tipo_dpr,
            nombre='Borrador Incompleto',
            codigo='TI-DPR-091',
            empresa='PTCA',
            version_actual='1',
            revision='0',
            estado='borrador',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            datos_dpr=datos_borr,
        )
        self.client.force_login(self.user_jefe_ti)
        resp_env = self.client.post(
            reverse('documentos:enviar_documento', args=['descripcion_procesos', doc_borr.uuid]),
        )
        self.assertRedirects(
            resp_env,
            reverse('documentos:detalle', args=['descripcion_procesos', doc_borr.uuid]),
        )
        doc_borr.refresh_from_db()
        self.assertEqual(doc_borr.estado, 'borrador')

        # 2. Hidratación en dpr_modificar (GET normal, error POST, y ?planilla=<uuid>)
        datos_act = _payload_dpr_completo()
        doc_act = Documento.objects.create(
            tipo=self.tipo_dpr,
            nombre='Proceso Activo Existente',
            descripcion='Descripción actual vigente',
            clasificacion='interno',
            codigo='TI-DPR-092',
            empresa='PTCA',
            version_actual='1',
            revision='1',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            datos_dpr=datos_act,
        )
        guardar_pdf_dpr(doc_act, datos_act)

        url_mod = reverse('documentos:dpr_modificar', args=[doc_act.uuid])
        r_get = self.client.get(url_mod)
        self.assertEqual(r_get.status_code, 200)
        self.assertEqual(r_get.context['nombre_val'], 'Proceso Activo Existente')
        self.assertEqual(r_get.context['datos_dpr']['riesgos'][0]['id'], 'r-dpr-1')

        # POST con error de validación (sin justificación) debe preservar el nombre editado
        r_err = self.client.post(
            url_mod,
            data={
                'accion': 'enviar',
                'nombre': 'Nombre Editado Temporal',
                'descripcion': 'Desc Temporal',
                'clasificacion': 'confidencial',
                'justificacion': '',
                'datos_dpr_json': json.dumps(datos_act),
            },
        )
        self.assertEqual(r_err.status_code, 200)
        self.assertEqual(r_err.context['nombre_val'], 'Nombre Editado Temporal')
        self.assertEqual(r_err.context['clasificacion_sel'], 'confidencial')

        # ?planilla=<uuid> hidrata datos propuestos desde planilla borrador
        planilla_draft = PlanillaCambios.objects.create(
            codigo='PC-TEST-99',
            documento=doc_act,
            tipo_cambio='modificacion',
            justificacion='Ajuste pendiente guardado',
            responsable=self.user_jefe_ti,
            version_destino='2',
            version_actual_snapshot='1',
            clasificacion_actual_snapshot='interno',
            datos_dpr_propuestos={**datos_act, 'dueno_proceso': 'Nuevo Dueño Borrador'},
            estado='borrador',
        )
        r_plan = self.client.get(f'{url_mod}?planilla={planilla_draft.uuid}')
        self.assertEqual(r_plan.status_code, 200)
        self.assertEqual(r_plan.context['justificacion_val'], 'Ajuste pendiente guardado')
        self.assertEqual(r_plan.context['datos_dpr']['dueno_proceso'], 'Nuevo Dueño Borrador')

    def test_crear_dpr_renderiza_selector_docs_y_distribucion_por_cargos(self):
        from documentos.models import Periodo

        Periodo.objects.get_or_create(
            nombre='1 año', defaults={'meses': 12, 'activo': True},
        )
        self.client.force_login(self.user_jefe_ti)
        with patch(
            'documentos.views_dpr.listar_cargos_catalogo',
            return_value=['ANALISTA DE SISTEMAS', 'COORDINADOR SGC'],
        ):
            r_get = self.client.get(
                reverse('documentos:crear_documento', args=['descripcion_procesos']),
            )
            self.assertEqual(r_get.status_code, 200)
            self.assertContains(r_get, 'js/documentos-selector.js')
            self.assertContains(r_get, 'id="dpr-cargo-select"')
            self.assertContains(r_get, 'ANALISTA DE SISTEMAS')
            self.assertContains(r_get, 'COORDINADOR SGC')

            datos_post = _payload_dpr_completo()
            datos_post['cargos_afectados'] = ['ANALISTA DE SISTEMAS']
            r_post = self.client.post(
                reverse('documentos:crear_documento', args=['descripcion_procesos']),
                data={
                    'accion': 'borrador',
                    'empresa': 'PTCA',
                    'secuencia': '095',
                    'nombre': 'Proceso con Cargos',
                    'descripcion': 'Prueba cargos afectados',
                    'clasificacion': 'interno',
                    'cargos_afectados': ['ANALISTA DE SISTEMAS'],
                    'datos_dpr_json': json.dumps(datos_post),
                },
            )
            doc = Documento.objects.get(codigo='PTCA-DPR-095')
            self.assertRedirects(
                r_post,
                reverse('documentos:detalle', args=['descripcion_procesos', doc.uuid]),
            )
            self.assertEqual(doc.datos_dpr['cargos_afectados'], ['ANALISTA DE SISTEMAS'])

            r_det = self.client.get(
                reverse('documentos:detalle', args=['descripcion_procesos', doc.uuid]),
            )
            self.assertContains(r_det, 'Cargos Afectados')
            self.assertContains(r_det, 'ANALISTA DE SISTEMAS')

            r_edit = self.client.get(
                reverse('documentos:editar_borrador', args=['descripcion_procesos', doc.uuid]),
            )
            self.assertEqual(r_edit.status_code, 200)
            self.assertEqual(r_edit.context['cargos_afectados_sel'], ['ANALISTA DE SISTEMAS'])

    def test_normalizacion_unicode_indicadores_y_formula_pdf(self):
        from pypdf import PdfReader
        from documentos.models import Indicador, normalizar_texto_unicode_sgc
        from documentos.services.dpr import construir_contexto_pdf_dpr
        from documentos.services.dpr_pdf import generar_pdf_dpr

        bruto = '𝑃𝑙𝑎𝑛𝑒𝑠\u200b 𝑑𝑒\u00a0𝑎𝑐𝑐𝑖ò𝑛 𝑒𝑗𝑒𝑐𝑢𝑡𝑎𝑑𝑜𝑠 ≥ 95% × m²'
        limpio = normalizar_texto_unicode_sgc(bruto)
        self.assertEqual(limpio, 'Planes de acciòn ejecutados ≥ 95% × m²')
        self.assertFalse(any(0x1D400 <= ord(c) <= 0x1D7FF for c in limpio))

        ind = Indicador.objects.create(
            nombre='Cumplimiento Planificación Unicode',
            objetivo='Evaluar 𝑒𝑗𝑒𝑐𝑢𝑐𝑖ó𝑛 de planes ≥ 95%',
            tipo_calculo='porcentaje',
            etiqueta_numerador='𝑃𝑙𝑎𝑛𝑒𝑠 𝑑𝑒 𝑎𝑐𝑐𝑖ò𝑛 𝑒𝑗𝑒𝑐𝑢𝑡𝑎𝑑𝑜𝑠',
            etiqueta_denominador='𝑇𝑜𝑡𝑎𝑙 𝑑𝑒 𝑃𝑙𝑎𝑛𝑒𝑠 𝑑𝑒 𝑎𝑐𝑐𝑖ò𝑛',
            unidad='%',
            meta_operador='gte',
            meta_valor=Decimal('95.00'),
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        self.assertEqual(ind.etiqueta_numerador, 'Planes de acciòn ejecutados')
        self.assertEqual(ind.etiqueta_denominador, 'Total de Planes de acciòn')
        self.assertEqual(ind.objetivo, 'Evaluar ejecución de planes ≥ 95%')

        payload = _payload_dpr_completo()
        doc = Documento(
            tipo=self.tipo_dpr,
            nombre='Planificación Unicode Test',
            codigo='PTH-DPR-950',
            empresa='PTH',
            version_actual='1',
            revision='0',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
        )
        ind_ctx = {
            'nombre': ind.nombre,
            'objetivo': ind.objetivo,
            'tipo_calculo': 'porcentaje',
            'etiqueta_numerador': '𝑃𝑙𝑎𝑛𝑒𝑠 𝑑𝑒 𝑎𝑐𝑐𝑖ò𝑛 𝑒𝑗𝑒𝑐𝑢𝑡𝑎𝑑𝑜𝑠',
            'etiqueta_denominador': '𝑇𝑜𝑡𝑎𝑙 𝑑𝑒 𝑃𝑙𝑎𝑛𝑒𝑠 𝑑𝑒 𝑎𝑐𝑐𝑖ò𝑛',
            'formula_texto': '',
            'formula_legible': '',
            'unidad': '%',
            'frecuencia': 'Trimestral',
            'responsable': 'Gerencia General',
            'meta_display': ind.meta_display(),
        }
        pdf_bytes = generar_pdf_dpr(
            construir_contexto_pdf_dpr(
                doc, payload, indicadores_override=[ind_ctx], solo_desde_datos=True,
            ),
        )
        texto = '\n'.join(p.extract_text() or '' for p in PdfReader(io.BytesIO(pdf_bytes)).pages)
        self.assertIn('Planes de acciòn ejecutados', texto)
        self.assertIn('Total de Planes de acciòn', texto)
        self.assertFalse(any(0x1D400 <= ord(c) <= 0x1D7FF for c in texto))

    def test_flujograma_ramificado_pdf_sin_truncar_ni_partir_palabras(self):
        from pypdf import PdfReader
        from documentos.services.dpr import construir_contexto_pdf_dpr
        from documentos.services.dpr_pdf import generar_pdf_dpr

        flujo_ramificado = {
            'sections': [],
            'nodes': [
                {'id': 'n1', 'shape': 'pill', 'x': 120, 'y': 40, 'w': 140, 'h': 48, 'text': 'Inicio', 'style': {}},
                {'id': 'n2', 'shape': 'rounded', 'x': 80, 'y': 140, 'w': 220, 'h': 72, 'text': 'Convocatoria de la Reunión\n1', 'style': {}},
                {'id': 'n3', 'shape': 'rounded', 'x': 80, 'y': 260, 'w': 220, 'h': 80, 'text': 'Determinar la matriz FODA de la empresa\n2', 'style': {}},
                {'id': 'n4', 'shape': 'diamond', 'x': 100, 'y': 400, 'w': 180, 'h': 100, 'text': '¿Análisis de debilidades y amenazas?\n3', 'style': {}},
                {'id': 'n5', 'shape': 'diamond', 'x': -160, 'y': 500, 'w': 200, 'h': 100, 'text': '¿Riesgos Extremos Altos?\n4', 'style': {}},
                {'id': 'n6', 'shape': 'rounded', 'x': -320, 'y': 620, 'w': 220, 'h': 80, 'text': 'Elaborar plan para tratamiento de riesgos\n5', 'style': {}},
                {'id': 'n7', 'shape': 'rounded', 'x': -40, 'y': 620, 'w': 220, 'h': 80, 'text': 'Determinar los indicadores de gestión por cada procesos\n6', 'style': {}},
                {'id': 'n8', 'shape': 'diamond', 'x': 400, 'y': 720, 'w': 180, 'h': 100, 'text': '¿Existen Cambios?\n11', 'style': {}},
                {'id': 'n9', 'shape': 'rounded', 'x': 380, 'y': 940, 'w': 220, 'h': 80, 'text': 'Elaborar Plan de Control de Cambios\n12', 'style': {}},
                {'id': 'n10', 'shape': 'rounded', 'x': -40, 'y': 1020, 'w': 220, 'h': 80, 'text': 'Revisión por la Dirección\n13', 'style': {}},
                {'id': 'n11', 'shape': 'pill', 'x': 0, 'y': 1140, 'w': 140, 'h': 48, 'text': 'Fin', 'style': {}},
            ],
            'edges': [
                {'id': 'e1', 'from': 'n1', 'fromAnchor': 'bottom', 'to': 'n2', 'toAnchor': 'top', 'label': '', 'arrowEnd': True},
                {'id': 'e2', 'from': 'n2', 'fromAnchor': 'bottom', 'to': 'n3', 'toAnchor': 'top', 'label': '', 'arrowEnd': True},
                {'id': 'e3', 'from': 'n3', 'fromAnchor': 'bottom', 'to': 'n4', 'toAnchor': 'top', 'label': '', 'arrowEnd': True},
                {'id': 'e4', 'from': 'n4', 'fromAnchor': 'left', 'to': 'n5', 'toAnchor': 'top', 'label': 'Si', 'arrowEnd': True},
                {'id': 'e5', 'from': 'n4', 'fromAnchor': 'right', 'to': 'n8', 'toAnchor': 'top', 'label': 'No', 'arrowEnd': True},
                {'id': 'e6', 'from': 'n5', 'fromAnchor': 'left', 'to': 'n6', 'toAnchor': 'top', 'label': 'Si', 'arrowEnd': True},
                {'id': 'e7', 'from': 'n5', 'fromAnchor': 'right', 'to': 'n7', 'toAnchor': 'top', 'label': 'No', 'arrowEnd': True},
                {'id': 'e8', 'from': 'n8', 'fromAnchor': 'left', 'to': 'n9', 'toAnchor': 'top', 'label': 'Si', 'arrowEnd': True},
                {'id': 'e9', 'from': 'n8', 'fromAnchor': 'right', 'to': 'n11', 'toAnchor': 'right', 'label': 'No', 'arrowEnd': True},
                {'id': 'e10', 'from': 'n6', 'fromAnchor': 'bottom', 'to': 'n10', 'toAnchor': 'left', 'label': '', 'arrowEnd': True},
                {'id': 'e11', 'from': 'n7', 'fromAnchor': 'bottom', 'to': 'n10', 'toAnchor': 'top', 'label': '', 'arrowEnd': True},
                {'id': 'e12', 'from': 'n9', 'fromAnchor': 'bottom', 'to': 'n10', 'toAnchor': 'right', 'label': '', 'arrowEnd': True},
                {'id': 'e13', 'from': 'n10', 'fromAnchor': 'bottom', 'to': 'n11', 'toAnchor': 'top', 'label': '', 'arrowEnd': True},
            ],
        }
        payload = _payload_dpr_completo()
        payload['flujograma'] = flujo_ramificado
        doc = Documento(
            tipo=self.tipo_dpr,
            nombre='Diagrama Ramificado',
            codigo='PTH-DPR-951',
            empresa='PTH',
            version_actual='1',
            revision='0',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
        )
        pdf_bytes = generar_pdf_dpr(construir_contexto_pdf_dpr(doc, payload, solo_desde_datos=True))
        texto = '\n'.join(p.extract_text() or '' for p in PdfReader(io.BytesIO(pdf_bytes)).pages)
        texto_norm = ' '.join(texto.split())
        for fragmento in (
            'Convocatoria de la Reunión',
            'Determinar la matriz FODA de la empresa',
            '¿Análisis de debilidades y amenazas?',
            '¿Riesgos Extremos Altos?',
            'Elaborar plan para tratamiento de riesgos',
            'Determinar los indicadores de gestión por cada procesos',
            '¿Existen Cambios?',
            'Elaborar Plan de Control de Cambios',
            'Revisión por la Dirección',
            'RECEPTORES DEL PROCESO',
        ):
            self.assertIn(fragmento, texto_norm)

    def test_editar_borrador_hidrata_relacionados_normativa_interaccion_y_cargo_manual(self):
        import copy
        import re
        from documentos.models import ReferenciaDocumento, TipoDocumento

        tipo_for, _ = TipoDocumento.objects.get_or_create(
            key='formulario',
            defaults={'codigo': 'FOR', 'nombre': 'Formulario', 'activo': True},
        )
        doc_ref = Documento.objects.create(
            tipo=tipo_for,
            nombre='Lista de Verificación Auditoría',
            codigo='SGC-FOR-907',
            version_actual='1',
            revision='0',
            estado='activo',
            clasificacion='publico',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
        )
        datos_init = _payload_dpr_completo()
        datos_init['informacion_documentada_extra'] = ['ISO 9001:2015', 'ISO 31000']
        datos_init['interaccion_procesos'] = 'Interactúa con Auditoría y Dirección'
        datos_init['cargos_afectados'] = ['GERENTE GENERAL']
        borr = Documento.objects.create(
            tipo=self.tipo_dpr,
            nombre='Revisión por la Dirección Borrador',
            descripcion='Borrador de prueba',
            codigo='PTH-DPR-952',
            empresa='PTH',
            version_actual='1',
            revision='0',
            estado='borrador',
            clasificacion='interno',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            datos_dpr=datos_init,
        )
        borr.documentos_relacionados.add(doc_ref)
        ReferenciaDocumento.objects.create(
            documento=borr, codigo_destino='SGC-PRG-907', creado_por=self.user_jefe_ti,
        )
        ReferenciaDocumento.objects.create(
            documento=borr, codigo_destino='SGC-FOR-917', creado_por=self.user_jefe_ti,
        )

        self.client.force_login(self.user_jefe_ti)
        url_edit = reverse('documentos:editar_borrador', args=['descripcion_procesos', borr.uuid])
        with patch('documentos.views_dpr.listar_cargos_catalogo', return_value=['GERENTE GENERAL']):
            r_get = self.client.get(url_edit)
            self.assertEqual(r_get.status_code, 200)
            html = r_get.content.decode('utf-8')
            m = re.search(r'<script[^>]*class="js-ds-initial"[^>]*>(.*?)</script>', html, re.S)
            self.assertIsNotNone(m)
            parsed_rel = json.loads(m.group(1))
            codigos_init = {it['codigo'] for it in parsed_rel}
            self.assertEqual(codigos_init, {'SGC-FOR-907', 'SGC-PRG-907', 'SGC-FOR-917'})
            self.assertIn('id="dpr-cargo-manual"', html)
            self.assertIn('id="dpr-cargo-add-manual"', html)
            self.assertIn('Interactúa con Auditoría y Dirección', html)
            self.assertIn('ISO 9001:2015', html)

            # Guardar quitando una pendiente (SGC-FOR-917) y agregando cargo manual fuera del catálogo
            datos_upd = copy.deepcopy(datos_init)
            datos_upd['cargos_afectados'] = ['GERENTE GENERAL', 'Coordinador Especial SGC']
            datos_upd['informacion_documentada_extra'] = ['ISO 9001:2015', 'LOPCYMAT']
            datos_upd['interaccion_procesos'] = 'Todos los procesos estratégicos'
            r_post = self.client.post(
                url_edit,
                data={
                    'accion': 'borrador',
                    'nombre': borr.nombre,
                    'descripcion': borr.descripcion,
                    'clasificacion': 'interno',
                    'documentos_relacionados': [str(doc_ref.id)],
                    'referencias_pendientes_json': json.dumps(['SGC-PRG-907']),
                    'cargos_afectados': ['GERENTE GENERAL', 'Coordinador Especial SGC'],
                    'datos_dpr_json': json.dumps(datos_upd),
                },
            )
            self.assertRedirects(
                r_post,
                reverse('documentos:detalle', args=['descripcion_procesos', borr.uuid]),
            )
            borr.refresh_from_db()
            self.assertEqual(
                borr.datos_dpr['cargos_afectados'],
                ['GERENTE GENERAL', 'Coordinador Especial SGC'],
            )
            self.assertEqual(
                borr.datos_dpr['informacion_documentada_extra'],
                ['ISO 9001:2015', 'LOPCYMAT'],
            )
            self.assertEqual(
                borr.datos_dpr['interaccion_procesos'],
                'Todos los procesos estratégicos',
            )
            self.assertEqual(
                set(borr.referencias_salientes.filter(documento_destino__isnull=True).values_list('codigo_destino', flat=True)),
                {'SGC-PRG-907'},
            )
            self.assertEqual(list(borr.documentos_relacionados.values_list('id', flat=True)), [doc_ref.id])

            from documentos.services.dpr import (
                _items_informacion_documentada,
                construir_contexto_pdf_dpr,
                generar_archivo_pdf_dpr_bytes,
            )

            ctx_pdf = construir_contexto_pdf_dpr(borr, borr.datos_dpr)
            self.assertEqual(ctx_pdf['fecha_vigencia'], '—')
            items_info = _items_informacion_documentada(borr, borr.datos_dpr)
            self.assertIn('SGC-PRG-907', items_info)
            self.assertFalse(any('(pendiente)' in x.lower() for x in items_info))
            pdf_bytes = generar_archivo_pdf_dpr_bytes(borr, borr.datos_dpr)
            pdf_txt = '\n'.join(p.extract_text() or '' for p in PdfReader(io.BytesIO(pdf_bytes)).pages)
            self.assertIn('SGC-PRG-907', pdf_txt)
            self.assertNotIn('(pendiente)', pdf_txt.lower())
            self.assertFalse(
                any(ln.strip().lower() == 'pendiente' for ln in pdf_txt.splitlines())
            )

            # Siguiente GET rehidrata el cargo manual incluso si no está en SQL Server
            r_get2 = self.client.get(url_edit)
            self.assertEqual(r_get2.status_code, 200)
            self.assertEqual(
                r_get2.context['cargos_afectados_sel'],
                ['GERENTE GENERAL', 'Coordinador Especial SGC'],
            )
            self.assertIn('Coordinador Especial SGC', r_get2.context['cargos_catalogo'])


    def test_admin_sin_departamento_puede_editar_borrador_dpr(self):
        perfil_admin = self.user_admin.perfil
        perfil_admin.departamento = None
        perfil_admin.save(update_fields=['departamento'])

        doc = Documento.objects.create(
            tipo=self.tipo_dpr,
            nombre='DPR Borrador Sin Depto Admin',
            codigo='PTH-DPR-952',
            empresa='PTH',
            version_actual='1',
            revision='0',
            estado='borrador',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            datos_dpr=_payload_dpr_completo(),
        )
        self.client.force_login(self.user_admin)
        url = reverse('documentos:editar_borrador', args=[doc.tipo_id, doc.uuid])

        r_get = self.client.get(url)
        self.assertEqual(r_get.status_code, 200)

        payload_post = _payload_dpr_completo()
        payload_post['objetivo_general'] = 'Objetivo actualizado por administrador.'
        r_post = self.client.post(url, {
            'nombre': 'DPR Borrador Editado Admin',
            'descripcion': 'Descripción borrador',
            'clasificacion': 'interno',
            'accion': 'borrador',
            'datos_dpr_json': json.dumps(payload_post),
        })
        self.assertEqual(r_post.status_code, 302)
        doc.refresh_from_db()
        self.assertEqual(doc.nombre, 'DPR Borrador Editado Admin')

    def test_indicador_mismo_nombre_distintos_deptos_y_unico_en_mismo_depto(self):
        nombre_comun = '% de Avance de los compromisos acordados'
        self.client.force_login(self.user_jefe_ti)
        r_ti = self.client.post(
            reverse('documentos:api_indicador_crear'),
            data=json.dumps({
                'nombre': nombre_comun,
                'objetivo': 'Seguimiento TI',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Cerrados',
                'etiqueta_denominador': 'Acordados',
            }),
            content_type='application/json',
        )
        self.assertEqual(r_ti.status_code, 201)

        # Duplicado en el mismo departamento (mismo nombre + misma fórmula) -> 400
        r_ti_dup = self.client.post(
            reverse('documentos:api_indicador_crear'),
            data=json.dumps({
                'nombre': nombre_comun.upper(),
                'objetivo': 'Duplicado mismo depto',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Cerrados',
                'etiqueta_denominador': 'Acordados',
            }),
            content_type='application/json',
        )
        self.assertEqual(r_ti_dup.status_code, 400)

        # Mismo nombre + distinta fórmula en el mismo departamento -> 201 permitido
        r_ti_otra_formula = self.client.post(
            reverse('documentos:api_indicador_crear'),
            data=json.dumps({
                'nombre': nombre_comun,
                'objetivo': 'Segunda fórmula TI',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Ejecutados en plazo',
                'etiqueta_denominador': 'Compromisos totales',
            }),
            content_type='application/json',
        )
        self.assertEqual(r_ti_otra_formula.status_code, 201)

        # Ambos indicadores (mismo nombre, distinta fórmula) se pueden vincular al mismo DPR
        dpr_multi = Documento.objects.create(
            tipo=TipoDocumento.objects.get_or_create(
                key='descripcion_procesos',
                defaults={'nombre': 'Descripción de Procesos', 'codigo': 'DPR', 'activo': True},
            )[0],
            nombre='Proceso Multi Fórmula',
            codigo='FS-DPR-991',
            empresa='FS',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
        )
        id_1 = r_ti.json()['indicador']['id']
        id_2 = r_ti_otra_formula.json()['indicador']['id']
        sincronizar_indicadores_dpr(
            dpr_multi,
            [{'indicador_id': id_1}, {'indicador_id': id_2}],
        )
        self.assertEqual(dpr_multi.indicadores_dpr.count(), 2)
        from documentos.services.dpr import _items_indicadores_pdf
        filas_pdf = _items_indicadores_pdf(dpr_multi, {})
        self.assertEqual(len(filas_pdf), 2)
        self.assertEqual(filas_pdf[0]['nombre'], nombre_comun)
        self.assertEqual(filas_pdf[1]['nombre'], nombre_comun)
        self.assertNotEqual(filas_pdf[0]['formula_legible'], filas_pdf[1]['formula_legible'])

        # Mismo nombre en departamento diferente (TH) -> 201 permitido
        self.client.force_login(self.user_jefe_th)
        r_th = self.client.post(
            reverse('documentos:api_indicador_crear'),
            data=json.dumps({
                'nombre': nombre_comun,
                'objetivo': 'Seguimiento TH',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Cerrados',
                'etiqueta_denominador': 'Acordados',
            }),
            content_type='application/json',
        )
        self.assertEqual(r_th.status_code, 201)
        self.assertEqual(Indicador.objects.filter(nombre__iexact=nombre_comun).count(), 3)

    def test_constraint_bd_nombre_formula_y_resolver_import_ambiguo(self):
        from django.db import IntegrityError, transaction
        from documentos.services.migracion_paquete import _resolver_indicador_para_import

        nombre_grp = 'Indicador Blindado BD'
        ind_a = Indicador.objects.create(
            nombre=nombre_grp,
            objetivo='Fórmula A',
            tipo_calculo='porcentaje',
            etiqueta_numerador='Casos A',
            etiqueta_denominador='Total A',
            unidad='%',
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        self.assertEqual(len(ind_a.formula_hash), 64)

        # Solo 1 candidato sin campos de fórmula -> resuelve al único existente
        self.assertEqual(
            _resolver_indicador_para_import({'nombre': nombre_grp}, self.depto_ti),
            ind_a,
        )

        # Duplicado exacto (mismo nombre + depto + fórmula) -> IntegrityError en BD
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Indicador.objects.create(
                    nombre=nombre_grp.upper(),
                    objetivo='Duplicado ORM',
                    tipo_calculo='porcentaje',
                    etiqueta_numerador='casos   a',
                    etiqueta_denominador='total a',
                    unidad='%',
                    departamento=self.depto_ti,
                    creado_por=self.user_jefe_ti,
                )

        # Distinta fórmula -> permitido en BD con hash distinto
        ind_b = Indicador.objects.create(
            nombre=nombre_grp,
            objetivo='Fórmula B',
            tipo_calculo='ratio',
            etiqueta_numerador='Casos B',
            etiqueta_denominador='Total B',
            unidad='u',
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        self.assertEqual(len(ind_b.formula_hash), 64)
        self.assertNotEqual(ind_a.formula_hash, ind_b.formula_hash)

        # 2 candidatos con el mismo nombre y sin campos de fórmula -> None (sin ambigüedad)
        self.assertIsNone(
            _resolver_indicador_para_import({'nombre': nombre_grp}, self.depto_ti),
        )

    def test_flujograma_lineal_compacto_en_pdf_sin_cajas_gigantes(self):
        from pypdf import PdfReader
        from documentos.services.dpr import construir_contexto_pdf_dpr
        from documentos.services.dpr_pdf import FlujogramaFlowable, generar_pdf_dpr

        flujo_lineal = {
            'sections': [],
            'nodes': [
                {'id': 'n1', 'shape': 'pill', 'x': 140, 'y': 40, 'w': 140, 'h': 48, 'text': 'Inicio', 'style': {}},
                {'id': 'n2', 'shape': 'rounded', 'x': 100, 'y': 120, 'w': 220, 'h': 72, 'text': 'Convocar a la Reunión', 'style': {}},
                {'id': 'n3', 'shape': 'rounded', 'x': 100, 'y': 220, 'w': 220, 'h': 80, 'text': 'Revisar los puntos a tratar de acuerdo al cronograma establecido', 'style': {}},
                {'id': 'n4', 'shape': 'rounded', 'x': 100, 'y': 320, 'w': 220, 'h': 80, 'text': 'Tomar decisiones', 'style': {}},
                {'id': 'n5', 'shape': 'rounded', 'x': 100, 'y': 420, 'w': 220, 'h': 80, 'text': 'Elaborar minuta', 'style': {}},
                {'id': 'n6', 'shape': 'pill', 'x': 140, 'y': 520, 'w': 140, 'h': 48, 'text': 'Fin', 'style': {}},
            ],
            'edges': [
                {'id': 'e1', 'from': 'n1', 'to': 'n2', 'fromAnchor': 'bottom', 'toAnchor': 'top', 'arrowEnd': True},
                {'id': 'e2', 'from': 'n2', 'to': 'n3', 'fromAnchor': 'bottom', 'toAnchor': 'top', 'arrowEnd': True},
                {'id': 'e3', 'from': 'n3', 'to': 'n4', 'fromAnchor': 'bottom', 'toAnchor': 'top', 'arrowEnd': True},
                {'id': 'e4', 'from': 'n4', 'to': 'n5', 'fromAnchor': 'bottom', 'toAnchor': 'top', 'arrowEnd': True},
                {'id': 'e5', 'from': 'n5', 'to': 'n6', 'fromAnchor': 'bottom', 'toAnchor': 'top', 'arrowEnd': True},
            ],
        }
        flowable = FlujogramaFlowable(flujo_lineal, width=242.0, max_height=460.0)
        self.assertLess(flowable.height, 265.0)

        payload = _payload_dpr_completo()
        payload['flujograma'] = flujo_lineal
        doc = Documento(
            tipo=self.tipo_dpr,
            nombre='Diagrama Lineal Compacto',
            codigo='PTH-DPR-953',
            empresa='PTH',
            version_actual='1',
            revision='0',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
        )
        pdf_bytes = generar_pdf_dpr(construir_contexto_pdf_dpr(doc, payload, solo_desde_datos=True))
        texto = '\n'.join(p.extract_text() or '' for p in PdfReader(io.BytesIO(pdf_bytes)).pages)
        texto_norm = ' '.join(texto.split())
        for fragmento in ('Convocar a la Reunión', 'cronograma establecido', 'Tomar decisiones', 'Elaborar minuta'):
            self.assertIn(fragmento, texto_norm)

    def test_elaborado_por_editable_en_dpr_no_sobrescribe_con_creador(self):
        from pypdf import PdfReader
        from documentos.services.dpr import construir_contexto_pdf_dpr
        from documentos.services.dpr_pdf import generar_pdf_dpr

        self.client.force_login(self.user_jefe_ti)
        r_form = self.client.get(reverse('documentos:crear_documento', args=['descripcion_procesos']))
        self.assertEqual(r_form.status_code, 200)
        self.assertContains(r_form, 'id="id_elaborado_nombre"')
        self.assertContains(r_form, 'id="id_elaborado_cargo"')
        self.assertContains(r_form, 'Líder del proceso')

        # 1. Solo cargo "Líder del proceso" (sin nombre) -> no inyecta al propietario creador
        payload = _payload_dpr_completo()
        payload['firmas'] = {'elaborado_nombre': '', 'elaborado_cargo': 'Líder del proceso'}
        doc = Documento(
            tipo=self.tipo_dpr,
            nombre='DPR Elaborado Editable',
            codigo='PTH-DPR-954',
            empresa='PTH',
            version_actual='1',
            revision='0',
            estado='borrador',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
        )
        pdf_bytes = generar_pdf_dpr(construir_contexto_pdf_dpr(doc, payload, solo_desde_datos=True))
        texto = ' '.join((p.extract_text() or '') for p in PdfReader(io.BytesIO(pdf_bytes)).pages)
        self.assertIn('Líder del proceso', texto)
        self.assertNotIn(self.user_jefe_ti.get_full_name() or self.user_jefe_ti.username, texto)

        # 2. Nombre y cargo personalizados -> se imprimen exactamente
        payload['firmas'] = {'elaborado_nombre': 'María Pérez', 'elaborado_cargo': 'Líder de Calidad'}
        pdf_bytes_custom = generar_pdf_dpr(construir_contexto_pdf_dpr(doc, payload, solo_desde_datos=True))
        texto_custom = ' '.join((p.extract_text() or '') for p in PdfReader(io.BytesIO(pdf_bytes_custom)).pages)
        self.assertIn('María Pérez', texto_custom)
        self.assertIn('Líder de Calidad', texto_custom)

    def test_participa_compacto_y_responsables_ahorran_hojas_en_pdf_dpr(self):
        from pypdf import PdfReader
        from documentos.services.dpr import construir_contexto_pdf_dpr
        from documentos.services.dpr_pdf import (
            _calcular_anchos_dueno_participa_cliente,
            generar_pdf_dpr,
        )

        # Con < 6 participantes mantiene los anchos originales
        anchos_base = _calcular_anchos_dueno_participa_cliente(
            'Junta Directiva (JD)', ['A', 'B', 'C'], 'Cliente', content_w=560.0,
        )
        self.assertEqual(anchos_base, [135.0, 215.0, 210.0])

        # Con >= 6 participantes compacta Dueño y Cliente y suma exactamente 560.0
        participantes = [f'Participante de Prueba {i:02d} (P{i:02d})' for i in range(1, 19)]
        anchos_din = _calcular_anchos_dueno_participa_cliente(
            'Gerente de Talento Humano',
            participantes,
            'Los departamentos y áreas de las estructuras organizativas',
            content_w=560.0,
        )
        self.assertAlmostEqual(sum(anchos_din), 560.0, places=2)
        self.assertLess(anchos_din[0], 135.0)
        self.assertLess(anchos_din[2], 210.0)
        self.assertGreater(anchos_din[1], 300.0)

        payload = _payload_dpr_completo()
        payload['dueno_proceso'] = 'Gerente de Talento Humano'
        payload['participa'] = participantes
        payload['cliente'] = 'Los departamentos y áreas de las estructuras organizativas'
        payload['responsables_proceso'] = [
            f'Responsable de actividad {i:02d} y coordinación general' for i in range(1, 12)
        ]
        doc = Documento(
            tipo=self.tipo_dpr,
            nombre='Provisión de Recursos Humanos',
            codigo='PTH-DPR-955',
            empresa='PTH',
            version_actual='1',
            revision='0',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
        )
        pdf_bytes = generar_pdf_dpr(construir_contexto_pdf_dpr(doc, payload, solo_desde_datos=True))
        reader = PdfReader(io.BytesIO(pdf_bytes))
        self.assertLessEqual(len(reader.pages), 2)
        texto = ' '.join((p.extract_text() or '') for p in reader.pages)
        for p_item in participantes:
            self.assertIn(p_item, texto)

    def test_sipoc_y_flujograma_caben_en_pagina1_con_18_participantes(self):
        from pypdf import PdfReader
        from documentos.services.dpr import construir_contexto_pdf_dpr
        from documentos.services.dpr_pdf import generar_pdf_dpr

        payload = _payload_dpr_completo()
        payload['dueno_proceso'] = 'Jefe de Enfermería (JEE)'
        payload['participa'] = [f'Cargo Hospitalización {i:02d} (C{i:02d})' for i in range(1, 19)]
        payload['cliente'] = 'Paciente/Cliente'
        payload['responsables_proceso'] = [f'Resp {i:02d}' for i in range(1, 6)]
        nodes = [
            {
                'id': f'n{i}',
                'shape': 'pill' if i in (1, 9) else 'rounded',
                'text': f'Paso {i:02d}',
                'x': 180,
                'y': 20 + (i - 1) * 76,
                'w': 150,
                'h': 44,
            }
            for i in range(1, 10)
        ]
        edges = [
            {'id': f'e{i}', 'from': f'n{i}', 'to': f'n{i + 1}', 'arrowEnd': True}
            for i in range(1, 9)
        ]
        payload['flujograma'] = {'sections': [], 'nodes': nodes, 'edges': edges}

        doc = Documento(
            tipo=self.tipo_dpr,
            nombre='Servicio de Hospitalización y Cuidados Críticos',
            codigo='PTH-DPR-956',
            empresa='PTH',
            version_actual='1',
            revision='0',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
        )
        pdf_bytes = generar_pdf_dpr(construir_contexto_pdf_dpr(doc, payload, solo_desde_datos=True))
        reader = PdfReader(io.BytesIO(pdf_bytes))
        p1_texto = ' '.join((reader.pages[0].extract_text() or '').split())
        self.assertIn('FUENTES DE LA ENTRADA', p1_texto)
        self.assertIn('Paso 01', p1_texto)
        self.assertIn('Paso 09', p1_texto)

    def test_sipoc_no_deja_cabecera_huerfana_si_flujograma_es_enorme(self):
        from pypdf import PdfReader
        from documentos.services.dpr import construir_contexto_pdf_dpr
        from documentos.services.dpr_pdf import generar_pdf_dpr

        payload = _payload_dpr_completo()
        payload['dueno_proceso'] = 'Jefe de Enfermería (JEE)'
        payload['participa'] = [f'Cargo Hospitalización {i:02d} (C{i:02d})' for i in range(1, 19)]
        payload['cliente'] = 'Paciente/Cliente'
        nodes = [
            {
                'id': f'n{i}',
                'shape': 'pill' if i in (1, 24) else 'rounded',
                'text': f'Paso Gigante {i:02d}',
                'x': 180,
                'y': 20 + (i - 1) * 76,
                'w': 150,
                'h': 44,
            }
            for i in range(1, 25)
        ]
        edges = [
            {'id': f'e{i}', 'from': f'n{i}', 'to': f'n{i + 1}', 'arrowEnd': True}
            for i in range(1, 24)
        ]
        payload['flujograma'] = {'sections': [], 'nodes': nodes, 'edges': edges}

        doc = Documento(
            tipo=self.tipo_dpr,
            nombre='Proceso Extenso',
            codigo='PTH-DPR-957',
            empresa='PTH',
            version_actual='1',
            revision='0',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
        )
        pdf_bytes = generar_pdf_dpr(construir_contexto_pdf_dpr(doc, payload, solo_desde_datos=True))
        reader = PdfReader(io.BytesIO(pdf_bytes))
        self.assertGreaterEqual(len(reader.pages), 2)
        p1_texto = ' '.join((reader.pages[0].extract_text() or '').split())
        p2_texto = ' '.join((reader.pages[1].extract_text() or '').split())
        self.assertNotIn('FUENTES DE LA ENTRADA', p1_texto)
        self.assertIn('FUENTES DE LA ENTRADA', p2_texto)
        self.assertIn('Paso Gigante 01', p2_texto)

    def test_flujograma_respeta_hueco_multiples_etiquetas_largas_sin_truncar(self):
        from pypdf import PdfReader
        from documentos.services.dpr import construir_contexto_pdf_dpr
        from documentos.services.dpr_pdf import (
            _compactar_flujograma_para_pdf,
            generar_pdf_dpr,
        )

        flujo = {
            'sections': [],
            'nodes': [
                {'id': 'n1', 'shape': 'diamond', 'text': 'Tipo de Servicio', 'x': 40.0, 'y': -240.0, 'w': 210.0, 'h': 96.0},
                {'id': 'n2', 'shape': 'diamond', 'text': '¿Mantenimiento Planificado?', 'x': 40.0, 'y': 80.0, 'w': 220.0, 'h': 96.0},
            ],
            'edges': [
                {'id': 'e1', 'from': 'n1', 'to': 'n2', 'fromAnchor': 'left', 'toAnchor': 'top', 'label': 'Mtto de Tecnología'},
                {'id': 'e2', 'from': 'n1', 'to': 'n2', 'fromAnchor': 'right', 'toAnchor': 'top', 'label': 'Limpieza y Lavandería'},
                {'id': 'e3', 'from': 'n1', 'to': 'n2', 'fromAnchor': 'bottom', 'toAnchor': 'top', 'label': 'Mtto de Máquinas e Infraestructura'},
            ],
        }
        compact = _compactar_flujograma_para_pdf(flujo)
        n1 = next(n for n in compact['nodes'] if n['id'] == 'n1')
        n2 = next(n for n in compact['nodes'] if n['id'] == 'n2')
        gap = float(n2['y']) - (float(n1['y']) + float(n1['h']))
        self.assertGreaterEqual(gap, 80.0)

        payload = _payload_dpr_completo()
        payload['flujograma'] = flujo
        doc = Documento(
            tipo=self.tipo_dpr,
            nombre='Mantenimiento',
            codigo='PTH-DPR-958',
            empresa='PTH',
            version_actual='1',
            revision='0',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
        )
        pdf_bytes = generar_pdf_dpr(construir_contexto_pdf_dpr(doc, payload, solo_desde_datos=True))
        reader = PdfReader(io.BytesIO(pdf_bytes))
        texto = ' '.join((p.extract_text() or '') for p in reader.pages)
        texto_norm = ' '.join(texto.split())
        self.assertIn('Mtto de Tecnología', texto_norm)
        self.assertIn('Limpieza y Lavandería', texto_norm)
        self.assertIn('Mtto de Máquinas e Infraestructura', texto_norm)

    def test_dpr_regenerar_pdf_permisos_y_actualizacion(self):
        payload = _payload_dpr_completo()
        doc = Documento.objects.create(
            tipo=self.tipo_dpr,
            nombre='DPR Regenerar',
            codigo='PTH-DPR-959',
            empresa='PTH',
            version_actual='1',
            revision='0',
            estado='borrador',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            datos_dpr=payload,
        )
        url = reverse('documentos:dpr_regenerar_pdf', kwargs={'documento_id': doc.uuid})

        # Trabajador ajeno no puede regenerar
        self.client.force_login(self.user_trabajador)
        resp_forb = self.client.post(url)
        self.assertEqual(resp_forb.status_code, 302)
        doc.refresh_from_db()
        self.assertFalse(bool(doc.archivo))

        # Admin regenera el PDF correctamente
        self.client.force_login(self.user_admin)
        resp_ok = self.client.post(url)
        self.assertEqual(resp_ok.status_code, 302)
        doc.refresh_from_db()
        self.assertTrue(bool(doc.archivo))
        with doc.archivo.open('rb') as f:
            self.assertTrue(f.read(4) == b'%PDF')

        # Obsoleto no permite regenerar
        doc.estado = 'obsoleto'
        doc.save(update_fields=['estado'])
        resp_obs = self.client.post(url, follow=True)
        self.assertEqual(resp_obs.status_code, 200)
        self.assertContains(resp_obs, 'No se puede regenerar el PDF de un documento obsoleto.')

    def test_api_indicador_editar_permisos_duplicado_y_admin_preserva_depto(self):
        ind_ti = Indicador.objects.create(
            nombre='Tasa Original TI',
            objetivo='Objetivo inicial TI',
            tipo_calculo='porcentaje',
            etiqueta_numerador='Cerrados',
            etiqueta_denominador='Totales',
            unidad='%',
            meta_operador='gte',
            meta_valor='90.00',
            frecuencia='mensual',
            responsable_cargo='Jefe de TI',
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        Indicador.objects.create(
            nombre='Otro Indicador TI',
            objetivo='Otro objetivo',
            tipo_calculo='valor_directo',
            etiqueta_numerador='Cantidad',
            unidad='u',
            frecuencia='mensual',
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        url_edit = reverse('documentos:api_indicador_editar', args=[ind_ti.uuid])

        # 1. Jefe de otro departamento -> 403
        self.client.force_login(self.user_jefe_th)
        r_otro = self.client.post(
            url_edit,
            data=json.dumps({'nombre': 'Intento TH', 'objetivo': 'X', 'tipo_calculo': 'valor_directo', 'etiqueta_numerador': 'A'}),
            content_type='application/json',
        )
        self.assertEqual(r_otro.status_code, 403)

        # 2. Trabajador -> 403
        self.client.force_login(self.user_trabajador)
        r_trab = self.client.post(
            url_edit,
            data=json.dumps({'nombre': 'Intento Trab', 'objetivo': 'X', 'tipo_calculo': 'valor_directo', 'etiqueta_numerador': 'A'}),
            content_type='application/json',
        )
        self.assertEqual(r_trab.status_code, 403)

        # 3. Jefe dueño -> duplicado en mismo depto (mismo nombre + misma fórmula) -> 400
        self.client.force_login(self.user_jefe_ti)
        r_dup = self.client.post(
            url_edit,
            data=json.dumps({
                'nombre': 'otro indicador ti',
                'objetivo': 'Obj',
                'tipo_calculo': 'valor_directo',
                'etiqueta_numerador': 'Cantidad',
            }),
            content_type='application/json',
        )
        self.assertEqual(r_dup.status_code, 400)

        # 4. Jefe dueño edita correctamente -> 200
        r_ok = self.client.post(
            url_edit,
            data=json.dumps({
                'nombre': 'Tasa Actualizada TI',
                'objetivo': 'Objetivo actualizado TI',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Tickets resueltos',
                'etiqueta_denominador': 'Tickets recibidos',
                'unidad': '%',
                'meta_operador': 'gte',
                'meta_valor': '95',
                'frecuencia': 'trimestral',
                'responsable_cargo': 'Coordinador de TI',
            }),
            content_type='application/json',
        )
        self.assertEqual(r_ok.status_code, 200)
        data_ok = r_ok.json()
        self.assertTrue(data_ok['ok'])
        self.assertTrue(data_ok['indicador']['puede_editar'])
        self.assertEqual(data_ok['indicador']['nombre'], 'Tasa Actualizada TI')
        ind_ti.refresh_from_db()
        self.assertEqual(ind_ti.nombre, 'Tasa Actualizada TI')
        self.assertEqual(ind_ti.frecuencia, 'trimestral')
        self.assertEqual(ind_ti.departamento_id, self.depto_ti.id)

        # 5. Admin edita sin enviar departamento_id -> conserva self.depto_ti
        self.client.force_login(self.user_admin)
        r_adm = self.client.post(
            url_edit,
            data=json.dumps({
                'nombre': 'Tasa Editada Admin',
                'objetivo': 'Objetivo editado por admin',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Tickets cerrados',
                'etiqueta_denominador': 'Tickets totales',
                'unidad': '%',
                'meta_operador': 'gte',
                'meta_valor': '98',
                'frecuencia': 'mensual',
                'responsable_cargo': 'Jefe de TI',
            }),
            content_type='application/json',
        )
        self.assertEqual(r_adm.status_code, 200)
        ind_ti.refresh_from_db()
        self.assertEqual(ind_ti.nombre, 'Tasa Editada Admin')
        self.assertEqual(ind_ti.departamento_id, self.depto_ti.id)

    def test_editar_borrador_hidrata_indicadores_y_regenera_pdf_con_edicion_inline(self):
        from pypdf import PdfReader

        ind = Indicador.objects.create(
            nombre='Indicador Borrador Inicial',
            objetivo='Medir cumplimiento inicial',
            tipo_calculo='porcentaje',
            etiqueta_numerador='Cumplidos',
            etiqueta_denominador='Planificados',
            unidad='%',
            meta_operador='gte',
            meta_valor='85.00',
            frecuencia='mensual',
            responsable_cargo='Jefe de TI',
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        payload = _payload_dpr_completo()
        payload['indicadores_vinc'] = [{
            'indicador_id': ind.id,
            'orden': 0,
            'frecuencia_override': 'trimestral',
            'responsable_override': 'Responsable Específico DPR',
            'meta_valor_override': None,
        }]
        doc = Documento.objects.create(
            tipo=self.tipo_dpr,
            nombre='DPR Edición Inline Indicador',
            codigo='PTH-DPR-956',
            empresa='PTH',
            version_actual='1',
            revision='0',
            estado='borrador',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            datos_dpr=payload,
        )
        IndicadorDPR.objects.create(
            documento=doc,
            indicador=ind,
            orden=0,
            frecuencia_override='trimestral',
            responsable_override='Responsable Específico DPR',
        )

        self.client.force_login(self.user_jefe_ti)
        url_borrador = reverse('documentos:editar_borrador', args=[doc.tipo_id, doc.uuid])
        r_get = self.client.get(url_borrador)
        self.assertEqual(r_get.status_code, 200)

        inds_init = r_get.context['indicadores_iniciales']
        self.assertEqual(len(inds_init), 1)
        item = inds_init[0]
        self.assertEqual(item['uuid'], str(ind.uuid))
        self.assertEqual(item['tipo_calculo'], 'porcentaje')
        self.assertEqual(item['etiqueta_numerador'], 'Cumplidos')
        self.assertEqual(item['etiqueta_denominador'], 'Planificados')
        self.assertEqual(item['meta_operador'], 'gte')
        self.assertEqual(item['meta_valor'], '85.00')
        self.assertTrue(item['puede_editar'])
        self.assertEqual(item['frecuencia_override'], 'trimestral')

        # Editar inline el indicador
        r_edit_ind = self.client.post(
            reverse('documentos:api_indicador_editar', args=[ind.uuid]),
            data=json.dumps({
                'nombre': 'Indicador Borrador Modificado',
                'objetivo': 'Medir cumplimiento actualizado',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Entregas puntuales',
                'etiqueta_denominador': 'Total entregas',
                'unidad': '%',
                'meta_operador': 'gte',
                'meta_valor': '96',
                'frecuencia': 'mensual',
                'responsable_cargo': 'Jefe de TI',
            }),
            content_type='application/json',
        )
        self.assertEqual(r_edit_ind.status_code, 200)

        # Guardar el borrador -> regenera PDF con el nuevo nombre y preserva overrides
        r_post = self.client.post(url_borrador, {
            'nombre': doc.nombre,
            'descripcion': 'Borrador actualizado',
            'clasificacion': 'interno',
            'accion': 'borrador',
            'datos_dpr_json': json.dumps(payload),
        })
        self.assertEqual(r_post.status_code, 302)
        doc.refresh_from_db()
        vinc = IndicadorDPR.objects.get(documento=doc, indicador=ind)
        self.assertEqual(vinc.frecuencia_override, 'trimestral')
        self.assertEqual(vinc.responsable_override, 'Responsable Específico DPR')

        with doc.archivo.open('rb') as fh:
            pdf_txt = ' '.join((p.extract_text() or '') for p in PdfReader(fh).pages)
        self.assertIn('Indicador Borrador Modificado', pdf_txt)
        self.assertIn('Entregas puntuales', pdf_txt)


class DPRResponsablesSecuenciaTests(BaseDocumentosTest):
    """Pruebas de Opción B: Paso · SIGLA, Formato B, múltiples responsables y validación."""

    def test_validar_datos_organigrama_sanea_y_omite_vacios(self):
        from documentos.services.organigrama import validar_datos_organigrama

        datos = {
            'schema_version': 1,
            'settings': {'gridSize': 20, 'snapToGrid': True},
            'sections': [],
            'nodes': [
                {'id': 'n_std', 'shape': 'rounded', 'x': 0, 'y': 0, 'w': 120, 'h': 50, 'text': 'Normal'},
                {
                    'id': 'n_lnk', 'shape': 'rounded', 'x': 0, 'y': 80, 'w': 160, 'h': 60, 'text': 'Paso',
                    'step_num': '  2.2  ',
                    'responsables': [
                        'Junta Directiva (JD)',
                        'junta directiva (jd)',
                        'Líderes de Procesos (LD)',
                        'Lideres de Procesos (LD)',
                        '   ',
                    ],
                },
            ],
            'edges': [],
        }
        limpio = validar_datos_organigrama(datos)
        self.assertNotIn('step_num', limpio['nodes'][0])
        self.assertNotIn('responsables', limpio['nodes'][0])
        self.assertEqual(limpio['nodes'][1]['step_num'], '2.2')
        self.assertEqual(
            limpio['nodes'][1]['responsables'],
            ['Junta Directiva (JD)', 'Líderes de Procesos (LD)'],
        )

        # Deduplicación sin sigla final (prefiere variante con sigla) y tope de 10 tras filtrar vacíos
        datos_edge = {
            'schema_version': 1,
            'settings': {'gridSize': 20, 'snapToGrid': True},
            'sections': [],
            'nodes': [
                {
                    'id': 'n_sig', 'shape': 'rounded', 'x': 0, 'y': 0, 'w': 120, 'h': 50, 'text': 'Sig',
                    'responsables': ['Gerencia General', 'Gerencia General (GG)'],
                },
                {
                    'id': 'n_cap', 'shape': 'rounded', 'x': 0, 'y': 80, 'w': 120, 'h': 50, 'text': 'Cap',
                    'responsables': ['', '   '] + [f'Cargo {i}' for i in range(1, 12)],
                },
            ],
            'edges': [],
        }
        limpio_edge = validar_datos_organigrama(datos_edge)
        self.assertEqual(limpio_edge['nodes'][0]['responsables'], ['Gerencia General (GG)'])
        self.assertEqual(len(limpio_edge['nodes'][1]['responsables']), 10)
        self.assertEqual(limpio_edge['nodes'][1]['responsables'][-1], 'Cargo 10')

    def test_siglas_rangos_formato_b_y_multi_responsables(self):
        from documentos.services.dpr import (
            construir_responsables_desde_flujograma,
            extraer_sigla_responsable,
            formatear_rangos_pasos,
        )

        self.assertEqual(extraer_sigla_responsable('Gerente de Talento Humano (GTH)'), 'GTH')
        self.assertEqual(extraer_sigla_responsable('Gerencia General'), 'GG')
        self.assertEqual(formatear_rangos_pasos(['16', '2', '3', '4', '5', '6', '7', '12']), '2–7, 12, 16')
        self.assertEqual(formatear_rangos_pasos(['1', '2']), '1, 2')
        self.assertEqual(formatear_rangos_pasos(['1', '2.2', '3']), '1, 2.2, 3')
        self.assertEqual(formatear_rangos_pasos(['1', '01', '2', '3']), '1–3')

        fl = {
            'nodes': [
                {'id': 'a1', 'shape': 'rounded', 'x': 0, 'y': 0, 'w': 140, 'h': 50, 'text': 'A1', 'step_num': '1', 'responsables': ['Junta Directiva (JD)']},
                {'id': 'a2', 'shape': 'rounded', 'x': 0, 'y': 80, 'w': 140, 'h': 50, 'text': 'A2', 'step_num': '2', 'responsables': ['Gerencia General (GG)']},
                {'id': 'a22', 'shape': 'rounded', 'x': 0, 'y': 140, 'w': 140, 'h': 50, 'text': 'A22', 'step_num': '2.2', 'responsables': ['Junta Directiva (JD)', 'Gerencia General (GG)']},
                {'id': 'd1', 'shape': 'diamond', 'x': 0, 'y': 220, 'w': 140, 'h': 70, 'text': '¿Dec?', 'step_num': '3', 'responsables': ['Gerencia General (GG)']},
                {'id': 'a4', 'shape': 'rounded', 'x': 0, 'y': 300, 'w': 140, 'h': 50, 'text': 'A4', 'step_num': '4', 'responsables': ['Gerencia General (GG)']},
            ],
            'edges': [],
            'sections': [],
        }
        res = construir_responsables_desde_flujograma(fl)
        self.assertEqual(res[0]['texto'], 'Junta Directiva (JD): pasos 1, 2.2')
        self.assertEqual(res[1]['texto'], 'Gerencia General (GG): pasos 2, 2.2, 3, 4')

    def test_validacion_obligatoria_en_enviar_y_rombos_opcionales(self):
        base = _payload_dpr_completo()
        # Rombo n_dec sin responsable no debe bloquear; al haber responsables enlazados se limpia legacy
        limpios_ok, errs_ok = validar_datos_dpr(base, parcial=False)
        self.assertEqual(errs_ok, [])
        self.assertEqual(limpios_ok['responsables_proceso'], [])

        # Borrador con responsables enlazados también elimina el rastro legacy
        base_borr = _payload_dpr_completo()
        base_borr['responsables_proceso'] = ['Rastro Viejo/ Duplicado']
        limpios_borr_lnk, errs_borr_lnk = validar_datos_dpr(base_borr, parcial=True)
        self.assertEqual(errs_borr_lnk, [])
        self.assertEqual(limpios_borr_lnk['responsables_proceso'], [])

        # Quitar responsable de actividad n_ok -> borrador pasa, enviar bloquea
        base['flujograma']['nodes'] = [
            {k: v for k, v in n.items() if k != 'responsables'} if n['id'] == 'n_ok' else n
            for n in base['flujograma']['nodes']
        ]
        _, errs_borr = validar_datos_dpr(base, parcial=True)
        self.assertEqual(errs_borr, [])
        _, errs_env = validar_datos_dpr(base, parcial=False)
        self.assertTrue(any('Faltan responsables' in e for e in errs_env), errs_env)

    def test_pdf_con_badges_formato_b_y_modo_legacy(self):
        from documentos.services.dpr import construir_responsables_desde_flujograma

        fl = {
            'nodes': [
                {'id': 'n0', 'shape': 'pill', 'x': 100, 'y': 20, 'w': 120, 'h': 44, 'text': 'Inicio'},
                {'id': 'n1', 'shape': 'rounded', 'x': 60, 'y': 90, 'w': 190, 'h': 60, 'text': 'Paso uno', 'step_num': '1', 'responsables': ['Junta Directiva (JD)']},
                {'id': 'n2', 'shape': 'rounded', 'x': 60, 'y': 170, 'w': 190, 'h': 60, 'text': 'Paso dos', 'step_num': '2', 'responsables': ['Gerencia General (GG)', 'Líderes de Procesos (LD)']},
                {'id': 'n3', 'shape': 'rounded', 'x': 60, 'y': 250, 'w': 190, 'h': 60, 'text': 'Paso tres', 'step_num': '3', 'responsables': ['Gerencia General (GG)', 'Líderes de Procesos (LD)']},
                {'id': 'n4', 'shape': 'rounded', 'x': 60, 'y': 330, 'w': 190, 'h': 60, 'text': 'Paso cuatro', 'step_num': '4', 'responsables': ['Gerencia General (GG)', 'Líderes de Procesos (LD)']},
            ],
            'edges': [],
            'sections': [],
        }
        ctx = {
            'codigo_formato': 'SGC-FOR-017', 'version': '1', 'edicion': '0', 'fecha_vigencia': '—',
            'codigo_proceso': 'TEST-DPR-001', 'nombre_proceso': 'Prueba', 'tipo_proceso': 'no_contratado',
            'dueno_proceso': 'Junta Directiva (JD)', 'participa': ['Junta Directiva (JD)'], 'cliente': 'Todos',
            'objetivo_general': 'Obj', 'alcance': 'Alc', 'entradas_sipoc': [],
            'flujograma': fl,
            'responsables_vinculados': construir_responsables_desde_flujograma(fl),
            'responsables_proceso': ['Rastro Legacy No Debe Aparecer'],
            'salidas_proceso': 'Sal', 'receptores_proceso': 'Rec', 'recursos': '',
            'riesgos': [], 'oportunidades': [], 'informacion_documentada': [], 'interaccion_procesos': 'Todos',
            'indicadores': [], 'firmas': {}, 'es_obsoleto': False,
        }
        pdf_bytes = generar_pdf_dpr(ctx)
        self.assertTrue(pdf_bytes.startswith(b'%PDF-'))
        txt = ' '.join((p.extract_text() or '') for p in PdfReader(io.BytesIO(pdf_bytes)).pages)
        self.assertTrue('2–4' in txt or '2-4' in txt, txt)
        self.assertNotIn('Rastro Legacy No Debe Aparecer', ' '.join(txt.split()))

        ctx_legacy = dict(
            ctx,
            responsables_vinculados=[],
            responsables_proceso=['Responsable Legacy Manual'],
            flujograma={'nodes': [{'id': 'x', 'shape': 'rounded', 'x': 0, 'y': 0, 'w': 120, 'h': 50, 'text': 'X'}], 'edges': [], 'sections': []},
        )
        pdf_legacy = generar_pdf_dpr(ctx_legacy)
        self.assertTrue(pdf_legacy.startswith(b'%PDF-'))
        txt_leg = ' '.join((p.extract_text() or '') for p in PdfReader(io.BytesIO(pdf_legacy)).pages)
        txt_leg_norm = ' '.join(txt_leg.split())
        self.assertIn('Responsable Legacy Manual', txt_leg_norm)






