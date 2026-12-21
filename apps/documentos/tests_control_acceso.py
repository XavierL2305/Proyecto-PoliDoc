"""Tests del Control de Acceso, modo Piloto Jefaturas, /health/ y comando de preparación."""
import io
import os
import tempfile
from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser, User
from django.core.exceptions import SuspiciousFileOperation
from django.core.management import call_command
from django.http import Http404
from django.test import Client, RequestFactory, override_settings
from django.urls import reverse

from autenticacion.models import PerfilUsuario
from documentos.models import (
    ConfiguracionAcceso,
    ConfiguracionIA,
    DelegacionJefatura,
    Departamento,
    Documento,
    TipoDocumento,
)
from documentos.services.configuracion_acceso import (
    PRESET_PILOTO_JEFATURAS,
    PRESET_PRODUCCION_COMPLETA,
    guardar_configuracion_acceso,
    invalidar_cache_configuracion_acceso,
    obtener_configuracion_acceso,
    usuario_tiene_acceso_sistema,
)
from documentos.services.configuracion_ia import (
    guardar_configuracion_ia,
    invalidar_cache_configuracion_ia,
    obtener_configuracion_ia,
    rol_permitido_asesor_ia,
)
from tests_base import BaseDocumentosTest


class ControlAccesoPilotoTest(BaseDocumentosTest):
    """Pruebas integrales de acceso por rol, módulos activos, UI y despliegue."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        ConfiguracionAcceso.objects.all().delete()
        ConfiguracionIA.objects.all().delete()
        invalidar_cache_configuracion_acceso()
        invalidar_cache_configuracion_ia()

        self.tipo_dpr, _ = TipoDocumento.objects.get_or_create(
            key='descripcion_procesos',
            defaults={'nombre': 'Descripción de Procesos', 'codigo': 'DPR', 'activo': True},
        )
        self.depto_sgc = Departamento.objects.create(
            nombre='Sistema de Gestión de la Calidad', codigo='SGC', activo=True,
        )
        self.user_sgc = User.objects.create(username='sgc_piloto', first_name='SGC', last_name='Calidad')
        self.user_sgc.set_password('testpass123')
        self.user_sgc.save()
        PerfilUsuario.objects.create(
            usuario=self.user_sgc, rol='trabajador', grupo_ldap='doc_trabajador', departamento=self.depto_sgc,
        )

    def tearDown(self):
        invalidar_cache_configuracion_acceso()
        invalidar_cache_configuracion_ia()
        super().tearDown()

    def test_configuracion_acceso_singleton_y_cache(self):
        cfg_ini = obtener_configuracion_acceso()
        self.assertEqual(cfg_ini.origen, 'default')
        self.assertFalse(cfg_ini.es_piloto_restringido)

        with patch('auditoria.services.registrar_log_iso'):
            guardar_configuracion_acceso(PRESET_PILOTO_JEFATURAS, self.user_admin)

        cfg_piloto = obtener_configuracion_acceso()
        self.assertEqual(cfg_piloto.origen, 'bd')
        self.assertTrue(cfg_piloto.es_piloto_restringido)
        self.assertEqual(cfg_piloto.roles_acceso_permitidos, ('administrador', 'jefe_departamento'))
        self.assertTrue(cfg_piloto.modulo_dpr)
        self.assertTrue(cfg_piloto.modulo_indicadores)
        self.assertTrue(cfg_piloto.modulo_contexto)
        self.assertFalse(cfg_piloto.modulo_organigrama)
        self.assertFalse(cfg_piloto.modulo_minutas)
        self.assertFalse(cfg_piloto.modulo_lista_maestra)
        self.assertFalse(cfg_piloto.modulo_formatos)

    def test_login_bloqueado_para_roles_no_habilitados_y_permitido_para_jefes_estrategicos_y_delegados(self):
        guardar_configuracion_acceso(PRESET_PILOTO_JEFATURAS, self.user_admin)

        # Trabajador común y coordinador común no pueden entrar
        for username in ('trab01', 'coord01'):
            c = Client()
            r = c.post(reverse('autenticacion:login'), {
                'usuario': username,
                'password': 'testpass123',
                'terms': 'on',
            })
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, 'etapa de lanzamiento controlada')
            self.assertNotIn('_auth_user_id', c.session)

        # Jefe, Admin y usuario SGC (estratégico) sí pueden entrar
        for username in ('jefe_ti', 'admin01', 'sgc_piloto'):
            c = Client()
            r = c.post(reverse('autenticacion:login'), {
                'usuario': username,
                'password': 'testpass123',
                'terms': 'on',
            })
            self.assertEqual(r.status_code, 302)
            self.assertIn('_auth_user_id', c.session)

        # Delegado activo de jefatura (aunque su rol base sea trabajador) sí puede entrar
        DelegacionJefatura.objects.create(
            departamento=self.depto_ti,
            jefe=self.user_jefe_ti,
            delegado=self.user_trabajador,
            fecha_inicio=date.today(),
            fecha_fin=date.today() + timedelta(days=5),
            creada_por=self.user_jefe_ti,
            activa=True,
        )
        self.user_trabajador.refresh_from_db()
        self.assertTrue(usuario_tiene_acceso_sistema(self.user_trabajador))

    def test_middleware_revoca_sesion_y_bloquea_modulos_fuera_de_piloto(self):
        # 1. Sesión activa de trabajador que luego queda fuera de roles permitidos -> expulsado
        self.client.login(username='trab01', password='testpass123')
        c_api = Client()
        c_api.login(username='trab01', password='testpass123')
        guardar_configuracion_acceso(PRESET_PILOTO_JEFATURAS, self.user_admin)

        r_api_kick = c_api.get('/documentos/api/indicadores/buscar/')
        self.assertEqual(r_api_kick.status_code, 403)

        r_kick = self.client.get('/inicio/')
        self.assertEqual(r_kick.status_code, 302)
        self.assertTrue(r_kick['Location'].startswith('/login/'))

        # 2. Jefe autenticado en modo Piloto Jefaturas
        self.client.login(username='jefe_ti', password='testpass123')

        # Módulos del piloto permitidos
        self.assertEqual(self.client.get('/documentos/indicadores/').status_code, 200)
        self.assertEqual(self.client.get('/documentos/contexto-anual/').status_code, 200)
        self.assertEqual(self.client.get('/documentos/nuevo/descripcion_procesos/').status_code, 200)
        self.assertEqual(self.client.get('/documentos/mis-documentos/').status_code, 200)

        # Módulos fuera del piloto bloqueados -> redirección a /inicio/
        for url_bloqueada in (
            '/documentos/organigrama/',
            '/documentos/minutas/',
            '/documentos/lista-maestra/',
            '/documentos/registros/',
            '/documentos/nuevo/procedimientos_generales/',
            '/documentos/',
        ):
            resp = self.client.get(url_bloqueada)
            self.assertEqual(resp.status_code, 302, f'Se esperaba 302 para {url_bloqueada}')
            self.assertEqual(resp['Location'], '/inicio/')

    def test_sidebar_dashboard_y_seleccionar_tipo_ocultan_modulos_deshabilitados(self):
        guardar_configuracion_acceso(PRESET_PILOTO_JEFATURAS, self.user_admin)
        self.client.login(username='jefe_ti', password='testpass123')

        r_dash = self.client.get('/inicio/')
        self.assertEqual(r_dash.status_code, 200)
        sidebar = r_dash.context['sidebar_nav']
        ids_visibles = {
            item['id'] for item in sidebar['fijos']
        } | {
            ent['id']
            for grupo in sidebar['grupos']
            for ent in grupo['entradas']
            if ent.get('tipo') == 'link'
        }
        self.assertIn('indicadores', ids_visibles)
        self.assertIn('contexto_anual', ids_visibles)
        self.assertIn('mis_documentos', ids_visibles)
        self.assertNotIn('organigrama', ids_visibles)
        self.assertNotIn('minutas', ids_visibles)
        self.assertNotIn('lista_maestra', ids_visibles)
        self.assertNotIn('registros', ids_visibles)

        titulos_rapidos = {a['titulo'] for a in r_dash.context['accesos_rapidos']}
        self.assertIn('Nuevo DPR', titulos_rapidos)
        self.assertIn('Indicadores', titulos_rapidos)
        self.assertIn('Contexto Anual', titulos_rapidos)
        self.assertNotIn('Lista Maestra', titulos_rapidos)
        self.assertNotIn('Organigrama', titulos_rapidos)

        r_sel = self.client.get('/documentos/seleccionar-tipo/')
        self.assertEqual(r_sel.status_code, 200)
        claves_tipos = [t['key'] for t in r_sel.context['tipos']]
        self.assertEqual(claves_tipos, ['descripcion_procesos'])
        self.assertEqual(r_sel.context['sin_codigo_opciones'], [])

    def test_panel_admin_control_acceso_presets_y_permisos(self):
        url_panel = reverse('documentos:configuracion_acceso')

        # Jefe no puede acceder (403)
        self.client.login(username='jefe_ti', password='testpass123')
        self.assertEqual(self.client.get(url_panel).status_code, 403)

        # Admin accede y aplica preset piloto (incluyendo si intenta guardar sin administrador)
        self.client.login(username='admin01', password='testpass123')
        r_get = self.client.get(url_panel)
        self.assertEqual(r_get.status_code, 200)
        self.assertContains(r_get, 'Control de Acceso y Lanzamiento')

        with patch('auditoria.services.registrar_log_iso'):
            r_piloto = self.client.post(url_panel, {'accion': 'preset_piloto'})
            self.assertEqual(r_piloto.status_code, 302)
            self.assertTrue(obtener_configuracion_acceso().es_piloto_restringido)

            # Guardar manual omitiendo administrador -> siempre conserva administrador
            r_manual = self.client.post(url_panel, {
                'accion': 'guardar',
                'roles_acceso_permitidos': ['jefe_departamento'],
                'permitir_estrategicos_y_delegados': 'on',
                'mensaje_acceso_restringido': 'Solo jefaturas por ahora.',
                'modulo_dpr': 'on',
                'modulo_indicadores': 'on',
                'modulo_contexto': 'on',
            })
            self.assertEqual(r_manual.status_code, 302)
            cfg = obtener_configuracion_acceso()
            self.assertIn('administrador', cfg.roles_acceso_permitidos)
            self.assertEqual(cfg.mensaje_acceso_restringido, 'Solo jefaturas por ahora.')

            # Volver a producción completa
            r_full = self.client.post(url_panel, {'accion': 'preset_completo'})
            self.assertEqual(r_full.status_code, 302)
            self.assertFalse(obtener_configuracion_acceso().es_piloto_restringido)

    def test_asesor_ia_permite_estrategicos_y_admin_cuando_jefes_activo(self):
        guardar_configuracion_ia({
            'ia_habilitada': True,
            'roles_chat_permitidos': ['administrador', 'jefe_departamento'],
        }, self.user_admin)
        cfg_ia = obtener_configuracion_ia()
        self.assertTrue(rol_permitido_asesor_ia(self.user_jefe_ti, cfg_ia))
        self.assertTrue(rol_permitido_asesor_ia(self.user_admin, cfg_ia))
        self.assertTrue(rol_permitido_asesor_ia(self.user_sgc, cfg_ia))
        self.assertFalse(rol_permitido_asesor_ia(self.user_trabajador, cfg_ia))

    def test_health_check_y_comando_preparar_piloto_produccion(self):
        r_health = self.client.get('/health/')
        self.assertEqual(r_health.status_code, 200)
        self.assertEqual(r_health.json(), {'status': 'ok'})

        User.objects.create(username='loadtest_jefe', is_active=True)

        # Dry-run no modifica BD
        out_dry = io.StringIO()
        call_command('preparar_piloto_produccion', '--dry-run', stdout=out_dry)
        self.assertFalse(obtener_configuracion_acceso(usar_cache=False).es_piloto_restringido)
        self.assertTrue(User.objects.get(username='loadtest_jefe').is_active)

        # --aplicar + --desactivar-cuentas-prueba aplica piloto e inactiva loadtest_*
        out_apply = io.StringIO()
        call_command(
            'preparar_piloto_produccion',
            '--aplicar',
            '--desactivar-cuentas-prueba',
            stdout=out_apply,
        )
        cfg_acc = obtener_configuracion_acceso(usar_cache=False)
        cfg_ia = obtener_configuracion_ia(usar_cache=False)
        self.assertTrue(cfg_acc.es_piloto_restringido)
        self.assertTrue(cfg_ia.ia_habilitada)
        self.assertEqual(cfg_ia.roles_chat_permitidos, ('administrador', 'jefe_departamento'))
        self.assertFalse(User.objects.get(username='loadtest_jefe').is_active)

    def test_servir_media_protegido_autenticacion_rol_y_traversal(self):
        from polidoc.urls import servir_media_protegido

        guardar_configuracion_acceso(PRESET_PILOTO_JEFATURAS, self.user_admin)
        rf = RequestFactory()

        with tempfile.TemporaryDirectory() as tmpdir:
            ruta_archivo = os.path.join(tmpdir, 'prueba.txt')
            with open(ruta_archivo, 'wb') as fh:
                fh.write(b'contenido-media-polidoc')

            with override_settings(MEDIA_ROOT=tmpdir):
                # 1. Usuario anónimo -> redirige a login (302)
                req_anon = rf.get('/media/prueba.txt')
                req_anon.user = AnonymousUser()
                resp_anon = servir_media_protegido(req_anon, path='prueba.txt')
                self.assertEqual(resp_anon.status_code, 302)
                self.assertIn('/login/', resp_anon.url)

                # 2. Usuario sin acceso en etapa piloto -> 403
                req_trab = rf.get('/media/prueba.txt')
                req_trab.user = self.user_trabajador
                resp_trab = servir_media_protegido(req_trab, path='prueba.txt')
                self.assertEqual(resp_trab.status_code, 403)

                # 3. Usuario autorizado -> 200 con contenido
                req_jefe = rf.get('/media/prueba.txt')
                req_jefe.user = self.user_jefe_ti
                resp_jefe = servir_media_protegido(req_jefe, path='prueba.txt')
                try:
                    self.assertEqual(resp_jefe.status_code, 200)
                    cuerpo = b''.join(resp_jefe.streaming_content)
                    self.assertEqual(cuerpo, b'contenido-media-polidoc')
                finally:
                    resp_jefe.close()

                # 4. Path traversal -> SuspiciousFileOperation (HTTP 400) y archivo inexistente -> 404
                req_trav = rf.get('/media/../settings.py')
                req_trav.user = self.user_jefe_ti
                with self.assertRaises(SuspiciousFileOperation):
                    servir_media_protegido(req_trav, path='../settings.py')

                req_404 = rf.get('/media/inexistente.txt')
                req_404.user = self.user_jefe_ti
                with self.assertRaises(Http404):
                    servir_media_protegido(req_404, path='inexistente.txt')

    def test_apis_inline_indicadores_permitidas_con_modulo_dpr_aunque_indicadores_este_apagado(self):
        import json

        cfg_solo_dpr = {
            **PRESET_PILOTO_JEFATURAS,
            'modulo_dpr': True,
            'modulo_indicadores': False,
        }
        guardar_configuracion_acceso(cfg_solo_dpr, self.user_admin)

        self.client.force_login(self.user_jefe_ti)

        # Vista HTML del catálogo completo sigue bloqueada -> redirect a /inicio/
        r_lista = self.client.get(reverse('documentos:indicadores_lista'))
        self.assertEqual(r_lista.status_code, 302)
        self.assertTrue(r_lista['Location'].startswith('/inicio/'))

        # APIs inline del DPR siguen disponibles
        r_buscar = self.client.get(reverse('documentos:api_indicadores_buscar'))
        self.assertEqual(r_buscar.status_code, 200)

        r_crear = self.client.post(
            reverse('documentos:api_indicador_crear'),
            data=json.dumps({
                'nombre': 'Indicador Solo DPR',
                'objetivo': 'Validar acceso inline',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'A',
                'etiqueta_denominador': 'B',
            }),
            content_type='application/json',
        )
        self.assertEqual(r_crear.status_code, 201)
        ind_uuid = r_crear.json()['indicador']['uuid']

        r_editar = self.client.post(
            reverse('documentos:api_indicador_editar', args=[ind_uuid]),
            data=json.dumps({
                'nombre': 'Indicador Solo DPR Editado',
                'objetivo': 'Validar edición inline',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'A2',
                'etiqueta_denominador': 'B2',
            }),
            content_type='application/json',
        )
        self.assertEqual(r_editar.status_code, 200)
        self.assertEqual(r_editar.json()['indicador']['nombre'], 'Indicador Solo DPR Editado')

    def test_sgc_for_010_de_indicador_permitido_con_modulo_formatos_apagado(self):
        from documentos.models import Formato, Indicador
        from documentos.services.indicadores_resultados import crear_nc_sgc_for_010_desde_indicador

        Formato.objects.get_or_create(
            codigo='SGC-FOR-010',
            defaults={
                'nombre': 'Plan de Acción ante No Conformidades',
                'version': '1',
                'edicion': '1',
                'permite_registros': True,
                'activo': True,
            },
        )
        ind = Indicador.objects.create(
            nombre='Indicador Piloto NC',
            objetivo='Validar acceso NC desde indicador',
            tipo_calculo='porcentaje',
            etiqueta_numerador='A',
            etiqueta_denominador='B',
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        nc = crear_nc_sgc_for_010_desde_indicador(ind, self.user_jefe_ti)

        guardar_configuracion_acceso(PRESET_PILOTO_JEFATURAS, self.user_admin)
        self.client.force_login(self.user_jefe_ti)

        # El Hub general de formatos sigue bloqueado -> redirect a /inicio/
        r_hub = self.client.get(reverse('documentos:registros_lista'))
        self.assertEqual(r_hub.status_code, 302)
        self.assertTrue(r_hub['Location'].startswith('/inicio/'))

        # El registro SGC-FOR-010 vinculado al indicador sí está accesible
        r_det = self.client.get(reverse('documentos:registro_detalle', args=[nc.uuid]))
        self.assertEqual(r_det.status_code, 200)
        r_edit = self.client.get(reverse('documentos:registro_editar', args=[nc.uuid]))
        self.assertEqual(r_edit.status_code, 200)
