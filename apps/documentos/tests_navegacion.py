"""Tests de navegación: sidebar con grupos colapsables (Documentación/Configuración).

Cubre: visibilidad por rol, accesos rápidos del panel, grupo activo abierto,
``aria-current``/``aria-expanded`` y las tarjetas del panel de configuración
(las admin-only no se muestran al jefe).
"""
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from tests_base import BaseDocumentosTest

from autenticacion.context_processors import navegacion
from autenticacion.services.sidebar_nav import (
    ITEMS_SIDEBAR,
    construir_sidebar,
    resolver_grupo_activo,
)


class _Match:
    def __init__(self, url_name):
        self.url_name = url_name


class _Request:
    def __init__(self, url_name, user=None):
        self.resolver_match = _Match(url_name)
        if user is not None:
            self.user = user


class ContextoNavegacionTest(BaseDocumentosTest):
    def test_grupo_documentacion(self):
        self.assertEqual(
            navegacion(_Request('mis_documentos'))['sidebar_grupo_activo'],
            'documentacion',
        )
        self.assertEqual(
            navegacion(_Request('registro_detalle'))['sidebar_grupo_activo'],
            'documentacion',
        )

    def test_grupo_configuracion(self):
        for url_name in ('configuracion', 'formatos_lista', 'periodo_crear',
                         'gestionar_usuarios', 'delegaciones_jefatura'):
            self.assertEqual(
                navegacion(_Request(url_name))['sidebar_grupo_activo'],
                'configuracion', url_name,
            )

    def test_fuera_de_grupos(self):
        self.assertEqual(
            navegacion(_Request('dashboard'))['sidebar_grupo_activo'], '',
        )
        self.assertEqual(
            navegacion(_Request('seleccionar_tipo'))['sidebar_grupo_activo'], '',
        )

    def test_urls_antes_faltantes_resuelven_en_clasico_y_presets(self):
        for url_name in (
            'mapa_procesos_index',
            'organigrama_accesos',
            'indicadores_lista',
        ):
            self.assertEqual(
                navegacion(_Request(url_name))['sidebar_grupo_activo'],
                'documentacion',
                url_name,
            )

        self.assertEqual(
            resolver_grupo_activo('bandeja_aprobaciones', 'prioridad'), '',
        )
        self.assertEqual(
            resolver_grupo_activo('registros_lista', 'prioridad'), '',
        )
        self.assertEqual(
            resolver_grupo_activo('indicadores_lista', 'prioridad'), 'sgc',
        )
        self.assertEqual(
            resolver_grupo_activo('mapa_procesos_index', 'prioridad'), 'sgc',
        )
        self.assertEqual(
            resolver_grupo_activo('indicadores_lista', 'iso'), 'calidad',
        )
        self.assertEqual(
            resolver_grupo_activo('organigrama_accesos', 'iso'), 'institucional',
        )
        self.assertEqual(
            resolver_grupo_activo('mapa_procesos_index', 'iso'), 'institucional',
        )
        self.assertEqual(
            resolver_grupo_activo('periodos_lista', 'compacto'), 'configuracion',
        )
        self.assertEqual(
            resolver_grupo_activo('periodos_lista', 'hibrido'), 'configuracion',
        )

    def test_todos_los_items_resuelven_reverse(self):
        for item in ITEMS_SIDEBAR.values():
            url = reverse(item.url_name)
            self.assertTrue(url.startswith('/'), item.id)


class SidebarTest(BaseDocumentosTest):
    def setUp(self):
        super().setUp()
        self.client = Client()

    def _get(self, username, url=None):
        self.client.login(username=username, password='testpass123')
        respuesta = self.client.get(url or reverse('autenticacion:dashboard'))
        self.assertEqual(respuesta.status_code, 200)
        return respuesta

    def test_admin_ve_grupos_y_accesos_rapidos(self):
        respuesta = self._get('admin01')
        for texto in (
            'data-group="documentacion"',
            'data-group="configuracion"',
            'aria-controls="sidebar-group-documentacion"',
            'aria-controls="sidebar-group-configuracion"',
            'Documentación',
            'Configuración',
            'Panel',
            'Formatos / Formularios',
            'Tipos de Documento',
            'Períodos',
            'Ciclo de Vida',
            'Delegaciones de Jefatura',
            'Transferencia Masiva',
            'Roles y Permisos',
            'Departamentos',
            'Usuarios',
            'Reportes de Auditoría',
            'Bandeja de aprobaciones',
        ):
            self.assertContains(respuesta, texto)

        # Los accesos rápidos apuntan a las páginas reales del panel.
        for url in (
            reverse('documentos:configuracion'),
            reverse('documentos:formatos_lista'),
            reverse('documentos:tipos_documento_lista'),
            reverse('documentos:auditoria_lista'),
            reverse('autenticacion:gestionar_usuarios'),
        ):
            self.assertContains(respuesta, f'href="{url}"')

    def test_trabajador_no_ve_configuracion_ni_bandeja(self):
        respuesta = self._get('trab01')
        self.assertContains(respuesta, 'data-group="documentacion"')
        self.assertNotContains(respuesta, 'data-group="configuracion"')
        self.assertNotContains(respuesta, 'Bandeja de aprobaciones')
        self.assertNotContains(respuesta, f'href="{reverse("documentos:configuracion")}"')

    def test_jefe_ve_configuracion_sin_opciones_admin(self):
        respuesta = self._get('jefe_ti')
        self.assertContains(respuesta, 'data-group="configuracion"')
        self.assertContains(respuesta, 'Roles y Permisos')
        self.assertContains(respuesta, 'Bandeja de aprobaciones')
        # Solo admin (las vistas rebotarían al jefe).
        for url in (
            reverse('autenticacion:gestionar_usuarios'),
            reverse('documentos:departamentos_lista'),
            reverse('documentos:auditoria_reportes_lista'),
        ):
            self.assertNotContains(respuesta, f'href="{url}"')

    def test_grupo_activo_configuracion_abierto(self):
        respuesta = self._get(
            'admin01', reverse('documentos:configuracion'),
        )
        self.assertContains(
            respuesta,
            'class="sidebar-group is-open has-active" data-group="configuracion"',
        )
        self.assertContains(respuesta, 'aria-current="page"')

    def test_grupo_activo_documentacion_abierto(self):
        respuesta = self._get('trab01', reverse('documentos:mis_documentos'))
        self.assertContains(
            respuesta,
            'class="sidebar-group is-open has-active" data-group="documentacion"',
        )
        self.assertContains(respuesta, 'aria-current="page"')

    def test_panel_configuracion_del_jefe_sin_tarjetas_admin(self):
        respuesta = self._get(
            'jefe_ti', reverse('documentos:configuracion'),
        )
        self.assertContains(respuesta, 'Formatos / Formularios')
        self.assertContains(respuesta, 'Roles y Permisos')
        self.assertNotContains(
            respuesta, f'href="{reverse("autenticacion:gestionar_usuarios")}"',
        )
        self.assertNotContains(
            respuesta, f'href="{reverse("documentos:departamentos_lista")}"',
        )
        self.assertNotContains(
            respuesta,
            f'href="{reverse("documentos:auditoria_reportes_lista")}"',
        )

    def test_panel_configuracion_del_admin_tiene_todo(self):
        respuesta = self._get(
            'admin01', reverse('documentos:configuracion'),
        )
        for url in (
            reverse('autenticacion:gestionar_usuarios'),
            reverse('documentos:departamentos_lista'),
            reverse('documentos:auditoria_reportes_lista'),
        ):
            self.assertContains(respuesta, f'href="{url}"')


class AssetsSidebarTest(BaseDocumentosTest):
    """Guardián: la fuente CSS/JS debe contener el comportamiento de grupos.

    Evita la regresión observada en producción: HTML nuevo con archivos
    estáticos viejos (grupos sin estilo y sin colapsar).
    """

    def _leer(self, *partes):
        from pathlib import Path

        from django.conf import settings

        return Path(settings.BASE_DIR).joinpath(*partes).read_text(
            encoding='utf-8',
        )

    def test_css_fuente_incluye_estilos_de_grupos(self):
        contenido = self._leer(
            'polidoc', 'static', 'css', 'components', 'sidebar.css',
        )
        self.assertIn('.sidebar-group-toggle', contenido)
        self.assertIn('.sidebar-group-body', contenido)
        self.assertIn('.sidebar-group.is-open', contenido)

    def test_js_fuente_inicializa_grupos_y_no_cierra_drawer_al_toggle(self):
        contenido = self._leer('polidoc', 'static', 'js', 'sidebar.js')
        self.assertIn("querySelectorAll('.sidebar-group')", contenido)
        self.assertIn('initGroups', contenido)
        self.assertIn('exclusivo', contenido)
        # Los toggles son <button>: el cierre del drawer aplica solo a enlaces.
        self.assertIn("querySelectorAll('a.sidebar-item')", contenido)


class SidebarUrlNameTest(BaseDocumentosTest):
    def test_url_name_none_no_rompe_el_sidebar(self):
        from types import SimpleNamespace

        from django.template.loader import render_to_string
        from django.test import RequestFactory

        request = RequestFactory().get('/')
        request.user = self.user_admin
        request.resolver_match = SimpleNamespace(url_name=None)
        html = render_to_string(
            'partials/_sidebar_nav.html',
            {'user': self.user_admin},
            request=request,
        )
        self.assertIn('sidebar', html)


class SidebarEstilosYPreferenciasTest(BaseDocumentosTest):
    def setUp(self):
        super().setUp()
        self.client = Client()

    def _set_preferencias(self, username, *, estilo='clasico', acordeon='independiente'):
        usuario = User.objects.get(username=username)
        usuario.perfil.sidebar_estilo = estilo
        usuario.perfil.sidebar_acordeon = acordeon
        usuario.perfil.save(update_fields=['sidebar_estilo', 'sidebar_acordeon'])
        return usuario

    def _get(self, username, url=None):
        self.client.login(username=username, password='testpass123')
        respuesta = self.client.get(url or reverse('autenticacion:dashboard'))
        self.assertEqual(respuesta.status_code, 200)
        return respuesta

    def test_preset_prioridad_y_hibrido_fijan_aprobaciones_y_registros(self):
        for estilo, titulo_sgc in (
            ('prioridad', 'Gestión SGC'),
            ('hibrido', 'SGC e Institucional'),
        ):
            self._set_preferencias('admin01', estilo=estilo)
            resp = self._get('admin01')
            self.assertContains(resp, f'data-sidebar-style="{estilo}"')
            self.assertContains(resp, 'data-group="documentos"')
            self.assertContains(resp, 'data-group="sgc"')
            self.assertContains(resp, 'data-group="configuracion"')
            self.assertContains(resp, titulo_sgc)

            # Aprobaciones y Registros aparecen antes del primer grupo (fijos).
            html = resp.content.decode('utf-8')
            idx_primer_grupo = html.index('data-group="documentos"')
            self.assertLess(html.index('Bandeja de aprobaciones'), idx_primer_grupo)
            self.assertLess(html.index('Formularios y Registros'), idx_primer_grupo)

    def test_preset_iso_y_ocultamiento_grupo_institucional_sin_acceso(self):
        self._set_preferencias('admin01', estilo='iso')
        resp_admin = self._get('admin01')
        self.assertContains(resp_admin, 'Trabajo diario')
        self.assertContains(resp_admin, 'Control SGC')
        self.assertContains(resp_admin, 'Institucional')
        self.assertContains(resp_admin, 'Catálogos y Flujos')

        # Si el usuario no tiene acceso a organigrama ni mapa de procesos,
        # el grupo "institucional" se omite por completo.
        trab = User.objects.get(username='trab01')
        sidebar_trab = construir_sidebar(
            trab,
            'dashboard',
            {'nav_organigrama': False, 'nav_mapa_procesos': False},
            estilo='iso',
        )
        ids_grupos = [g['id'] for g in sidebar_trab['grupos']]
        self.assertNotIn('institucional', ids_grupos)
        self.assertIn('operacion', ids_grupos)

    def test_presets_compacto_y_hibrido_abren_configuracion_en_periodos(self):
        for estilo in ('compacto', 'hibrido'):
            self._set_preferencias('admin01', estilo=estilo)
            resp = self._get('admin01', reverse('documentos:periodos_lista'))
            self.assertContains(resp, 'Panel de Configuración')
            self.assertNotContains(resp, '<span>Períodos</span>')
            self.assertNotContains(resp, '<span>Ciclo de Vida</span>')
            self.assertContains(
                resp,
                'class="sidebar-group is-open has-active" data-group="configuracion"',
            )
            html = resp.content.decode('utf-8')
            self.assertLess(
                html.index('Bandeja de aprobaciones'),
                html.index('data-group="documentos"'),
            )
            if estilo == 'compacto':
                self.assertContains(resp, 'Documentos y Registros')
                self.assertContains(resp, 'SGC y Organización')

    def test_modo_exclusivo_abre_solo_grupo_activo(self):
        self._set_preferencias('admin01', estilo='clasico', acordeon='exclusivo')
        resp = self._get('admin01', reverse('documentos:configuracion'))
        self.assertContains(resp, 'data-sidebar-accordion="exclusivo"')
        self.assertContains(
            resp,
            'class="sidebar-group is-open has-active" data-group="configuracion"',
        )
        # El grupo Documentación por defecto NO debe salir abierto si el activo es otro.
        self.assertContains(resp, 'class="sidebar-group" data-group="documentacion"')

    def test_perfil_guarda_preferencias_sidebar_validas_y_rechaza_invalidas(self):
        self.client.login(username='admin01', password='testpass123')
        url_perfil = reverse('autenticacion:perfil')

        resp_ok = self.client.post(url_perfil, {
            'accion': 'guardar_sidebar',
            'sidebar_estilo': 'hibrido',
            'sidebar_acordeon': 'exclusivo',
        })
        self.assertRedirects(resp_ok, url_perfil)
        perfil = User.objects.get(username='admin01').perfil
        self.assertEqual(perfil.sidebar_estilo, 'hibrido')
        self.assertEqual(perfil.sidebar_acordeon, 'exclusivo')

        resp_dash = self.client.get(reverse('autenticacion:dashboard'))
        self.assertContains(resp_dash, 'data-sidebar-style="hibrido"')
        self.assertContains(resp_dash, 'data-sidebar-accordion="exclusivo"')

        resp_bad = self.client.post(url_perfil, {
            'accion': 'guardar_sidebar',
            'sidebar_estilo': 'inventado',
            'sidebar_acordeon': 'raro',
        })
        self.assertEqual(resp_bad.status_code, 200)
        perfil.refresh_from_db()
        self.assertEqual(perfil.sidebar_estilo, 'hibrido')
        self.assertEqual(perfil.sidebar_acordeon, 'exclusivo')

    def test_perfil_layouts_renderizan_secciones_clave_y_tabs_esperados(self):
        url_perfil = reverse('autenticacion:perfil')
        perfil = User.objects.get(username='admin01').perfil

        for layout, tabs_esperados in (
            ('hero_tabs', 4),
            ('settings', 5),
            ('bento', 0),
            ('minimal', 3),
        ):
            perfil.perfil_estilo = layout
            perfil.save(update_fields=['perfil_estilo'])
            resp = self._get('admin01', url_perfil)
            self.assertContains(resp, f'data-profile-layout="{layout}"')
            self.assertContains(resp, 'id="firma-electronica"')
            self.assertContains(resp, 'id="preferencias-navegacion"')
            self.assertContains(resp, 'id="cedula-rrhh"')
            self.assertContains(resp, 'id="mis-solicitudes"')
            html = resp.content.decode('utf-8')
            self.assertEqual(html.count('profile-tab-btn'), tabs_esperados, layout)

    def test_perfil_guarda_estilo_y_rechaza_invalido(self):
        self.client.login(username='admin01', password='testpass123')
        url_perfil = reverse('autenticacion:perfil')

        resp_ok = self.client.post(url_perfil, {
            'accion': 'guardar_sidebar',
            'sidebar_estilo': 'clasico',
            'sidebar_acordeon': 'independiente',
            'perfil_estilo': 'bento',
        })
        self.assertRedirects(resp_ok, url_perfil)
        perfil = User.objects.get(username='admin01').perfil
        self.assertEqual(perfil.perfil_estilo, 'bento')

        resp_get = self.client.get(url_perfil)
        self.assertContains(resp_get, 'data-profile-layout="bento"')

        resp_bad = self.client.post(url_perfil, {
            'accion': 'guardar_sidebar',
            'sidebar_estilo': 'clasico',
            'sidebar_acordeon': 'independiente',
            'perfil_estilo': 'inventado',
        })
        self.assertEqual(resp_bad.status_code, 200)
        perfil.refresh_from_db()
        self.assertEqual(perfil.perfil_estilo, 'bento')


class CacheNavegacionLote1Test(BaseDocumentosTest):
    """Pruebas de caché versionado del menú, consolidación y sesiones cached_db."""

    def _request(self, user, url_name='dashboard'):
        req = _Request(url_name, user=user)
        return req

    def test_cache_menu_reduce_consultas_a_cero_en_hit(self):
        user = User.objects.select_related('perfil').get(pk=self.user_trabajador.pk)
        req = self._request(user)

        # Primera ejecución (cache miss): calcula y guarda en caché.
        primera = navegacion(req)
        self.assertIn('nav_docs_personales', primera)

        # Segunda ejecución (cache hit): 0 consultas SQL de banderas ni perfil.
        with self.assertNumQueries(0):
            segunda = navegacion(req)

        self.assertEqual(primera['nav_docs_personales'], segunda['nav_docs_personales'])
        self.assertEqual(primera['nav_lista_maestra'], segunda['nav_lista_maestra'])
        self.assertEqual(primera['nav_organigrama'], segunda['nav_organigrama'])

    def test_invalidacion_acceso_formato_otorgar_y_revocar(self):
        from documentos.models import Formato
        from documentos.services import acceso_formato

        formato, _ = Formato.objects.get_or_create(
            codigo='SGC-FOR-007',
            defaults={'nombre': 'Programa', 'version': '1', 'edicion': '1', 'activo': True},
        )
        req = self._request(self.user_trabajador)
        self.assertFalse(navegacion(req)['nav_programa_revision'])

        acceso_formato.otorgar(self.user_trabajador, formato)
        self.assertTrue(navegacion(req)['nav_programa_revision'])

        actualizados = acceso_formato.revocar(self.user_trabajador, formato)
        self.assertGreater(actualizados, 0)
        self.assertFalse(navegacion(req)['nav_programa_revision'])

    def test_invalidacion_acceso_apartado_contexto_anual(self):
        from documentos.services import acceso_apartado

        req = self._request(self.user_trabajador)
        self.assertFalse(navegacion(req)['nav_contexto_anual'])

        acceso = acceso_apartado.otorgar(
            self.user_trabajador,
            acceso_apartado.APARTADO_CONTEXTO_ANUAL,
            nivel=acceso_apartado.NIVEL_VER,
            otorgado_por=self.user_admin,
        )
        self.assertTrue(navegacion(req)['nav_contexto_anual'])

        acceso_apartado.revocar_por_id(acceso.id, acceso_apartado.APARTADO_CONTEXTO_ANUAL)
        self.assertFalse(navegacion(req)['nav_contexto_anual'])

    def test_invalidacion_documento_sin_codigo_personal_y_sgc(self):
        import shutil
        import tempfile
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        from documentos.models import DocumentoSinCodigo

        tmp_media = tempfile.mkdtemp(prefix='polidoc_nav_test_')
        self.addCleanup(shutil.rmtree, tmp_media, True)

        with override_settings(MEDIA_ROOT=tmp_media, PERSONAL_DOCS_ENABLED=True):
            req_trab = self._request(self.user_trabajador)
            req_jefe = self._request(self.user_jefe_ti)

            self.assertFalse(navegacion(req_trab)['nav_docs_personales'])
            self.assertFalse(navegacion(req_jefe)['nav_docs_sgc_sin_codigo'])

            doc_personal = DocumentoSinCodigo.objects.create(
                titulo='Nota Personal',
                ambito='personal',
                propietario=self.user_trabajador,
                archivo=SimpleUploadedFile('nota.pdf', b'%PDF-1.4\n%test\n'),
            )
            self.assertTrue(navegacion(req_trab)['nav_docs_personales'])

            doc_personal.delete()
            self.assertFalse(navegacion(req_trab)['nav_docs_personales'])

            DocumentoSinCodigo.objects.create(
                titulo='Soporte SGC TI',
                ambito='sgc',
                propietario=self.user_trabajador,
                departamento=self.depto_ti,
                archivo=SimpleUploadedFile('sgc.pdf', b'%PDF-1.4\n%test\n'),
            )
            self.assertTrue(navegacion(req_jefe)['nav_docs_sgc_sin_codigo'])

    def test_invalidacion_global_documento_org(self):
        from documentos.models import Documento, TipoDocumento
        from documentos.services.organigrama import TIPO_MAPA_PROCESOS, TIPO_ORGANIGRAMA

        tipo_org, _ = TipoDocumento.objects.get_or_create(
            key=TIPO_ORGANIGRAMA,
            defaults={'codigo': 'ORG', 'nombre': 'Organigrama', 'activo': True},
        )
        tipo_map, _ = TipoDocumento.objects.get_or_create(
            key=TIPO_MAPA_PROCESOS,
            defaults={'codigo': 'MAP', 'nombre': 'Mapa de Procesos', 'activo': True},
        )
        req_trab = self._request(self.user_trabajador)
        self.assertFalse(navegacion(req_trab)['nav_organigrama'])
        self.assertFalse(navegacion(req_trab)['nav_mapa_procesos'])

        Documento.objects.create(
            tipo=tipo_org,
            nombre='Organigrama General',
            codigo='SGC-ORG-001',
            estado='activo',
            clasificacion='publico',
            propietario=self.user_admin,
            departamento=self.depto_gg,
            version_actual='1.0',
        )
        self.assertTrue(navegacion(req_trab)['nav_organigrama'])

        Documento.objects.create(
            tipo=tipo_map,
            nombre='Mapa de Procesos PTH',
            codigo='SGC-MAP-001',
            empresa='PTH',
            estado='activo',
            clasificacion='publico',
            propietario=self.user_admin,
            departamento=self.depto_gg,
            version_actual='1.0',
        )
        self.assertTrue(navegacion(req_trab)['nav_mapa_procesos'])

    def test_sesion_cached_db_y_fallback_si_se_limpia_cache(self):
        from django.conf import settings
        from django.core.cache import cache

        self.assertIn('cached_db', settings.SESSION_ENGINE)

        client = Client()
        self.assertTrue(client.login(username='trab01', password='testpass123'))
        resp1 = client.get(reverse('autenticacion:dashboard'))
        self.assertEqual(resp1.status_code, 200)

        # Limpiar toda la caché: la sesión sigue resolviéndose desde BD.
        cache.clear()
        resp2 = client.get(reverse('autenticacion:dashboard'))
        self.assertEqual(resp2.status_code, 200)
