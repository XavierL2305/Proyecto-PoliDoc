"""Tests del filtro de auditoría por checkboxes (multi-selección)."""
import json
from datetime import datetime
from io import BytesIO
from unittest.mock import patch

from django.test import Client, override_settings
from django.urls import reverse
from pypdf import PdfReader

from tests_base import BaseDocumentosTest

from auditoria.services import ACCIONES_ACCESO_AUDITORIA, obtener_logs
from documentos.models import Formato, SolicitudAccesoDocumento


class _Cursor:
    def __init__(self, docs=None):
        self._docs = list(docs or [])

    def sort(self, *args, **kwargs):
        return self

    def limit(self, *args, **kwargs):
        return self

    def __iter__(self):
        return iter(self._docs)


class _Coleccion:
    def __init__(self, docs=None):
        self.ultima_query = None
        self._docs = list(docs or [])

    def find(self, query):
        self.ultima_query = query
        return _Cursor(self._docs)

    def find_one(self, query):
        log_id = (query or {}).get('log_id')
        for doc in self._docs:
            if doc.get('log_id') == log_id:
                return doc
        return None


class _FakeDB:
    def __init__(self, docs=None):
        self.audit_logs = _Coleccion(docs)

    def command(self, *args, **kwargs):
        return {'ok': 1}


class ObtenerLogsMultiTest(BaseDocumentosTest):
    def test_lista_usa_in(self):
        db = _FakeDB()
        with patch('auditoria.services.get_mongo_client', return_value=db):
            obtener_logs(
                accion_tipo=['creacion', 'edicion'],
                accion_categoria=['documento', 'seguridad'],
            )
        self.assertEqual(
            db.audit_logs.ultima_query['accion.tipo'],
            {'$in': ['creacion', 'edicion']},
        )
        self.assertEqual(
            db.audit_logs.ultima_query['accion.categoria'],
            {'$in': ['documento', 'seguridad']},
        )

    def test_un_valor_usa_igualdad(self):
        db = _FakeDB()
        with patch('auditoria.services.get_mongo_client', return_value=db):
            obtener_logs(accion_tipo='creacion', accion_categoria='documento')
        self.assertEqual(db.audit_logs.ultima_query['accion.tipo'], 'creacion')
        self.assertEqual(db.audit_logs.ultima_query['accion.categoria'], 'documento')

    def test_sin_filtros_no_agrega_condiciones(self):
        db = _FakeDB()
        with patch('auditoria.services.get_mongo_client', return_value=db):
            obtener_logs(usuario='admin01')
        self.assertNotIn('accion.tipo', db.audit_logs.ultima_query)
        self.assertNotIn('accion.categoria', db.audit_logs.ultima_query)

    def test_accesos_expande_todas_las_acciones_de_acceso(self):
        for filtro in ('accesos', ['accesos']):
            db = _FakeDB()
            with patch('auditoria.services.get_mongo_client', return_value=db):
                obtener_logs(accion_tipo=filtro)
            self.assertEqual(
                db.audit_logs.ultima_query['accion.tipo'],
                {'$in': list(ACCIONES_ACCESO_AUDITORIA)},
            )

    def test_accesos_combinado_con_otro_tipo_sin_duplicados(self):
        db = _FakeDB()
        with patch('auditoria.services.get_mongo_client', return_value=db):
            obtener_logs(accion_tipo=['accesos', 'login', 'organigrama_acceso_otorgado'])
        esperado = list(ACCIONES_ACCESO_AUDITORIA) + ['login']
        self.assertEqual(
            db.audit_logs.ultima_query['accion.tipo'],
            {'$in': esperado},
        )


@override_settings(ALLOWED_HOSTS=['testserver'])
class VistaAuditoriaMultiTest(BaseDocumentosTest):
    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.user_admin)
        self._mongo = patch(
            'auditoria.services.get_mongo_client', return_value=_FakeDB(),
        )
        self._mongo.start()
        self.addCleanup(self._mongo.stop)

    def test_getlist_accion_y_categoria(self):
        resp = self.client.get(reverse('documentos:auditoria_lista'), {
            'accion_tipo': ['creacion', 'edicion'],
            'accion_categoria': ['documento'],
        })
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['accion_tipo'], ['creacion', 'edicion'])
        self.assertEqual(resp.context['accion_categoria'], ['documento'])

    def test_render_checkboxes_marcados(self):
        resp = self.client.get(reverse('documentos:auditoria_lista'), {
            'accion_tipo': ['creacion', 'edicion'],
        })
        html = resp.content.decode()
        self.assertIn('type="checkbox"', html)
        self.assertIn('name="accion_tipo"', html)
        self.assertIn('name="accion_categoria"', html)
        # Ya no hay un <select> de tipo de acción.
        self.assertNotIn('name="accion_tipo" class="form-input"', html)

    def test_pdf_recibe_multiseleccion(self):
        with patch('auditoria.services.obtener_logs', return_value=[]) as mock:
            resp = self.client.get(
                reverse('documentos:auditoria_reporte_pdf'),
                {'tipo': 'registro', 'accion_tipo': ['creacion', 'edicion']},
            )
        # Puede responder PDF (200), o redirigir si falta reportlab.
        self.assertIn(resp.status_code, (200, 302))
        if mock.called:
            _, kwargs = mock.call_args
            self.assertEqual(kwargs.get('accion_tipo'), ['creacion', 'edicion'])

    def test_pdf_footer_incluye_huella_y_total_paginas(self):
        from datetime import datetime
        from io import BytesIO
        from pypdf import PdfReader

        logs_fake = [
            {
                'log_id': f'LOG-2026-000{i}',
                'timestamp': datetime(2026, 11, 23, 12, 0),
                'usuario': {'username': 'admin01', 'nombre_completo': 'Admin'},
                'accion': {'tipo': 'login', 'categoria': 'autenticacion'},
                'recurso': {'nombre': 'POLIDOC'},
                'contexto': {'ip_address': '127.0.0.1'},
                'resultado': {'exitoso': True},
            }
            for i in range(1, 35)
        ]
        with patch('auditoria.services.obtener_logs', return_value=logs_fake):
            resp = self.client.get(
                reverse('documentos:auditoria_reporte_pdf'),
                {'tipo': 'registro'},
                REMOTE_ADDR='15.15.1.88',
            )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')

        pdf_bytes = b''.join(resp.streaming_content)
        reader = PdfReader(BytesIO(pdf_bytes))
        total_paginas = len(reader.pages)
        self.assertGreaterEqual(total_paginas, 2)
        texto_p1 = reader.pages[0].extract_text() or ''
        self.assertIn('IP de origen:', texto_p1)
        self.assertIn('15.15.1.88', texto_p1)
        for idx, page in enumerate(reader.pages, start=1):
            texto = page.extract_text() or ''
            self.assertIn(f'Página {idx} de {total_paginas}', texto)
            self.assertIn('SGC-RPT-AUD-', texto)
            self.assertIn('Huella: ', texto)
            self.assertNotIn('de ?', texto)

    def test_checkbox_accesos_render_y_propagacion_enlaces(self):
        logs_fake = [
            {
                'log_id': f'LOG-2026-00{i:02d}',
                'timestamp': datetime(2026, 12, 4, 10, i % 60),
                'usuario': {'username': 'admin01', 'nombre_completo': 'Admin Test'},
                'accion': {'tipo': 'organigrama_acceso_otorgado', 'categoria': 'documento'},
                'recurso': {'nombre': 'Organigrama'},
                'detalles': {'usuario_id': self.user_coordinador.id, 'username': 'coord01', 'nivel': 'editar'},
                'contexto': {'ip_address': '127.0.0.1'},
                'resultado': {'exitoso': True},
            }
            for i in range(1, 28)
        ]
        db = _FakeDB(docs=logs_fake)
        with patch('auditoria.services.get_mongo_client', return_value=db):
            resp = self.client.get(reverse('documentos:auditoria_lista'), {
                'accion_tipo': ['accesos'],
            })
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            db.audit_logs.ultima_query['accion.tipo'],
            {'$in': list(ACCIONES_ACCESO_AUDITORIA)},
        )
        html = resp.content.decode()
        self.assertIn('value="accesos"', html)
        self.assertIn('Accesos', html)
        self.assertIn('&accion_tipo=accesos', html)
        self.assertIn('?pagina=2', html)

    def test_tabla_muestra_vista_y_beneficiario_incluyendo_historicos(self):
        logs_fake = [
            {
                'log_id': 'LOG-2026-ACC-01',
                'timestamp': datetime(2026, 12, 4, 10, 0),
                'usuario': {'username': 'admin01', 'nombre_completo': 'Admin Test'},
                'accion': {'tipo': 'organigrama_acceso_otorgado', 'categoria': 'documento'},
                'recurso': {'tipo': 'organigrama', 'codigo': 'ORG', 'nombre': 'Organigrama'},
                'detalles': {
                    'usuario_id': self.user_coordinador.id,
                    'username': self.user_coordinador.username,
                    'usuario_nombre': 'Coord Test',
                    'nivel': 'editar',
                },
                'contexto': {'ip_address': '10.0.0.1'},
                'resultado': {'exitoso': True},
            },
            {
                # Log histórico sin username ni usuario_nombre en detalles.
                'log_id': 'LOG-2026-ACC-02',
                'timestamp': datetime(2026, 12, 4, 10, 5),
                'usuario': {'username': 'admin01', 'nombre_completo': 'Admin Test'},
                'accion': {'tipo': 'minuta_acceso', 'categoria': 'documento'},
                'recurso': {'tipo': 'minuta', 'codigo': 'SGC-FOR-009', 'nombre': 'Minuta de reunión'},
                'detalles': {
                    'usuario_id': self.user_trabajador.id,
                    'nivel': 'ver',
                },
                'contexto': {'ip_address': '10.0.0.1'},
                'resultado': {'exitoso': True},
            },
        ]
        db = _FakeDB(docs=logs_fake)
        with patch('auditoria.services.get_mongo_client', return_value=db):
            resp = self.client.get(reverse('documentos:auditoria_lista'), {
                'accion_tipo': ['accesos'],
            })
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode()
        self.assertIn('Acceso otorgado (Organigrama)', html)
        self.assertIn('Coord Test (coord01)', html)
        self.assertIn('Acceso otorgado (Minutas)', html)
        self.assertIn('Minuta de reunión', html)
        self.assertIn('Trab Test (trab01)', html)

    def test_detalle_muestra_datos_de_acceso(self):
        log_fake = {
            'log_id': 'LOG-2026-DET-01',
            'correlation_id': 'CORR-01',
            'timestamp': datetime(2026, 12, 4, 11, 0),
            'usuario': {
                'username': 'admin01',
                'nombre_completo': 'Admin Test',
                'rol': 'administrador',
                'departamento': 'GG',
            },
            'accion': {
                'tipo': 'minuta_acceso',
                'categoria': 'documento',
                'descripcion': 'Acceso otorgado (Minutas)',
            },
            'recurso': {
                'tipo': 'minuta',
                'codigo': 'SGC-FOR-009',
                'nombre': 'Minuta de reunión',
            },
            'detalles': {
                'usuario_id': self.user_trabajador.id,
                'nivel': 'ver',
            },
            'contexto': {'sistema': 'POLIDOC', 'ip_address': '10.0.0.1', 'user_agent': 'Test'},
            'resultado': {'exitoso': True, 'mensaje': 'minuta_acceso'},
            'integridad': {'hash': 'sha256:abc'},
        }
        db = _FakeDB(docs=[log_fake])
        with patch('auditoria.services.get_mongo_client', return_value=db):
            resp = self.client.get(
                reverse('documentos:auditoria_detalle', kwargs={'log_id': 'LOG-2026-DET-01'}),
            )
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode()
        self.assertIn('Detalle de Acceso', html)
        self.assertIn('Otorgado / Aprobado por', html)
        self.assertIn('Trab Test', html)
        self.assertIn('trab01', html)
        self.assertIn('ver', html)

    def test_pdf_genera_con_logs_de_acceso_y_caracteres_especiales(self):
        logs_fake = [
            {
                'log_id': 'LOG-2026-PDF-01',
                'timestamp': datetime(2026, 12, 4, 12, 0),
                'usuario': {'username': 'admin01', 'nombre_completo': 'Admin & Co'},
                'accion': {'tipo': 'organigrama_acceso_otorgado', 'categoria': 'documento'},
                'recurso': {'tipo': 'organigrama', 'codigo': 'ORG', 'nombre': 'Organigrama'},
                'detalles': {
                    'usuario_id': self.user_coordinador.id,
                    'username': 'coord01',
                    'usuario_nombre': 'Coord & Test',
                    'nivel': 'editar',
                },
                'contexto': {'ip_address': '127.0.0.1'},
                'resultado': {'exitoso': True},
                'integridad': {'hash': 'sha256:12345678'},
            }
        ]
        with patch('auditoria.services.obtener_logs', return_value=logs_fake) as mock_logs:
            resp = self.client.get(
                reverse('documentos:auditoria_reporte_pdf'),
                {'tipo': 'registro', 'accion_tipo': ['accesos']},
            )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')
        _, kwargs = mock_logs.call_args
        self.assertEqual(kwargs.get('accion_tipo'), ['accesos'])
        pdf_bytes = b''.join(resp.streaming_content)
        reader = PdfReader(BytesIO(pdf_bytes))
        texto = reader.pages[0].extract_text() or ''
        self.assertIn('Accesos', texto)
        self.assertIn('Coord', texto)


@override_settings(ALLOWED_HOSTS=['testserver'])
class AuditoriaAccesosPayloadTest(BaseDocumentosTest):
    def setUp(self):
        super().setUp()
        self.client = Client()

    def test_organigrama_otorgar_y_revocar_auditan_beneficiario(self):
        self.client.force_login(self.user_admin)
        with patch('documentos.views_organigrama.registrar_log_iso') as mock_audit:
            r_grant = self.client.post(
                reverse('documentos:organigrama_accesos'),
                {'usuario_id': self.user_coordinador.id},
            )
        self.assertEqual(r_grant.status_code, 302)
        mock_audit.assert_called_once()
        kw = mock_audit.call_args.kwargs
        self.assertEqual(kw['accion_tipo'], 'organigrama_acceso_otorgado')
        self.assertEqual(kw['detalles']['usuario_id'], self.user_coordinador.id)
        self.assertEqual(kw['detalles']['username'], self.user_coordinador.username)
        self.assertEqual(kw['detalles']['usuario_nombre'], 'Coord Test')
        self.assertEqual(kw['detalles']['nivel'], 'editar')

        with patch('documentos.views_organigrama.registrar_log_iso') as mock_rev:
            r_rev = self.client.post(
                reverse('documentos:organigrama_acceso_revocar', args=[self.user_coordinador.id]),
            )
        self.assertEqual(r_rev.status_code, 302)
        mock_rev.assert_called_once()
        kw_rev = mock_rev.call_args.kwargs
        self.assertEqual(kw_rev['accion_tipo'], 'organigrama_acceso_revocado')
        self.assertEqual(kw_rev['detalles']['usuario_id'], self.user_coordinador.id)
        self.assertEqual(kw_rev['detalles']['username'], self.user_coordinador.username)
        self.assertEqual(kw_rev['detalles']['usuario_nombre'], 'Coord Test')

    def test_minutas_otorgar_y_revocar_auditan_beneficiario(self):
        Formato.objects.get_or_create(
            codigo='SGC-FOR-009',
            defaults={'nombre': 'Minuta de reunión', 'activo': True},
        )
        self.client.force_login(self.user_admin)
        with patch('auditoria.services.registrar_log_iso') as mock_audit:
            r_grant = self.client.post(
                reverse('documentos:minuta_acceso'),
                {'usuario_id': self.user_trabajador.id, 'nivel': 'ver'},
            )
        self.assertEqual(r_grant.status_code, 302)
        mock_audit.assert_called_once()
        kw = mock_audit.call_args.kwargs
        self.assertEqual(kw['accion_tipo'], 'minuta_acceso')
        self.assertEqual(kw['detalles']['usuario_id'], self.user_trabajador.id)
        self.assertEqual(kw['detalles']['username'], self.user_trabajador.username)
        self.assertEqual(kw['detalles']['usuario_nombre'], 'Trab Test')
        self.assertEqual(kw['detalles']['nivel'], 'ver')

        with patch('auditoria.services.registrar_log_iso') as mock_rev:
            r_rev = self.client.post(
                reverse('documentos:minuta_revocar', args=[self.user_trabajador.id]),
            )
        self.assertEqual(r_rev.status_code, 302)
        mock_rev.assert_called_once()
        kw_rev = mock_rev.call_args.kwargs
        self.assertEqual(kw_rev['accion_tipo'], 'minuta_acceso_revocado')
        self.assertEqual(kw_rev['detalles']['usuario_id'], self.user_trabajador.id)
        self.assertEqual(kw_rev['detalles']['username'], self.user_trabajador.username)
        self.assertEqual(kw_rev['detalles']['usuario_nombre'], 'Trab Test')

    def test_responder_solicitud_acceso_audita_evento(self):
        solicitud = SolicitudAccesoDocumento.objects.create(
            documento=self.doc_th,
            solicitante=self.user_jefe_ti,
            jefe_destino=self.user_jefe_th,
            departamento_destino=self.depto_th,
        )
        self.client.force_login(self.user_jefe_th)
        with patch('auditoria.services.registrar_log_iso') as mock_audit:
            resp = self.client.post(
                reverse('documentos:api_responder_solicitud_acceso', args=[solicitud.id]),
                data=json.dumps({'accion': 'aprobar', 'observaciones': 'Autorizado'}),
                content_type='application/json',
            )
        self.assertEqual(resp.status_code, 200)
        mock_audit.assert_called_once()
        kw = mock_audit.call_args.kwargs
        self.assertEqual(kw['accion_tipo'], 'acceso_documento_aprobado')
        self.assertEqual(kw['detalles']['usuario_id'], self.user_jefe_ti.id)
        self.assertEqual(kw['detalles']['username'], self.user_jefe_ti.username)
        self.assertEqual(kw['detalles']['usuario_nombre'], 'Jefe TI')
        self.assertEqual(kw['detalles']['observaciones'], 'Autorizado')
