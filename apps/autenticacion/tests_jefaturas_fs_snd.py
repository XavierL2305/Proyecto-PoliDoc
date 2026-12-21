"""Pruebas de cuentas locales sintéticas y sincronización de jefaturas FS/SNd."""
from io import StringIO
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError
from django.test import Client, TestCase
from django.urls import reverse

from autenticacion.models import PerfilUsuario
from documentos.models import Departamento, Documento, SolicitudAprobacionDocumento
from tests_base import BaseDocumentosTest


class CrearUsuariosFsSndCommandTest(TestCase):
    """Valida --solo-fs-snd, --incluir-fs-snd, --borrar y protecciones de jefe previo."""

    def setUp(self):
        self.depto_fs = Departamento.objects.create(
            nombre='Fuente de Soda Policlínica Táchira, C.A',
            codigo='FS',
            activo=True,
        )
        self.depto_snd = Departamento.objects.create(
            nombre='Servicio de Nutrición y Dietética',
            codigo='SNd',
            activo=True,
        )

    def test_solo_fs_snd_crea_cuentas_login_local_y_borra(self):
        real_user = User.objects.create_user(username='mrodriguez', password='x')
        PerfilUsuario.objects.create(usuario=real_user, rol='jefe_departamento')

        out1 = StringIO()
        call_command('crear_usuarios_prueba', solo_fs_snd=True, stdout=out1)
        self.assertIn('4 creados, 0 actualizados', out1.getvalue())

        self.depto_fs.refresh_from_db()
        self.depto_snd.refresh_from_db()
        self.assertEqual(self.depto_fs.jefe.username, 'test_jefe_fs')
        self.assertEqual(self.depto_snd.jefe.username, 'test_jefe_snd')
        self.assertEqual(PerfilUsuario.objects.filter(departamento=self.depto_fs).count(), 2)
        self.assertEqual(PerfilUsuario.objects.filter(departamento=self.depto_snd).count(), 2)

        client = Client()
        for uname in ('test_jefe_fs', 'test_trab_fs', 'test_jefe_snd', 'test_trab_snd'):
            self.assertTrue(
                client.login(username=uname, password='12345678'),
                msg=f'Falló login ModelBackend para {uname}',
            )
            client.logout()

        # Idempotente y sin alterar cuentas preexistentes.
        out2 = StringIO()
        call_command('crear_usuarios_prueba', solo_fs_snd=True, stdout=out2)
        self.assertIn('0 creados, 4 actualizados', out2.getvalue())
        real_user.refresh_from_db()
        self.assertEqual(real_user.perfil.rol, 'jefe_departamento')

        out_del = StringIO()
        call_command('crear_usuarios_prueba', solo_fs_snd=True, borrar=True, stdout=out_del)
        self.assertIn('Usuarios de prueba eliminados: 4', out_del.getvalue())
        self.depto_fs.refresh_from_db()
        self.depto_snd.refresh_from_db()
        self.assertIsNone(self.depto_fs.jefe)
        self.assertIsNone(self.depto_snd.jefe)

    def test_incluir_fs_snd_crea_nueve_usuarios(self):
        Departamento.objects.create(nombre='TI', codigo='TI', activo=True)
        Departamento.objects.create(nombre='Gerencia General', codigo='GG', activo=True)
        out = StringIO()
        call_command('crear_usuarios_prueba', incluir_fs_snd=True, stdout=out)
        self.assertIn('9 creados, 0 actualizados', out.getvalue())

    def test_error_si_falta_depto_o_hay_jefe_previo_sin_forzar(self):
        jefe_previo = User.objects.create_user(username='otro_jefe_fs', password='x')
        PerfilUsuario.objects.create(
            usuario=jefe_previo, rol='jefe_departamento', departamento=self.depto_fs,
        )
        with self.assertRaises(CommandError):
            call_command('crear_usuarios_prueba', solo_fs_snd=True)

        call_command('crear_usuarios_prueba', solo_fs_snd=True, forzar_jefe=True, stdout=StringIO())
        self.depto_fs.refresh_from_db()
        self.assertEqual(self.depto_fs.jefe.username, 'test_jefe_fs')

        self.depto_snd.delete()
        with self.assertRaises(CommandError):
            call_command('crear_usuarios_prueba', solo_fs_snd=True, forzar_jefe=True)

    def test_flags_mutuamente_excluyentes(self):
        with self.assertRaises(CommandError):
            call_command(
                'crear_usuarios_prueba',
                solo_fs_snd=True,
                incluir_fs_snd=True,
            )


class AsignarDepartamentoJefeTest(BaseDocumentosTest):
    """Verifica sincronización atómica, validaciones y bloqueos en asignar_departamento_usuario."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.depto_fs = Departamento.objects.create(
            nombre='Fuente de Soda', codigo='FS', activo=True,
        )
        self.depto_snd = Departamento.objects.create(
            nombre='Nutrición y Dietética', codigo='SNd', activo=True,
        )
        self.jefe_nuevo = User.objects.create_user('test_jefe_fs_api', password='x')
        self.perfil_jefe = PerfilUsuario.objects.create(
            usuario=self.jefe_nuevo,
            rol='jefe_departamento',
            grupo_ldap='doc_jefes',
        )
        self.url = reverse('autenticacion:asignar_departamento_usuario')

    def test_asignar_cambiar_y_remover_departamento_sincroniza_jefe(self):
        self.client.force_login(self.user_admin)

        resp1 = self.client.post(
            self.url,
            data={'usuario_id': self.jefe_nuevo.id, 'departamento_id': self.depto_fs.id},
            content_type='application/json',
        )
        self.assertEqual(resp1.status_code, 200)
        self.depto_fs.refresh_from_db()
        self.assertEqual(self.depto_fs.jefe_id, self.jefe_nuevo.id)

        resp2 = self.client.post(
            self.url,
            data={'usuario_id': self.jefe_nuevo.id, 'departamento_id': self.depto_snd.id},
            content_type='application/json',
        )
        self.assertEqual(resp2.status_code, 200)
        self.depto_fs.refresh_from_db()
        self.depto_snd.refresh_from_db()
        self.assertIsNone(self.depto_fs.jefe_id)
        self.assertEqual(self.depto_snd.jefe_id, self.jefe_nuevo.id)

        resp3 = self.client.post(
            self.url,
            data={'usuario_id': self.jefe_nuevo.id, 'departamento_id': None},
            content_type='application/json',
        )
        self.assertEqual(resp3.status_code, 200)
        self.depto_snd.refresh_from_db()
        self.assertIsNone(self.depto_snd.jefe_id)

    def test_rechaza_409_si_depto_ya_tiene_otro_jefe_sin_split_brain(self):
        jefe_existente = User.objects.create_user('jefe_fs_actual', password='x')
        PerfilUsuario.objects.create(
            usuario=jefe_existente,
            rol='jefe_departamento',
            grupo_ldap='doc_jefes',
            departamento=self.depto_fs,
        )
        self.depto_fs.refresh_from_db()
        self.assertEqual(self.depto_fs.jefe_id, jefe_existente.id)

        self.client.force_login(self.user_admin)
        resp = self.client.post(
            self.url,
            data={'usuario_id': self.jefe_nuevo.id, 'departamento_id': self.depto_fs.id},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 409)
        self.depto_fs.refresh_from_db()
        self.perfil_jefe.refresh_from_db()
        self.assertEqual(self.depto_fs.jefe_id, jefe_existente.id)
        self.assertIsNone(self.perfil_jefe.departamento_id)

        # El login del jefe existente no se altera ni roba nada de otros deptos.
        jefe_existente.last_login = None
        jefe_existente.save(update_fields=['last_login'])
        self.depto_fs.refresh_from_db()
        self.assertEqual(self.depto_fs.jefe_id, jefe_existente.id)

    def test_mismo_depto_repara_jefe_y_pendientes_e_idempotente(self):
        # Caso desincronizado: perfil ya tiene depto=FS pero depto_fs.jefe=None
        self.perfil_jefe.departamento = self.depto_fs
        self.perfil_jefe.departamento_texto = self.depto_fs.nombre
        self.perfil_jefe.save()
        Departamento.objects.filter(pk=self.depto_fs.pk).update(jefe=None)

        doc = Documento.objects.create(
            tipo=self.tipo_formulario,
            nombre='Doc FS',
            codigo='FS-FOR-999',
            estado='en_revision',
            propietario=self.user_trabajador,
            departamento=self.depto_fs,
            version_actual='1.0',
        )
        sol = SolicitudAprobacionDocumento.objects.create(
            documento=doc,
            accion_solicitud='creacion',
            solicitante=self.user_trabajador,
            propietario=self.user_trabajador,
            departamento_origen=self.depto_fs,
            aprobador=None,
            rol_aprobador='evaluador',
            es_final=True,
            estado='esperando',
        )

        self.client.force_login(self.user_admin)
        resp = self.client.post(
            self.url,
            data={'usuario_id': self.jefe_nuevo.id, 'departamento_id': self.depto_fs.id},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        self.depto_fs.refresh_from_db()
        sol.refresh_from_db()
        self.assertEqual(self.depto_fs.jefe_id, self.jefe_nuevo.id)
        self.assertEqual(sol.aprobador_id, self.jefe_nuevo.id)
        self.assertEqual(sol.estado, 'pendiente')

        # Repetir cuando ya está consistente no falla ni altera nada.
        resp_rep = self.client.post(
            self.url,
            data={'usuario_id': self.jefe_nuevo.id, 'departamento_id': self.depto_fs.id},
            content_type='application/json',
        )
        self.assertEqual(resp_rep.status_code, 200)

    def test_trabajador_y_validaciones_http(self):
        self.client.force_login(self.user_admin)
        # Asignar trabajador al depto con jefe previo es válido y NO altera dept.jefe
        self.client.post(
            self.url,
            data={'usuario_id': self.jefe_nuevo.id, 'departamento_id': self.depto_fs.id},
            content_type='application/json',
        )
        resp_trab = self.client.post(
            self.url,
            data={'usuario_id': self.user_trabajador.id, 'departamento_id': self.depto_fs.id},
            content_type='application/json',
        )
        self.assertEqual(resp_trab.status_code, 200)
        self.depto_fs.refresh_from_db()
        self.assertEqual(self.depto_fs.jefe_id, self.jefe_nuevo.id)

        # Validaciones de entrada (400 / 404 / 403 / 409)
        for bad_id in (0, False, True, -5, 'abc', 10**20):
            r = self.client.post(
                self.url,
                data={'usuario_id': self.user_trabajador.id, 'departamento_id': bad_id},
                content_type='application/json',
            )
            self.assertEqual(r.status_code, 400, msg=f'Falló rechazo para {bad_id!r}')

        r_404 = self.client.post(
            self.url,
            data={'usuario_id': self.user_trabajador.id, 'departamento_id': 999999},
            content_type='application/json',
        )
        self.assertEqual(r_404.status_code, 404)

        with patch.object(PerfilUsuario, 'save', side_effect=IntegrityError('dup')):
            r_int = self.client.post(
                self.url,
                data={'usuario_id': self.jefe_nuevo.id, 'departamento_id': self.depto_snd.id},
                content_type='application/json',
            )
            self.assertEqual(r_int.status_code, 409)

        self.client.force_login(self.user_trabajador)
        r_403 = self.client.post(
            self.url,
            data={'usuario_id': self.user_trabajador.id, 'departamento_id': self.depto_fs.id},
            content_type='application/json',
        )
        self.assertEqual(r_403.status_code, 403)

    def test_select_for_update_sin_left_outer_join_postgresql(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from documentos.models import AnalisisContextoAnual, SolicitudDescarga

        self.client.force_login(self.user_admin)
        with CaptureQueriesContext(connection) as ctx:
            resp = self.client.post(
                self.url,
                data={'usuario_id': self.jefe_nuevo.id, 'departamento_id': self.depto_fs.id},
                content_type='application/json',
            )
        self.assertEqual(resp.status_code, 200)
        for q in ctx.captured_queries:
            sql_up = q['sql'].upper()
            if 'FOR UPDATE' in sql_up:
                self.assertNotIn('LEFT OUTER JOIN', sql_up, msg=q['sql'])

        # Verificar también el SQL generado por los querysets corregidos en documentos
        qs_checks = (
            PerfilUsuario.objects.select_for_update().select_related('usuario').filter(pk=self.perfil_jefe.pk),
            Departamento.objects.select_for_update().filter(pk=self.depto_fs.pk),
            AnalisisContextoAnual.objects.select_for_update().select_related('departamento').filter(pk=0),
            SolicitudDescarga.objects.select_for_update().select_related('solicitado_por').filter(pk=0),
        )
        for qs in qs_checks:
            sql_up = str(qs.query).upper()
            self.assertNotIn('LEFT OUTER JOIN', sql_up, msg=sql_up)
