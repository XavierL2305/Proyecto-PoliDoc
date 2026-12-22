"""Tests de presencia de usuarios y aviso global de mantenimiento sobre caché."""

import json
import os
import time
from io import StringIO
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase
from django.urls import reverse

from autenticacion.models import PerfilUsuario
from autenticacion.services import presencia


class PresenciaServicioTest(TestCase):
    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def test_etiqueta_seccion_y_en_edicion(self):
        self.assertEqual(
            presencia.etiqueta_seccion('/documentos/descripcion_procesos/abc/editar-borrador/'),
            'Editando DPR',
        )
        self.assertEqual(
            presencia.etiqueta_seccion('/documentos/indicadores/123/'),
            'Indicadores',
        )
        self.assertEqual(presencia.etiqueta_seccion('/inicio/'), 'Panel principal')
        self.assertEqual(presencia.etiqueta_seccion('no-inicia-barra'), 'En el sistema')

    def test_estados_conectado_ausente_desconectado(self):
        t0 = 1_700_000_000.0
        presencia.registrar_presencia(1, path='/inicio/', ahora=t0)
        presencia.registrar_presencia(
            2, path='/documentos/descripcion_procesos/x/editar-borrador/',
            idle_segundos=400, ahora=t0,
        )
        presencia.registrar_presencia(3, path='/perfil/', ahora=t0 - 1500)

        lote = presencia.obtener_presencia_lote([1, 2, 3, 4], ahora=t0)
        self.assertEqual(lote[1]['estado'], 'conectado')
        self.assertEqual(lote[2]['estado'], 'ausente')
        self.assertTrue(lote[2]['en_edicion'])
        self.assertEqual(lote[3]['estado'], 'desconectado')
        self.assertEqual(lote[4]['estado'], 'desconectado')

        resumen = presencia.resumen_presencia([1, 2, 3, 4], ahora=t0)
        self.assertEqual(resumen['conectados'], 1)
        self.assertEqual(resumen['ausentes'], 1)
        self.assertEqual(resumen['desconectados'], 2)
        self.assertEqual(resumen['editando'], 1)

    def test_aviso_mantenimiento_ciclo_vida(self):
        self.assertIsNone(presencia.obtener_aviso_mantenimiento())
        t0 = time.time()
        aviso = presencia.activar_aviso_mantenimiento(
            '  Reinicio   en 5 min  ',
            minutos_duracion=1,
            nivel='invalido',
            activado_por='Admin',
            ahora=t0,
        )
        self.assertEqual(aviso['mensaje'], 'Reinicio en 5 min')
        self.assertEqual(aviso['nivel'], 'warning')
        self.assertEqual(aviso['minutos_restantes'], 5)  # clamped al mínimo 5

        activo = presencia.obtener_aviso_mantenimiento(ahora=t0 + 60)
        self.assertIsNotNone(activo)
        self.assertTrue(activo['activo'])

        expirado = presencia.obtener_aviso_mantenimiento(ahora=t0 + 360)
        self.assertIsNone(expirado)

        presencia.activar_aviso_mantenimiento('Otro aviso', minutos_duracion=15)
        self.assertTrue(presencia.desactivar_aviso_mantenimiento())
        self.assertIsNone(presencia.obtener_aviso_mantenimiento())

    def test_aviso_mantenimiento_tipos_invalidos_y_fallo_cache(self):
        aviso = presencia.activar_aviso_mantenimiento(
            123,  # type: ignore[arg-type]
            minutos_duracion=float('inf'),  # type: ignore[arg-type]
            nivel=999,  # type: ignore[arg-type]
        )
        self.assertIsNotNone(aviso)
        self.assertEqual(aviso['nivel'], 'warning')
        self.assertEqual(aviso['minutos_restantes'], 30)
        self.assertEqual(aviso['mensaje'], presencia.MENSAJE_MANTENIMIENTO_DEFAULT)

        aviso_bool = presencia.activar_aviso_mantenimiento('Ok', minutos_duracion=True)
        self.assertIsNotNone(aviso_bool)
        self.assertEqual(aviso_bool['minutos_restantes'], 30)

        with patch('autenticacion.services.presencia.cache.set', side_effect=RuntimeError('redis down')):
            self.assertIsNone(presencia.activar_aviso_mantenimiento('Fallo'))
        with patch('autenticacion.services.presencia.cache.delete', side_effect=RuntimeError('redis down')):
            self.assertFalse(presencia.desactivar_aviso_mantenimiento())

    def test_cuenta_regresiva_separada_del_ttl(self):
        t0 = 1_700_000_000.0
        aviso = presencia.activar_aviso_mantenimiento(
            'Relevo en 5 min',
            minutos_duracion=10,
            cuenta_regresiva_min=5,
            ahora=t0,
        )
        self.assertEqual(aviso['segundos_restantes'], 300)
        self.assertEqual(aviso['minutos_restantes'], 10)

        mitad = presencia.obtener_aviso_mantenimiento(ahora=t0 + 90)
        self.assertIsNotNone(mitad)
        self.assertEqual(mitad['segundos_restantes'], 210)

        despues = presencia.obtener_aviso_mantenimiento(ahora=t0 + 305)
        self.assertIsNotNone(despues)
        self.assertEqual(despues['segundos_restantes'], 0)


class PresenciaYBannerIntegracionTest(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client()
        self.admin = User.objects.create_user(username='admin_p', password='pw')
        PerfilUsuario.objects.update_or_create(
            usuario=self.admin, defaults={'rol': 'administrador'},
        )

        self.user = User.objects.create_user(username='trab_p', password='pw')
        PerfilUsuario.objects.update_or_create(
            usuario=self.user, defaults={'rol': 'trabajador'},
        )

    def tearDown(self):
        cache.clear()

    def test_middleware_registra_y_logout_limpia_presencia(self):
        self.client.force_login(self.user)
        resp = self.client.get(reverse('autenticacion:dashboard'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            presencia.obtener_presencia_lote([self.user.id])[self.user.id]['estado'],
            'conectado',
        )

        self.client.post(reverse('autenticacion:logout'))
        self.assertEqual(
            presencia.obtener_presencia_lote([self.user.id])[self.user.id]['estado'],
            'desconectado',
        )

    def test_api_notificaciones_actualiza_idle_y_retorna_mantenimiento(self):
        self.client.force_login(self.user)
        presencia.activar_aviso_mantenimiento('Guardar borradores', minutos_duracion=15, nivel='danger')
        resp = self.client.get(
            reverse('autenticacion:api_notificaciones'),
            {
                'solo_conteo': '1',
                'idle_s': '360',
                'ruta': '/documentos/descripcion_procesos/123/editar-borrador/',
            },
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIsNotNone(data['mantenimiento'])
        self.assertEqual(data['mantenimiento']['mensaje'], 'Guardar borradores')
        self.assertEqual(data['mantenimiento']['nivel'], 'danger')

        info = presencia.obtener_presencia_lote([self.user.id])[self.user.id]
        self.assertEqual(info['estado'], 'ausente')
        self.assertEqual(info['seccion'], 'Editando DPR')

    def test_api_mantenimiento_permisos_y_banner_en_dashboard(self):
        url = reverse('autenticacion:api_mantenimiento_aviso')
        self.client.force_login(self.user)
        resp_forb = self.client.post(
            url,
            data=json.dumps({'accion': 'activar', 'mensaje': 'No autorizado'}),
            content_type='application/json',
        )
        self.assertEqual(resp_forb.status_code, 403)

        self.client.force_login(self.admin)
        resp_on = self.client.post(
            url,
            data=json.dumps({
                'accion': 'activar',
                'mensaje': 'Actualización en 5 minutos',
                'minutos': 15,
                'nivel': 'warning',
            }),
            content_type='application/json',
        )
        self.assertEqual(resp_on.status_code, 200)
        self.assertTrue(resp_on.json()['ok'])

        html_on = self.client.get(reverse('autenticacion:dashboard')).content.decode()
        self.assertIn('Actualización en 5 minutos', html_on)
        self.assertNotIn('id="app-maintenance-banner"\n         class="app-maintenance app-maintenance--warning"\n         role="alert"\n         hidden', html_on)

        resp_off = self.client.post(
            url,
            data=json.dumps({'accion': 'desactivar'}),
            content_type='application/json',
        )
        self.assertEqual(resp_off.status_code, 200)
        self.assertIsNone(resp_off.json()['mantenimiento'])

        html_off = self.client.get(reverse('autenticacion:dashboard')).content.decode()
        self.assertNotIn('Actualización en 5 minutos', html_off)

    def test_gestionar_usuarios_muestra_presencia_y_filtra_conectados(self):
        presencia.registrar_presencia(self.user.id, path='/inicio/')
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('autenticacion:gestionar_usuarios'))
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode()
        self.assertIn('Aviso de mantenimiento', html)
        self.assertIn('Conectado', html)

        resp_filtro = self.client.get(
            reverse('autenticacion:gestionar_usuarios'),
            {'estado': 'conectado'},
        )
        self.assertEqual(resp_filtro.status_code, 200)
        self.assertIn(self.user.username, resp_filtro.content.decode())

    def test_api_mantenimiento_casos_borde_y_fallo_redis(self):
        url = reverse('autenticacion:api_mantenimiento_aviso')
        self.client.force_login(self.admin)

        resp_utf8 = self.client.post(url, data=b'\xff\xfe', content_type='application/json')
        self.assertEqual(resp_utf8.status_code, 400)

        resp_surrogate = self.client.post(
            url,
            data='{"accion":"activar","mensaje":"\\ud800"}',
            content_type='application/json',
        )
        self.assertEqual(resp_surrogate.status_code, 400)

        for payload in (
            {'accion': 123},
            {'accion': 'activar', 'mensaje': 123},
            {'accion': 'activar', 'nivel': []},
        ):
            r = self.client.post(url, data=json.dumps(payload), content_type='application/json')
            self.assertEqual(r.status_code, 400)

        resp_inf = self.client.post(
            url,
            data='{"accion": "activar", "mensaje": "OK", "minutos": 1e400}',
            content_type='application/json',
        )
        self.assertEqual(resp_inf.status_code, 200)
        self.assertEqual(resp_inf.json()['mantenimiento']['minutos_restantes'], 30)

        with patch('autenticacion.services.presencia.cache.set', side_effect=RuntimeError('redis down')):
            resp_503_on = self.client.post(
                url,
                data=json.dumps({'accion': 'activar', 'mensaje': 'Prueba'}),
                content_type='application/json',
            )
            self.assertEqual(resp_503_on.status_code, 503)
            self.assertFalse(resp_503_on.json()['ok'])

        with patch('autenticacion.services.presencia.cache.delete', side_effect=RuntimeError('redis down')):
            resp_503_off = self.client.post(
                url,
                data=json.dumps({'accion': 'desactivar'}),
                content_type='application/json',
            )
            self.assertEqual(resp_503_off.status_code, 503)
            self.assertFalse(resp_503_off.json()['ok'])

    def test_comando_aviso_mantenimiento(self):
        out_on = StringIO()
        call_command(
            'aviso_mantenimiento',
            'activar',
            '--mensaje',
            'Actualización CLI',
            '--minutos',
            '5',
            '--nivel',
            'warning',
            '--json',
            stdout=out_on,
        )
        data_on = json.loads(out_on.getvalue())
        self.assertEqual(data_on['mensaje'], 'Actualización CLI')
        self.assertEqual(data_on['minutos_restantes'], 5)

        out_env = StringIO()
        msg_especial = 'Texto con "comillas" y \\'
        with patch.dict(os.environ, {'POLIDOC_MAINT_MSG': msg_especial}):
            call_command(
                'aviso_mantenimiento', 'activar', '--minutos', '10', '--cuenta-minutos', '5', '--json', stdout=out_env,
            )
        data_env = json.loads(out_env.getvalue())
        self.assertEqual(data_env['mensaje'], msg_especial)
        self.assertEqual(data_env['minutos_restantes'], 10)
        self.assertEqual(data_env['segundos_restantes'], 300)

        presencia.registrar_presencia(self.user.id, path='/inicio/')
        out_estado = StringIO()
        call_command('aviso_mantenimiento', 'estado', '--json', stdout=out_estado)
        data_estado = json.loads(out_estado.getvalue())
        self.assertGreaterEqual(data_estado['conectados'], 1)
        self.assertIsNotNone(data_estado['mantenimiento'])

        out_off = StringIO()
        call_command('aviso_mantenimiento', 'desactivar', '--json', stdout=out_off)
        self.assertIsNone(presencia.obtener_aviso_mantenimiento())

        with patch('autenticacion.services.presencia.cache.set', side_effect=RuntimeError('redis down')):
            with self.assertRaises(CommandError):
                call_command('aviso_mantenimiento', 'activar', '--mensaje', 'Fail')

    def test_api_presencia_usuarios_ajax(self):
        url = reverse('autenticacion:api_presencia_usuarios')
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(url).status_code, 403)

        presencia.registrar_presencia(
            self.user.id,
            path='/documentos/descripcion_procesos/abc/editar-borrador/',
        )
        self.client.force_login(self.admin)
        resp = self.client.get(url, {'ids': f'{self.user.id},abc,-5'})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data['ok'])
        self.assertGreaterEqual(data['resumen']['conectados'], 1)
        info = data['usuarios'][str(self.user.id)]
        self.assertEqual(info['estado'], 'conectado')
        self.assertEqual(info['seccion'], 'Editando DPR')
