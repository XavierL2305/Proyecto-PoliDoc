"""Tests del módulo de Empresas, mapa del organigrama y tablero interactivo de asignación."""
import importlib
import json
from unittest.mock import MagicMock, patch

from django import forms
from django.apps import apps as django_apps
from django.db import migrations
from django.test import Client
from django.urls import reverse

from tests_base import BaseDocumentosTest, MONGO_PATCH_TARGET

from documentos.cache_utils import (
    departamentos_activos,
    empresas_activas,
    invalidar_departamentos,
    invalidar_empresas,
)
from documentos.models import Departamento, Empresa
from documentos.services.empresas import EMPRESAS_OFICIALES, MAPA_EMPRESA_POR_DEPTO


def _payload_desde_form(form, overrides=None):
    """Construye un diccionario POST válido a partir del estado inicial de un Form."""
    data = {}
    for name, field in form.fields.items():
        val = form[name].value()
        if isinstance(field, forms.BooleanField):
            if val:
                data[name] = 'on'
        elif val is not None:
            data[name] = str(val)
    if overrides:
        for key, val in overrides.items():
            if val is None or val is False:
                data.pop(key, None)
            elif val is True:
                data[key] = 'on'
            else:
                data[key] = str(val)
    return data


class EmpresasOrganigramaSeedTest(BaseDocumentosTest):
    """Verifica la semilla de Empresas desde SGC-ORG-001 y la idempotencia de 0082."""

    def setUp(self):
        super().setUp()
        self._mongo = patch(MONGO_PATCH_TARGET, return_value=MagicMock())
        self._mongo.start()
        self.addCleanup(self._mongo.stop)
        self.addCleanup(invalidar_empresas)
        self.addCleanup(invalidar_departamentos)

    def test_migracion_0082_creo_cinco_empresas_y_mapa_cubre_todos_los_codigos(self):
        empresas = Empresa.objects.filter(activo=True)
        self.assertEqual(empresas.count(), 5)
        self.assertEqual(
            set(empresas.values_list('codigo', flat=True)),
            {'CORP', 'PTCA', 'PTH', 'FP', 'FS'},
        )
        self.assertEqual(len(EMPRESAS_OFICIALES), 5)

        corp = Empresa.objects.get(codigo='CORP')
        self.assertTrue(corp.es_corporativo)
        self.assertFalse(Empresa.objects.filter(es_corporativo=True).exclude(id=corp.id).exists())

        codigos_oficiales = {cod for cod, _ in Departamento.CODIGOS_DEPTO}
        self.assertEqual(set(MAPA_EMPRESA_POR_DEPTO.keys()), codigos_oficiales)

        conteos = {}
        for emp_cod in MAPA_EMPRESA_POR_DEPTO.values():
            conteos[emp_cod] = conteos.get(emp_cod, 0) + 1
        self.assertEqual(
            conteos,
            {'CORP': 6, 'PTCA': 2, 'PTH': 27, 'FP': 1, 'FS': 2},
        )
        self.assertEqual(sum(conteos.values()), 38)

    def test_migracion_0082_runpython_es_idempotente_y_respeta_asignacion_previa(self):
        mig_mod = importlib.import_module(
            'documentos.migrations.0082_poblar_empresas_y_asignar_departamentos',
        )
        run_py = next(
            op for op in mig_mod.Migration.operations
            if isinstance(op, migrations.RunPython)
        )

        emp_fs = Empresa.objects.get(codigo='FS')
        emp_pth = Empresa.objects.get(codigo='PTH')
        emp_corp = Empresa.objects.get(codigo='CORP')

        # Simular un departamento ya asignado manualmente y otros huérfanos
        self.depto_th.empresa = emp_fs
        self.depto_th.save(update_fields=['empresa'])
        self.assertIsNone(self.depto_ti.empresa_id)
        self.assertIsNone(self.depto_gg.empresa_id)

        run_py.code(django_apps, None)

        self.depto_ti.refresh_from_db()
        self.depto_gg.refresh_from_db()
        self.depto_th.refresh_from_db()
        self.assertEqual(self.depto_ti.empresa_id, emp_pth.id)
        self.assertEqual(self.depto_gg.empresa_id, emp_corp.id)
        self.assertEqual(self.depto_th.empresa_id, emp_fs.id)

        # Segunda ejecución es completamente idempotente
        run_py.code(django_apps, None)
        self.assertEqual(Empresa.objects.count(), 5)


class EmpresasCRUDyTableroTest(BaseDocumentosTest):
    """Pruebas de permisos, CRUD, bloqueo de desactivación y API Drag & Drop / Móvil."""

    def setUp(self):
        super().setUp()
        self._mongo = patch(MONGO_PATCH_TARGET, return_value=MagicMock())
        self._mongo.start()
        self.addCleanup(self._mongo.stop)
        self.addCleanup(invalidar_empresas)
        self.addCleanup(invalidar_departamentos)
        self.client = Client()

    def test_permisos_solo_admin_crud_tablero_y_api_mover(self):
        emp_fs = Empresa.objects.get(codigo='FS')
        urls_admin_html = [
            reverse('documentos:empresas_lista'),
            reverse('documentos:empresa_crear'),
            reverse('documentos:empresa_editar', args=[emp_fs.id]),
        ]

        # Usuario no autenticado -> login
        for url in urls_admin_html:
            r_anon = self.client.get(url)
            self.assertEqual(r_anon.status_code, 302)
            self.assertIn('/login', r_anon.url.lower())

        # Roles no administradores bloqueados
        for usr in (
            self.user_jefe_ti,
            self.user_jefe_gg,
            self.user_coordinador,
            self.user_trabajador,
        ):
            self.client.force_login(usr)
            r_home = self.client.get(reverse('documentos:mis_documentos'))
            self.assertNotContains(r_home, reverse('documentos:empresas_lista'))

            for url in urls_admin_html:
                r = self.client.get(url)
                self.assertRedirects(
                    r, reverse('documentos:configuracion'), fetch_redirect_response=False,
                )

            r_estado = self.client.post(
                reverse('documentos:empresa_cambiar_estado', args=[emp_fs.id]),
            )
            self.assertRedirects(
                r_estado, reverse('documentos:configuracion'), fetch_redirect_response=False,
            )

            r_api = self.client.post(
                reverse('documentos:api_empresa_mover_departamento'),
                data=json.dumps({'departamento_id': self.depto_ti.id, 'empresa_id': emp_fs.id}),
                content_type='application/json',
            )
            self.assertEqual(r_api.status_code, 403)

        # Administrador accede al tablero y ve controles esperados
        self.client.force_login(self.user_admin)
        r_cfg = self.client.get(reverse('documentos:configuracion'))
        self.assertEqual(r_cfg.status_code, 200)
        self.assertContains(r_cfg, reverse('documentos:empresas_lista'))

        r_board = self.client.get(reverse('documentos:empresas_lista'))
        self.assertEqual(r_board.status_code, 200)
        for key in (
            'columnas',
            'departamentos_huerfanos',
            'empresas_inactivas',
            'total_empresas',
            'total_departamentos',
            'empresas_catalogo',
            'url_mover_api',
        ):
            self.assertIn(key, r_board.context)
        self.assertContains(r_board, 'id="emp-orphan-tray"')
        self.assertContains(r_board, 'id="emp-move-modal"')
        self.assertContains(r_board, 'id="emp-board-search"')
        self.assertContains(r_board, 'Departamentos sin empresa asignada')

    def test_crud_empresas_validaciones_y_bloqueo_desactivacion_con_deptos(self):
        self.client.force_login(self.user_admin)
        url_crear = reverse('documentos:empresa_crear')

        # Color hex inválido
        r_bad_color = self.client.post(url_crear, {
            'codigo': 'HOLD',
            'nombre': 'Holding Test',
            'color': '#FFF',
            'orden': '6',
            'activo': 'on',
        })
        self.assertEqual(r_bad_color.status_code, 200)
        self.assertTrue(r_bad_color.context['form'].errors.get('color'))
        self.assertFalse(Empresa.objects.filter(codigo='HOLD').exists())

        # Código inválido (muy corto / con espacios)
        r_bad_code = self.client.post(url_crear, {
            'codigo': 'A B',
            'nombre': 'Invalida',
            'color': '#0F766E',
            'orden': '6',
            'activo': 'on',
        })
        self.assertEqual(r_bad_code.status_code, 200)
        self.assertTrue(r_bad_code.context['form'].errors.get('codigo'))

        # Código duplicado (case-insensitive)
        r_dup = self.client.post(url_crear, {
            'codigo': 'fs',
            'nombre': 'Fuente Duplicada',
            'color': '#0F766E',
            'orden': '6',
            'activo': 'on',
        })
        self.assertEqual(r_dup.status_code, 200)
        self.assertTrue(r_dup.context['form'].errors.get('codigo'))
        self.assertEqual(Empresa.objects.filter(codigo__iexact='FS').count(), 1)

        # Alta válida
        r_ok = self.client.post(url_crear, {
            'codigo': 'NEWCO',
            'nombre': 'Nueva Empresa Test',
            'color': '#0F766E',
            'orden': '10',
            'activo': 'on',
        })
        self.assertRedirects(r_ok, reverse('documentos:empresas_lista'))
        newco = Empresa.objects.get(codigo='NEWCO')
        self.assertTrue(any(e.id == newco.id for e in empresas_activas()))

        # Edición válida
        r_edit_get = self.client.get(reverse('documentos:empresa_editar', args=[newco.id]))
        self.assertEqual(r_edit_get.status_code, 200)
        payload_edit = _payload_desde_form(
            r_edit_get.context['form'],
            overrides={'nombre': 'Nueva Empresa Editada'},
        )
        r_edit_post = self.client.post(
            reverse('documentos:empresa_editar', args=[newco.id]),
            payload_edit,
        )
        self.assertRedirects(r_edit_post, reverse('documentos:empresas_lista'))
        newco.refresh_from_db()
        self.assertEqual(newco.nombre, 'Nueva Empresa Editada')

        # Asignar departamento activo a NEWCO -> bloquear desactivación por botón y por form
        self.depto_ti.empresa = newco
        self.depto_ti.save(update_fields=['empresa'])

        r_block_btn = self.client.post(
            reverse('documentos:empresa_cambiar_estado', args=[newco.id]),
        )
        self.assertRedirects(r_block_btn, reverse('documentos:empresas_lista'))
        newco.refresh_from_db()
        self.assertTrue(newco.activo)

        r_edit_block_get = self.client.get(reverse('documentos:empresa_editar', args=[newco.id]))
        payload_off = _payload_desde_form(
            r_edit_block_get.context['form'],
            overrides={'activo': False},
        )
        r_block_form = self.client.post(
            reverse('documentos:empresa_editar', args=[newco.id]),
            payload_off,
        )
        self.assertEqual(r_block_form.status_code, 200)
        self.assertTrue(r_block_form.context['form'].errors)
        newco.refresh_from_db()
        self.assertTrue(newco.activo)

        # Tras retirar el departamento, se puede desactivar y volver a reactivar
        self.depto_ti.empresa = None
        self.depto_ti.save(update_fields=['empresa'])

        r_off = self.client.post(reverse('documentos:empresa_cambiar_estado', args=[newco.id]))
        self.assertRedirects(r_off, reverse('documentos:empresas_lista'))
        newco.refresh_from_db()
        self.assertFalse(newco.activo)

        r_on = self.client.post(reverse('documentos:empresa_cambiar_estado', args=[newco.id]))
        self.assertRedirects(r_on, reverse('documentos:empresas_lista'))
        newco.refresh_from_db()
        self.assertTrue(newco.activo)

    def test_api_mover_departamento_validaciones_cache_y_auditoria(self):
        self.client.force_login(self.user_admin)
        url_api = reverse('documentos:api_empresa_mover_departamento')
        emp_fs = Empresa.objects.get(codigo='FS')
        emp_pth = Empresa.objects.get(codigo='PTH')
        emp_inactiva = Empresa.objects.create(
            codigo='INAC',
            nombre='Empresa Inactiva',
            color='#64748B',
            orden=99,
            activo=False,
        )

        # Calentar caché antes del movimiento para validar invalidación
        self.assertTrue(
            any(d.id == self.depto_ti.id and d.empresa_id is None for d in departamentos_activos()),
        )

        # JSON inválido / IDs inexistentes / empresa inactiva
        r_bad_json = self.client.post(url_api, data='no-json', content_type='application/json')
        self.assertEqual(r_bad_json.status_code, 400)

        r_no_depto = self.client.post(
            url_api,
            data=json.dumps({'departamento_id': 999999, 'empresa_id': emp_fs.id}),
            content_type='application/json',
        )
        self.assertIn(r_no_depto.status_code, (400, 404))

        r_no_emp = self.client.post(
            url_api,
            data=json.dumps({'departamento_id': self.depto_ti.id, 'empresa_id': 999999}),
            content_type='application/json',
        )
        self.assertIn(r_no_emp.status_code, (400, 404))

        r_emp_off = self.client.post(
            url_api,
            data=json.dumps({'departamento_id': self.depto_ti.id, 'empresa_id': emp_inactiva.id}),
            content_type='application/json',
        )
        self.assertEqual(r_emp_off.status_code, 400)
        self.depto_ti.refresh_from_db()
        self.assertIsNone(self.depto_ti.empresa_id)

        # Mover a FS (registra auditoría e invalida caché de departamentos)
        with patch('documentos.views_empresas.registrar_log_iso') as mock_audit:
            r_to_fs = self.client.post(
                url_api,
                data=json.dumps({'departamento_id': self.depto_ti.id, 'empresa_id': emp_fs.id}),
                content_type='application/json',
            )
        self.assertEqual(r_to_fs.status_code, 200)
        self.assertTrue(r_to_fs.json().get('ok'))
        mock_audit.assert_called_once()
        self.depto_ti.refresh_from_db()
        self.assertEqual(self.depto_ti.empresa_id, emp_fs.id)
        self.assertEqual(
            [d.empresa_id for d in departamentos_activos() if d.id == self.depto_ti.id],
            [emp_fs.id],
        )

        # Mover entre empresas (FS -> PTH)
        with patch('documentos.views_empresas.registrar_log_iso') as mock_audit2:
            r_to_pth = self.client.post(
                url_api,
                data=json.dumps({'departamento_id': self.depto_ti.id, 'empresa_id': emp_pth.id}),
                content_type='application/json',
            )
        self.assertEqual(r_to_pth.status_code, 200)
        mock_audit2.assert_called_once()
        self.depto_ti.refresh_from_db()
        self.assertEqual(self.depto_ti.empresa_id, emp_pth.id)

        # Devolver a bandeja de huérfanos (empresa_id = None)
        with patch('documentos.views_empresas.registrar_log_iso'):
            r_to_orphan = self.client.post(
                url_api,
                data=json.dumps({'departamento_id': self.depto_ti.id, 'empresa_id': None}),
                content_type='application/json',
            )
        self.assertEqual(r_to_orphan.status_code, 200)
        self.depto_ti.refresh_from_db()
        self.assertIsNone(self.depto_ti.empresa_id)

        r_board = self.client.get(reverse('documentos:empresas_lista'))
        orphan_ids = [d.id for d in r_board.context['departamentos_huerfanos']]
        self.assertIn(self.depto_ti.id, orphan_ids)

    def test_departamento_form_y_lista_permiten_asignar_y_limpiar_empresa(self):
        self.client.force_login(self.user_admin)
        emp_pth = Empresa.objects.get(codigo='PTH')

        r_lista_inicial = self.client.get(reverse('documentos:departamentos_lista'))
        self.assertEqual(r_lista_inicial.status_code, 200)
        self.assertContains(r_lista_inicial, 'Empresa')
        self.assertContains(r_lista_inicial, 'Sin empresa')

        url_edit = reverse('documentos:departamento_editar', args=[self.depto_ti.id])
        r_form_get = self.client.get(url_edit)
        self.assertEqual(r_form_get.status_code, 200)
        self.assertIn('empresa', r_form_get.context['form'].fields)

        payload_set = _payload_desde_form(
            r_form_get.context['form'],
            overrides={'empresa': str(emp_pth.id)},
        )
        r_post_set = self.client.post(url_edit, payload_set)
        self.assertRedirects(r_post_set, reverse('documentos:departamentos_lista'))
        self.depto_ti.refresh_from_db()
        self.assertEqual(self.depto_ti.empresa_id, emp_pth.id)

        r_lista_asignada = self.client.get(reverse('documentos:departamentos_lista'))
        self.assertContains(r_lista_asignada, emp_pth.codigo)

        # Limpiar empresa -> vuelve a quedar huérfano (None)
        r_form_get2 = self.client.get(url_edit)
        payload_clear = _payload_desde_form(
            r_form_get2.context['form'],
            overrides={'empresa': ''},
        )
        r_post_clear = self.client.post(url_edit, payload_clear)
        self.assertRedirects(r_post_clear, reverse('documentos:departamentos_lista'))
        self.depto_ti.refresh_from_db()
        self.assertIsNone(self.depto_ti.empresa_id)

    def test_auditoria_movimientos_sin_cambio_y_formularios_departamento(self):
        self.client.force_login(self.user_admin)
        emp_fs = Empresa.objects.get(codigo='FS')
        emp_pth = Empresa.objects.get(codigo='PTH')
        url_api = reverse('documentos:api_empresa_mover_departamento')

        # El tablero muestra enlace rápido a la auditoría filtrada por configuración
        r_board = self.client.get(reverse('documentos:empresas_lista'))
        self.assertContains(
            r_board,
            reverse('documentos:auditoria_lista') + '?accion_categoria=configuracion',
        )

        # Mover a FS por primera vez sí audita
        with patch('documentos.views_empresas.registrar_log_iso') as mock_first:
            r1 = self.client.post(
                url_api,
                data=json.dumps({'departamento_id': self.depto_ti.id, 'empresa_id': emp_fs.id}),
                content_type='application/json',
            )
        self.assertEqual(r1.status_code, 200)
        self.assertFalse(r1.json().get('sin_cambios'))
        mock_first.assert_called_once()

        # Reenviar el mismo movimiento no altera BD ni genera auditoría duplicada
        with patch('documentos.views_empresas.registrar_log_iso') as mock_same:
            r_same = self.client.post(
                url_api,
                data=json.dumps({'departamento_id': self.depto_ti.id, 'empresa_id': emp_fs.id}),
                content_type='application/json',
            )
        self.assertEqual(r_same.status_code, 200)
        self.assertTrue(r_same.json().get('sin_cambios'))
        mock_same.assert_not_called()

        # Editar departamento cambiando empresa desde formulario clásico sí audita
        url_edit = reverse('documentos:departamento_editar', args=[self.depto_ti.id])
        r_get1 = self.client.get(url_edit)
        payload_chg = _payload_desde_form(
            r_get1.context['form'],
            overrides={'empresa': str(emp_pth.id)},
        )
        with patch('documentos.views_empresas.registrar_log_iso') as mock_edit_emp:
            r_edit_emp = self.client.post(url_edit, payload_chg)
        self.assertRedirects(r_edit_emp, reverse('documentos:departamentos_lista'))
        mock_edit_emp.assert_called_once()
        self.assertEqual(
            mock_edit_emp.call_args.kwargs['accion_tipo'],
            'departamento_empresa_actualizada',
        )
        self.assertEqual(
            mock_edit_emp.call_args.kwargs['detalles']['origen'],
            'formulario_departamento',
        )

        # Editar departamento sin cambiar empresa no emite evento de reubicación
        r_get2 = self.client.get(url_edit)
        payload_same_emp = _payload_desde_form(
            r_get2.context['form'],
            overrides={'nombre': 'Tecnología e Información Editado'},
        )
        with patch('documentos.views_empresas.registrar_log_iso') as mock_no_emp_chg:
            r_edit_same = self.client.post(url_edit, payload_same_emp)
        self.assertRedirects(r_edit_same, reverse('documentos:departamentos_lista'))
        mock_no_emp_chg.assert_not_called()

        # Crear departamento desde configuración sí audita departamento_creado
        r_get_new = self.client.get(reverse('documentos:departamento_crear'))
        payload_new = _payload_desde_form(
            r_get_new.context['form'],
            overrides={
                'codigo': 'ZZ',
                'nombre': 'Departamento Prueba Auditoría',
                'empresa': str(emp_fs.id),
                'activo': True,
            },
        )
        with patch('documentos.views_empresas.registrar_log_iso') as mock_create:
            r_create = self.client.post(reverse('documentos:departamento_crear'), payload_new)
        self.assertRedirects(r_create, reverse('documentos:departamentos_lista'))
        mock_create.assert_called_once()
        self.assertEqual(mock_create.call_args.kwargs['accion_tipo'], 'departamento_creado')
        self.assertEqual(mock_create.call_args.kwargs['detalles']['empresa'], 'FS')

