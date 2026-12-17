"""Tests de Fase 0: Contexto Anual (Porter + PESTEL -> FODA -> Riesgos -> PTR/PAO)."""
import io
import json
import os
import shutil
import tempfile
import unittest
from datetime import date, timedelta
from unittest.mock import MagicMock, patch

import openpyxl
from django.test import Client, override_settings
from django.urls import reverse
from pypdf import PdfReader

from tests_base import BaseDocumentosTest, MONGO_PATCH_TARGET

from documentos.models import (
    AccesoApartado,
    AnalisisContextoAnual,
    DelegacionJefatura,
    Departamento,
    EvaluacionRiesgo,
    FactorContexto,
    PlanTratamientoContexto,
)
from documentos.services import contexto_estrategico as svc
from documentos.services import contexto_export as export_svc

TEST_MEDIA = tempfile.mkdtemp(prefix='polidoc_media_contexto_')
LIBREOFFICE = shutil.which('libreoffice')


@override_settings(MEDIA_ROOT=TEST_MEDIA)
class BaseContextoTest(BaseDocumentosTest):
    def setUp(self):
        super().setUp()
        self._mongo = patch(MONGO_PATCH_TARGET, return_value=MagicMock())
        self._mongo.start()
        self.addCleanup(self._mongo.stop)
        self.client = Client()

    def _poblar_analisis_ejemplo(self, depto, anio=2026, usuario=None):
        usuario = usuario or self.user_jefe_ti
        analisis, _ = svc.obtener_o_crear_analisis(depto, anio, usuario=usuario)
        svc.guardar_factores(analisis, [
            {
                'herramienta': 'porter',
                'dimension': 'nuevos_competidores',
                'clasificacion': 'F',
                'descripcion': 'Distinción de calidad e infraestructura clínica.',
            },
            {
                'herramienta': 'porter',
                'dimension': 'nuevos_competidores',
                'clasificacion': 'A',
                'descripcion': 'Surgimiento de nuevos competidores locales.',
            },
            {
                'herramienta': 'porter',
                'dimension': 'rivalidad_competidores',
                'clasificacion': 'D',
                'descripcion': 'Falta de estrategias de publicidad y mercadeo.',
            },
            {
                'herramienta': 'porter',
                'dimension': 'poder_proveedores',
                'clasificacion': 'O',
                'descripcion': 'Variedad de proveedores para adquirir insumos.',
            },
            {
                'herramienta': 'pestel',
                'dimension': 'economico',
                'clasificacion': 'A',
                'descripcion': 'Variabilidad cambiaria que eleva los costos operativos.',
            },
            {
                'herramienta': 'pestel',
                'dimension': 'legal',
                'clasificacion': 'F',
                'descripcion': 'Cumplimiento normativo laboral y sanitario vigente.',
            },
        ], usuario=usuario)
        return analisis


class MatrizSeveridadTest(BaseContextoTest):
    def test_las_25_combinaciones_exactas_tabla_4(self):
        esperado = {
            5: {1: 'ALTO', 2: 'ALTO', 3: 'EXTREMO', 4: 'EXTREMO', 5: 'EXTREMO'},
            4: {1: 'MODERADO', 2: 'ALTO', 3: 'ALTO', 4: 'EXTREMO', 5: 'EXTREMO'},
            3: {1: 'BAJO', 2: 'MODERADO', 3: 'ALTO', 4: 'EXTREMO', 5: 'EXTREMO'},
            2: {1: 'BAJO', 2: 'BAJO', 3: 'MODERADO', 4: 'ALTO', 5: 'EXTREMO'},
            1: {1: 'BAJO', 2: 'BAJO', 3: 'MODERADO', 4: 'ALTO', 5: 'ALTO'},
        }
        for prob, cols in esperado.items():
            for imp, sev_esperada in cols.items():
                sev, nivel = svc.calcular_severidad(prob, imp)
                self.assertEqual(sev, sev_esperada, f'P={prob}, I={imp}')
                self.assertEqual(nivel, prob * imp)

        self.assertEqual(svc.calcular_severidad(None, 3), ('', None))
        for invalido in (0, 6, -1, 3.5, 'abc', True):
            with self.assertRaises(ValueError):
                svc.calcular_severidad(invalido, 2)


class DominioYSincronizacionTest(BaseContextoTest):
    def test_numeracion_foda_y_sincronizacion_riesgos_ptr_pao(self):
        analisis = self._poblar_analisis_ejemplo(self.depto_ti, anio=2026)

        codigos = sorted(
            analisis.factores.values_list('codigo_foda', flat=True),
        )
        self.assertEqual(codigos, ['A1', 'A2', 'D1', 'F1', 'F2', 'O1'])

        riesgos = {
            r.factor.codigo_foda: r
            for r in analisis.riesgos.filter(activo=True).select_related('factor')
        }
        self.assertEqual(set(riesgos.keys()), {'D1', 'A1', 'A2'})
        self.assertEqual(riesgos['D1'].origen, 'interno')
        self.assertEqual(riesgos['A1'].origen, 'externo')
        self.assertEqual(riesgos['A2'].origen, 'externo')

        paos = list(analisis.planes.filter(tipo='PAO', activo=True))
        self.assertEqual(len(paos), 1)
        self.assertEqual(paos[0].codigo_plan, 'PAO - 1')
        self.assertEqual(paos[0].tipo_cruce, 'FO')
        self.assertEqual(paos[0].factor.codigo_foda, 'O1')

        svc.guardar_riesgos(analisis, [
            {
                'id': riesgos['D1'].id,
                'tipo_riesgo': 'ESTRATEGICO',
                'probabilidad': 4,
                'impacto': 2,
                'opcion_tratamiento': 'MODIFICAR LAS CONSECUENCIAS',
                'accion_abordar': 'Campaña digital trimestral',
            },
            {
                'id': riesgos['A1'].id,
                'tipo_riesgo': 'ESTRATEGICO',
                'probabilidad': 5,
                'impacto': 4,
                'opcion_tratamiento': 'MODIFICAR LA PROBABILIDAD',
                'accion_abordar': 'Fidelización de clientes',
            },
            {
                'id': riesgos['A2'].id,
                'tipo_riesgo': 'FINANCIEROS',
                'probabilidad': 2,
                'impacto': 3,
                'opcion_tratamiento': 'ACEPTAR RIESGO',
                'accion_abordar': 'Monitoreo mensual de costos',
            },
        ], usuario=self.user_jefe_ti)

        ptrs = list(
            analisis.planes.filter(tipo='PTR', activo=True)
            .select_related('factor')
            .order_by('numero')
        )
        self.assertEqual([p.factor.codigo_foda for p in ptrs], ['A1', 'D1'])
        self.assertEqual([p.codigo_plan for p in ptrs], ['PTR - 1', 'PTR - 2'])

        svc.guardar_planes(analisis, [
            {
                'id': ptrs[0].id,
                'tipo_cruce': 'FA',
                'factores_relacionados': 'F1 - A1',
                'estrategia': 'Diferenciación por calidad médica',
                'recursos': ['HUMANOS', 'TECNOLOGICOS'],
                'responsables': 'Jefe de Área',
                'acciones': [
                    {'descripcion': 'Definir paquete corporativo', 'frecuencia': 'Trimestral', 'avance': 100},
                    {'descripcion': 'Encuesta trimestral', 'frecuencia': 'Trimestral', 'avance': 50},
                ],
            },
            {
                'id': paos[0].id,
                'factores_relacionados': 'F1 - O1',
                'estrategia': 'Alianzas multianuales con proveedores',
                'recursos': ['FINANCIEROS'],
                'responsables': 'Compras',
                'acciones': [
                    {'descripcion': 'Licitar 3 proveedores clave', 'frecuencia': 'Semestral', 'avance': 60},
                ],
            },
        ], usuario=self.user_jefe_ti)

        ptrs[0].refresh_from_db()
        paos[0].refresh_from_db()
        self.assertEqual(ptrs[0].avance_promedio, 75)
        self.assertEqual(ptrs[0].recursos, ['HUMANOS', 'TECNOLOGICOS'])
        self.assertEqual(paos[0].avance_promedio, 60)

    def test_preservacion_datos_al_reclasificar_y_bajar_severidad(self):
        analisis = self._poblar_analisis_ejemplo(self.depto_ti, anio=2026)
        riesgo_d1 = analisis.riesgos.get(origen='interno')
        factor_d1 = riesgo_d1.factor
        svc.guardar_riesgos(analisis, [{
            'id': riesgo_d1.id,
            'tipo_riesgo': 'PROCESOS',
            'probabilidad': 5,
            'impacto': 4,
            'opcion_tratamiento': 'ELIMINAR EL RIESGO',
            'accion_abordar': 'Acción inicial',
        }], usuario=self.user_jefe_ti)
        ptr_d1 = analisis.planes.get(tipo='PTR', factor=factor_d1, activo=True)
        svc.guardar_planes(analisis, [{
            'id': ptr_d1.id,
            'tipo_cruce': 'DO',
            'factores_relacionados': 'D1 - O1',
            'estrategia': 'Estrategia crítica valiosa',
            'recursos': ['HUMANOS'],
            'responsables': 'Jefe TI',
            'acciones': [{'descripcion': 'Ejecutar automatización', 'frecuencia': 'Mensual', 'avance': 40}],
        }], usuario=self.user_jefe_ti)

        # 1. Bajar temporalmente severidad a BAJO -> PTR se desactiva (no se borra)
        svc.guardar_riesgos(analisis, [{
            'id': riesgo_d1.id,
            'tipo_riesgo': 'PROCESOS',
            'probabilidad': 1,
            'impacto': 1,
            'opcion_tratamiento': 'ACEPTAR RIESGO',
            'accion_abordar': 'Acción inicial',
        }], usuario=self.user_jefe_ti)
        ptr_d1.refresh_from_db()
        self.assertFalse(ptr_d1.activo)
        self.assertEqual(ptr_d1.estrategia, 'Estrategia crítica valiosa')

        # 2. Subir de nuevo a EXTREMO -> PTR se reactiva conservando estrategia y acciones
        svc.guardar_riesgos(analisis, [{
            'id': riesgo_d1.id,
            'tipo_riesgo': 'PROCESOS',
            'probabilidad': 5,
            'impacto': 4,
            'opcion_tratamiento': 'ELIMINAR EL RIESGO',
            'accion_abordar': 'Acción inicial',
        }], usuario=self.user_jefe_ti)
        ptr_d1.refresh_from_db()
        self.assertTrue(ptr_d1.activo)
        self.assertEqual(ptr_d1.estrategia, 'Estrategia crítica valiosa')
        self.assertEqual(ptr_d1.avance_promedio, 40)

        # 3. Cambiar temporalmente factor D1 -> F y volver a D -> conserva riesgo y PTR
        factores_payload = [
            {
                'id': f.id,
                'herramienta': f.herramienta,
                'dimension': f.dimension,
                'clasificacion': 'F' if f.id == factor_d1.id else f.clasificacion,
                'descripcion': f.descripcion,
            }
            for f in analisis.factores.all()
        ]
        svc.guardar_factores(analisis, factores_payload, usuario=self.user_jefe_ti)
        riesgo_d1.refresh_from_db()
        ptr_d1.refresh_from_db()
        self.assertFalse(riesgo_d1.activo)
        self.assertFalse(ptr_d1.activo)

        for item in factores_payload:
            if item['id'] == factor_d1.id:
                item['clasificacion'] = 'D'
        svc.guardar_factores(analisis, factores_payload, usuario=self.user_jefe_ti)
        riesgo_d1.refresh_from_db()
        ptr_d1.refresh_from_db()
        self.assertTrue(riesgo_d1.activo)
        self.assertTrue(ptr_d1.activo)
        self.assertEqual(ptr_d1.estrategia, 'Estrategia crítica valiosa')

    def test_insertar_factor_porter_renumera_pestel_consecutivamente(self):
        analisis = self._poblar_analisis_ejemplo(self.depto_ti, anio=2026)
        factores = [
            {
                'id': f.id, 'herramienta': f.herramienta, 'dimension': f.dimension,
                'clasificacion': f.clasificacion, 'descripcion': f.descripcion,
            }
            for f in analisis.factores.all()
        ]
        factores.append({
            'id': None, 'herramienta': 'porter', 'dimension': 'poder_clientes',
            'clasificacion': 'F', 'descripcion': 'Nueva fortaleza en clientes',
        })
        svc.guardar_factores(analisis, factores, usuario=self.user_jefe_ti)
        codigos_f = [
            (f.herramienta, f.dimension, f.codigo_foda)
            for f in sorted(analisis.factores.filter(clasificacion='F'), key=svc._clave_orden_factor)
        ]
        self.assertEqual(codigos_f, [
            ('porter', 'nuevos_competidores', 'F1'),
            ('porter', 'poder_clientes', 'F2'),
            ('pestel', 'legal', 'F3'),
        ])

    def test_copiar_desde_anio_anterior_reinicia_avance_y_estado(self):
        a2025 = self._poblar_analisis_ejemplo(self.depto_ti, anio=2025)
        riesgo_d1 = a2025.riesgos.filter(origen='interno', activo=True).first()
        svc.guardar_riesgos(a2025, [{
            'id': riesgo_d1.id,
            'tipo_riesgo': 'PROCESOS',
            'probabilidad': 4,
            'impacto': 4,
            'opcion_tratamiento': 'ELIMINAR EL RIESGO',
            'accion_abordar': 'Plan anual',
        }], usuario=self.user_jefe_ti)
        ptr = a2025.planes.filter(tipo='PTR', activo=True).first()
        svc.guardar_planes(a2025, [{
            'id': ptr.id,
            'tipo_cruce': 'DO',
            'factores_relacionados': 'D1 - O1',
            'estrategia': 'Estrategia base',
            'recursos': ['HUMANOS'],
            'responsables': 'Jefe TI',
            'acciones': [{'descripcion': 'Acción recurrente', 'frecuencia': 'Mensual', 'avance': 100}],
        }], usuario=self.user_jefe_ti)
        svc.cambiar_estado(a2025, 'aprobar', self.user_admin)

        a2026 = svc.copiar_desde_anio_anterior(a2025, 2026, self.user_jefe_ti)
        self.assertEqual(a2026.estado, 'borrador')
        self.assertEqual(a2026.factores.count(), a2025.factores.count())
        ptr_2026 = a2026.planes.filter(tipo='PTR', activo=True).first()
        self.assertEqual(ptr_2026.estrategia, 'Estrategia base')
        self.assertEqual(ptr_2026.avance_promedio, 0)
        self.assertEqual(ptr_2026.acciones[0]['avance'], 0)


class PermisosYFlujoVistasTest(BaseContextoTest):
    def test_trabajador_y_coordinador_sin_jefatura_bloqueados(self):
        analisis = self._poblar_analisis_ejemplo(self.depto_ti, anio=2026)

        for usr in (self.user_trabajador, self.user_coordinador):
            self.client.force_login(usr)
            r_home = self.client.get(reverse('documentos:mis_documentos'))
            self.assertNotContains(r_home, reverse('documentos:contexto_lista'))

            for url in (
                reverse('documentos:contexto_lista'),
                reverse('documentos:contexto_workspace', args=[analisis.uuid]),
            ):
                r = self.client.get(url)
                self.assertRedirects(
                    r, reverse('documentos:mis_documentos'),
                    fetch_redirect_response=False,
                )

            for api_name in (
                'documentos:api_contexto_guardar_factores',
                'documentos:api_contexto_guardar_riesgos',
                'documentos:api_contexto_guardar_planes',
                'documentos:api_contexto_guardar_meta',
            ):
                r_api = self.client.post(
                    reverse(api_name, args=[analisis.uuid]),
                    data=json.dumps({}),
                    content_type='application/json',
                )
                self.assertEqual(r_api.status_code, 403)

    def test_aislamiento_jefe_propio_depto_delegacion_vigente_y_expirada(self):
        a_ti = self._poblar_analisis_ejemplo(self.depto_ti, anio=2026)
        a_th = self._poblar_analisis_ejemplo(self.depto_th, anio=2026, usuario=self.user_jefe_th)

        self.client.force_login(self.user_jefe_ti)
        r_lista = self.client.get(reverse('documentos:contexto_lista') + '?anio=2026')
        self.assertEqual(r_lista.status_code, 200)
        self.assertContains(r_lista, 'TI-FOR-022')
        self.assertNotContains(r_lista, 'TH-FOR-022')

        # IDOR cruzado en workspace, APIs, cambio de estado, descarga e iniciar
        self.assertRedirects(
            self.client.get(reverse('documentos:contexto_workspace', args=[a_th.uuid])),
            reverse('documentos:contexto_lista'), fetch_redirect_response=False,
        )
        for api_name in (
            'documentos:api_contexto_guardar_factores',
            'documentos:api_contexto_guardar_riesgos',
            'documentos:api_contexto_guardar_planes',
            'documentos:api_contexto_guardar_meta',
        ):
            self.assertEqual(
                self.client.post(
                    reverse(api_name, args=[a_th.uuid]),
                    data=json.dumps({}), content_type='application/json',
                ).status_code,
                403,
            )
        self.assertEqual(
            self.client.get(reverse('documentos:contexto_descargar', args=[a_th.uuid, 'xlsx'])).status_code,
            404,
        )
        self.client.post(
            reverse('documentos:contexto_cambiar_estado', args=[a_th.uuid]),
            {'accion': 'enviar'},
        )
        a_th.refresh_from_db()
        self.assertEqual(a_th.estado, 'borrador')

        # Jefe TI intentando aprobar su propio análisis -> rechazado
        self.client.post(
            reverse('documentos:contexto_cambiar_estado', args=[a_ti.uuid]),
            {'accion': 'aprobar'},
        )
        a_ti.refresh_from_db()
        self.assertEqual(a_ti.estado, 'borrador')

        # Inyección de ID de riesgo perteneciente a TH dentro del payload de TI -> ignorado (no muta TH)
        riesgo_th = a_th.riesgos.filter(activo=True).first()
        self.client.post(
            reverse('documentos:api_contexto_guardar_riesgos', args=[a_ti.uuid]),
            data=json.dumps({'riesgos': [{
                'id': riesgo_th.id, 'tipo_riesgo': 'PROCESOS',
                'probabilidad': 5, 'impacto': 5,
            }]}),
            content_type='application/json',
        )
        riesgo_th.refresh_from_db()
        self.assertIsNone(riesgo_th.probabilidad)

        # Delegación expirada NO habilita acceso
        hoy = date.today()
        deleg = DelegacionJefatura.objects.create(
            departamento=self.depto_ti,
            jefe=self.user_jefe_ti,
            delegado=self.user_trabajador,
            fecha_inicio=hoy - timedelta(days=10),
            fecha_fin=hoy - timedelta(days=1),
            motivo='Expirada',
            activa=True,
        )
        self.client.force_login(self.user_trabajador)
        self.assertRedirects(
            self.client.get(reverse('documentos:contexto_workspace', args=[a_ti.uuid])),
            reverse('documentos:mis_documentos'), fetch_redirect_response=False,
        )

        # Delegación vigente sí habilita acceso al departamento delegado
        deleg.fecha_fin = hoy + timedelta(days=5)
        deleg.save(update_fields=['fecha_fin'])
        r_del = self.client.get(reverse('documentos:contexto_workspace', args=[a_ti.uuid]))
        self.assertEqual(r_del.status_code, 200)

    def test_jefe_sin_departamento_no_ve_enlace_y_rebota(self):
        self.user_jefe_ti.perfil.departamento = None
        self.user_jefe_ti.perfil.save(update_fields=['departamento'])
        self.client.force_login(self.user_jefe_ti)
        r_home = self.client.get(reverse('documentos:mis_documentos'))
        self.assertNotContains(r_home, reverse('documentos:contexto_lista'))
        self.assertRedirects(
            self.client.get(reverse('documentos:contexto_lista')),
            reverse('documentos:mis_documentos'), fetch_redirect_response=False,
        )

    def test_validacion_json_entradas_invalidas_y_meta(self):
        analisis = self._poblar_analisis_ejemplo(self.depto_ti, anio=2026)
        factor_existente = analisis.factores.first()
        riesgo = analisis.riesgos.filter(activo=True).first()
        pao = analisis.planes.filter(tipo='PAO', activo=True).first()
        self.client.force_login(self.user_jefe_ti)

        # JSON no-dict ([]) y JSON malformado
        for body in ('[]', '"texto"', '{invalido'):
            r = self.client.post(
                reverse('documentos:api_contexto_guardar_factores', args=[analisis.uuid]),
                data=body, content_type='application/json',
            )
            self.assertEqual(r.status_code, 400)

        # Descripción vacía en factor existente debe rechazarse (no borrar en silencio)
        r_vacio = self.client.post(
            reverse('documentos:api_contexto_guardar_factores', args=[analisis.uuid]),
            data=json.dumps({'factores': [{
                'id': factor_existente.id, 'herramienta': 'porter',
                'dimension': 'nuevos_competidores', 'clasificacion': 'F',
                'descripcion': '   ',
            }]}),
            content_type='application/json',
        )
        self.assertEqual(r_vacio.status_code, 400)
        self.assertTrue(FactorContexto.objects.filter(pk=factor_existente.id).exists())

        # Probabilidad 0 / 3.5 / abc debe retornar 400
        for bad_prob in (0, 6, 3.5, 'abc'):
            r_bad_p = self.client.post(
                reverse('documentos:api_contexto_guardar_riesgos', args=[analisis.uuid]),
                data=json.dumps({'riesgos': [{
                    'id': riesgo.id, 'probabilidad': bad_prob, 'impacto': 2,
                }]}),
                content_type='application/json',
            )
            self.assertEqual(r_bad_p.status_code, 400)

        # Avance > 0 sin descripción o > 100 debe retornar 400
        r_bad_av = self.client.post(
            reverse('documentos:api_contexto_guardar_planes', args=[analisis.uuid]),
            data=json.dumps({'planes': [{
                'id': pao.id,
                'acciones': [{'descripcion': '', 'frecuencia': 'Mensual', 'avance': 50}],
            }]}),
            content_type='application/json',
        )
        self.assertEqual(r_bad_av.status_code, 400)

        # Metadatos válidos y límite de PositiveSmallIntegerField
        r_meta_bad = self.client.post(
            reverse('documentos:api_contexto_guardar_meta', args=[analisis.uuid]),
            data=json.dumps({'version': 40000}), content_type='application/json',
        )
        self.assertEqual(r_meta_bad.status_code, 400)

        r_meta_ok = self.client.post(
            reverse('documentos:api_contexto_guardar_meta', args=[analisis.uuid]),
            data=json.dumps({
                'codigo_contexto': 'TI-FOR-099',
                'version': 2,
                'edicion': 3,
                'fecha_vigencia': '2026-06-01',
                'notas_contexto': 'Alcance de infraestructura TI.',
            }),
            content_type='application/json',
        )
        self.assertEqual(r_meta_ok.status_code, 200)
        analisis.refresh_from_db()
        self.assertEqual(analisis.codigo_contexto, 'TI-FOR-099')
        self.assertEqual(analisis.version, 2)
        self.assertEqual(analisis.notas_contexto, 'Alcance de infraestructura TI.')

    def test_flujo_completo_envio_aprobacion_bloqueo_admin_y_devolucion(self):
        self.client.force_login(self.user_jefe_ti)
        r_ini = self.client.post(reverse('documentos:contexto_iniciar'), {
            'departamento_id': self.depto_ti.id,
            'anio': 2026,
        })
        analisis = AnalisisContextoAnual.objects.get(departamento=self.depto_ti, anio=2026)
        self.assertRedirects(
            r_ini, reverse('documentos:contexto_workspace', args=[analisis.uuid]),
            fetch_redirect_response=False,
        )

        r_fac = self.client.post(
            reverse('documentos:api_contexto_guardar_factores', args=[analisis.uuid]),
            data=json.dumps({'factores': [
                {'herramienta': 'porter', 'dimension': 'nuevos_competidores', 'clasificacion': 'F', 'descripcion': 'Talento experto'},
                {'herramienta': 'pestel', 'dimension': 'tecnologico', 'clasificacion': 'D', 'descripcion': 'Falta automatización'},
                {'herramienta': 'pestel', 'dimension': 'ecologico', 'clasificacion': 'O', 'descripcion': 'Eficiencia energética'},
            ]}),
            content_type='application/json',
        )
        self.assertEqual(r_fac.status_code, 200)
        riesgo_id = r_fac.json()['analisis']['riesgos'][0]['id']

        r_rie = self.client.post(
            reverse('documentos:api_contexto_guardar_riesgos', args=[analisis.uuid]),
            data=json.dumps({'riesgos': [{
                'id': riesgo_id,
                'tipo_riesgo': 'TECNOLOGICOS',
                'probabilidad': 5,
                'impacto': 4,
                'opcion_tratamiento': 'ELIMINAR EL RIESGO',
                'accion_abordar': 'Digitalización de procesos',
            }]}),
            content_type='application/json',
        )
        self.assertEqual(r_rie.status_code, 200)
        self.assertEqual(len(r_rie.json()['analisis']['ptr']), 1)

        self.client.post(
            reverse('documentos:contexto_cambiar_estado', args=[analisis.uuid]),
            {'accion': 'enviar'},
        )
        analisis.refresh_from_db()
        self.assertEqual(analisis.estado, 'en_revision')

        # Bloqueado para jefe en revisión
        self.assertEqual(
            self.client.post(
                reverse('documentos:api_contexto_guardar_factores', args=[analisis.uuid]),
                data=json.dumps({'factores': []}), content_type='application/json',
            ).status_code,
            403,
        )

        # Admin aprueba -> queda bloqueado INCLUSO para Admin hasta devolver a borrador
        self.client.force_login(self.user_admin)
        self.client.post(
            reverse('documentos:contexto_cambiar_estado', args=[analisis.uuid]),
            {'accion': 'aprobar', 'observaciones': 'Conforme ISO 9001'},
        )
        analisis.refresh_from_db()
        self.assertEqual(analisis.estado, 'aprobado')
        self.assertEqual(analisis.aprobado_por_id, self.user_admin.id)

        self.assertEqual(
            self.client.post(
                reverse('documentos:api_contexto_guardar_meta', args=[analisis.uuid]),
                data=json.dumps({'codigo_contexto': 'OTRO'}), content_type='application/json',
            ).status_code,
            403,
        )

        # Re-aprobar sin devolver no debe sobrescribir
        with self.assertRaises(ValueError):
            svc.cambiar_estado(analisis, 'aprobar', self.user_admin)

        # Devolver a borrador limpia aprobado_por / aprobado_en
        self.client.post(
            reverse('documentos:contexto_cambiar_estado', args=[analisis.uuid]),
            {'accion': 'devolver', 'observaciones': 'Ampliar riesgo tecnológico'},
        )
        analisis.refresh_from_db()
        self.assertEqual(analisis.estado, 'borrador')
        self.assertIsNone(analisis.aprobado_por)
        self.assertIsNone(analisis.aprobado_en)
        self.assertEqual(analisis.observaciones_revision, 'Ampliar riesgo tecnológico')

    def test_lista_previos_toma_anio_mas_reciente_y_clona_via_http(self):
        a2024 = self._poblar_analisis_ejemplo(self.depto_ti, anio=2024)
        a2025 = self._poblar_analisis_ejemplo(self.depto_ti, anio=2025)
        svc.guardar_factores(a2025, [{
            'herramienta': 'porter', 'dimension': 'nuevos_competidores',
            'clasificacion': 'F', 'descripcion': 'Factor exclusivo 2025',
        }], usuario=self.user_jefe_ti)

        self.client.force_login(self.user_jefe_ti)
        r_lista = self.client.get(reverse('documentos:contexto_lista') + '?anio=2026')
        self.assertContains(r_lista, 'Copiar 2025')
        self.assertNotContains(r_lista, 'Copiar 2024')

        r_clon = self.client.post(reverse('documentos:contexto_iniciar'), {
            'departamento_id': self.depto_ti.id,
            'anio': 2026,
            'copiar_anterior': '1',
        })
        a2026 = AnalisisContextoAnual.objects.get(departamento=self.depto_ti, anio=2026)
        self.assertRedirects(
            r_clon, reverse('documentos:contexto_workspace', args=[a2026.uuid]),
            fetch_redirect_response=False,
        )
        self.assertEqual(
            list(a2026.factores.values_list('descripcion', flat=True)),
            ['Factor exclusivo 2025'],
        )
        self.assertGreater(a2024.factores.count(), 1)


class ExportacionContextoTest(BaseContextoTest):
    def test_xlsx_7_hojas_sanitizacion_formulas_y_preparacion_pdf(self):
        analisis = self._poblar_analisis_ejemplo(self.depto_ti, anio=2026)
        # Inyectar payload estilo formula injection
        factor = analisis.factores.filter(herramienta='porter').first()
        factor.descripcion = '=HYPERLINK("http://evil.local","click")'
        factor.save(update_fields=['descripcion'])

        r_d1 = analisis.riesgos.filter(origen='interno', activo=True).first()
        svc.guardar_riesgos(analisis, [{
            'id': r_d1.id,
            'tipo_riesgo': 'ESTRATEGICO',
            'probabilidad': 5,
            'impacto': 4,
            'opcion_tratamiento': 'ELIMINAR EL RIESGO',
            'accion_abordar': '+CMD|calc',
        }], usuario=self.user_jefe_ti)

        xlsx_bytes = export_svc.generar_xlsx(analisis)
        wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
        self.assertEqual(wb.sheetnames, [
            'FUERZAS DE PORTER', 'PESTEL', 'FODA',
            'ANALISIS DE RIESGOS', 'PTR', 'PAO', 'ESCALAS REFERENCIA',
        ])
        self.assertEqual(wb['ESCALAS REFERENCIA'].sheet_state, 'visible')
        self.assertFalse(wb['FODA'].sheet_properties.pageSetUpPr.fitToPage)
        self.assertIn('F1', [wb['FODA'].cell(r, 1).value for r in range(1, wb['FODA'].max_row + 1)])

        # Sanitización Formula Injection
        self.assertTrue(any(
            str(wb['FUERZAS DE PORTER'].cell(row, 6).value or '').startswith("'=HYPERLINK")
            for row in range(6, wb['FUERZAS DE PORTER'].max_row + 1)
        ))
        self.assertTrue(any(
            str(wb['ANALISIS DE RIESGOS'].cell(row, 12).value or '').startswith("'+CMD")
            for row in range(6, wb['ANALISIS DE RIESGOS'].max_row + 1)
        ))

        # Escalas incluye Tabla Nº4
        escalas_txt = ' '.join(
            str(celda.value or '')
            for fila in wb['ESCALAS REFERENCIA'].iter_rows() for celda in fila
        )
        self.assertIn('TABLA N°4', escalas_txt)

        prep_bytes = export_svc.preparar_para_pdf_contexto(xlsx_bytes)
        wb_pdf = openpyxl.load_workbook(io.BytesIO(prep_bytes))
        self.assertNotIn('ESCALAS REFERENCIA', wb_pdf.sheetnames)
        self.assertTrue(wb_pdf['FODA'].sheet_properties.pageSetUpPr.fitToPage)
        self.assertEqual(wb_pdf['ANALISIS DE RIESGOS'].page_setup.fitToWidth, 1)

    def test_descarga_http_xlsx_no_invoca_libreoffice_y_recupera_si_falta_archivo(self):
        analisis = self._poblar_analisis_ejemplo(self.depto_ti, anio=2026)
        self.client.force_login(self.user_jefe_ti)

        with patch('documentos.services.contexto_export.xlsx_bytes_a_pdf') as mock_pdf:
            r_xlsx = self.client.get(
                reverse('documentos:contexto_descargar', args=[analisis.uuid, 'xlsx']),
            )
            self.assertEqual(r_xlsx.status_code, 200)
            mock_pdf.assert_not_called()
            self.assertEqual(r_xlsx['X-Content-Type-Options'], 'nosniff')
            self.assertIn('no-store', r_xlsx['Cache-Control'])

        analisis.refresh_from_db()
        self.assertTrue(analisis.archivo_xlsx.name)
        ruta_fisica = analisis.archivo_xlsx.path
        os.remove(ruta_fisica)

        # Aunque falte en disco, la descarga regenera sin HTTP 500
        with patch('documentos.services.contexto_export.xlsx_bytes_a_pdf') as mock_pdf:
            r_xlsx2 = self.client.get(
                reverse('documentos:contexto_descargar', args=[analisis.uuid, 'xlsx']),
            )
            self.assertEqual(r_xlsx2.status_code, 200)
            mock_pdf.assert_not_called()

    @unittest.skipUnless(LIBREOFFICE, 'LibreOffice no instalado')
    def test_descarga_pdf_real_con_libreoffice(self):
        analisis = self._poblar_analisis_ejemplo(self.depto_ti, anio=2026)
        res = export_svc.generar_y_guardar(analisis, forzar=True)
        self.assertTrue(res['success'])
        analisis.refresh_from_db()
        self.assertTrue(analisis.archivo_pdf.name)
        with analisis.archivo_pdf.open('rb') as fh:
            reader = PdfReader(fh)
            self.assertEqual(len(reader.pages), 6)
            texto = ' '.join((p.extract_text() or '') for p in reader.pages)
        self.assertIn('MATRIZ FODA', texto)
        self.assertNotIn('ESCALAS OFICIALES DE REFERENCIA', texto)

        self.client.force_login(self.user_jefe_ti)
        r_pdf = self.client.get(
            reverse('documentos:contexto_descargar', args=[analisis.uuid, 'pdf']),
        )
        self.assertEqual(r_pdf.status_code, 200)
        self.assertEqual(r_pdf['X-Content-Type-Options'], 'nosniff')
        self.assertIn('no-store', r_pdf['Cache-Control'])


class DashboardContextoTest(BaseContextoTest):
    @staticmethod
    def _extraer_json_script(response, script_id):
        import re
        html = response.content.decode('utf-8')
        match = re.search(
            rf'<script id="{re.escape(script_id)}"[^>]*>(.*?)</script>',
            html,
            re.DOTALL,
        )
        return json.loads(match.group(1)) if match else '__MISSING__'

    def test_resumen_comparativo_anterior_aislado_y_excluye_inactivos(self):
        self.assertIsNone(svc.resumen_comparativo_anterior(None))

        # Año previo en otro departamento no debe filtrarse a TI
        self._poblar_analisis_ejemplo(self.depto_th, anio=2025, usuario=self.user_jefe_th)
        a2026_ti, _ = svc.obtener_o_crear_analisis(self.depto_ti, 2026, usuario=self.user_jefe_ti)
        self.assertIsNone(svc.resumen_comparativo_anterior(a2026_ti))

        # Existen 2024 y 2025 para TI -> debe elegir 2025
        self._poblar_analisis_ejemplo(self.depto_ti, anio=2024, usuario=self.user_jefe_ti)
        a2025_ti, _ = svc.obtener_o_crear_analisis(self.depto_ti, 2025, usuario=self.user_jefe_ti)
        svc.guardar_factores(a2025_ti, [
            {'herramienta': 'porter', 'dimension': 'nuevos_competidores', 'clasificacion': 'F', 'descripcion': 'F1'},
            {'herramienta': 'porter', 'dimension': 'rivalidad_competidores', 'clasificacion': 'D', 'descripcion': 'D1'},
            {'herramienta': 'pestel', 'dimension': 'economico', 'clasificacion': 'A', 'descripcion': 'A1'},
            {'herramienta': 'pestel', 'dimension': 'tecnologico', 'clasificacion': 'O', 'descripcion': 'O1'},
            {'herramienta': 'pestel', 'dimension': 'social', 'clasificacion': '', 'descripcion': 'Sin clasif'},
        ], usuario=self.user_jefe_ti)

        riesgos_25 = list(a2025_ti.riesgos.filter(activo=True).order_by('id'))
        self.assertEqual(len(riesgos_25), 2)
        svc.guardar_riesgos(a2025_ti, [
            {
                'id': r.id, 'tipo_riesgo': 'PROCESOS',
                'probabilidad': 5, 'impacto': 5,
                'opcion_tratamiento': 'MODIFICAR LA PROBABILIDAD',
                'accion_abordar': 'Mitigar',
            }
            for r in riesgos_25
        ], usuario=self.user_jefe_ti)

        planes_25 = list(a2025_ti.planes.filter(activo=True).order_by('tipo', 'id'))
        self.assertEqual(len(planes_25), 3)  # 2 PTR + 1 PAO

        # Reclasificamos A1 -> F para dejar su riesgo y PTR previos con activo=False
        factores_reclasif = [
            {
                'id': f.id,
                'herramienta': f.herramienta,
                'dimension': f.dimension,
                'clasificacion': 'F' if f.descripcion == 'A1' else f.clasificacion,
                'descripcion': f.descripcion,
            }
            for f in a2025_ti.factores.all().order_by('id')
        ]
        svc.guardar_factores(a2025_ti, factores_reclasif, usuario=self.user_jefe_ti)
        self.assertEqual(EvaluacionRiesgo.objects.filter(analisis=a2025_ti, activo=False).count(), 1)
        self.assertEqual(PlanTratamientoContexto.objects.filter(analisis=a2025_ti, activo=False).count(), 1)

        activos_planes = list(a2025_ti.planes.filter(activo=True).order_by('tipo'))
        self.assertEqual(len(activos_planes), 2)  # 1 PTR + 1 PAO
        svc.guardar_planes(a2025_ti, [
            {
                'id': p.id,
                'tipo_cruce': 'DO' if p.tipo == 'PTR' else 'FO',
                'estrategia': 'Estrategia prueba',
                'recursos': ['HUMANOS'],
                'responsables': 'Jefe TI',
                'acciones': [{
                    'descripcion': 'Acción única',
                    'frecuencia': 'Mensual',
                    'avance': 40 if p.tipo == 'PTR' else 80,
                }],
            }
            for p in activos_planes
        ], usuario=self.user_jefe_ti)

        resumen = svc.resumen_comparativo_anterior(a2026_ti)
        self.assertIsNotNone(resumen)
        self.assertEqual(resumen['anio'], 2025)
        self.assertEqual(resumen['factores_total'], 5)
        self.assertEqual(resumen['foda'], {'F': 2, 'D': 1, 'O': 1, 'A': 0})
        self.assertEqual(resumen['riesgos_total'], 1)
        self.assertEqual(resumen['riesgos_criticos'], 1)
        self.assertEqual(resumen['ptr_total'], 1)
        self.assertEqual(resumen['pao_total'], 1)
        self.assertEqual(resumen['planes_total'], 2)
        self.assertEqual(resumen['avance_global'], 60)

    def test_workspace_renderiza_dashboard_y_comparativo_con_aislamiento(self):
        # Dato previo en otro departamento no debe aparecer en TI 2026
        self._poblar_analisis_ejemplo(self.depto_th, anio=2025, usuario=self.user_jefe_th)
        a2026_ti = self._poblar_analisis_ejemplo(self.depto_ti, anio=2026, usuario=self.user_jefe_ti)

        self.client.force_login(self.user_jefe_ti)
        url_ws = reverse('documentos:contexto_workspace', args=[a2026_ti.uuid])
        resp_sin_prev = self.client.get(url_ws)
        self.assertEqual(resp_sin_prev.status_code, 200)
        self.assertContains(resp_sin_prev, 'id="ctx-dashboard"')
        self.assertContains(resp_sin_prev, 'id="ctx-prev-summary-data"')
        self.assertIsNone(self._extraer_json_script(resp_sin_prev, 'ctx-prev-summary-data'))

        # Creamos año anterior 2025 en TI con 1 riesgo crítico y PTR al 50%
        a2025_ti, _ = svc.obtener_o_crear_analisis(self.depto_ti, 2025, usuario=self.user_jefe_ti)
        svc.guardar_factores(a2025_ti, [
            {'herramienta': 'porter', 'dimension': 'nuevos_competidores', 'clasificacion': 'D', 'descripcion': 'Brecha'},
        ], usuario=self.user_jefe_ti)
        r25 = a2025_ti.riesgos.get(activo=True)
        svc.guardar_riesgos(a2025_ti, [{
            'id': r25.id, 'tipo_riesgo': 'PROCESOS',
            'probabilidad': 4, 'impacto': 4,
            'opcion_tratamiento': 'MODIFICAR LA PROBABILIDAD',
            'accion_abordar': 'Mitigar brecha',
        }], usuario=self.user_jefe_ti)
        p25 = a2025_ti.planes.get(activo=True)
        svc.guardar_planes(a2025_ti, [{
            'id': p25.id, 'tipo_cruce': 'DO',
            'estrategia': 'Plan', 'recursos': ['HUMANOS'], 'responsables': 'Jefe TI',
            'acciones': [{'descripcion': 'Tarea 1', 'frecuencia': 'Mensual', 'avance': 50}],
        }], usuario=self.user_jefe_ti)

        resp_con_prev = self.client.get(url_ws)
        self.assertEqual(resp_con_prev.status_code, 200)
        prev_json = self._extraer_json_script(resp_con_prev, 'ctx-prev-summary-data')
        self.assertIsInstance(prev_json, dict)
        self.assertEqual(prev_json['anio'], 2025)
        self.assertEqual(prev_json['riesgos_criticos'], 1)
        self.assertEqual(prev_json['avance_global'], 50)

        # Otro departamento sigue bloqueado
        self.client.force_login(self.user_jefe_th)
        self.assertRedirects(
            self.client.get(url_ws),
            reverse('documentos:contexto_lista'),
            fetch_redirect_response=False,
        )


class SeguimientoGerenciaGeneralTest(BaseContextoTest):
    def test_jefe_gg_ve_y_edita_contextos_departamentales_borrador_y_revision(self):
        a_ti = self._poblar_analisis_ejemplo(self.depto_ti, anio=2026)

        self.client.force_login(self.user_jefe_gg)
        r_lista = self.client.get(reverse('documentos:contexto_lista') + '?anio=2026')
        self.assertEqual(r_lista.status_code, 200)
        self.assertContains(r_lista, 'Departamentos / Empresas activas')
        self.assertContains(r_lista, 'TI-FOR-022')
        self.assertContains(r_lista, self.depto_th.nombre)
        self.assertContains(r_lista, self.depto_gg.nombre)

        # GG tiene acceso global de edición departamental y ve el consolidado privado
        self.assertContains(r_lista, f'<option value="{self.depto_gg.id}">')
        self.assertContains(r_lista, f'<option value="{self.depto_ti.id}">')
        self.assertContains(r_lista, 'Contexto Consolidado de Gerencia General')

        r_ws = self.client.get(reverse('documentos:contexto_workspace', args=[a_ti.uuid]))
        self.assertEqual(r_ws.status_code, 200)
        self.assertTrue(r_ws.context['puede_editar'])
        self.assertContains(r_ws, 'id="btn-guardar-activo"')
        self.assertContains(r_ws, 'Enviar a Revisión')

        # GG puede editar factores de TI con trazabilidad
        factores_ti = svc.serializar_analisis(a_ti)['factores']
        factores_ti.append({
            'herramienta': 'pestel',
            'dimension': 'legal',
            'clasificacion': 'A',
            'descripcion': 'Ajuste observado por Gerencia General',
        })
        r_fac = self.client.post(
            reverse('documentos:api_contexto_guardar_factores', args=[a_ti.uuid]),
            data=json.dumps({'factores': factores_ti}),
            content_type='application/json',
        )
        self.assertEqual(r_fac.status_code, 200)
        self.assertTrue(r_fac.json()['ok'])

        # GG puede iniciar TH desde 2025 anterior y enviar TI a revisión, mas NO aprobar
        self._poblar_analisis_ejemplo(self.depto_th, anio=2025, usuario=self.user_jefe_th)
        self.client.post(reverse('documentos:contexto_iniciar'), {
            'departamento_id': self.depto_th.id,
            'anio': 2026,
            'copiar_anterior': '1',
        })
        self.assertTrue(
            AnalisisContextoAnual.objects.filter(
                departamento=self.depto_th, anio=2026, ambito='departamental',
            ).exists(),
        )

        self.client.post(
            reverse('documentos:contexto_cambiar_estado', args=[a_ti.uuid]),
            {'accion': 'enviar'},
        )
        a_ti.refresh_from_db()
        self.assertEqual(a_ti.estado, 'en_revision')

        # En revisión GG aún puede editar, pero no aprobar/devolver
        r_rev = self.client.get(reverse('documentos:contexto_workspace', args=[a_ti.uuid]))
        self.assertTrue(r_rev.context['puede_editar'])

        self.client.post(
            reverse('documentos:contexto_cambiar_estado', args=[a_ti.uuid]),
            {'accion': 'aprobar'},
        )
        a_ti.refresh_from_db()
        self.assertEqual(a_ti.estado, 'en_revision')

        with patch('documentos.services.contexto_export.xlsx_bytes_a_pdf') as mock_pdf:
            r_xlsx = self.client.get(
                reverse('documentos:contexto_descargar', args=[a_ti.uuid, 'xlsx']),
            )
            self.assertEqual(r_xlsx.status_code, 200)
            mock_pdf.assert_not_called()

        # Una vez aprobado por Admin, tampoco GG puede editar
        self.client.force_login(self.user_admin)
        self.client.post(
            reverse('documentos:contexto_cambiar_estado', args=[a_ti.uuid]),
            {'accion': 'aprobar'},
        )
        a_ti.refresh_from_db()
        self.assertEqual(a_ti.estado, 'aprobado')

        self.client.force_login(self.user_jefe_gg)
        r_bloq = self.client.post(
            reverse('documentos:api_contexto_guardar_factores', args=[a_ti.uuid]),
            data=json.dumps({'factores': []}),
            content_type='application/json',
        )
        self.assertEqual(r_bloq.status_code, 403)

    def test_jefe_gg_si_puede_iniciar_editar_y_enviar_propio_depto_gg(self):
        self.client.force_login(self.user_jefe_gg)
        self.client.post(reverse('documentos:contexto_iniciar'), {
            'departamento_id': self.depto_gg.id,
            'anio': 2026,
        })
        a_gg = AnalisisContextoAnual.objects.get(departamento=self.depto_gg, anio=2026)

        r_ws = self.client.get(reverse('documentos:contexto_workspace', args=[a_gg.uuid]))
        self.assertEqual(r_ws.status_code, 200)
        self.assertTrue(r_ws.context['puede_editar'])
        self.assertContains(r_ws, 'id="btn-guardar-activo"')
        self.assertContains(r_ws, 'Enviar a Revisión')

        r_fac = self.client.post(
            reverse('documentos:api_contexto_guardar_factores', args=[a_gg.uuid]),
            data=json.dumps({'factores': [{
                'herramienta': 'porter',
                'dimension': 'nuevos_competidores',
                'clasificacion': 'F',
                'descripcion': 'Gobernanza consolidada en GG',
            }]}),
            content_type='application/json',
        )
        self.assertEqual(r_fac.status_code, 200)
        self.assertTrue(r_fac.json()['ok'])

        self.client.post(
            reverse('documentos:contexto_cambiar_estado', args=[a_gg.uuid]),
            {'accion': 'enviar'},
        )
        a_gg.refresh_from_db()
        self.assertEqual(a_gg.estado, 'en_revision')

    def test_delegado_de_gg_no_hereda_visibilidad_global(self):
        a_ti = self._poblar_analisis_ejemplo(self.depto_ti, anio=2026)
        a_gg = self._poblar_analisis_ejemplo(self.depto_gg, anio=2026, usuario=self.user_jefe_gg)

        hoy = date.today()
        DelegacionJefatura.objects.create(
            departamento=self.depto_gg,
            jefe=self.user_jefe_gg,
            delegado=self.user_coordinador,
            fecha_inicio=hoy - timedelta(days=1),
            fecha_fin=hoy + timedelta(days=5),
            motivo='Vacaciones GG',
            activa=True,
        )

        self.client.force_login(self.user_coordinador)
        r_lista = self.client.get(reverse('documentos:contexto_lista') + '?anio=2026')
        self.assertEqual(r_lista.status_code, 200)
        self.assertContains(r_lista, 'GG-FOR-022')
        self.assertNotContains(r_lista, 'TI-FOR-022')
        self.assertNotContains(r_lista, 'Departamentos / Empresas activas')

        r_ws_gg = self.client.get(reverse('documentos:contexto_workspace', args=[a_gg.uuid]))
        self.assertEqual(r_ws_gg.status_code, 200)
        self.assertTrue(r_ws_gg.context['puede_editar'])

        self.assertRedirects(
            self.client.get(reverse('documentos:contexto_workspace', args=[a_ti.uuid])),
            reverse('documentos:contexto_lista'),
            fetch_redirect_response=False,
        )
        self.assertEqual(
            self.client.get(reverse('documentos:contexto_descargar', args=[a_ti.uuid, 'xlsx'])).status_code,
            404,
        )


@override_settings(MEDIA_ROOT=TEST_MEDIA)
class AccesosNominalesContextoTest(BaseContextoTest):
    """Pruebas de concesiones nominales (ver/editar, global/por depto) en Contexto Anual."""

    def test_solo_admin_gestiona_accesos_y_ve_boton_y_auditoria(self):
        # Trabajador/coordinador bloqueados sin acceso
        for usr in (self.user_trabajador, self.user_coordinador):
            self.client.force_login(usr)
            r_get = self.client.get(reverse('documentos:contexto_accesos'))
            self.assertEqual(r_get.status_code, 302)
            r_post = self.client.post(reverse('documentos:contexto_accesos'), {
                'usuario_id': self.user_trabajador.id,
                'nivel': 'ver',
                'departamento_id': '',
            })
            self.assertEqual(r_post.status_code, 302)
            self.assertEqual(AccesoApartado.objects.count(), 0)

        # Jefes (TI y GG) tampoco ven el botón ni acceden a contexto_accesos
        for usr in (self.user_jefe_ti, self.user_jefe_gg):
            self.client.force_login(usr)
            r_lista = self.client.get(reverse('documentos:contexto_lista'))
            self.assertEqual(r_lista.status_code, 200)
            self.assertNotContains(r_lista, reverse('documentos:contexto_accesos'))
            self.assertRedirects(
                self.client.get(reverse('documentos:contexto_accesos')),
                reverse('documentos:contexto_lista'),
                fetch_redirect_response=False,
            )

        # Admin sí ve botón, otorga, actualiza nivel y revoca con auditoría ISO
        self.client.force_login(self.user_admin)
        r_adm_lista = self.client.get(reverse('documentos:contexto_lista'))
        self.assertContains(r_adm_lista, reverse('documentos:contexto_accesos'))

        r_adm_get = self.client.get(reverse('documentos:contexto_accesos'))
        self.assertEqual(r_adm_get.status_code, 200)

        # Rechaza asignar a un administrador
        self.client.post(reverse('documentos:contexto_accesos'), {
            'usuario_id': self.user_admin.id,
            'nivel': 'ver',
            'departamento_id': '',
        })
        self.assertEqual(AccesoApartado.objects.count(), 0)

        # Otorga (ver, Todos) a user_trabajador
        with patch('documentos.views_contexto.registrar_log_iso') as mock_audit:
            r_grant = self.client.post(reverse('documentos:contexto_accesos'), {
                'usuario_id': self.user_trabajador.id,
                'nivel': 'ver',
                'departamento_id': '',
            })
        self.assertRedirects(r_grant, reverse('documentos:contexto_accesos'))
        mock_audit.assert_called_once()
        self.assertEqual(mock_audit.call_args.kwargs['accion_tipo'], 'contexto_acceso_otorgado')

        acc = AccesoApartado.objects.get(
            apartado=AccesoApartado.APARTADO_CONTEXTO_ANUAL,
            usuario=self.user_trabajador,
            departamento__isnull=True,
        )
        self.assertTrue(acc.activo)
        self.assertEqual(acc.nivel, 'ver')

        # Actualizar mismo usuario+alcance reutiliza fila (sin duplicar)
        with patch('documentos.views_contexto.registrar_log_iso'):
            self.client.post(reverse('documentos:contexto_accesos'), {
                'usuario_id': self.user_trabajador.id,
                'nivel': 'editar',
                'departamento_id': '',
            })
        self.assertEqual(AccesoApartado.objects.count(), 1)
        acc.refresh_from_db()
        self.assertEqual(acc.nivel, 'editar')

        # Revocar conserva la traza en BD con activo=False y audita
        with patch('documentos.views_contexto.registrar_log_iso') as mock_rev:
            r_rev = self.client.post(
                reverse('documentos:contexto_acceso_revocar', args=[acc.id]),
            )
        self.assertRedirects(r_rev, reverse('documentos:contexto_accesos'))
        mock_rev.assert_called_once()
        self.assertEqual(mock_rev.call_args.kwargs['accion_tipo'], 'contexto_acceso_revocado')
        acc.refresh_from_db()
        self.assertFalse(acc.activo)

    def test_usuario_nominal_ver_global_y_acotado_por_departamento(self):
        a_ti = self._poblar_analisis_ejemplo(self.depto_ti, anio=2026)
        a_th = self._poblar_analisis_ejemplo(self.depto_th, anio=2026, usuario=self.user_jefe_th)

        # 1. Trabajador con (ver, Todos) ve sidebar, KPIs, todos los deptos y descarga XLSX sin poder editar
        self.client.force_login(self.user_admin)
        with patch('documentos.views_contexto.registrar_log_iso'):
            self.client.post(reverse('documentos:contexto_accesos'), {
                'usuario_id': self.user_trabajador.id,
                'nivel': 'ver',
                'departamento_id': '',
            })
        acc_global = AccesoApartado.objects.get(usuario=self.user_trabajador, departamento__isnull=True)

        self.client.force_login(self.user_trabajador)
        r_home = self.client.get(reverse('documentos:mis_documentos'))
        self.assertContains(r_home, reverse('documentos:contexto_lista'))

        r_lista = self.client.get(reverse('documentos:contexto_lista') + '?anio=2026')
        self.assertEqual(r_lista.status_code, 200)
        self.assertTrue(r_lista.context['ve_todos_deptos'])
        self.assertEqual(r_lista.context['departamentos'], [])
        self.assertContains(r_lista, 'TI-FOR-022')
        self.assertContains(r_lista, 'TH-FOR-022')

        r_ws_ti = self.client.get(reverse('documentos:contexto_workspace', args=[a_ti.uuid]))
        self.assertEqual(r_ws_ti.status_code, 200)
        self.assertFalse(r_ws_ti.context['puede_editar'])
        self.assertNotContains(r_ws_ti, 'id="btn-guardar-activo"')

        r_xlsx = self.client.get(reverse('documentos:contexto_descargar', args=[a_ti.uuid, 'xlsx']))
        self.assertEqual(r_xlsx.status_code, 200)
        b''.join(r_xlsx.streaming_content)
        r_xlsx.close()

        # Bloqueado de iniciar, guardar API o enviar/aprobar
        self.client.post(reverse('documentos:contexto_iniciar'), {
            'departamento_id': self.depto_gg.id,
            'anio': 2026,
        })
        self.assertFalse(AnalisisContextoAnual.objects.filter(departamento=self.depto_gg, anio=2026).exists())

        r_api = self.client.post(
            reverse('documentos:api_contexto_guardar_factores', args=[a_ti.uuid]),
            data=json.dumps({'factores': []}),
            content_type='application/json',
        )
        self.assertEqual(r_api.status_code, 403)

        for accion in ('enviar', 'aprobar'):
            self.client.post(
                reverse('documentos:contexto_cambiar_estado', args=[a_ti.uuid]),
                {'accion': accion},
            )
            a_ti.refresh_from_db()
            self.assertEqual(a_ti.estado, 'borrador')

        # 2. Revocar global y conceder (ver, solo TI) -> ve TI, no ve TH
        self.client.force_login(self.user_admin)
        with patch('documentos.views_contexto.registrar_log_iso'):
            self.client.post(reverse('documentos:contexto_acceso_revocar', args=[acc_global.id]))
            self.client.post(reverse('documentos:contexto_accesos'), {
                'usuario_id': self.user_trabajador.id,
                'nivel': 'ver',
                'departamento_id': str(self.depto_ti.id),
            })

        self.client.force_login(self.user_trabajador)
        r_lista_ti = self.client.get(reverse('documentos:contexto_lista') + '?anio=2026')
        self.assertEqual(r_lista_ti.status_code, 200)
        self.assertFalse(r_lista_ti.context['ve_todos_deptos'])
        self.assertContains(r_lista_ti, 'TI-FOR-022')
        self.assertNotContains(r_lista_ti, 'TH-FOR-022')

        self.assertEqual(
            self.client.get(reverse('documentos:contexto_workspace', args=[a_ti.uuid])).status_code,
            200,
        )
        self.assertRedirects(
            self.client.get(reverse('documentos:contexto_workspace', args=[a_th.uuid])),
            reverse('documentos:contexto_lista'),
            fetch_redirect_response=False,
        )

        self.assertEqual(
            self.client.post(
                reverse('documentos:api_contexto_guardar_factores', args=[a_ti.uuid]),
                data=json.dumps({'factores': []}),
                content_type='application/json',
            ).status_code,
            403,
        )

    def test_usuario_nominal_editar_por_depto_y_global_respeta_aprobacion_admin(self):
        # 1. Coordinador con (editar, TI) inicia y edita TI, pero no ve TH ni puede aprobar
        self.client.force_login(self.user_admin)
        with patch('documentos.views_contexto.registrar_log_iso'):
            self.client.post(reverse('documentos:contexto_accesos'), {
                'usuario_id': self.user_coordinador.id,
                'nivel': 'editar',
                'departamento_id': str(self.depto_ti.id),
            })

        self.client.force_login(self.user_coordinador)
        self.client.post(reverse('documentos:contexto_iniciar'), {
            'departamento_id': self.depto_ti.id,
            'anio': 2026,
        })
        a_ti = AnalisisContextoAnual.objects.get(departamento=self.depto_ti, anio=2026)

        r_fac = self.client.post(
            reverse('documentos:api_contexto_guardar_factores', args=[a_ti.uuid]),
            data=json.dumps({'factores': [{
                'herramienta': 'porter',
                'dimension': 'nuevos_competidores',
                'clasificacion': 'F',
                'descripcion': 'Factor editado por delegado nominal',
            }]}),
            content_type='application/json',
        )
        self.assertEqual(r_fac.status_code, 200)

        # Enviar a revisión permitido; aprobar bloqueado; ya en revisión no puede editar
        self.client.post(
            reverse('documentos:contexto_cambiar_estado', args=[a_ti.uuid]),
            {'accion': 'enviar'},
        )
        a_ti.refresh_from_db()
        self.assertEqual(a_ti.estado, 'en_revision')

        self.client.post(
            reverse('documentos:contexto_cambiar_estado', args=[a_ti.uuid]),
            {'accion': 'aprobar'},
        )
        a_ti.refresh_from_db()
        self.assertEqual(a_ti.estado, 'en_revision')

        self.assertEqual(
            self.client.post(
                reverse('documentos:api_contexto_guardar_factores', args=[a_ti.uuid]),
                data=json.dumps({'factores': []}),
                content_type='application/json',
            ).status_code,
            403,
        )

        # TH sigue bloqueado
        self.client.post(reverse('documentos:contexto_iniciar'), {
            'departamento_id': self.depto_th.id,
            'anio': 2026,
        })
        self.assertFalse(AnalisisContextoAnual.objects.filter(departamento=self.depto_th, anio=2026).exists())

        # 2. Concesión (editar, Todos) habilita iniciar/editar/enviar en TH, sigue sin aprobar
        self.client.force_login(self.user_admin)
        with patch('documentos.views_contexto.registrar_log_iso'):
            self.client.post(reverse('documentos:contexto_accesos'), {
                'usuario_id': self.user_coordinador.id,
                'nivel': 'editar',
                'departamento_id': '',
            })

        self.client.force_login(self.user_coordinador)
        self.client.post(reverse('documentos:contexto_iniciar'), {
            'departamento_id': self.depto_th.id,
            'anio': 2026,
        })
        a_th = AnalisisContextoAnual.objects.get(departamento=self.depto_th, anio=2026)

        r_fac_th = self.client.post(
            reverse('documentos:api_contexto_guardar_factores', args=[a_th.uuid]),
            data=json.dumps({'factores': [{
                'herramienta': 'porter',
                'dimension': 'nuevos_competidores',
                'clasificacion': 'O',
                'descripcion': 'Factor TH editado con permiso global',
            }]}),
            content_type='application/json',
        )
        self.assertEqual(r_fac_th.status_code, 200)
        self.client.post(
            reverse('documentos:contexto_cambiar_estado', args=[a_th.uuid]),
            {'accion': 'enviar'},
        )
        a_th.refresh_from_db()
        self.assertEqual(a_th.estado, 'en_revision')

        # Admin aprueba y coordinador ya no edita
        self.client.force_login(self.user_admin)
        self.client.post(
            reverse('documentos:contexto_cambiar_estado', args=[a_th.uuid]),
            {'accion': 'aprobar'},
        )
        a_th.refresh_from_db()
        self.assertEqual(a_th.estado, 'aprobado')

        self.client.force_login(self.user_coordinador)
        r_ws_ap = self.client.get(reverse('documentos:contexto_workspace', args=[a_th.uuid]))
        self.assertFalse(r_ws_ap.context['puede_editar'])

    def test_regla_aditiva_jefe_ti_con_ver_global_y_revocacion_inmediata(self):
        a_ti = self._poblar_analisis_ejemplo(self.depto_ti, anio=2026)
        a_th = self._poblar_analisis_ejemplo(self.depto_th, anio=2026, usuario=self.user_jefe_th)

        # Jefe TI con permiso adicional (ver, Todos) ve todo pero solo edita TI
        self.client.force_login(self.user_admin)
        with patch('documentos.views_contexto.registrar_log_iso'):
            self.client.post(reverse('documentos:contexto_accesos'), {
                'usuario_id': self.user_jefe_ti.id,
                'nivel': 'ver',
                'departamento_id': '',
            })
        acc = AccesoApartado.objects.get(usuario=self.user_jefe_ti, departamento__isnull=True)

        self.client.force_login(self.user_jefe_ti)
        r_lista = self.client.get(reverse('documentos:contexto_lista') + '?anio=2026')
        self.assertTrue(r_lista.context['ve_todos_deptos'])
        self.assertContains(r_lista, 'TI-FOR-022')
        self.assertContains(r_lista, 'TH-FOR-022')

        r_ws_ti = self.client.get(reverse('documentos:contexto_workspace', args=[a_ti.uuid]))
        self.assertTrue(r_ws_ti.context['puede_editar'])

        r_ws_th = self.client.get(reverse('documentos:contexto_workspace', args=[a_th.uuid]))
        self.assertEqual(r_ws_th.status_code, 200)
        self.assertFalse(r_ws_th.context['puede_editar'])

        self.assertEqual(
            self.client.post(
                reverse('documentos:api_contexto_guardar_factores', args=[a_th.uuid]),
                data=json.dumps({'factores': []}),
                content_type='application/json',
            ).status_code,
            403,
        )

        # Revocar deja a Jefe TI nuevamente aislado solo a su propio departamento TI
        self.client.force_login(self.user_admin)
        with patch('documentos.views_contexto.registrar_log_iso'):
            self.client.post(reverse('documentos:contexto_acceso_revocar', args=[acc.id]))

        self.client.force_login(self.user_jefe_ti)
        r_lista_post = self.client.get(reverse('documentos:contexto_lista') + '?anio=2026')
        self.assertFalse(r_lista_post.context['ve_todos_deptos'])
        self.assertNotContains(r_lista_post, 'TH-FOR-022')
        self.assertRedirects(
            self.client.get(reverse('documentos:contexto_workspace', args=[a_th.uuid])),
            reverse('documentos:contexto_lista'),
            fetch_redirect_response=False,
        )


@override_settings(MEDIA_ROOT=TEST_MEDIA)
class AuditoriaInternaYConsolidadoGerenciaTest(BaseContextoTest):
    """Pruebas Lote 2: Auditoría Interna (solo lectura), Consolidado GG y trazabilidad."""

    def setUp(self):
        super().setUp()
        from django.contrib.auth.models import User
        from autenticacion.models import PerfilUsuario

        self.depto_ai, _ = Departamento.objects.get_or_create(
            codigo='AI', defaults={'nombre': 'Auditoría Interna', 'activo': True},
        )
        self.user_ai = User.objects.create_user(
            username='auditoria_interna', password='pw',
            first_name='Carla', last_name='Auditora',
        )
        PerfilUsuario.objects.update_or_create(
            usuario=self.user_ai,
            defaults={'rol': 'coordinador', 'departamento': self.depto_ai},
        )

    def test_auditoria_interna_ve_todo_y_consolidado_gg_solo_lectura(self):
        a_ti = self._poblar_analisis_ejemplo(self.depto_ti, anio=2026)
        cons, _ = svc.obtener_o_crear_consolidado_gg(2026, usuario=self.user_jefe_gg)

        self.client.force_login(self.user_ai)
        r_lista = self.client.get(reverse('documentos:contexto_lista') + '?anio=2026')
        self.assertEqual(r_lista.status_code, 200)
        self.assertTrue(r_lista.context['ve_todos_deptos'])
        self.assertTrue(r_lista.context['es_ai'])
        self.assertTrue(r_lista.context['puede_ver_consolidado'])
        self.assertFalse(r_lista.context['puede_editar_consolidado'])
        self.assertContains(r_lista, 'TI-FOR-022')
        self.assertContains(r_lista, 'Ver Consolidado GG')
        self.assertNotContains(r_lista, 'Iniciar Consolidado GG')

        for analisis in (a_ti, cons):
            r_ws = self.client.get(reverse('documentos:contexto_workspace', args=[analisis.uuid]))
            self.assertEqual(r_ws.status_code, 200)
            self.assertFalse(r_ws.context['puede_editar'])
            self.assertNotContains(r_ws, 'id="btn-guardar-activo"')

            for api_name in (
                'documentos:api_contexto_guardar_factores',
                'documentos:api_contexto_guardar_riesgos',
                'documentos:api_contexto_guardar_planes',
                'documentos:api_contexto_guardar_meta',
            ):
                self.assertEqual(
                    self.client.post(
                        reverse(api_name, args=[analisis.uuid]),
                        data=json.dumps({}),
                        content_type='application/json',
                    ).status_code,
                    403,
                )

        self.assertEqual(
            self.client.post(
                reverse('documentos:api_contexto_decidir_aporte', args=[cons.uuid]),
                data=json.dumps({'factor_id': 1, 'decision': 'aceptado'}),
                content_type='application/json',
            ).status_code,
            403,
        )
        self.client.post(reverse('documentos:contexto_iniciar'), {
            'departamento_id': self.depto_th.id, 'anio': 2026,
        })
        self.assertFalse(
            AnalisisContextoAnual.objects.filter(departamento=self.depto_th, anio=2026).exists(),
        )

    def test_sgc_observa_todo_y_consolidado_solo_lectura_mientras_jefe_edita_solo_sgc(self):
        from django.contrib.auth.models import User
        from autenticacion.models import PerfilUsuario

        depto_sgc, _ = Departamento.objects.get_or_create(
            codigo='SGC', defaults={'nombre': 'Sistema de Gestión de la Calidad', 'activo': True},
        )
        user_sgc = User.objects.create_user(
            username='analista_sgc', password='pw',
            first_name='Sofía', last_name='Calidad',
        )
        PerfilUsuario.objects.update_or_create(
            usuario=user_sgc,
            defaults={'rol': 'coordinador', 'departamento': depto_sgc},
        )
        user_jefe_sgc = User.objects.create_user(
            username='jefe_sgc', password='pw',
            first_name='Marco', last_name='Jefe SGC',
        )
        PerfilUsuario.objects.update_or_create(
            usuario=user_jefe_sgc,
            defaults={'rol': 'jefe_departamento', 'departamento': depto_sgc},
        )
        depto_sgc.jefe = user_jefe_sgc
        depto_sgc.save(update_fields=['jefe'])

        a_ti = self._poblar_analisis_ejemplo(self.depto_ti, anio=2026)
        cons, _ = svc.obtener_o_crear_consolidado_gg(2026, usuario=self.user_jefe_gg)

        # 1. Integrante SGC: observador global en solo lectura
        self.client.force_login(user_sgc)
        r_lista = self.client.get(reverse('documentos:contexto_lista') + '?anio=2026')
        self.assertEqual(r_lista.status_code, 200)
        self.assertTrue(r_lista.context['ve_todos_deptos'])
        self.assertTrue(r_lista.context['es_sgc'])
        self.assertTrue(r_lista.context['es_observador_global'])
        self.assertTrue(r_lista.context['puede_ver_consolidado'])
        self.assertFalse(r_lista.context['puede_editar_consolidado'])
        self.assertContains(r_lista, 'Solo lectura (Sistema de Gestión de la Calidad)')
        self.assertContains(r_lista, 'TI-FOR-022')
        self.assertContains(r_lista, 'Ver Consolidado GG')

        for analisis in (a_ti, cons):
            r_ws = self.client.get(reverse('documentos:contexto_workspace', args=[analisis.uuid]))
            self.assertEqual(r_ws.status_code, 200)
            self.assertFalse(r_ws.context['puede_editar'])
            self.assertContains(r_ws, 'Solo lectura (SGC)')
            self.assertContains(r_ws, 'Vista de Sistema de Gestión de la Calidad (solo lectura)')
            self.assertEqual(
                self.client.post(
                    reverse('documentos:api_contexto_guardar_factores', args=[analisis.uuid]),
                    data=json.dumps({}),
                    content_type='application/json',
                ).status_code,
                403,
            )

        self.assertEqual(
            self.client.post(
                reverse('documentos:api_contexto_decidir_aporte', args=[cons.uuid]),
                data=json.dumps({'factor_id': 1, 'decision': 'aceptado'}),
                content_type='application/json',
            ).status_code,
            403,
        )

        # 2. Jefe de SGC: edita su propio departamento SGC, ve el resto y Consolidado GG solo lectura
        self.client.force_login(user_jefe_sgc)
        self.client.post(reverse('documentos:contexto_iniciar'), {
            'departamento_id': depto_sgc.id, 'anio': 2026,
        })
        a_sgc = AnalisisContextoAnual.objects.get(
            departamento=depto_sgc, anio=2026, ambito='departamental',
        )
        r_ws_sgc = self.client.get(reverse('documentos:contexto_workspace', args=[a_sgc.uuid]))
        self.assertEqual(r_ws_sgc.status_code, 200)
        self.assertTrue(r_ws_sgc.context['puede_editar'])

        for analisis_ajeno in (a_ti, cons):
            r_ws_aj = self.client.get(reverse('documentos:contexto_workspace', args=[analisis_ajeno.uuid]))
            self.assertEqual(r_ws_aj.status_code, 200)
            self.assertFalse(r_ws_aj.context['puede_editar'])
            self.assertEqual(
                self.client.post(
                    reverse('documentos:api_contexto_guardar_factores', args=[analisis_ajeno.uuid]),
                    data=json.dumps({}),
                    content_type='application/json',
                ).status_code,
                403,
            )

    def test_consolidado_gg_privado_curacion_y_export_trazabilidad(self):
        from django.core.management import call_command
        from documentos.models import Documento
        from documentos.services.dpr import sincronizar_riesgos_oportunidades_dpr

        call_command('poblar_tipos_documento', stdout=io.StringIO())
        a_ti = self._poblar_analisis_ejemplo(self.depto_ti, anio=2026)

        doc_dpr = Documento.objects.create(
            tipo_id='descripcion_procesos',
            nombre='Infraestructura TI',
            codigo='TI-DPR-010',
            empresa='PTCA',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            datos_dpr={
                'riesgos': [{'id': 'r1', 'clasificacion': 'D', 'descripcion': 'Enlace redundante manual'}],
                'oportunidades': [{'id': 'o1', 'clasificacion': 'O', 'descripcion': 'Automatización monitoreo'}],
            },
        )
        sincronizar_riesgos_oportunidades_dpr(doc_dpr, doc_dpr.datos_dpr, usuario=self.user_jefe_ti, anio=2026)

        self.client.force_login(self.user_jefe_gg)
        r_init = self.client.post(
            reverse('documentos:contexto_iniciar_consolidado'), {'anio': 2026},
        )
        cons = AnalisisContextoAnual.objects.get(anio=2026, ambito='gerencia_consolidado')
        self.assertRedirects(
            r_init,
            reverse('documentos:contexto_workspace', args=[cons.uuid]),
        )

        from documentos.services import acceso_apartado as svc_acc

        svc_acc.otorgar(
            self.user_coordinador,
            svc_acc.APARTADO_CONTEXTO_ANUAL,
            nivel=svc_acc.NIVEL_EDITAR,
            departamento=None,
            otorgado_por=self.user_admin,
        )
        for usr in (self.user_jefe_ti, self.user_coordinador):
            self.client.force_login(usr)
            r_lista = self.client.get(reverse('documentos:contexto_lista') + '?anio=2026')
            self.assertNotContains(r_lista, 'Contexto Consolidado de Gerencia General')
            self.assertRedirects(
                self.client.get(reverse('documentos:contexto_workspace', args=[cons.uuid])),
                reverse('documentos:contexto_lista'),
                fetch_redirect_response=False,
            )
            self.assertEqual(
                self.client.post(
                    reverse('documentos:api_contexto_decidir_aporte', args=[cons.uuid]),
                    data=json.dumps({'factor_id': 1, 'decision': 'aceptado'}),
                    content_type='application/json',
                ).status_code,
                403,
            )

        factor_dpr_r = FactorContexto.objects.get(analisis=a_ti, herramienta='dpr', clasificacion='D')
        factor_descarte = FactorContexto.objects.filter(analisis=a_ti, herramienta='porter').first()

        self.client.force_login(self.user_jefe_gg)
        r_acc = self.client.post(
            reverse('documentos:api_contexto_decidir_aporte', args=[cons.uuid]),
            data=json.dumps({
                'factor_id': factor_dpr_r.id,
                'decision': 'aceptado',
                'nota': 'Prioridad corporativa 2026',
            }),
            content_type='application/json',
        )
        self.assertEqual(r_acc.status_code, 200)
        factor_dpr_r.refresh_from_db()
        self.assertEqual(factor_dpr_r.decision_gerencia, 'aceptado')
        self.assertEqual(factor_dpr_r.decidido_por_id, self.user_jefe_gg.id)
        self.assertEqual(factor_dpr_r.nota_decision, 'Prioridad corporativa 2026')

        espejo = FactorContexto.objects.get(analisis=cons, origen_factor=factor_dpr_r)
        self.assertEqual(espejo.origen_dpr_id, doc_dpr.id)
        self.assertEqual(espejo.origen_departamento_id, self.depto_ti.id)
        self.assertEqual(espejo.creado_por_id, self.user_jefe_ti.id)
        self.assertTrue(EvaluacionRiesgo.objects.filter(analisis=cons, factor=espejo, activo=True).exists())

        r_desc = self.client.post(
            reverse('documentos:api_contexto_decidir_aporte', args=[cons.uuid]),
            data=json.dumps({
                'factor_id': factor_descarte.id,
                'decision': 'descartado',
                'nota': 'No aplica a nivel consolidado',
            }),
            content_type='application/json',
        )
        self.assertEqual(r_desc.status_code, 200)
        self.assertFalse(FactorContexto.objects.filter(analisis=cons, origen_factor=factor_descarte).exists())

        xlsx_bytes = export_svc.generar_xlsx(cons)
        wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
        hoja_foda = wb['FODA']
        cabecera = str(hoja_foda['A3'].value or '')
        self.assertIn('Consolidado Gerencia General', cabecera)
        celdas_foda = ' '.join(
            str(cel.value or '')
            for row in hoja_foda.iter_rows(min_row=5)
            for cel in row
        )
        self.assertIn('TI-DPR-010', celdas_foda)
        self.assertEqual(
            export_svc.nombre_archivo(cons, 'xlsx'),
            'GG_Consolidado_Contexto_FODA_Riesgos_2026.xlsx',
        )


@override_settings(MEDIA_ROOT=TEST_MEDIA)
class EstilosWorkspaceContextoTest(BaseContextoTest):
    """Pruebas Lote 3: estilos Interactivo vs Clásico/Ejecutivo y API rápida."""

    def test_cambiar_y_renderizar_estilos_interactivo_y_ejecutivo(self):
        analisis = self._poblar_analisis_ejemplo(self.depto_ti, anio=2026)
        self.client.force_login(self.user_jefe_ti)

        # Por defecto: interactivo
        ws_int = self.client.get(reverse('documentos:contexto_workspace', args=[analisis.uuid]))
        self.assertEqual(ws_int.status_code, 200)
        self.assertEqual(ws_int.context['contexto_estilo'], 'interactivo')
        self.assertContains(ws_int, 'window.CTX_ESTILO_INICIAL = "interactivo"')
        self.assertContains(ws_int, 'id="ctx-view-ejecutivo" hidden')

        # Cambiar vía API rápida a ejecutivo
        r_bad = self.client.post(
            reverse('documentos:api_contexto_estilo'),
            data=json.dumps({'estilo': 'invalido'}),
            content_type='application/json',
        )
        self.assertEqual(r_bad.status_code, 400)

        r_ok = self.client.post(
            reverse('documentos:api_contexto_estilo'),
            data=json.dumps({'estilo': 'ejecutivo'}),
            content_type='application/json',
        )
        self.assertEqual(r_ok.status_code, 200)
        self.assertEqual(r_ok.json()['estilo'], 'ejecutivo')
        self.user_jefe_ti.perfil.refresh_from_db()
        self.assertEqual(self.user_jefe_ti.perfil.contexto_estilo, 'ejecutivo')

        ws_exec = self.client.get(reverse('documentos:contexto_workspace', args=[analisis.uuid]))
        self.assertEqual(ws_exec.status_code, 200)
        self.assertEqual(ws_exec.context['contexto_estilo'], 'ejecutivo')
        self.assertContains(ws_exec, 'window.CTX_ESTILO_INICIAL = "ejecutivo"')
        self.assertContains(ws_exec, 'id="ctx-view-interactivo" hidden')
        self.assertContains(ws_exec, 'id="exec-foda-host"')


@override_settings(MEDIA_ROOT=TEST_MEDIA)
class SincronizacionYPreeliminaresDprContextoTest(BaseContextoTest):
    """Pruebas de auto-importación/sincronización de DPRs activos y avisos de DPRs no aprobados."""

    def test_iniciar_contexto_importa_dprs_activos_e_ignora_borrador_en_foda(self):
        from django.core.management import call_command
        from documentos.models import Documento

        call_command('poblar_tipos_documento', stdout=io.StringIO())
        doc_activo = Documento.objects.create(
            tipo_id='descripcion_procesos',
            nombre='Operación Activa',
            codigo='TI-DPR-050',
            empresa='PTCA',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            datos_dpr={
                'riesgos': [{'id': 'ra1', 'clasificacion': 'A', 'descripcion': 'Falla eléctrica externa'}],
                'oportunidades': [{'id': 'oa1', 'clasificacion': 'O', 'descripcion': 'Respaldo solar en sede'}],
            },
        )
        doc_borrador = Documento.objects.create(
            tipo_id='descripcion_procesos',
            nombre='Proceso en Borrador',
            codigo='TI-DPR-051',
            empresa='PTCA',
            estado='borrador',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            datos_dpr={
                'riesgos': [{'id': 'rb1', 'clasificacion': 'D', 'descripcion': 'Falta manual operativo borrador'}],
                'oportunidades': [{'id': 'ob1', 'clasificacion': 'O', 'descripcion': 'Capacitación pendiente borrador'}],
            },
        )
        doc_rev = Documento.objects.create(
            tipo_id='descripcion_procesos',
            nombre='Proceso en Revisión TH',
            codigo='TH-DPR-052',
            empresa='PTCA',
            estado='en_revision',
            propietario=self.user_jefe_th,
            departamento=self.depto_th,
            datos_dpr={
                'riesgos': [{'id': 'rr1', 'clasificacion': 'A', 'descripcion': 'Riesgo preliminar en revisión'}],
                'oportunidades': [],
            },
        )

        # Al iniciar contexto TI 2026 solo se importan factores del DPR activo
        self.client.force_login(self.user_jefe_ti)
        resp_init = self.client.post(reverse('documentos:contexto_iniciar'), {
            'departamento_id': self.depto_ti.id,
            'anio': 2026,
        })
        analisis_ti = AnalisisContextoAnual.objects.get(
            departamento=self.depto_ti, anio=2026, ambito='departamental',
        )
        self.assertRedirects(
            resp_init,
            reverse('documentos:contexto_workspace', args=[analisis_ti.uuid]),
        )
        factores = list(FactorContexto.objects.filter(analisis=analisis_ti, herramienta='dpr'))
        self.assertEqual(len(factores), 2)
        self.assertTrue(all(f.origen_dpr_id == doc_activo.id for f in factores))
        self.assertFalse(FactorContexto.objects.filter(analisis=analisis_ti, origen_dpr=doc_borrador).exists())

        # Workspace muestra botón sincronizar DPRs y serializa solo preliminares de TI (no de TH)
        ws_ti = self.client.get(reverse('documentos:contexto_workspace', args=[analisis_ti.uuid]))
        self.assertEqual(ws_ti.status_code, 200)
        self.assertContains(ws_ti, 'id="btn-sincronizar-dprs"')
        datos_ti = svc.serializar_analisis(analisis_ti)
        prelim_ti = datos_ti['dpr_preliminares']
        self.assertEqual(len(prelim_ti), 2)
        self.assertEqual({p['documento_codigo'] for p in prelim_ti}, {'TI-DPR-051'})
        riesgo_prelim = next(p for p in prelim_ti if p['tipo'] == 'riesgo')
        self.assertEqual(riesgo_prelim['nivel'], 'MEDIANO')
        self.assertEqual(riesgo_prelim['nivel_display'], 'Mediano')

        # Nuevo DPR activo posterior se sincroniza con el botón / API
        doc_nuevo = Documento.objects.create(
            tipo_id='descripcion_procesos',
            nombre='Soporte Activo Nuevo',
            codigo='TI-DPR-053',
            empresa='PTCA',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            datos_dpr={
                'riesgos': [{'id': 'rn1', 'clasificacion': 'D', 'descripcion': 'Saturación mesa de ayuda'}],
                'oportunidades': [{'id': 'on1', 'clasificacion': 'O', 'descripcion': 'Mesa automatizada'}],
            },
        )
        with patch('documentos.views_contexto.registrar_log_iso'):
            r_sync = self.client.post(
                reverse('documentos:api_contexto_sincronizar_dprs', args=[analisis_ti.uuid]),
                data=json.dumps({}),
                content_type='application/json',
            )
        self.assertEqual(r_sync.status_code, 200)
        payload = r_sync.json()
        self.assertEqual(payload['resumen']['dprs_procesados'], 2)
        self.assertEqual(payload['resumen']['factores_sincronizados'], 4)
        self.assertTrue(FactorContexto.objects.filter(analisis=analisis_ti, origen_dpr=doc_nuevo).exists())

        # Usuario TH sin permiso de edición en TI no puede sincronizar TI
        self.client.force_login(self.user_jefe_th)
        self.assertEqual(
            self.client.post(
                reverse('documentos:api_contexto_sincronizar_dprs', args=[analisis_ti.uuid]),
                data=json.dumps({}),
                content_type='application/json',
            ).status_code,
            403,
        )

        # En Consolidado GG se muestran los preliminares de TODOS los deptos (TI borrador + TH en revisión)
        cons, _ = svc.obtener_o_crear_consolidado_gg(2026, usuario=self.user_jefe_gg)
        datos_cons = svc.serializar_analisis(cons)
        codigos_prelim_cons = {p['documento_codigo'] for p in datos_cons['dpr_preliminares']}
        self.assertEqual(codigos_prelim_cons, {doc_borrador.codigo, doc_rev.codigo})

        # Resguardo: aunque existiera un factor vinculado a un DPR pasado a borrador, GG no puede aceptarlo
        factor_activo = FactorContexto.objects.filter(analisis=analisis_ti, origen_dpr=doc_activo).first()
        Documento.objects.filter(pk=doc_activo.pk).update(estado='borrador')
        with self.assertRaises(ValueError):
            svc.decidir_aporte_gerencia(
                cons, factor_activo.id, 'aceptado', nota='Intento', usuario=self.user_jefe_gg,
            )




