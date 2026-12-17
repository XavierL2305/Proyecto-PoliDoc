"""Tests de la Fase 0: Panel de Administración IA, modelos, cuotas y privacidad."""
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.test import Client, override_settings

from tests_base import BaseDocumentosTest
from documentos import ai
from documentos.models import ConfiguracionIA, Departamento, ResumenIAUso, UsoIA
from documentos.services.configuracion_ia import (
    clasificacion_permitida_ia,
    es_modelo_texto_compatible,
    guardar_configuracion_ia,
    invalidar_cache_configuracion_ia,
    limite_diario_para_usuario,
    obtener_configuracion_ia,
    tope_global_alcanzado,
    validar_modelo_id,
)


class ConfiguracionIAPanelTest(BaseDocumentosTest):
    """Pruebas del panel /documentos/configuracion/ia/ y sus servicios."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        ConfiguracionIA.objects.all().delete()
        UsoIA.objects.all().delete()
        ResumenIAUso.objects.all().delete()
        invalidar_cache_configuracion_ia()

    def tearDown(self):
        invalidar_cache_configuracion_ia()
        super().tearDown()

    def _payload_valido(self, **overrides):
        data = {
            'ia_habilitada': 'on',
            'resumen_habilitado': 'on',
            'asesor_dpr_habilitado': 'on',
            'modelo_principal': 'gemini-4-hydrogen',
            'modelo_principal_custom': '',
            'modelo_fallback': 'gemini-3.5-flash-lite',
            'modelo_fallback_custom': '',
            'modelo_avanzado': 'gemini-4-neon',
            'modelo_avanzado_custom': '',
            'temperatura': '0.25',
            'max_tokens': '4096',
            'reintentos': '3',
            'max_mb_archivo': '20',
            'cuota_trabajador': '5',
            'cuota_coordinador': '10',
            'cuota_jefe': '25',
            'cuota_estrategico': '60',
            'cuota_administrador': '0',
            'tope_global_diario': '200',
            'roles_chat_permitidos': ['administrador', 'jefe_departamento'],
            'contexto_institucional': 'Grupo Policlínica Táchira ISO 9001:2015',
        }
        data.update(overrides)
        return data

    def test_acceso_denegado_trabajador_y_jefe(self):
        for username in ('trab01', 'jefe_ti'):
            self.client.login(username=username, password='testpass123')
            resp = self.client.get('/documentos/configuracion/ia/')
            self.assertEqual(resp.status_code, 302)
            resp_post = self.client.post('/documentos/configuracion/ia/', self._payload_valido())
            self.assertEqual(resp_post.status_code, 302)
            resp_api = self.client.post('/documentos/configuracion/ia/api/probar-conexion/')
            self.assertEqual(resp_api.status_code, 403)
            resp_cat = self.client.post('/documentos/configuracion/ia/api/actualizar-modelos/')
            self.assertEqual(resp_cat.status_code, 403)

    @override_settings(GEMINI_API_KEY='AQ.test-token-env')
    def test_admin_abre_y_guarda_configuracion_con_auditoria(self):
        self.client.login(username='admin01', password='testpass123')
        resp_get = self.client.get('/documentos/configuracion/ia/')
        self.assertEqual(resp_get.status_code, 200)
        self.assertContains(resp_get, 'Configuración de Inteligencia Artificial')
        self.assertContains(resp_get, 'AQ. (Auth key')

        with patch('auditoria.services.registrar_log_iso') as mock_audit:
            resp_post = self.client.post(
                '/documentos/configuracion/ia/',
                self._payload_valido(),
            )

        self.assertEqual(resp_post.status_code, 302)
        obj = ConfiguracionIA.objects.get(pk=1)
        self.assertTrue(obj.ia_habilitada)
        self.assertTrue(obj.asesor_dpr_habilitado)
        self.assertEqual(obj.modelo_principal, 'gemini-4-hydrogen')
        self.assertEqual(obj.modelo_fallback, 'gemini-3.5-flash-lite')
        self.assertEqual(obj.modelo_avanzado, 'gemini-4-neon')
        self.assertEqual(obj.cuota_trabajador, 5)
        self.assertTrue(ai.esta_habilitado())
        estado = ai.estado_configuracion()
        self.assertEqual(estado['origen'], 'bd')
        self.assertEqual(estado['modelo'], 'gemini-4-hydrogen')
        self.assertTrue(mock_audit.called)
        self.assertEqual(mock_audit.call_args.kwargs['accion_tipo'], 'configurar_ia')

    def test_validacion_modelos_compatibles_y_custom(self):
        self.assertTrue(es_modelo_texto_compatible('gemini-4-hydrogen'))
        self.assertTrue(es_modelo_texto_compatible('gemini-3.8-flash'))
        self.assertFalse(es_modelo_texto_compatible('gemini-embedding-2'))
        self.assertFalse(es_modelo_texto_compatible('gemini-2.0-flash'))
        self.assertFalse(es_modelo_texto_compatible('gemini-nano-banana-3'))
        self.assertFalse(es_modelo_texto_compatible('lyria-3.5'))
        self.assertFalse(es_modelo_texto_compatible('gpt-4o'))

        ok, _ = validar_modelo_id('gemini-4-carbon')
        self.assertTrue(ok)
        ok_bad, _ = validar_modelo_id('gemini-2.5-pro')
        self.assertFalse(ok_bad)

        self.client.login(username='admin01', password='testpass123')
        resp_bad = self.client.post(
            '/documentos/configuracion/ia/',
            self._payload_valido(
                modelo_principal='__custom__',
                modelo_principal_custom='gemini-embedding-2',
            ),
        )
        self.assertEqual(resp_bad.status_code, 200)
        self.assertFalse(ConfiguracionIA.objects.filter(pk=1).exists())

        resp_good = self.client.post(
            '/documentos/configuracion/ia/',
            self._payload_valido(
                modelo_principal='__custom__',
                modelo_principal_custom='gemini-4-carbon',
                modelo_fallback='',
            ),
        )
        self.assertEqual(resp_good.status_code, 302)
        self.assertEqual(ConfiguracionIA.objects.get(pk=1).modelo_principal, 'gemini-4-carbon')

    def test_validacion_temperatura_y_max_tokens(self):
        self.client.login(username='admin01', password='testpass123')
        resp = self.client.post(
            '/documentos/configuracion/ia/',
            self._payload_valido(temperatura='0.95', max_tokens='100'),
        )
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(ConfiguracionIA.objects.filter(pk=1).exists())

    @override_settings(GEMINI_API_KEY='AQ.test-key')
    def test_privacidad_restringido_y_confidencial(self):
        guardar_configuracion_ia({'ia_habilitada': True, 'permitir_confidencial': False}, self.user_admin)
        self.assertFalse(clasificacion_permitida_ia('restringido'))
        self.assertFalse(clasificacion_permitida_ia('confidencial'))
        self.assertTrue(clasificacion_permitida_ia('interno'))
        self.assertTrue(clasificacion_permitida_ia('publico'))

        self.doc_activo.clasificacion = 'restringido'
        self.doc_activo.save(update_fields=['clasificacion'])
        res_rest = ai.generar_resumen(self.doc_activo)
        self.assertFalse(res_rest['ok'])
        self.assertIn('clasificación de seguridad', res_rest['error'])

        # Incluso si habilitaran confidencial, restringido sigue bloqueado siempre.
        guardar_configuracion_ia({'ia_habilitada': True, 'permitir_confidencial': True}, self.user_admin)
        self.assertTrue(clasificacion_permitida_ia('confidencial'))
        self.assertFalse(clasificacion_permitida_ia('restringido'))

    def test_cuotas_por_rol_y_tope_global(self):
        depto_sgc = Departamento.objects.create(
            nombre='Sistema de Gestión de la Calidad', codigo='SGC', activo=True,
        )
        from django.contrib.auth.models import User
        from autenticacion.models import PerfilUsuario

        user_sgc = User.objects.create(username='sgc01', first_name='SGC', last_name='User')
        PerfilUsuario.objects.create(usuario=user_sgc, rol='trabajador', departamento=depto_sgc)

        guardar_configuracion_ia({
            'ia_habilitada': True,
            'cuota_trabajador': 3,
            'cuota_coordinador': 7,
            'cuota_jefe': 20,
            'cuota_estrategico': 55,
            'cuota_administrador': 0,
            'tope_global_diario': 2,
        }, self.user_admin)

        self.assertEqual(limite_diario_para_usuario(self.user_trabajador), 3)
        self.assertEqual(limite_diario_para_usuario(self.user_coordinador), 7)
        self.assertEqual(limite_diario_para_usuario(self.user_jefe_ti), 20)
        self.assertEqual(limite_diario_para_usuario(self.user_jefe_gg), 55)
        self.assertEqual(limite_diario_para_usuario(user_sgc), 55)
        self.assertEqual(limite_diario_para_usuario(self.user_admin), 0)

        self.assertFalse(tope_global_alcanzado())
        ai.registrar_uso(self.user_trabajador)
        self.assertFalse(tope_global_alcanzado())
        ai.registrar_uso(self.user_coordinador)
        self.assertTrue(tope_global_alcanzado())
        self.assertTrue(ai.limite_alcanzado(self.user_jefe_ti))

    @override_settings(GEMINI_API_KEY='AQ.test-key')
    def test_api_probar_conexion_y_actualizar_modelos(self):
        self.client.login(username='admin01', password='testpass123')

        with patch('documentos.ai._crear_cliente') as mock_crear, \
                patch('auditoria.services.registrar_log_iso'):
            mock_client = mock_crear.return_value
            mock_client.models.generate_content.return_value = SimpleNamespace(text='OK')
            resp_test = self.client.post(
                '/documentos/configuracion/ia/api/probar-conexion/',
                {'modelo': 'gemini-4-neon'},
            )
            self.assertEqual(resp_test.status_code, 200)
            payload_test = resp_test.json()
            self.assertTrue(payload_test['ok'])
            self.assertEqual(payload_test['modelo'], 'gemini-4-neon')

            mock_client.models.list.return_value = [
                SimpleNamespace(name='models/gemini-4-hydrogen'),
                SimpleNamespace(name='models/gemini-4-neon'),
                SimpleNamespace(name='models/gemini-embedding-2'),
                SimpleNamespace(name='models/gemini-2.0-flash'),
                SimpleNamespace(name='models/gemini-3.8-flash-tts'),
            ]
            resp_cat = self.client.post('/documentos/configuracion/ia/api/actualizar-modelos/')
            self.assertEqual(resp_cat.status_code, 200)
            payload_cat = resp_cat.json()
            self.assertTrue(payload_cat['ok'])
            self.assertEqual(payload_cat['modelos'], ['gemini-4-hydrogen', 'gemini-4-neon'])
            self.assertEqual(payload_cat['total_descartados'], 3)

        cfg = obtener_configuracion_ia()
        self.assertEqual(cfg.modelos_cacheados, ('gemini-4-hydrogen', 'gemini-4-neon'))
