"""Tests de Fase 1: Motor del Asesor IA ISO 9001, permisos, privacidad e Interactions API."""
from datetime import date, timedelta
from decimal import Decimal
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import User
from django.test import Client, override_settings

from autenticacion.models import PerfilUsuario
from tests_base import BaseDocumentosTest
from documentos.models import (
    AnalisisContextoAnual,
    ConfiguracionIA,
    ConversacionAsesorIA,
    Departamento,
    Documento,
    EvaluacionRiesgo,
    FactorContexto,
    Indicador,
    MedicionIndicador,
    MensajeAsesorIA,
    PlanTratamientoContexto,
    TipoDocumento,
    UsoIA,
)
from documentos.services.asesor_iso import (
    CuotaAsesorISOError,
    ModuloIADeshabilitadoError,
    PermisoAsesorISOError,
    _parsear_json_respuesta,
    analizar_contexto_anual_iso,
    analizar_dpr_iso,
    consultar_asesor_iso,
    generar_briefing_direccion_iso,
)
from documentos.services.asesor_iso_contexto import (
    recolectar_briefing_direccion,
    recolectar_contexto_anual,
    recolectar_documentos_autorizados,
    resolver_alcance_usuario,
)
from documentos.services.configuracion_ia import (
    guardar_configuracion_ia,
    invalidar_cache_configuracion_ia,
    obtener_configuracion_ia,
)


class _FakeTransientError(Exception):
    def __init__(self, msg='503 UNAVAILABLE', code=503):
        super().__init__(msg)
        self.code = code


class AsesorISOMotorTest(BaseDocumentosTest):
    """Pruebas del motor Asesor ISO 9001 (Gemini mockeado)."""

    def setUp(self):
        super().setUp()
        ConfiguracionIA.objects.all().delete()
        UsoIA.objects.all().delete()
        invalidar_cache_configuracion_ia()

        self.tipo_dpr, _ = TipoDocumento.objects.get_or_create(
            key='descripcion_procesos',
            defaults={'nombre': 'Descripción de Procesos', 'codigo': 'DPR', 'activo': True},
        )
        self.dpr_ti = Documento.objects.create(
            tipo=self.tipo_dpr,
            nombre='Gestión de Tecnología',
            codigo='TI-DPR-001',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            clasificacion='interno',
            version_actual='1',
            datos_dpr={
                'dueno_proceso': 'Jefe TI',
                'objetivo_general': 'Garantizar continuidad tecnológica clínica',
                'alcance': 'Toda la clínica',
                'entradas_sipoc': [{'fuente': 'Usuarios', 'entrada': 'Tickets'}],
                'salidas_proceso': 'Incidentes resueltos',
                'receptores_proceso': 'Servicios asistenciales',
                'cargos_afectados': ['Coordinador TI'],
                'riesgos': [{'descripcion': 'Falla de respaldo eléctrico', 'nivel': 'ALTO'}],
                'oportunidades': [{'descripcion': 'Automatizar monitoreo'}],
            },
        )
        self.doc_restringido_ti = Documento.objects.create(
            tipo=self.tipo_procedimiento,
            nombre='Claves Maestras Restringidas',
            codigo='TI-PRG-999',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            clasificacion='restringido',
            version_actual='1',
        )
        self.doc_confidencial_ti = Documento.objects.create(
            tipo=self.tipo_procedimiento,
            nombre='Auditoría Confidencial TI',
            codigo='TI-PRG-888',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            clasificacion='confidencial',
            version_actual='1',
        )
        self.depto_sgc = Departamento.objects.create(
            nombre='Sistema de Gestión de la Calidad', codigo='SGC', activo=True,
        )
        self.user_sgc = User.objects.create(username='sgc_iso', first_name='SGC', last_name='Lead')
        PerfilUsuario.objects.create(usuario=self.user_sgc, rol='trabajador', departamento=self.depto_sgc)

    def tearDown(self):
        invalidar_cache_configuracion_ia()
        super().tearDown()

    def _habilitar_todos_los_modulos(self, **extra):
        datos = {
            'ia_habilitada': True,
            'resumen_habilitado': True,
            'asesor_dpr_habilitado': True,
            'asesor_contexto_habilitado': True,
            'briefing_direccion_habilitado': True,
            'chat_asesor_habilitado': True,
            'modelo_principal': 'gemini-4-hydrogen',
            'modelo_fallback': 'gemini-3.5-flash-lite',
            'modelo_avanzado': 'gemini-4-neon',
            'roles_chat_permitidos': ['administrador', 'jefe_departamento', 'coordinador', 'trabajador'],
            'cuota_trabajador': 10,
            'cuota_jefe': 20,
            'cuota_estrategico': 50,
            'cuota_administrador': 0,
            'tope_global_diario': 200,
            'contexto_institucional': 'Policlínica Táchira ISO 9001:2015',
        }
        datos.update(extra)
        guardar_configuracion_ia(datos, self.user_admin)

    def _fake_interaction(self, payload: dict, *, in_tok=120, out_tok=85):
        return SimpleNamespace(
            output_text=json.dumps(payload, ensure_ascii=False),
            usage=SimpleNamespace(total_input_tokens=in_tok, total_output_tokens=out_tok),
        )

    def test_alcance_jerarquico_por_rol(self):
        self.assertEqual(resolver_alcance_usuario(self.user_trabajador).nivel, 'operativo')
        self.assertFalse(resolver_alcance_usuario(self.user_trabajador).puede_briefing_9_3)

        alcance_jefe = resolver_alcance_usuario(self.user_jefe_ti)
        self.assertEqual(alcance_jefe.nivel, 'departamental')
        self.assertIn(self.depto_ti.id, alcance_jefe.departamentos_ids)
        self.assertFalse(alcance_jefe.puede_briefing_9_3)

        for estrategico in (self.user_jefe_gg, self.user_sgc, self.user_admin):
            alc = resolver_alcance_usuario(estrategico)
            self.assertEqual(alc.nivel, 'transversal')
            self.assertIsNone(alc.departamentos_ids)
            self.assertTrue(alc.puede_briefing_9_3)

    @override_settings(GEMINI_API_KEY='AQ.test-key')
    def test_privacidad_restringido_y_confidencial_en_grounding_y_dpr(self):
        self._habilitar_todos_los_modulos(permitir_confidencial=False)
        cfg = obtener_configuracion_ia()

        docs = recolectar_documentos_autorizados(self.user_jefe_ti, cfg)
        codigos = {d['codigo'] for d in docs}
        self.assertIn('TI-DPR-001', codigos)
        self.assertNotIn('TI-PRG-999', codigos)
        self.assertNotIn('TI-PRG-888', codigos)

        # Trabajador no ve docs internos de otro departamento ni confidenciales/restringidos
        docs_trab = recolectar_documentos_autorizados(self.user_trabajador, cfg)
        codigos_trab = {d['codigo'] for d in docs_trab}
        self.assertIn('TI-FOR-003', codigos_trab)  # publico
        self.assertNotIn(self.doc_th.codigo, codigos_trab)
        self.assertNotIn('TI-PRG-999', codigos_trab)

        # Even with permitir_confidencial=True, restringido stays strictly blocked
        self._habilitar_todos_los_modulos(permitir_confidencial=True)
        cfg_conf = obtener_configuracion_ia()
        codigos_conf = {d['codigo'] for d in recolectar_documentos_autorizados(self.user_jefe_ti, cfg_conf)}
        self.assertIn('TI-PRG-888', codigos_conf)
        self.assertNotIn('TI-PRG-999', codigos_conf)

        with self.assertRaises(PermisoAsesorISOError):
            analizar_dpr_iso(self.user_jefe_ti, self.doc_restringido_ti)

    @override_settings(GEMINI_API_KEY='AQ.test-key')
    def test_permisos_cruzados_contexto_y_briefing(self):
        self._habilitar_todos_los_modulos()
        anio = date.today().year
        ctx_th = AnalisisContextoAnual.objects.create(
            departamento=self.depto_th, anio=anio, ambito='departamental',
        )
        ctx_consolidado = AnalisisContextoAnual.objects.create(
            departamento=self.depto_gg, anio=anio, ambito='gerencia_consolidado',
        )

        with self.assertRaises(PermisoAsesorISOError):
            analizar_contexto_anual_iso(self.user_jefe_ti, ctx_th)

        with self.assertRaises(PermisoAsesorISOError):
            analizar_contexto_anual_iso(self.user_jefe_ti, ctx_consolidado)

        with self.assertRaises(PermisoAsesorISOError):
            generar_briefing_direccion_iso(self.user_jefe_ti)

        with self.assertRaises(PermisoAsesorISOError):
            generar_briefing_direccion_iso(self.user_trabajador)

        with self.assertRaises(PermisoAsesorISOError):
            analizar_dpr_iso(self.user_trabajador_otro, self.dpr_ti)

    @override_settings(GEMINI_API_KEY='AQ.test-key')
    def test_switches_roles_chat_y_cuotas(self):
        self._habilitar_todos_los_modulos(asesor_dpr_habilitado=False)
        with self.assertRaises(ModuloIADeshabilitadoError):
            analizar_dpr_iso(self.user_jefe_ti, self.dpr_ti)

        self._habilitar_todos_los_modulos(roles_chat_permitidos=['administrador', 'jefe_departamento'])
        with self.assertRaises(PermisoAsesorISOError):
            consultar_asesor_iso(self.user_trabajador, '¿Cómo aplico el control de cambios?')
        with self.assertRaises(PermisoAsesorISOError):
            analizar_dpr_iso(self.user_trabajador, self.dpr_ti)

        # Desmarcar administrador también lo bloquea estrictamente
        self._habilitar_todos_los_modulos(roles_chat_permitidos=['jefe_departamento'])
        with self.assertRaises(PermisoAsesorISOError):
            generar_briefing_direccion_iso(self.user_admin)

        # Cuota individual alcanzada para trabajador
        self._habilitar_todos_los_modulos(cuota_trabajador=1)
        with patch('documentos.ai._crear_cliente') as mock_crear, \
                patch('auditoria.services.registrar_log_iso'):
            mock_crear.return_value.interactions.create.return_value = self._fake_interaction({
                'respuesta': 'Sigue el procedimiento TI-FOR-003.',
                'clausulas_iso': ['7.5'],
                'acciones_sugeridas': ['Revisar vigencia'],
                'codigos_citados': ['TI-FOR-003'],
                'brechas_evidencia': [],
                'aviso_validacion_humana': 'Orientación IA.',
            })
            res1 = consultar_asesor_iso(self.user_trabajador, '¿Qué formato público está vigente?')
            self.assertTrue(res1['ok'])

        with self.assertRaises(CuotaAsesorISOError):
            consultar_asesor_iso(self.user_trabajador, 'Segunda consulta el mismo día')

    @override_settings(GEMINI_API_KEY='AQ.test-key')
    def test_interactions_api_store_false_fallback_y_auditoria(self):
        self._habilitar_todos_los_modulos()
        llamadas = []

        def fake_create(**kwargs):
            llamadas.append(kwargs)
            if kwargs['model'] == 'gemini-4-hydrogen':
                raise _FakeTransientError()
            return self._fake_interaction({
                'resumen_ejecutivo': 'DPR coherente con brecha en indicador.',
                'nivel_madurez': 'medio',
                'hallazgos': [{
                    'titulo': 'Falta indicador vinculado',
                    'prioridad': 'alta',
                    'clausula_iso': '9.1',
                    'detalle': 'El DPR TI-DPR-001 no tiene indicadores registrados en IndicadorDPR.',
                    'accion_sugerida': 'Vincular al menos un indicador de eficacia.',
                    'codigos_citados': ['TI-DPR-001'],
                }],
                'brechas_evidencia': ['Sin mediciones recientes'],
                'aviso_validacion_humana': '',
            })

        with patch('documentos.ai._crear_cliente') as mock_crear, \
                patch('auditoria.services.registrar_log_iso') as mock_audit:
            mock_crear.return_value.interactions.create.side_effect = fake_create
            res = analizar_dpr_iso(self.user_jefe_ti, self.dpr_ti, ip_address='127.0.0.1')

        self.assertTrue(res['ok'])
        self.assertEqual(res['modelo'], 'gemini-3.5-flash-lite')
        self.assertEqual(len(llamadas), 2)
        self.assertFalse(llamadas[0]['store'])
        self.assertEqual(llamadas[0]['response_format']['mime_type'], 'application/json')
        self.assertEqual(llamadas[0]['generation_config']['temperature'], 0.2)
        self.assertIn('<contexto_institucional>', llamadas[0]['system_instruction'])
        self.assertTrue(res['datos']['aviso_validacion_humana'])
        self.assertEqual(res['tokens'], {'entrada': 120, 'salida': 85})

        uso = UsoIA.objects.get(usuario=self.user_jefe_ti, operacion='asesor_dpr')
        self.assertEqual(uso.modelo, 'gemini-3.5-flash-lite')
        self.assertEqual(uso.tokens_entrada, 120)
        self.assertEqual(uso.tokens_salida, 85)
        self.assertTrue(uso.exito)

        self.assertTrue(mock_audit.called)
        self.assertEqual(mock_audit.call_args.kwargs['accion_categoria'], 'inteligencia_artificial')
        self.assertEqual(mock_audit.call_args.kwargs['accion_tipo'], 'asesor_dpr')

    @override_settings(GEMINI_API_KEY='AQ.test-key')
    def test_grounding_detecta_brechas_contexto_y_briefing_usa_modelo_avanzado(self):
        self._habilitar_todos_los_modulos()
        anio = date.today().year
        ctx_ti = AnalisisContextoAnual.objects.create(
            departamento=self.depto_ti, anio=anio, ambito='departamental', estado='en_revision',
        )
        f_riesgo = FactorContexto.objects.create(
            analisis=ctx_ti, herramienta='porter', dimension='rivalidad_competidores',
            clasificacion='A', codigo_foda='A1', descripcion='Falla crítica de enlace principal',
        )
        f_oport = FactorContexto.objects.create(
            analisis=ctx_ti, herramienta='pestel', dimension='tecnologico',
            clasificacion='O', codigo_foda='O1', descripcion='Automatización de mesas de servicio',
        )
        FactorContexto.objects.create(
            analisis=ctx_ti, herramienta='pestel', dimension='legal',
            clasificacion='', codigo_foda='', descripcion='Factor aún sin clasificar',
        )
        EvaluacionRiesgo.objects.create(
            analisis=ctx_ti, factor=f_riesgo, origen='externo', severidad='EXTREMO', activo=True,
        )

        # Indicador en alerta
        ind = Indicador.objects.create(
            nombre='Disponibilidad PACS', objetivo='Mantener servicio', tipo_calculo='porcentaje',
            meta_operador='gte', meta_valor=Decimal('99.00'), departamento=self.depto_ti,
        )
        MedicionIndicador.objects.create(
            indicador=ind, periodo_inicio=date(anio, 1, 1), periodo_fin=date(anio, 1, 31),
            valor_numerador=Decimal('92'), valor_denominador=Decimal('100'),
        )
        # Documento activo vencido
        self.doc_activo.fecha_vencimiento = date.today() - timedelta(days=5)
        self.doc_activo.save(update_fields=['fecha_vencimiento'])

        cfg = obtener_configuracion_ia()
        datos_ctx = recolectar_contexto_anual(self.user_jefe_ti, ctx_ti, cfg)
        self.assertEqual(datos_ctx['brechas_detectadas']['riesgos_criticos_sin_ptr'], ['A1'])
        self.assertEqual(datos_ctx['brechas_detectadas']['oportunidades_sin_pao'], ['O1'])
        self.assertEqual(datos_ctx['brechas_detectadas']['factores_sin_clasificar'], 1)

        briefing_raw = recolectar_briefing_direccion(self.user_sgc, cfg, anio=anio)
        self.assertGreaterEqual(briefing_raw['portafolio_documental']['activos_vencidos'], 1)
        self.assertEqual(briefing_raw['contexto_anual']['riesgos_criticos_totales'], 1)
        self.assertEqual(len(briefing_raw['contexto_anual']['riesgos_criticos_sin_ptr']), 1)
        self.assertEqual(briefing_raw['indicadores_gestion']['en_alerta'], 1)

        # Cuando ya tiene PTR no aparece como brecha sin PTR
        PlanTratamientoContexto.objects.create(
            analisis=ctx_ti, tipo='PTR', numero=1, factor=f_riesgo,
            tipo_cruce='DA', estrategia='Enlace redundante', activo=True,
        )
        PlanTratamientoContexto.objects.create(
            analisis=ctx_ti, tipo='PAO', numero=1, factor=f_oport,
            tipo_cruce='FO', estrategia='Portal autoservicio', activo=True,
        )
        datos_ctx2 = recolectar_contexto_anual(self.user_jefe_ti, ctx_ti, cfg)
        self.assertEqual(datos_ctx2['brechas_detectadas']['riesgos_criticos_sin_ptr'], [])
        self.assertEqual(datos_ctx2['brechas_detectadas']['oportunidades_sin_pao'], [])

        with patch('documentos.ai._crear_cliente') as mock_crear, \
                patch('auditoria.services.registrar_log_iso'):
            mock_crear.return_value.interactions.create.return_value = self._fake_interaction({
                'estado_general': 'atencion',
                'resumen_ejecutivo': 'Existen alertas en indicadores TI y documentos vencidos.',
                'prioridades_direccion': ['Renovar TI-PRG-001', 'Revisar Disponibilidad PACS'],
                'hallazgos': [],
                'agenda_revision_9_3': ['Revisión de desempeño de procesos (9.3.2.c)'],
                'brechas_evidencia': [],
                'aviso_validacion_humana': 'Solo sugerencia para Dirección.',
            })
            res_93 = generar_briefing_direccion_iso(self.user_sgc, anio=anio)

        self.assertTrue(res_93['ok'])
        self.assertEqual(res_93['modelo'], 'gemini-4-neon')
        call_kwargs = mock_crear.return_value.interactions.create.call_args.kwargs
        self.assertEqual(call_kwargs['model'], 'gemini-4-neon')
        self.assertEqual(call_kwargs['generation_config']['thinking_level'], 'low')
        self.assertGreaterEqual(call_kwargs['generation_config']['max_output_tokens'], 8192)
        self.assertEqual(
            _parsear_json_respuesta('```json\n{"estado_general": "saludable"}\n```'),
            {'estado_general': 'saludable'},
        )


class AsesorISOFase2ViewsTest(BaseDocumentosTest):
    """Pruebas HTTP y visibilidad UI de los botones del Asesor IA (Fase 2)."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        ConfiguracionIA.objects.all().delete()
        UsoIA.objects.all().delete()
        invalidar_cache_configuracion_ia()

        self.tipo_dpr, _ = TipoDocumento.objects.get_or_create(
            key='descripcion_procesos',
            defaults={'nombre': 'Descripción de Procesos', 'codigo': 'DPR', 'activo': True},
        )
        self.dpr_ti = Documento.objects.create(
            tipo=self.tipo_dpr,
            nombre='Gestión TI DPR',
            codigo='TI-DPR-100',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            clasificacion='interno',
            version_actual='1',
            datos_dpr={'objetivo_general': 'Asegurar soporte técnico', 'alcance': 'Clínica'},
        )
        self.dpr_restringido = Documento.objects.create(
            tipo=self.tipo_dpr,
            nombre='DPR Restringido TI',
            codigo='TI-DPR-999',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            clasificacion='restringido',
            version_actual='1',
        )
        anio = date.today().year
        self.ctx_ti = AnalisisContextoAnual.objects.create(
            departamento=self.depto_ti, anio=anio, ambito='departamental', estado='borrador',
        )
        self.ctx_th = AnalisisContextoAnual.objects.create(
            departamento=self.depto_th, anio=anio, ambito='departamental', estado='borrador',
        )
        self.depto_sgc = Departamento.objects.create(
            nombre='Sistema de Gestión de la Calidad', codigo='SGC', activo=True,
        )
        self.user_sgc = User.objects.create(username='sgc_ui', first_name='SGC', last_name='UI')
        self.user_sgc.set_password('testpass123')
        self.user_sgc.save()
        PerfilUsuario.objects.create(usuario=self.user_sgc, rol='trabajador', departamento=self.depto_sgc)

    def tearDown(self):
        invalidar_cache_configuracion_ia()
        super().tearDown()

    def _habilitar(self, **extra):
        datos = {
            'ia_habilitada': True,
            'asesor_dpr_habilitado': True,
            'asesor_contexto_habilitado': True,
            'briefing_direccion_habilitado': True,
            'modelo_principal': 'gemini-4-hydrogen',
            'modelo_fallback': 'gemini-3.5-flash-lite',
            'modelo_avanzado': 'gemini-4-neon',
            'cuota_trabajador': 5,
            'cuota_jefe': 20,
            'cuota_estrategico': 50,
            'cuota_administrador': 0,
            'tope_global_diario': 200,
            'roles_chat_permitidos': ['administrador', 'jefe_departamento', 'trabajador'],
        }
        datos.update(extra)
        guardar_configuracion_ia(datos, self.user_admin)

    def _fake_resp(self, payload: dict):
        return SimpleNamespace(
            output_text=json.dumps(payload, ensure_ascii=False),
            usage=SimpleNamespace(total_input_tokens=80, total_output_tokens=60),
        )

    def test_metodos_y_autenticacion_endpoints_fase2(self):
        urls = [
            f'/documentos/asesor-iso/api/dpr/{self.dpr_ti.uuid}/',
            f'/documentos/asesor-iso/api/contexto/{self.ctx_ti.uuid}/',
            '/documentos/asesor-iso/api/briefing-9-3/',
        ]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 302)
            self.assertEqual(self.client.post(url).status_code, 302)

        self.client.login(username='jefe_ti', password='testpass123')
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 405)

    @override_settings(GEMINI_API_KEY='AQ.test-key')
    def test_modulo_deshabilitado_permisos_y_cuota_http_status(self):
        self._habilitar(
            asesor_dpr_habilitado=False,
            asesor_contexto_habilitado=False,
            briefing_direccion_habilitado=False,
        )
        self.client.login(username='jefe_ti', password='testpass123')
        self.assertEqual(
            self.client.post(f'/documentos/asesor-iso/api/dpr/{self.dpr_ti.uuid}/').status_code,
            400,
        )

        self._habilitar()
        # Jefe TI no puede consultar Contexto de TH ni Briefing 9.3
        self.assertEqual(
            self.client.post(f'/documentos/asesor-iso/api/contexto/{self.ctx_th.uuid}/').status_code,
            403,
        )
        self.assertEqual(
            self.client.post('/documentos/asesor-iso/api/briefing-9-3/').status_code,
            403,
        )
        # Jefe TI tampoco puede enviar DPR restringido a Gemini
        self.assertEqual(
            self.client.post(f'/documentos/asesor-iso/api/dpr/{self.dpr_restringido.uuid}/').status_code,
            403,
        )

        # Trabajador de otro departamento no puede ver DPR interno de TI
        self.client.login(username='trab02', password='testpass123')
        self.assertEqual(
            self.client.post(f'/documentos/asesor-iso/api/dpr/{self.dpr_ti.uuid}/').status_code,
            403,
        )

        # Cuota agotada devuelve 429
        self._habilitar(tope_global_diario=1, cuota_jefe=1)
        UsoIA.objects.create(
            usuario=self.user_jefe_ti, fecha=date.today(), operacion='asesor_dpr', exito=True,
        )
        self.client.login(username='jefe_ti', password='testpass123')
        self.assertEqual(
            self.client.post(f'/documentos/asesor-iso/api/dpr/{self.dpr_ti.uuid}/').status_code,
            429,
        )

    @override_settings(GEMINI_API_KEY='AQ.test-key')
    def test_endpoints_fase2_exitosos_json(self):
        self._habilitar()
        self.client.login(username='jefe_ti', password='testpass123')

        with patch('documentos.ai._crear_cliente') as mock_crear, \
                patch('auditoria.services.registrar_log_iso'):
            mock_crear.return_value.interactions.create.return_value = self._fake_resp({
                'resumen_ejecutivo': 'DPR revisado.',
                'nivel_madurez': 'alto',
                'hallazgos': [],
                'brechas_evidencia': [],
                'aviso_validacion_humana': 'Orientación IA.',
            })
            r_dpr = self.client.post(f'/documentos/asesor-iso/api/dpr/{self.dpr_ti.uuid}/')
            self.assertEqual(r_dpr.status_code, 200)
            self.assertTrue(r_dpr.json()['ok'])
            self.assertEqual(r_dpr.json()['datos']['nivel_madurez'], 'alto')

            mock_crear.return_value.interactions.create.return_value = self._fake_resp({
                'resumen_ejecutivo': 'Contexto analizado.',
                'hallazgos': [],
                'cruces_foda_sugeridos': [{'tipo_cruce': 'FO', 'factores': 'F1-O1', 'estrategia': 'Digitalizar'}],
                'borradores_ptr_pao': [],
                'brechas_evidencia': [],
                'aviso_validacion_humana': 'Orientación IA.',
            })
            r_ctx = self.client.post(f'/documentos/asesor-iso/api/contexto/{self.ctx_ti.uuid}/')
            self.assertEqual(r_ctx.status_code, 200)
            self.assertTrue(r_ctx.json()['ok'])

            self.client.login(username='sgc_ui', password='testpass123')
            mock_crear.return_value.interactions.create.return_value = self._fake_resp({
                'estado_general': 'saludable',
                'resumen_ejecutivo': 'Sistema estable.',
                'prioridades_direccion': ['Mantener metas'],
                'hallazgos': [],
                'agenda_revision_9_3': ['Cláusula 9.3'],
                'brechas_evidencia': [],
                'aviso_validacion_humana': 'Orientación IA.',
            })
            r_bad = self.client.post('/documentos/asesor-iso/api/briefing-9-3/', {'anio': 'abc'})
            self.assertEqual(r_bad.status_code, 400)

            r_93 = self.client.post(
                '/documentos/asesor-iso/api/briefing-9-3/', {'anio': str(date.today().year)},
            )
            self.assertEqual(r_93.status_code, 200)
            self.assertEqual(r_93.json()['datos']['estado_general'], 'saludable')

    @override_settings(GEMINI_API_KEY='AQ.test-key')
    def test_visibilidad_botones_en_templates(self):
        self._habilitar()
        self.client.login(username='jefe_ti', password='testpass123')

        r_det = self.client.get(f'/documentos/descripcion_procesos/{self.dpr_ti.uuid}/')
        self.assertEqual(r_det.status_code, 200)
        self.assertContains(r_det, 'id="asesor-iso-nav-btn"')
        self.assertContains(r_det, 'id="asesor-iso-drawer"')
        self.assertContains(r_det, 'id="asesor-page-context"')
        self.assertContains(r_det, '"tipo":"dpr"')
        self.assertNotContains(r_det, 'id="card-asesor-dpr-ia"')
        self.assertNotContains(r_det, 'data-asesor-trigger=')

        r_rest = self.client.get(f'/documentos/descripcion_procesos/{self.dpr_restringido.uuid}/')
        self.assertEqual(r_rest.status_code, 200)
        self.assertNotContains(r_rest, 'id="asesor-page-context"')

        r_ws = self.client.get(f'/documentos/contexto-anual/{self.ctx_ti.uuid}/')
        self.assertEqual(r_ws.status_code, 200)
        self.assertContains(r_ws, 'id="asesor-page-context"')
        self.assertContains(r_ws, '"tipo":"contexto"')

        r_lista_jefe = self.client.get('/documentos/contexto-anual/')
        self.assertEqual(r_lista_jefe.status_code, 200)
        self.assertNotContains(r_lista_jefe, '"tipo":"briefing_9_3"')

        for estrategico in ('jefe_gg', 'sgc_ui', 'admin01'):
            self.client.login(username=estrategico, password='testpass123')
            r_lista_dir = self.client.get('/documentos/contexto-anual/')
            self.assertEqual(r_lista_dir.status_code, 200)
            self.assertContains(r_lista_dir, 'id="asesor-page-context"')
            self.assertContains(r_lista_dir, '"tipo":"briefing_9_3"')

        # Con módulos apagados no se inyecta contexto ni botón del navbar
        self._habilitar(
            ia_habilitada=False,
            asesor_dpr_habilitado=False,
            asesor_contexto_habilitado=False,
            briefing_direccion_habilitado=False,
            chat_asesor_habilitado=False,
        )
        self.client.login(username='admin01', password='testpass123')
        r_off_dpr = self.client.get(f'/documentos/descripcion_procesos/{self.dpr_ti.uuid}/')
        self.assertNotContains(r_off_dpr, 'id="asesor-iso-nav-btn"')
        self.assertNotContains(r_off_dpr, 'id="asesor-page-context"')
        self.assertNotContains(
            self.client.get('/documentos/contexto-anual/'),
            'id="asesor-page-context"',
        )


class AsesorISOFase3ChatTest(BaseDocumentosTest):
    """Pruebas del chat lateral Asesor ISO, historial local e isolamento por usuario."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        ConfiguracionIA.objects.all().delete()
        ConversacionAsesorIA.objects.all().delete()
        UsoIA.objects.all().delete()
        invalidar_cache_configuracion_ia()

    def tearDown(self):
        invalidar_cache_configuracion_ia()
        super().tearDown()

    def _configurar(self, **extra):
        datos = {
            'ia_habilitada': True,
            'chat_asesor_habilitado': True,
            'asesor_dpr_habilitado': True,
            'modelo_principal': 'gemini-4-hydrogen',
            'modelo_fallback': 'gemini-3.5-flash-lite',
            'roles_chat_permitidos': ['administrador', 'jefe_departamento', 'coordinador'],
            'cuota_trabajador': 3,
            'cuota_jefe': 20,
            'tope_global_diario': 200,
        }
        datos.update(extra)
        guardar_configuracion_ia(datos, self.user_admin)

    def _fake_chat_resp(self, texto='Respuesta ISO', codigos=None):
        return SimpleNamespace(
            output_text=json.dumps({
                'respuesta': texto,
                'clausulas_iso': ['7.5'],
                'acciones_sugeridas': ['Revisar control documental'],
                'codigos_citados': codigos or [self.doc_activo.codigo],
                'brechas_evidencia': [],
                'aviso_validacion_humana': 'Orientación IA.',
            }, ensure_ascii=False),
            usage=SimpleNamespace(total_input_tokens=110, total_output_tokens=70),
        )

    @override_settings(GEMINI_API_KEY='AQ.test-key')
    def test_chat_crea_conversacion_historial_y_respeta_aislamiento(self):
        self._configurar()
        self.client.login(username='jefe_ti', password='testpass123')

        with patch('documentos.ai._crear_cliente') as mock_crear, \
                patch('auditoria.services.registrar_log_iso'):
            mock_crear.return_value.interactions.create.return_value = self._fake_chat_resp()
            r1 = self.client.post(
                '/documentos/asesor-iso/api/chat/',
                data=json.dumps({'mensaje': '¿Qué documentos tenemos en TI?'}),
                content_type='application/json',
            )
            self.assertEqual(r1.status_code, 200)
            p1 = r1.json()
            self.assertTrue(p1['ok'])
            conv_uuid = p1['conversacion_uuid']
            self.assertTrue(conv_uuid)
            self.assertEqual(p1['cuota']['usados_hoy'], 1)
            self.assertEqual(ConversacionAsesorIA.objects.filter(usuario=self.user_jefe_ti).count(), 1)
            self.assertEqual(MensajeAsesorIA.objects.filter(conversacion__uuid=conv_uuid).count(), 2)

            # Segundo turno reutiliza la conversación y envía historial
            r2 = self.client.post(
                '/documentos/asesor-iso/api/chat/',
                data=json.dumps({
                    'mensaje': '¿Y qué cláusula ISO aplica?',
                    'conversacion_uuid': conv_uuid,
                }),
                content_type='application/json',
            )
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(r2.json()['conversacion_uuid'], conv_uuid)
            self.assertEqual(MensajeAsesorIA.objects.filter(conversacion__uuid=conv_uuid).count(), 4)
            prompt_enviado = mock_crear.return_value.interactions.create.call_args.kwargs['input']
            self.assertIn('<historial>', prompt_enviado)

        # Historial GET devuelve la conversación y sus 4 mensajes
        r_hist = self.client.get(f'/documentos/asesor-iso/api/historial/?conversacion={conv_uuid}')
        self.assertEqual(r_hist.status_code, 200)
        self.assertEqual(len(r_hist.json()['conversacion_actual']['mensajes']), 4)

        # Aislamiento: otro usuario no puede leer ni escribir en esa conversación (404)
        self.client.login(username='jefe_th', password='testpass123')
        self.assertEqual(
            self.client.get(f'/documentos/asesor-iso/api/historial/?conversacion={conv_uuid}').status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                '/documentos/asesor-iso/api/chat/',
                data=json.dumps({'mensaje': 'Intento ajeno', 'conversacion_uuid': conv_uuid}),
                content_type='application/json',
            ).status_code,
            404,
        )

        # El dueño puede archivar la conversación con api/nueva/
        self.client.login(username='jefe_ti', password='testpass123')
        r_del = self.client.post(
            '/documentos/asesor-iso/api/nueva/',
            data=json.dumps({'eliminar_uuid': conv_uuid}),
            content_type='application/json',
        )
        self.assertEqual(r_del.status_code, 200)
        self.assertFalse(ConversacionAsesorIA.objects.get(uuid=conv_uuid).activa)

    @override_settings(GEMINI_API_KEY='AQ.test-key')
    def test_chat_control_roles_apagado_y_cuota(self):
        self._configurar(chat_asesor_habilitado=False)
        self.client.login(username='jefe_ti', password='testpass123')
        self.assertEqual(
            self.client.post('/documentos/asesor-iso/api/chat/', {'mensaje': 'Hola'}).status_code,
            400,
        )
        # Chat apagado pero asesor_dpr activo para rol autorizado -> drawer visible sin composer
        r_inicio_jefe = self.client.get('/inicio/')
        self.assertContains(r_inicio_jefe, 'id="asesor-iso-nav-btn"')
        self.assertNotContains(r_inicio_jefe, 'id="asesor-chat-form"')

        tipo_dpr, _ = TipoDocumento.objects.get_or_create(
            key='descripcion_procesos',
            defaults={'nombre': 'Descripción de Procesos', 'codigo': 'DPR', 'activo': True},
        )
        dpr_prueba = Documento.objects.create(
            tipo=tipo_dpr,
            nombre='DPR Prueba Roles',
            codigo='TI-DPR-777',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            clasificacion='interno',
            version_actual='1',
        )

        # Rol trabajador fuera de roles_chat_permitidos -> 403 en TODOS los endpoints y sin botón/contexto
        self._configurar(
            roles_chat_permitidos=['administrador', 'jefe_departamento'],
            briefing_direccion_habilitado=True,
        )
        self.client.login(username='trab01', password='testpass123')
        self.assertEqual(
            self.client.post('/documentos/asesor-iso/api/chat/', {'mensaje': 'Hola'}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(f'/documentos/asesor-iso/api/dpr/{dpr_prueba.uuid}/').status_code,
            403,
        )
        self.assertEqual(
            self.client.get('/documentos/asesor-iso/api/historial/').status_code,
            403,
        )
        self.assertEqual(
            self.client.post('/documentos/asesor-iso/api/nueva/', {}).status_code,
            403,
        )
        r_inicio_trab = self.client.get('/inicio/')
        self.assertNotContains(r_inicio_trab, 'id="asesor-iso-nav-btn"')
        self.assertNotContains(r_inicio_trab, 'id="asesor-chat-form"')
        self.assertNotContains(r_inicio_trab, 'id="asesor-page-context"')

        # Si administrador no está marcado en roles_chat_permitidos -> también bloqueado (403 y sin botón)
        self._configurar(
            roles_chat_permitidos=['jefe_departamento'],
            briefing_direccion_habilitado=True,
        )
        self.client.login(username='admin01', password='testpass123')
        self.assertEqual(
            self.client.post('/documentos/asesor-iso/api/briefing-9-3/', {}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post('/documentos/asesor-iso/api/chat/', {'mensaje': 'Hola'}).status_code,
            403,
        )
        self.assertEqual(
            self.client.get('/documentos/asesor-iso/api/historial/').status_code,
            403,
        )
        r_inicio_admin = self.client.get('/inicio/')
        self.assertNotContains(r_inicio_admin, 'id="asesor-iso-nav-btn"')

        # Cuota agotada -> 429
        self.client.login(username='trab01', password='testpass123')
        self._configurar(roles_chat_permitidos=['trabajador'], cuota_trabajador=1)
        UsoIA.objects.create(
            usuario=self.user_trabajador, fecha=date.today(), operacion='chat_iso', exito=True,
        )
        self.assertEqual(
            self.client.post('/documentos/asesor-iso/api/chat/', {'mensaje': 'Hola'}).status_code,
            429,
        )
