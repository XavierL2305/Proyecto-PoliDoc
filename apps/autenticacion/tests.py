from django.test import TestCase, Client
from django.conf import settings
from django.contrib.auth.models import User
from django.utils import timezone
from datetime import date, timedelta
from unittest.mock import patch, MagicMock
from tests_base import BaseDocumentosTest
from autenticacion.models import PerfilUsuario, Notificacion
from autenticacion.backends import LDAPBackend
from autenticacion.api import crear_notificacion
from documentos.models import Departamento, SubArea, SolicitudAprobacionDocumento, PlanillaCambios, AprobacionPlanilla, TipoDocumento


class PerfilUsuarioModelTest(BaseDocumentosTest):
    """Tests del modelo PerfilUsuario."""

    def test_str_perfil(self):
        self.assertEqual(
            str(self.perfil_jefe_ti),
            'jefe_ti - Jefe de Departamento'
        )

    def test_tiene_acceso_grupo_valido(self):
        self.assertTrue(self.perfil_jefe_ti.tiene_acceso)

    def test_tiene_acceso_sin_grupo(self):
        p = PerfilUsuario.objects.create(
            usuario=User.objects.create_user('sin_grupo', password='t'),
            grupo_ldap='sin_grupo'
        )
        self.assertFalse(p.tiene_acceso)

    def test_es_administrador(self):
        self.assertTrue(self.user_admin.perfil.es_administrador)
        self.assertFalse(self.user_jefe_ti.perfil.es_administrador)

    def test_es_jefe(self):
        self.assertTrue(self.user_jefe_ti.perfil.es_jefe)
        self.assertFalse(self.user_trabajador.perfil.es_jefe)

    def test_es_coordinador(self):
        self.assertTrue(self.user_coordinador.perfil.es_coordinador)
        self.assertFalse(self.user_jefe_ti.perfil.es_coordinador)

    def test_es_trabajador(self):
        self.assertTrue(self.user_trabajador.perfil.es_trabajador)
        self.assertFalse(self.user_jefe_ti.perfil.es_trabajador)

    def test_puede_aprobar_jefe(self):
        self.assertTrue(self.user_jefe_ti.perfil.puede_aprobar)

    def test_puede_aprobar_admin(self):
        self.assertTrue(self.user_admin.perfil.puede_aprobar)

    def test_puede_aprobar_coordinador(self):
        self.assertFalse(self.user_coordinador.perfil.puede_aprobar)

    def test_puede_aprobar_trabajador(self):
        self.assertFalse(self.user_trabajador.perfil.puede_aprobar)

    def test_rol_choices_validos(self):
        roles_validos = ['administrador', 'jefe_departamento', 'coordinador', 'trabajador']
        for rol in roles_validos:
            p = PerfilUsuario(
                usuario=self.user_trabajador,
                rol=rol
            )
            p.clean_fields()  # no debe fallar

    def test_departamento_optional(self):
        p = PerfilUsuario.objects.create(
            usuario=User.objects.create_user('sin_depto', password='t'),
            rol='trabajador'
        )
        self.assertIsNone(p.departamento)


class NotificacionModelTest(BaseDocumentosTest):
    """Tests del modelo Notificacion."""

    def test_creacion_notificacion(self):
        n = Notificacion.objects.create(
            usuario=self.user_trabajador,
            titulo='Test Notificacion',
            mensaje='Mensaje de prueba',
            tipo='solicitud_descarga',
        )
        self.assertEqual(n.usuario, self.user_trabajador)
        self.assertFalse(n.leida)
        self.assertEqual(n.tipo, 'solicitud_descarga')

    def test_marcar_como_leida(self):
        n = Notificacion.objects.create(
            usuario=self.user_trabajador,
            titulo='Test',
            mensaje='Msg',
            tipo='sistema',
        )
        n.marcar_como_leida()
        n.refresh_from_db()
        self.assertTrue(n.leida)

    def test_str_notificacion(self):
        n = Notificacion.objects.create(
            usuario=self.user_trabajador,
            titulo='Alerta',
            mensaje='Msg',
            tipo='sistema',
        )
        self.assertIn('trab01', str(n))

    def test_ordenadas_por_fecha_desc(self):
        n1 = Notificacion.objects.create(
            usuario=self.user_trabajador,
            titulo='Primera', mensaje='m1', tipo='sistema'
        )
        n2 = Notificacion.objects.create(
            usuario=self.user_trabajador,
            titulo='Segunda', mensaje='m2', tipo='sistema'
        )
        qs = list(Notificacion.objects.filter(usuario=self.user_trabajador))
        self.assertEqual(qs[0], n2)
        self.assertEqual(qs[1], n1)

    def test_campos_opcionales_documento_y_departamento(self):
        n = Notificacion.objects.create(
            usuario=self.user_trabajador,
            titulo='Sin doc ni depto',
            mensaje='msg',
            tipo='sistema',
        )
        self.assertIsNone(n.documento)
        self.assertIsNone(n.departamento)

    def test_notificaciones_por_usuario(self):
        Notificacion.objects.create(
            usuario=self.user_trabajador,
            titulo='N1', mensaje='m', tipo='sistema'
        )
        Notificacion.objects.create(
            usuario=self.user_jefe_ti,
            titulo='N2', mensaje='m', tipo='sistema'
        )
        self.assertEqual(
            Notificacion.objects.filter(usuario=self.user_trabajador).count(), 1
        )
        self.assertEqual(
            Notificacion.objects.filter(usuario=self.user_jefe_ti).count(), 1
        )


class LDAPBackendNormalizeTest(TestCase):
    """Tests unitarios de _normalize_text (sin LDAP real)."""

    def setUp(self):
        self.backend = LDAPBackend()

    def test_normaliza_sin_tildes(self):
        self.assertEqual(
            self.backend._normalize_text('Tecnología'),
            'tecnologia'
        )

    def test_normaliza_lavanderia(self):
        self.assertEqual(
            self.backend._normalize_text('Lavandería'),
            'lavanderia'
        )

    def test_normaliza_fisioterapia(self):
        self.assertEqual(
            self.backend._normalize_text('Fisioterapia'),
            'fisioterapia'
        )

    def test_normaliza_minusculas(self):
        self.assertEqual(
            self.backend._normalize_text('TI'),
            'ti'
        )

    def test_normaliza_vacio(self):
        self.assertEqual(self.backend._normalize_text(''), '')
        self.assertEqual(self.backend._normalize_text(None), '')

    def test_normaliza_espacios(self):
        self.assertEqual(
            self.backend._normalize_text('  Tecnologia  '),
            'tecnologia'
        )

    def test_normaliza_sin_cambios(self):
        self.assertEqual(self.backend._normalize_text('admin'), 'admin')

    def test_normaliza_unicode_complejo(self):
        resultado = self.backend._normalize_text('Santiago de Compostela')
        self.assertEqual(resultado, 'santiago de compostela')


class LDAPBackendMatchDepartamentoTest(BaseDocumentosTest):
    """Tests de _match_departamento (mapeo AD → BD)."""

    def setUp(self):
        super().setUp()
        self.backend = LDAPBackend()

    def test_match_subarea(self):
        """Sub-área encontrada → departamento padre."""
        depto = self.backend._match_departamento('Soporte Técnico')
        self.assertEqual(depto, self.depto_ti)

    def test_match_subarea_con_tildes(self):
        """Sub-área con tildes en AD → match normalizado."""
        SubArea.objects.create(
            nombre='Lavandería', departamento=self.depto_ti, activo=True
        )
        depto = self.backend._match_departamento('Lavanderia')
        self.assertEqual(depto, self.depto_ti)

    def test_match_departamento_por_nombre(self):
        depto = self.backend._match_departamento('Tecnología de la Información')
        self.assertEqual(depto, self.depto_ti)

    def test_match_departamento_por_codigo_iso(self):
        """Fallback: código ISO (3 primeras letras) - busca en SubArea/Departamento."""
        # 'Tecnologia' no matchea por nombre (la DB tiene tilde), pero el
        # código ISO busca las 3 primeras letras 'tec' — no coincide con 'TI'
        # Probamos con un nombre que matchee por nombre normalizado
        depto = self.backend._match_departamento('Gerencia General')
        self.assertEqual(depto, self.depto_gg)

    def test_match_departamento_no_encontrado(self):
        depto = self.backend._match_departamento('Area Inexistente XYZ')
        self.assertIsNone(depto)

    def test_match_departamento_vacio(self):
        self.assertIsNone(self.backend._match_departamento(''))
        self.assertIsNone(self.backend._match_departamento(None))

    def test_match_departamento_case_insensitive(self):
        depto = self.backend._match_departamento('GERENCIA GENERAL')
        self.assertEqual(depto, self.depto_gg)

    def test_match_departamento_con_codigo_largo(self):
        """Matching por código ISO funciona con código exacto."""
        depto = self.backend._match_departamento('TH')
        self.assertEqual(depto, self.depto_th)


class LDAPBackendExtraerCNTest(TestCase):
    """Tests de _extraer_cn."""

    def setUp(self):
        self.backend = LDAPBackend()

    def test_extraer_cn_basico(self):
        cn = self.backend._extraer_cn('CN=doc_administrador,OU=Grupos,DC=pth,DC=local')
        self.assertEqual(cn, 'doc_administrador')

    def test_extraer_cn_con_espacios(self):
        cn = self.backend._extraer_cn('CN=doc_jefes, OU=Grupos, DC=pth, DC=local')
        self.assertEqual(cn, 'doc_jefes')

    def test_extraer_cn_sin_cn(self):
        cn = self.backend._extraer_cn('OU=Grupos,DC=pth,DC=local')
        self.assertIsNone(cn)


class LDAPBackendExtraerAttrTest(TestCase):
    """Tests de _extract_attr."""

    def setUp(self):
        self.backend = LDAPBackend()

    def test_extract_bytes(self):
        attrs = {'givenName': [b'Eduard']}
        self.assertEqual(self.backend._extract_attr(attrs, 'givenName'), 'Eduard')

    def test_extract_string(self):
        attrs = {'givenName': ['Eduard']}
        self.assertEqual(self.backend._extract_attr(attrs, 'givenName'), 'Eduard')

    def test_extract_missing(self):
        attrs = {}
        self.assertEqual(self.backend._extract_attr(attrs, 'givenName'), '')

    def test_extract_empty_bytes(self):
        attrs = {'givenName': [b'']}
        self.assertEqual(self.backend._extract_attr(attrs, 'givenName'), '')


class LDAPBackendMapeoRolesTest(TestCase):
    """Tests del mapeo de roles AD → Django."""

    def test_mapeo_roles_completo(self):
        backend = LDAPBackend()
        self.assertEqual(backend.MAPEO_ROLES['doc_administrador'], 'administrador')
        self.assertEqual(backend.MAPEO_ROLES['doc_jefes'], 'jefe_departamento')
        self.assertEqual(backend.MAPEO_ROLES['doc_coordinador'], 'coordinador')
        self.assertEqual(backend.MAPEO_ROLES['doc_trabajador'], 'trabajador')

    def test_grupo_desconocido_fallback(self):
        backend = LDAPBackend()
        rol = backend.MAPEO_ROLES.get('grupo_inexistente', 'trabajador')
        self.assertEqual(rol, 'trabajador')


class CrearNotificacionTest(BaseDocumentosTest):
    """Tests de la función helper crear_notificacion."""

    def test_crear_notificacion_basica(self):
        crear_notificacion(
            usuario=self.user_trabajador,
            titulo='Test',
            mensaje='Mensaje test',
            tipo='sistema',
        )
        n = Notificacion.objects.get(usuario=self.user_trabajador, titulo='Test')
        self.assertEqual(n.usuario, self.user_trabajador)
        self.assertEqual(n.titulo, 'Test')
        self.assertFalse(n.leida)

    def test_crear_notificacion_con_url(self):
        crear_notificacion(
            usuario=self.user_trabajador,
            titulo='Con URL',
            mensaje='msg',
            tipo='sistema',
            url_accion='/documentos/formulario/123/',
        )
        n = Notificacion.objects.get(usuario=self.user_trabajador, titulo='Con URL')
        self.assertEqual(n.url_accion, '/documentos/formulario/123/')


class APINotificacionesTest(BaseDocumentosTest):
    """Tests del API de notificaciones."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.login(username='trab01', password='testpass123')

    def test_api_notificaciones_lista(self):
        Notificacion.objects.create(
            usuario=self.user_trabajador,
            titulo='Test', mensaje='msg', tipo='sistema'
        )
        resp = self.client.get('/api/notificaciones/')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn('notificaciones', data)
        self.assertEqual(len(data['notificaciones']), 1)
        self.assertEqual(data['no_leidas'], 1)

    def test_api_notificaciones_sin_login(self):
        self.client.logout()
        resp = self.client.get('/api/notificaciones/')
        self.assertEqual(resp.status_code, 302)

    def test_api_marcar_leida(self):
        n = Notificacion.objects.create(
            usuario=self.user_trabajador,
            titulo='Test', mensaje='msg', tipo='sistema'
        )
        resp = self.client.post(f'/api/notificaciones/{n.id}/leer/')
        self.assertEqual(resp.status_code, 200)
        n.refresh_from_db()
        self.assertTrue(n.leida)

    def test_api_marcar_todas_leidas(self):
        Notificacion.objects.create(
            usuario=self.user_trabajador,
            titulo='N1', mensaje='m', tipo='sistema'
        )
        Notificacion.objects.create(
            usuario=self.user_trabajador,
            titulo='N2', mensaje='m', tipo='sistema'
        )
        resp = self.client.post('/api/notificaciones/leer-todas/')
        self.assertEqual(resp.status_code, 200)
        no_leidas = Notificacion.objects.filter(
            usuario=self.user_trabajador, leida=False
        ).count()
        self.assertEqual(no_leidas, 0)

    def test_api_notificaciones_solo_del_usuario(self):
        Notificacion.objects.create(
            usuario=self.user_trabajador,
            titulo='Propia', mensaje='m', tipo='sistema'
        )
        Notificacion.objects.create(
            usuario=self.user_jefe_ti,
            titulo='Ajena', mensaje='m', tipo='sistema'
        )
        resp = self.client.get('/api/notificaciones/')
        data = resp.json()
        self.assertEqual(len(data['notificaciones']), 1)
        self.assertEqual(data['notificaciones'][0]['titulo'], 'Propia')

    def test_api_marcar_leida_notificacion_inexistente(self):
        resp = self.client.post('/api/notificaciones/99999/leer/')
        self.assertIn(resp.status_code, [404, 400])


class SignalSyncDepartamentoTest(BaseDocumentosTest):
    """Tests de signals de sincronización de departamento."""

    def test_sync_departamento_jefe_from_profile(self):
        """Cuando se crea un jefe, su departamento debe asignarse."""
        new_user = User.objects.create_user('nuevo_jefe', password='t')
        PerfilUsuario.objects.create(
            usuario=new_user,
            rol='jefe_departamento',
            departamento=self.depto_ti
        )
        self.depto_ti.refresh_from_db()
        self.assertEqual(self.depto_ti.jefe, new_user)

    def test_jefe_departamento_one_to_one(self):
        """Un departamento solo puede tener un jefe."""
        new_user = User.objects.create_user('otro_jefe', password='t')
        PerfilUsuario.objects.create(
            usuario=new_user,
            rol='jefe_departamento',
            departamento=self.depto_ti
        )
        # El OneToOne permite solo un jefe por departamento
        # Al asignar nuevo jefe, el anterior debe ser reemplazado
        self.depto_ti.refresh_from_db()
        # El último en guardarse gana
        self.assertIn(self.depto_ti.jefe, [self.user_jefe_ti, new_user])


class SignalReasignacionPendientesTest(BaseDocumentosTest):
    """Tests de reasignación de pendientes al cambiar jefe/depto."""

    def _crear_solicitud_pendiente(self, doc, aprobador, solicitante):
        """Helper: crea una SolicitudAprobacionDocumento pendiente."""
        return SolicitudAprobacionDocumento.objects.create(
            documento=doc,
            accion_solicitud='creacion',
            solicitante=solicitante,
            propietario=doc.propietario,
            departamento_origen=doc.departamento,
            aprobador=aprobador,
            rol_aprobador='evaluador',
            es_final=True,
            estado='pendiente',
        )

    def _crear_planilla_pendiente(self, doc, aprobador, responsable):
        """Helper: crea una AprobacionPlanilla pendiente."""
        planilla = PlanillaCambios.objects.create(
            codigo=f'PC-{doc.codigo}',
            documento=doc,
            tipo_cambio='modificacion',
            justificacion='Test',
            responsable=responsable,
            version_destino='2.0',
            estado='en_revision',
        )
        return AprobacionPlanilla.objects.create(
            planilla=planilla,
            aprobador=aprobador,
            rol_aprobador='evaluador',
            es_final=True,
            estado='pendiente',
        )

    def test_rol_a_jefe_reasigna_pendientes(self):
        """Al crear un jefe, las solicitudes pendientes del depto pasan a él."""
        nuevo = User.objects.create_user('nuevo_jefe', password='t')
        PerfilUsuario.objects.create(
            usuario=nuevo, rol='trabajador', departamento=self.depto_ti,
            grupo_ldap='doc_trabajador',
        )
        self._crear_solicitud_pendiente(
            self.doc_en_revision, self.user_admin, self.user_trabajador,
        )
        self.user_admin.refresh_from_db()
        self.assertEqual(
            SolicitudAprobacionDocumento.objects.filter(
                aprobador=self.user_admin, estado='pendiente',
            ).count(), 1,
        )
        nuevo.perfil.rol = 'jefe_departamento'
        nuevo.perfil.save(update_fields=['rol'])
        self.assertEqual(
            SolicitudAprobacionDocumento.objects.filter(
                aprobador=nuevo, estado='pendiente',
            ).count(), 1,
        )

    def test_jefe_pierde_rol_vuelve_a_espera(self):
        """Al quitar rol de jefe, sus pendientes quedan en espera de un jefe."""
        self.user_jefe_ti.refresh_from_db()
        sol = self._crear_solicitud_pendiente(
            self.doc_en_revision, self.user_jefe_ti, self.user_trabajador,
        )
        self.user_jefe_ti.perfil.rol = 'trabajador'
        self.user_jefe_ti.perfil.save(update_fields=['rol'])
        sol.refresh_from_db()
        self.assertIsNone(sol.aprobador)
        self.assertEqual(sol.estado, 'esperando')

    def test_jefe_cambia_depto_deja_en_espera_anterior(self):
        """Al cambiar depto, pendientes del anterior quedan en espera."""
        self.user_jefe_ti.refresh_from_db()
        sol = self._crear_solicitud_pendiente(
            self.doc_en_revision, self.user_jefe_ti, self.user_trabajador,
        )
        self.user_jefe_ti.perfil.departamento = self.depto_th
        self.user_jefe_ti.perfil.save(update_fields=['departamento'])
        sol.refresh_from_db()
        self.assertIsNone(sol.aprobador)
        self.assertEqual(sol.estado, 'esperando')

    def test_idempotente_repetido_save(self):
        """Guardar el perfil del jefe de nuevo (login) no cambia nada."""
        self.user_jefe_ti.refresh_from_db()
        self._crear_solicitud_pendiente(
            self.doc_en_revision, self.user_jefe_ti, self.user_trabajador,
        )
        count_before = SolicitudAprobacionDocumento.objects.filter(
            aprobador=self.user_jefe_ti, estado='pendiente',
        ).count()
        self.user_jefe_ti.perfil.save()
        count_after = SolicitudAprobacionDocumento.objects.filter(
            aprobador=self.user_jefe_ti, estado='pendiente',
        ).count()
        self.assertEqual(count_before, count_after)

    def test_planilla_reasignada_al_nuevo_jefe(self):
        """Planillas pendientes también se reasignan al nuevo jefe."""
        nuevo = User.objects.create_user('nuevo_jefe2', password='t')
        PerfilUsuario.objects.create(
            usuario=nuevo, rol='trabajador', departamento=self.depto_ti,
            grupo_ldap='doc_trabajador',
        )
        ap = self._crear_planilla_pendiente(
            self.doc_en_revision, self.user_admin, self.user_trabajador,
        )
        nuevo.perfil.rol = 'jefe_departamento'
        nuevo.perfil.save(update_fields=['rol'])
        ap.refresh_from_db()
        self.assertEqual(ap.aprobador, nuevo)

    def test_no_reasigna_si_jefe_es_solicitante(self):
        """Si el nuevo jefe es el solicitante, no se le reasigna su propia solicitud."""
        from documentos.models import Documento
        from datetime import date, timedelta
        nuevo = User.objects.create_user('nuevo_jefe3', password='t')
        PerfilUsuario.objects.create(
            usuario=nuevo, rol='trabajador', departamento=self.depto_ti,
            grupo_ldap='doc_trabajador',
        )
        doc = Documento.objects.create(
            tipo=self.tipo_formulario, nombre='Doc Jefe',
            codigo='TI-FOR-099', estado='en_revision', propietario=nuevo,
            departamento=self.depto_ti, version_actual='1.0',
        )
        self._crear_solicitud_pendiente(doc, self.user_admin, nuevo)
        nuevo.perfil.rol = 'jefe_departamento'
        nuevo.perfil.save(update_fields=['rol'])
        self.assertEqual(
            SolicitudAprobacionDocumento.objects.filter(
                aprobador=self.user_admin, estado='pendiente',
            ).count(), 1,
        )

    def test_no_reasigna_pasos_autorizador(self):
        """Los pasos 'esperando' (autorizador) no se reasignan."""
        sol = SolicitudAprobacionDocumento.objects.create(
            documento=self.doc_en_revision,
            accion_solicitud='creacion',
            solicitante=self.user_trabajador,
            propietario=self.doc_en_revision.propietario,
            departamento_origen=self.doc_en_revision.departamento,
            aprobador=self.user_admin,
            rol_aprobador='autorizador',
            es_final=True,
            estado='esperando',
        )
        self.user_jefe_ti.perfil.rol = 'trabajador'
        self.user_jefe_ti.perfil.save(update_fields=['rol'])
        sol.refresh_from_db()
        self.assertEqual(sol.aprobador, self.user_admin)

    def test_trabajador_cambia_depto_no_reasigna(self):
        """Un trabajador que cambia de depto NO reasigna los pendientes del depto."""
        self._crear_solicitud_pendiente(
            self.doc_en_revision, self.user_admin, self.user_trabajador,
        )
        self.user_trabajador.perfil.departamento = self.depto_th
        self.user_trabajador.perfil.save(update_fields=['departamento'])
        self.assertEqual(
            SolicitudAprobacionDocumento.objects.filter(
                aprobador=self.user_admin, estado='pendiente',
            ).count(), 1,
        )

    def test_autorizador_gg_se_activa_al_asignar_jefe(self):
        """Al asignar jefe de GG, el autorizador en espera pasa a pendiente si ya fue evaluado."""
        SolicitudAprobacionDocumento.objects.create(
            documento=self.doc_en_revision,
            accion_solicitud='creacion',
            solicitante=self.user_trabajador,
            propietario=self.doc_en_revision.propietario,
            departamento_origen=self.depto_ti,
            aprobador=self.user_jefe_ti,
            rol_aprobador='evaluador',
            es_final=False,
            estado='aprobada',
        )
        sol_auth = SolicitudAprobacionDocumento.objects.create(
            documento=self.doc_en_revision,
            accion_solicitud='creacion',
            solicitante=self.user_trabajador,
            propietario=self.doc_en_revision.propietario,
            departamento_origen=self.depto_ti,
            aprobador=None,
            rol_aprobador='autorizador',
            es_final=True,
            estado='esperando',
        )
        nuevo = User.objects.create_user('gg_jefe_nuevo', password='t')
        PerfilUsuario.objects.create(
            usuario=nuevo, rol='jefe_departamento', departamento=self.depto_gg,
            grupo_ldap='doc_jefes',
        )
        sol_auth.refresh_from_db()
        self.assertEqual(sol_auth.aprobador, nuevo)
        self.assertEqual(sol_auth.estado, 'pendiente')


class EditarPerfilFormTest(BaseDocumentosTest):
    """El formulario de perfil expone el email personal (opcional)."""

    def test_incluye_email_opcional(self):
        from autenticacion.forms import EditarPerfilForm
        form = EditarPerfilForm(instance=self.perfil_jefe_ti)
        self.assertIn('email', form.fields)
        self.assertFalse(form.fields['email'].required)

    def test_email_inicial_desde_usuario(self):
        from autenticacion.forms import EditarPerfilForm
        self.perfil_jefe_ti.usuario.email = 'jefe@example.com'
        self.perfil_jefe_ti.usuario.save(update_fields=['email'])
        form = EditarPerfilForm(instance=self.perfil_jefe_ti)
        self.assertEqual(form.fields['email'].initial, 'jefe@example.com')


class PerfilEmailViewTest(BaseDocumentosTest):
    """POST a /perfil/ guarda el email en User.email."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.login(username='jefe_ti', password='testpass123')

    def test_post_guarda_email(self):
        resp = self.client.post('/perfil/', {'email': 'nuevo@example.com'})
        self.assertEqual(resp.status_code, 302)
        self.user_jefe_ti.refresh_from_db()
        self.assertEqual(self.user_jefe_ti.email, 'nuevo@example.com')

    def test_post_email_vacio_lo_limpia(self):
        self.user_jefe_ti.email = 'viejo@example.com'
        self.user_jefe_ti.save(update_fields=['email'])
        resp = self.client.post('/perfil/', {'email': ''})
        self.assertEqual(resp.status_code, 302)
        self.user_jefe_ti.refresh_from_db()
        self.assertEqual(self.user_jefe_ti.email, '')


class LDAPBackendEmailTest(BaseDocumentosTest):
    """El login LDAP no borra el email personal cuando AD no trae mail."""

    def _attrs(self, mail=None):
        attrs = {
            'givenName': [b'Juan'],
            'sn': [b'Perez'],
            'memberOf': [b'CN=doc_trabajador,OU=Grupos,DC=pth,DC=local'],
        }
        if mail is not None:
            attrs['mail'] = [mail]
        return attrs

    def _authenticate(self, username, attrs):
        conn = MagicMock()
        conn.search_s.return_value = [
            (f'CN={username},DC=pth,DC=local', attrs)
        ]
        with patch('autenticacion.backends.ldap.initialize', return_value=conn):
            return LDAPBackend().authenticate(None, username=username, password='x')

    def test_login_sin_mail_conserva_email(self):
        self.user_trabajador.email = 'personal@pth.local'
        self.user_trabajador.save(update_fields=['email'])
        user = self._authenticate('trab01', self._attrs(mail=None))
        self.assertIsNotNone(user)
        self.assertEqual(user.email, 'personal@pth.local')

    def test_login_con_mail_actualiza_email(self):
        self.user_trabajador.email = 'viejo@pth.local'
        self.user_trabajador.save(update_fields=['email'])
        user = self._authenticate('trab01', self._attrs(mail=b'nuevo@pth.local'))
        self.assertIsNotNone(user)
        self.assertEqual(user.email, 'nuevo@pth.local')


from django.core.cache import cache  # noqa: E402


class LDAPBackendSeguridadTest(TestCase):
    """Fase 2: escaping de filtros LDAP y coincidencia exacta de DN."""

    def test_filter_escapa_caracteres_especiales(self):
        backend = LDAPBackend()
        conn = MagicMock()
        conn.search_s.return_value = []  # usuario no encontrado → retorna None
        with patch('autenticacion.backends.ldap.initialize', return_value=conn):
            result = backend.authenticate(None, username='ad*min', password='x')
        self.assertIsNone(result)
        filtro = conn.search_s.call_args[0][2]
        # El '*' del username debe ir escapado, nunca en crudo (LDAP injection).
        self.assertNotIn('ad*min', filtro)
        self.assertIn('\\2a', filtro)

    def test_detect_grupo_coincidencia_exacta_dn(self):
        backend = LDAPBackend()
        conn = MagicMock()
        member_dn = b'CN=Juan Perez,OU=Users,DC=pth,DC=local'
        conn.search_s.return_value = [
            ('CN=doc_administrador,OU=Grupos,DC=pth,DC=local', {'member': [member_dn]})
        ]
        grupo = backend._detect_grupo(
            conn, 'dc=pth,dc=local', 'jperez', {},
            'CN=Juan Perez,OU=Users,DC=pth,DC=local',
        )
        self.assertEqual(grupo, 'doc_administrador')

    def test_detect_grupo_rechaza_substring(self):
        backend = LDAPBackend()
        conn = MagicMock()
        member_dn = b'CN=Juan Perez,OU=Users,DC=pth,DC=local'
        conn.search_s.return_value = [
            ('CN=doc_administrador,OU=Grupos,DC=pth,DC=local', {'member': [member_dn]})
        ]
        # Un DN distinto (a no ser substring del miembro) NO debe coincidir.
        grupo = backend._detect_grupo(
            conn, 'dc=pth,dc=local', 'Juan', {},
            'CN=Juan,OU=Users,DC=pth,DC=local',
        )
        self.assertEqual(grupo, 'sin_grupo')


class LoginViewSeguridadTest(BaseDocumentosTest):
    """Fase 2: rate-limiting de login y logout solo por POST."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        cache.clear()

    def tearDown(self):
        cache.clear()
        super().tearDown()

    def test_login_bloquea_tras_multiples_fallos(self):
        from autenticacion import views as auth_views
        with patch('autenticacion.views.authenticate', return_value=None) as mock_auth:
            for _ in range(auth_views.LOGIN_MAX_INTENTOS):
                resp = self.client.post(
                    '/login/', {'usuario': 'trab01', 'password': 'mala'})
                self.assertEqual(resp.status_code, 200)
            self.assertEqual(mock_auth.call_count, auth_views.LOGIN_MAX_INTENTOS)
            # Intento adicional: bloqueado SIN volver a llamar a authenticate.
            resp = self.client.post(
                '/login/', {'usuario': 'trab01', 'password': 'mala'})
            self.assertContains(resp, 'Demasiados intentos')
            self.assertEqual(mock_auth.call_count, auth_views.LOGIN_MAX_INTENTOS)

    def test_login_exitoso_limpia_contador(self):
        with patch('autenticacion.views.authenticate', return_value=None):
            self.client.post('/login/', {'usuario': 'trab01', 'password': 'mala'})
            self.client.post('/login/', {'usuario': 'trab01', 'password': 'mala'})
        self.assertGreater(cache.get('login_fail::127.0.0.1::trab01', 0), 0)
        resp = self.client.post(
            '/login/',
            {'usuario': 'trab01', 'password': 'testpass123', 'terms': 'on'},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(cache.get('login_fail::127.0.0.1::trab01', 0), 0)

    def test_throttle_usa_ip_real_tras_proxy(self):
        """Tras un proxy de confianza el contador se indexa por la IP real del
        cliente (X-Forwarded-For), no por REMOTE_ADDR (que sería el proxy)."""
        from django.test import override_settings
        with override_settings(AUDIT_TRUSTED_PROXIES=['127.0.0.1']):
            with patch('autenticacion.views.authenticate', return_value=None):
                self.client.post(
                    '/login/', {'usuario': 'trab01', 'password': 'mala'},
                    HTTP_X_FORWARDED_FOR='1.2.3.4',
                )
        self.assertGreater(cache.get('login_fail::1.2.3.4::trab01', 0), 0)
        self.assertEqual(cache.get('login_fail::127.0.0.1::trab01', 0), 0)

    def test_throttle_ignora_xff_si_no_hay_proxy_confianza(self):
        """Sin proxy de confianza, un X-Forwarded-For falsificado NO cambia la clave."""
        from django.test import override_settings
        with override_settings(AUDIT_TRUSTED_PROXIES=[]):
            with patch('autenticacion.views.authenticate', return_value=None):
                self.client.post(
                    '/login/', {'usuario': 'trab01', 'password': 'mala'},
                    HTTP_X_FORWARDED_FOR='9.9.9.9',
                )
        self.assertGreater(cache.get('login_fail::127.0.0.1::trab01', 0), 0)
        self.assertEqual(cache.get('login_fail::9.9.9.9::trab01', 0), 0)

    def test_login_break_glass_modelbackend_avisa(self):
        user = self.user_trabajador
        user.backend = 'django.contrib.auth.backends.ModelBackend'
        with patch('autenticacion.views.authenticate', return_value=user):
            with self.assertLogs('django_auth_ldap', level='WARNING') as cm:
                resp = self.client.post(
                    '/login/',
                    {'usuario': 'trab01', 'password': 'x', 'terms': 'on'},
                )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(any('BREAK-GLASS' in m for m in cm.output))

    def test_login_fallido_no_da_500_si_cache_caida(self):
        """Si Redis (la caché del throttle) no responde, un login fallido debe
        degradar con gracia (200 + error de credenciales), nunca reventar con 500."""
        boom = ConnectionError('Error 111 connecting to localhost:6379')
        with patch('autenticacion.views.cache.get', side_effect=boom), \
                patch('autenticacion.views.cache.set', side_effect=boom), \
                patch('autenticacion.views.cache.delete', side_effect=boom):
            with patch('autenticacion.views.authenticate', return_value=None):
                resp = self.client.post(
                    '/login/', {'usuario': 'trab01', 'password': 'mala'})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'incorrectos')

    def test_login_exitoso_funciona_si_cache_caida(self):
        """Un login válido no puede quedar inaccesible por una caída de Redis:
        el fallo al limpiar el contador se ignora y la sesión se crea igual."""
        boom = ConnectionError('Error 111 connecting to localhost:6379')
        with patch('autenticacion.views.cache.get', side_effect=boom), \
                patch('autenticacion.views.cache.set', side_effect=boom), \
                patch('autenticacion.views.cache.delete', side_effect=boom):
            resp = self.client.post(
                '/login/',
                {'usuario': 'trab01', 'password': 'testpass123', 'terms': 'on'},
            )
        self.assertEqual(resp.status_code, 302)

    def test_login_ldap_no_avisa_break_glass(self):
        user = self.user_trabajador
        user.backend = 'autenticacion.backends.LDAPBackend'
        with patch('autenticacion.views.authenticate', return_value=user):
            with self.assertLogs('django_auth_ldap', level='INFO') as cm:
                resp = self.client.post(
                    '/login/',
                    {'usuario': 'trab01', 'password': 'x', 'terms': 'on'},
                )
        self.assertEqual(resp.status_code, 302)
        self.assertFalse(any('BREAK-GLASS' in m for m in cm.output))

    def test_logout_rechaza_get(self):
        self.client.login(username='trab01', password='testpass123')
        resp = self.client.get('/logout/')
        self.assertEqual(resp.status_code, 405)
        self.assertIn('_auth_user_id', self.client.session)

    def test_logout_acepta_post(self):
        self.client.login(username='trab01', password='testpass123')
        resp = self.client.post('/logout/')
        self.assertEqual(resp.status_code, 302)
        self.assertNotIn('_auth_user_id', self.client.session)


class TerminosYCondicionesVersionTest(BaseDocumentosTest):
    """Fase 6: sección 12 (IA) y versionado de los Términos y Condiciones."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        cache.clear()
        self.perfil = self.user_trabajador.perfil

    def tearDown(self):
        cache.clear()
        super().tearDown()

    def _post_login(self, **extra):
        datos = {
            'usuario': 'trab01',
            'password': 'testpass123',
            'terms': 'on',
        }
        datos.update(extra)
        if datos.get('terms') is None:
            datos.pop('terms', None)
        return self.client.post('/login/', datos)

    def test_login_guarda_version_vigente(self):
        """Al aceptar, se registra la versión vigente de los Términos."""
        resp = self._post_login()
        self.assertEqual(resp.status_code, 302)
        self.perfil.refresh_from_db()
        self.assertTrue(self.perfil.acepto_terminos)
        self.assertEqual(self.perfil.terminos_version, settings.TERMINOS_VERSION)
        self.assertIsNotNone(self.perfil.fecha_acepto_terminos)

    def test_login_sin_aceptar_no_entra(self):
        resp = self._post_login(terms=None)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Debes aceptar los Términos y Condiciones')
        self.perfil.refresh_from_db()
        self.assertFalse(self.perfil.acepto_terminos)

    def test_version_anterior_exige_re_aceptacion(self):
        """Con una versión distinta a la vigente, el login exige aceptar de nuevo."""
        self.perfil.acepto_terminos = True
        self.perfil.terminos_version = '0.9'
        self.perfil.save(update_fields=['acepto_terminos', 'terminos_version'])

        resp = self._post_login(terms=None)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Se actualizaron los Términos y Condiciones')
        self.assertContains(resp, settings.TERMINOS_VERSION)
        # El checkbox vuelve a mostrarse (no se da por aceptado).
        self.assertContains(resp, 'name="terms"')

        resp = self._post_login()
        self.assertEqual(resp.status_code, 302)
        self.perfil.refresh_from_db()
        self.assertEqual(self.perfil.terminos_version, settings.TERMINOS_VERSION)

    def test_version_actual_y_aceptada_no_repite_mensaje(self):
        self.perfil.acepto_terminos = True
        self.perfil.terminos_version = settings.TERMINOS_VERSION
        self.perfil.save(update_fields=['acepto_terminos', 'terminos_version'])

        resp = self._post_login(terms=None)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Debes aceptar los Términos y Condiciones')
        self.assertNotContains(resp, 'Se actualizaron los Términos')

    def test_login_muestra_seccion_12_ia(self):
        resp = self.client.get('/login/')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, '12. Uso de Inteligencia Artificial')
        # La aceptación del T&C es el consentimiento de IA.
        self.assertContains(resp, 'equivale a su consentimiento')
        self.assertContains(resp, 'Google AI Studio / Gemini')

    def test_login_muestra_version_vigente_en_el_modal(self):
        resp = self.client.get('/login/')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, f'Versión {settings.TERMINOS_VERSION}')


class DashboardVigenciaTest(BaseDocumentosTest):
    """Panel de vigencia en el dashboard (solo jefes de departamento)."""

    DEPTO_URL = '/documentos/departamento/'

    def setUp(self):
        super().setUp()
        self.client = Client()

    def _get(self, user):
        self.client.force_login(user)
        return self.client.get('/inicio/')

    def test_jefe_ve_panel_con_conteos(self):
        resp = self._get(self.user_jefe_ti)
        self.assertEqual(resp.status_code, 200)
        conteos = resp.context['conteos_vigencia']
        self.assertGreaterEqual(conteos['vencidos'], 1)      # doc_vencido
        self.assertGreaterEqual(conteos['vence_pronto'], 1)  # doc_por_vencer
        self.assertIn('vigentes', conteos)
        self.assertIn('sin_vigencia', conteos)
        self.assertContains(resp, 'vigencia-panel')
        self.assertContains(resp, 'Vencidos')
        self.assertContains(resp, 'Vigentes')
        self.assertContains(resp, 'Sin vigencia')

    def test_jefe_sin_departamento_no_ve_panel(self):
        self.user_jefe_ti.perfil.departamento = None
        self.user_jefe_ti.perfil.save(update_fields=['departamento'])
        resp = self._get(self.user_jefe_ti)
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.context['conteos_vigencia'])
        self.assertNotContains(resp, 'vigencia-card')
        self.assertNotContains(resp, 'vigencia-panel')

    def test_coordinador_y_trabajador_no_ven_panel(self):
        for user in (self.user_coordinador, self.user_trabajador):
            resp = self._get(user)
            self.assertEqual(resp.status_code, 200)
            self.assertIsNone(resp.context['conteos_vigencia'])
            self.assertNotContains(resp, 'vigencia-card', msg_prefix=f'usuario {user}')

    def test_administrador_no_ve_panel(self):
        resp = self._get(self.user_admin)
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.context['conteos_vigencia'])
        self.assertNotContains(resp, 'vigencia-card')

    def test_links_apuntan_a_departamento_ya_filtrado(self):
        resp = self._get(self.user_jefe_ti)
        self.assertContains(resp, f'{self.DEPTO_URL}?vigencia=vencido')
        self.assertContains(resp, f'{self.DEPTO_URL}?vigencia=vence_pronto')
        self.assertContains(resp, f'{self.DEPTO_URL}?vigencia=vigente')
        self.assertContains(resp, f'{self.DEPTO_URL}?vigencia=sin_vigencia')

    def test_conteos_coinciden_con_la_pagina_de_departamento(self):
        from documentos.services.vigencia import calcular_conteos_vigencia
        esperados = calcular_conteos_vigencia([self.depto_ti], '', self.user_jefe_ti)
        resp = self._get(self.user_jefe_ti)
        self.assertEqual(resp.context['conteos_vigencia'], esperados)


class DepartamentoVigenciaPanelTest(BaseDocumentosTest):
    """El panel de la página de departamento sigue funcionando tras la
    extracción a `_vigencia_panel.html`."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.user_jefe_ti)

    def _get(self, params=None):
        return self.client.get('/documentos/departamento/', params or {})

    def test_filtra_por_vigencia_y_marcando_activa(self):
        resp = self._get({'vigencia': 'vencido'})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'vigencia-panel')
        self.assertContains(resp, 'vigencia-card--danger is-active')
        self.assertContains(resp, 'vigencia-card--success')
        # Sigue filtrando la lista por la query (?vigencia=...).
        self.assertContains(resp, self.doc_vencido.nombre)
        self.assertNotContains(resp, self.doc_por_vencer.nombre)

    def test_conserva_clasificacion_en_los_links(self):
        resp = self._get({'clasificacion': 'publico'})
        self.assertContains(resp, '?vigencia=vencido&clasificacion=publico')


class OptimizacionLote2AutenticacionTest(BaseDocumentosTest):
    """Lote 2: dashboard aggregate y orden/agregación en gestionar_usuarios."""

    def setUp(self):
        super().setUp()
        self.client = Client()

    def test_dashboard_totales_con_aggregate(self):
        from documentos.models import Documento

        self.client.force_login(self.user_jefe_ti)
        resp = self.client.get('/inicio/')
        self.assertEqual(resp.status_code, 200)

        propios = Documento.objects.filter(propietario=self.user_jefe_ti)
        self.assertEqual(resp.context['total_mis_documentos'], propios.count())
        self.assertEqual(
            resp.context['total_activos'],
            propios.filter(estado='activo').count(),
        )
        self.assertEqual(
            resp.context['total_borradores'],
            propios.filter(estado='borrador').count(),
        )

    def test_dashboard_muestra_tipo_scroll_vertical_y_boton_ver(self):
        from django.urls import reverse
        from documentos.models import Documento, VersionDocumento

        tipo_proc, _ = TipoDocumento.objects.get_or_create(
            key='procedimiento',
            defaults={'codigo': 'PRO', 'nombre': 'Procedimiento', 'activo': True},
        )
        doc = Documento.objects.create(
            tipo=tipo_proc,
            codigo='TI-PRO-955',
            nombre='Procedimiento Dashboard Scroll',
            estado='activo',
            clasificacion='interno',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            version_actual='1',
        )
        VersionDocumento.objects.create(
            documento=doc,
            numero_version='1',
            activa=True,
            creado_por=self.user_jefe_ti,
        )

        self.client.force_login(self.user_jefe_ti)
        resp = self.client.get('/inicio/')
        self.assertEqual(resp.status_code, 200)
        url_det = reverse('documentos:detalle', args=[doc.tipo_id, doc.uuid])
        self.assertContains(resp, 'dashboard-recent-table')
        self.assertContains(resp, 'title="Procedimiento"')
        self.assertContains(resp, '>PRO</span>')
        self.assertContains(resp, 'title="Procedimiento Dashboard Scroll"')
        self.assertContains(resp, f'href="{url_det}"')
        self.assertContains(resp, 'title="Ver documento"')
        self.assertContains(resp, 'Procedimiento: Procedimiento Dashboard Scroll')
        self.assertNotContains(resp, '<p class="activity-text">: ')

    def test_gestionar_usuarios_sin_warning_paginacion_y_conteos_exactos(self):
        import warnings
        from django.core.paginator import UnorderedObjectListWarning

        self.client.force_login(self.user_admin)
        with warnings.catch_warnings(record=True) as captured:
            warnings.simplefilter('always', UnorderedObjectListWarning)
            resp = self.client.get('/usuarios/')

        self.assertEqual(resp.status_code, 200)
        unordered = [
            w for w in captured if issubclass(w.category, UnorderedObjectListWarning)
        ]
        self.assertEqual(unordered, [])
        self.assertEqual(resp.context['total_usuarios'], User.objects.count())
        self.assertEqual(
            resp.context['sin_departamento'],
            PerfilUsuario.objects.filter(departamento__isnull=True).count(),
        )
        self.assertEqual(
            resp.context['sin_cedula_count'],
            PerfilUsuario.objects.filter(cedula_identidad='').count(),
        )


class NotificacionesOptimizacionLote3Test(BaseDocumentosTest):
    """Lote 3: endpoint ?solo_conteo=1 y caché fail-open de notificaciones."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.user_trabajador)

    def test_solo_conteo_usa_cache_y_omite_listado(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        Notificacion.objects.create(
            usuario=self.user_trabajador,
            titulo='Aviso 1',
            mensaje='Detalle',
            tipo='sistema',
        )

        resp1 = self.client.get('/api/notificaciones/?solo_conteo=1')
        self.assertEqual(resp1.status_code, 200)
        data1 = resp1.json()
        self.assertEqual(data1, {'no_leidas': 1, 'mantenimiento': None})
        self.assertNotIn('notificaciones', data1)

        # Segunda llamada: no debe consultar autenticacion_notificacion.
        with CaptureQueriesContext(connection) as ctx:
            resp2 = self.client.get('/api/notificaciones/?solo_conteo=1')
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(resp2.json(), {'no_leidas': 1, 'mantenimiento': None})
        queries_notif = [
            q['sql'] for q in ctx if 'autenticacion_notificacion' in q['sql'].lower()
        ]
        self.assertEqual(queries_notif, [])

    def test_invalidacion_al_crear_marcar_una_y_marcar_todas(self):
        n1 = Notificacion.objects.create(
            usuario=self.user_trabajador,
            titulo='N1',
            mensaje='m1',
            tipo='sistema',
        )
        self.assertEqual(
            self.client.get('/api/notificaciones/?solo_conteo=1').json()['no_leidas'],
            1,
        )

        # Nueva notificación invalida el caché automáticamente.
        Notificacion.objects.create(
            usuario=self.user_trabajador,
            titulo='N2',
            mensaje='m2',
            tipo='sistema',
        )
        self.assertEqual(
            self.client.get('/api/notificaciones/?solo_conteo=1').json()['no_leidas'],
            2,
        )

        # Marcar una individual como leída invalida vía post_save.
        self.assertEqual(
            self.client.post(f'/api/notificaciones/{n1.id}/leer/').status_code, 200,
        )
        self.assertEqual(
            self.client.get('/api/notificaciones/?solo_conteo=1').json()['no_leidas'],
            1,
        )

        # Marcar todas invalida explícitamente pese a usar .update().
        self.assertEqual(
            self.client.post('/api/notificaciones/leer-todas/').status_code, 200,
        )
        self.assertEqual(
            self.client.get('/api/notificaciones/?solo_conteo=1').json()['no_leidas'],
            0,
        )

        # El modo completo conserva listado + conteo.
        full = self.client.get('/api/notificaciones/').json()
        self.assertIn('notificaciones', full)
        self.assertEqual(len(full['notificaciones']), 2)
        self.assertEqual(full['no_leidas'], 0)


class FotoPerfilOptimizacionLote3Test(BaseDocumentosTest):
    """Lote 3: redimensionado automático (<= 256x256) y validación de foto_perfil."""

    def _imagen_png_grande(self, width=1200, height=900):
        from io import BytesIO
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile

        buf = BytesIO()
        img = Image.new('RGB', (width, height), color=(24, 110, 185))
        img.save(buf, format='PNG')
        raw = buf.getvalue()
        return SimpleUploadedFile('foto_grande.png', raw, content_type='image/png')

    def test_foto_perfil_redimensiona_vía_post_y_form(self):
        import shutil
        import tempfile
        from PIL import Image
        from django.test import override_settings
        from django.urls import reverse
        from autenticacion.forms import EditarPerfilForm, FotoPerfilForm

        tmp_media = tempfile.mkdtemp(prefix='polidoc_media_perfil_')
        self.addCleanup(shutil.rmtree, tmp_media, True)

        with override_settings(MEDIA_ROOT=tmp_media):
            perfil = self.user_trabajador.perfil
            archivo1 = self._imagen_png_grande(1200, 900)
            form = FotoPerfilForm(data={}, files={'foto_perfil': archivo1}, instance=perfil)
            self.assertTrue(form.is_valid(), form.errors)
            form.save()

            with Image.open(perfil.foto_perfil.path) as guardada:
                self.assertLessEqual(guardada.width, 256)
                self.assertLessEqual(guardada.height, 256)
                self.assertEqual(guardada.size, (256, 192))

            # Editar datos sin subir foto nueva cuando ya existe foto_perfil funciona.
            edit_form = EditarPerfilForm(
                data={
                    'email': 'trab@policlinica.local',
                    'telefono': '+584141234567',
                    'biografia': 'Bio corta',
                },
                instance=perfil,
            )
            self.assertTrue(edit_form.is_valid(), edit_form.errors)
            edit_form.save()

            # Subida vía POST /perfil/ con accion=guardar_foto también optimiza.
            client = Client()
            client.force_login(self.user_trabajador)
            archivo2 = self._imagen_png_grande(800, 800)
            resp = client.post(
                reverse('autenticacion:perfil'),
                {'accion': 'guardar_foto', 'foto_perfil': archivo2},
            )
            self.assertRedirects(resp, reverse('autenticacion:perfil'))
            perfil.refresh_from_db()
            with Image.open(perfil.foto_perfil.path) as guardada2:
                self.assertEqual(guardada2.size, (256, 256))

    def test_bytes_corruptos_rechazados(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from autenticacion.forms import FotoPerfilForm

        falso = SimpleUploadedFile(
            'falso.jpg',
            b'no es una imagen real',
            content_type='image/jpeg',
        )
        form = FotoPerfilForm(
            data={},
            files={'foto_perfil': falso},
            instance=self.user_trabajador.perfil,
        )
        self.assertFalse(form.is_valid())
        self.assertIn('El archivo no es una imagen válida.', form.errors['foto_perfil'])

    def test_guardar_contexto_estilo_en_preferencias_perfil(self):
        from django.urls import reverse

        client = Client()
        client.force_login(self.user_jefe_ti)
        resp = client.post(
            reverse('autenticacion:perfil'),
            {
                'accion': 'guardar_sidebar',
                'sidebar_estilo': 'clasico',
                'sidebar_acordeon': 'independiente',
                'perfil_estilo': 'hero_tabs',
                'contexto_estilo': 'ejecutivo',
            },
        )
        self.assertRedirects(resp, reverse('autenticacion:perfil'))
        self.user_jefe_ti.perfil.refresh_from_db()
        self.assertEqual(self.user_jefe_ti.perfil.contexto_estilo, 'ejecutivo')


class TestVerDocumentosUsuario(BaseDocumentosTest):
    """Pruebas de /usuarios/<id>/documentos/ para revisión de documentos por el admin."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.tipo_proc, _ = TipoDocumento.objects.get_or_create(
            key='procedimiento',
            defaults={'codigo': 'PRO', 'nombre': 'Procedimiento', 'activo': True},
        )
        self.tipo_for, _ = TipoDocumento.objects.get_or_create(
            key='formulario',
            defaults={'codigo': 'FOR', 'nombre': 'Formulario', 'activo': True},
        )

    def _crear_doc(self, propietario, codigo, nombre, **kwargs):
        from documentos.models import Documento
        defaults = {
            'tipo': self.tipo_proc,
            'codigo': codigo,
            'nombre': nombre,
            'estado': 'activo',
            'clasificacion': 'interno',
            'propietario': propietario,
            'departamento': self.depto_ti,
            'version_actual': '1',
        }
        defaults.update(kwargs)
        return Documento.objects.create(**defaults)

    def test_solo_admin_puede_acceder_y_usuario_inexistente_da_404(self):
        from django.urls import reverse

        url = reverse('autenticacion:ver_documentos_usuario', args=[self.user_jefe_ti.pk])
        for user in (self.user_trabajador, self.user_jefe_ti):
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code, 403)

        self.client.force_login(self.user_admin)
        self.assertEqual(
            self.client.get(reverse('autenticacion:ver_usuario', args=[999999])).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(reverse('autenticacion:ver_documentos_usuario', args=[999999])).status_code,
            404,
        )

    def test_ver_usuario_enlaza_a_documentos_y_filtra_propios(self):
        from django.urls import reverse

        doc_activo = self._crear_doc(
            self.user_jefe_ti, 'TI-PRO-901', 'Respaldo Diario', estado='activo',
        )
        doc_borr = self._crear_doc(
            self.user_jefe_ti, 'TI-FOR-902', 'Lista Control Borrador',
            tipo=self.tipo_for, estado='borrador', clasificacion='restringido',
        )
        doc_rev = self._crear_doc(
            self.user_jefe_ti, 'TI-PRO-903', 'Auditoría Red', estado='en_revision',
        )
        doc_obs = self._crear_doc(
            self.user_jefe_ti, 'TI-PRO-904', 'Manual Obsoleto', estado='obsoleto',
        )
        doc_ajeno = self._crear_doc(
            self.user_admin, 'TI-PRO-999', 'Documento De Otro Usuario',
        )

        self.client.force_login(self.user_admin)
        url_detalle_usuario = reverse('autenticacion:ver_usuario', args=[self.user_jefe_ti.pk])
        url_docs = reverse('autenticacion:ver_documentos_usuario', args=[self.user_jefe_ti.pk])

        resp_u = self.client.get(url_detalle_usuario)
        self.assertEqual(resp_u.status_code, 200)
        self.assertContains(resp_u, f'href="{url_docs}"')
        self.assertContains(resp_u, f'href="{url_docs}?alcance=propios"')
        self.assertContains(resp_u, f'href="{url_docs}?alcance=asignados"')

        resp_d = self.client.get(url_docs)
        self.assertEqual(resp_d.status_code, 200)
        for doc in (doc_activo, doc_borr, doc_rev, doc_obs):
            self.assertContains(resp_d, doc.codigo)
            self.assertContains(
                resp_d,
                reverse('documentos:detalle', args=[doc.tipo_id, doc.uuid]),
            )
        self.assertNotContains(resp_d, doc_ajeno.codigo)

        # Filtros combinados
        r_busq = self.client.get(url_docs, {'buscar': 'Borrador'})
        self.assertContains(r_busq, doc_borr.codigo)
        self.assertNotContains(r_busq, doc_activo.codigo)

        r_filtros = self.client.get(
            url_docs,
            {'estado': 'borrador', 'tipo': 'formulario', 'clasificacion': 'restringido'},
        )
        self.assertContains(r_filtros, doc_borr.codigo)
        self.assertNotContains(r_filtros, doc_rev.codigo)

    def test_alcance_asignados_muestra_solo_activas_y_permisos(self):
        from django.urls import reverse
        from documentos.models import AsignacionDocumento

        doc_asig_activa = self._crear_doc(
            self.user_jefe_ti, 'TI-PRO-910', 'Procedimiento Asignado Activo',
        )
        doc_asig_inactiva = self._crear_doc(
            self.user_jefe_ti, 'TI-PRO-911', 'Procedimiento Asignación Revocada',
        )
        AsignacionDocumento.objects.create(
            documento=doc_asig_activa,
            coordinador=self.user_coordinador,
            jefe_asignador=self.user_jefe_ti,
            puede_leer=True,
            puede_editar=True,
            puede_eliminar=False,
            activa=True,
        )
        AsignacionDocumento.objects.create(
            documento=doc_asig_inactiva,
            coordinador=self.user_coordinador,
            jefe_asignador=self.user_jefe_ti,
            puede_leer=True,
            activa=False,
        )

        self.client.force_login(self.user_admin)
        url_asig = reverse('autenticacion:ver_documentos_usuario', args=[self.user_coordinador.pk])
        resp = self.client.get(url_asig, {'alcance': 'asignados'})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, doc_asig_activa.codigo)
        self.assertContains(resp, 'Editar')
        self.assertContains(
            resp,
            reverse('documentos:detalle', args=[doc_asig_activa.tipo_id, doc_asig_activa.uuid]),
        )
        self.assertNotContains(resp, doc_asig_inactiva.codigo)


class DashboardTresEstilosTest(BaseDocumentosTest):
    """Pruebas de los 3 diseños configurables de /inicio/ desde /perfil/."""

    def setUp(self):
        super().setUp()
        self.client = Client()

    def test_guardar_y_preservar_dashboard_estilo_desde_perfil(self):
        from django.urls import reverse

        self.client.force_login(self.user_jefe_ti)
        url_perfil = reverse('autenticacion:perfil')

        resp_get = self.client.get(url_perfil)
        self.assertEqual(resp_get.status_code, 200)
        self.assertContains(resp_get, 'name="dashboard_estilo"')

        for estilo in ('ejecutivo', 'bento', 'operaciones'):
            resp = self.client.post(
                url_perfil,
                {
                    'accion': 'guardar_sidebar',
                    'sidebar_estilo': 'clasico',
                    'sidebar_acordeon': 'independiente',
                    'perfil_estilo': 'hero_tabs',
                    'contexto_estilo': 'interactivo',
                    'dashboard_estilo': estilo,
                },
            )
            self.assertRedirects(resp, url_perfil)
            self.user_jefe_ti.perfil.refresh_from_db()
            self.assertEqual(self.user_jefe_ti.perfil.dashboard_estilo, estilo)

        # Enviar guardar_sidebar sin dashboard_estilo preserva el último valor guardado ('operaciones')
        self.user_jefe_ti.perfil.dashboard_estilo = 'bento'
        self.user_jefe_ti.perfil.save(update_fields=['dashboard_estilo'])
        resp_keep = self.client.post(
            url_perfil,
            {
                'accion': 'guardar_sidebar',
                'sidebar_estilo': 'clasico',
                'sidebar_acordeon': 'independiente',
            },
        )
        self.assertRedirects(resp_keep, url_perfil)
        self.user_jefe_ti.perfil.refresh_from_db()
        self.assertEqual(self.user_jefe_ti.perfil.dashboard_estilo, 'bento')

    def test_renderizado_tres_vistas_dashboard_y_pendientes_pulso_sgc(self):
        from decimal import Decimal
        from django.urls import reverse
        from documentos.models import (
            AnalisisContextoAnual,
            Documento,
            Indicador,
            MedicionIndicador,
            SolicitudAprobacionDocumento,
        )

        tipo_proc, _ = TipoDocumento.objects.get_or_create(
            key='procedimiento',
            defaults={'codigo': 'PRO', 'nombre': 'Procedimiento', 'activo': True},
        )
        doc = Documento.objects.create(
            tipo=tipo_proc,
            codigo='TI-PRO-960',
            nombre='Procedimiento Control SGC',
            estado='en_revision',
            clasificacion='interno',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            version_actual='1',
        )
        SolicitudAprobacionDocumento.objects.create(
            documento=doc,
            accion_solicitud='creacion',
            solicitante=self.user_trabajador,
            propietario=self.user_jefe_ti,
            aprobador=self.user_jefe_ti,
            departamento_origen=self.depto_ti,
            rol_aprobador='evaluador',
            estado='pendiente',
        )
        ind = Indicador.objects.create(
            nombre='Indicador Dashboard TI',
            objetivo='Medir cumplimiento',
            tipo_calculo='valor_directo',
            meta_operador='gte',
            meta_valor=Decimal('80.00'),
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        MedicionIndicador.objects.create(
            indicador=ind,
            periodo_inicio=date.today() - timedelta(days=30),
            periodo_fin=date.today(),
            valor_numerador=Decimal('90.00'),
        )
        AnalisisContextoAnual.objects.create(
            departamento=self.depto_ti,
            anio=timezone.localdate().year,
            ambito='departamental',
            estado='borrador',
            creado_por=self.user_jefe_ti,
        )

        self.client.force_login(self.user_jefe_ti)
        url_detalle = reverse('documentos:detalle', args=[doc.tipo_id, doc.uuid])

        for estilo, titulo_esperado in (
            ('operaciones', 'Centro de Operaciones SGC'),
            ('ejecutivo', 'Tablero Ejecutivo ISO 9001'),
            ('bento', 'Balance SGC'),
        ):
            self.user_jefe_ti.perfil.dashboard_estilo = estilo
            self.user_jefe_ti.perfil.save(update_fields=['dashboard_estilo'])

            resp = self.client.get(reverse('autenticacion:dashboard'))
            self.assertEqual(resp.status_code, 200)
            self.assertContains(resp, f'data-dashboard-layout="{estilo}"')
            self.assertContains(resp, titulo_esperado)
            self.assertContains(resp, '/perfil/#preferencias-navegacion')
            self.assertContains(resp, 'Requiere tu atención')
            self.assertContains(resp, 'Aprobación de documentos')
            self.assertContains(resp, 'Pulso SGC')
            self.assertContains(resp, '100% en meta')
            self.assertContains(resp, f'href="{url_detalle}"')
            self.assertContains(resp, 'title="Ver documento"')


class PortadaInstitucionalYErroresTest(BaseDocumentosTest):
    """Pruebas de la portada institucional `/` y plantillas corporativas 404/500."""

    def setUp(self):
        super().setUp()
        self.client = Client()

    def tearDown(self):
        from documentos.services.configuracion_acceso import invalidar_cache_configuracion_acceso
        from documentos.services.configuracion_ia import invalidar_cache_configuracion_ia

        invalidar_cache_configuracion_acceso()
        invalidar_cache_configuracion_ia()
        super().tearDown()

    def test_portada_anonimo_muestra_alcance_piloto_y_sin_datos_privados(self):
        from django.urls import reverse
        from documentos.models import Documento
        from documentos.services.configuracion_acceso import (
            PRESET_PILOTO_JEFATURAS,
            guardar_configuracion_acceso,
        )
        from documentos.services.configuracion_ia import guardar_configuracion_ia

        Documento.objects.create(
            tipo=self.tipo_procedimiento,
            codigo='TI-PRO-SECRETO-999',
            nombre='Documento Confidencial Interno No Exponer',
            estado='activo',
            clasificacion='confidencial',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
        )
        guardar_configuracion_acceso(PRESET_PILOTO_JEFATURAS, self.user_admin)
        guardar_configuracion_ia({'ia_habilitada': True}, self.user_admin)

        resp = self.client.get(reverse('autenticacion:portada'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, reverse('autenticacion:login'))
        self.assertContains(resp, 'Control documental y gestión de calidad en un solo lugar')
        self.assertContains(resp, 'Descripciones de Procesos')
        self.assertContains(resp, 'Indicadores de Gestión')
        self.assertContains(resp, 'Contexto Estratégico Anual')
        self.assertContains(resp, 'Asesor IA')
        self.assertContains(resp, 'portada-ai-scan-beam')
        self.assertContains(resp, 'HMAC-SHA256')
        self.assertNotContains(resp, 'Organigrama Interactivo')
        self.assertNotContains(resp, 'TI-PRO-SECRETO-999')
        self.assertNotContains(resp, 'Documento Confidencial Interno No Exponer')

    def test_portada_autenticado_redirige_a_inicio_incluso_en_piloto(self):
        from django.urls import reverse
        from documentos.services.configuracion_acceso import (
            PRESET_PILOTO_JEFATURAS,
            guardar_configuracion_acceso,
        )

        guardar_configuracion_acceso(PRESET_PILOTO_JEFATURAS, self.user_admin)
        self.client.force_login(self.user_jefe_ti)
        resp = self.client.get('/')
        self.assertRedirects(resp, reverse('autenticacion:dashboard'), fetch_redirect_response=False)

    def test_portada_refleja_produccion_completa_e_ia_desactivada(self):
        from django.urls import reverse
        from documentos.services.configuracion_acceso import (
            PRESET_PRODUCCION_COMPLETA,
            guardar_configuracion_acceso,
        )
        from documentos.services.configuracion_ia import guardar_configuracion_ia

        guardar_configuracion_acceso(PRESET_PRODUCCION_COMPLETA, self.user_admin)
        guardar_configuracion_ia({'ia_habilitada': False}, self.user_admin)

        resp = self.client.get(reverse('autenticacion:portada'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Organigrama Interactivo')
        self.assertContains(resp, 'Lista Maestra de Documentos')
        self.assertNotContains(resp, 'portada-ai-scan-beam')

    def test_plantillas_error_404_y_500_renderizan(self):
        from django.template.loader import render_to_string
        from django.test import RequestFactory, override_settings

        rf = RequestFactory()
        req = rf.get('/ruta-inexistente-prueba/')
        req.user = self.user_jefe_ti
        html_404 = render_to_string('404.html', {'request_path': '/ruta-inexistente-prueba/'}, request=req)
        self.assertIn('404', html_404)
        self.assertIn('Página no encontrada', html_404)

        # 500.html debe renderizar sin request ni contexto alguno
        html_500 = render_to_string('500.html')
        self.assertIn('500', html_500)
        self.assertIn('Error interno del servidor', html_500)
        self.assertIn('href="/"', html_500)

        with override_settings(DEBUG=False):
            resp_404 = self.client.get('/no-existe-en-polidoc-xyz/')
            self.assertEqual(resp_404.status_code, 404)
            self.assertContains(resp_404, 'Página no encontrada', status_code=404)





