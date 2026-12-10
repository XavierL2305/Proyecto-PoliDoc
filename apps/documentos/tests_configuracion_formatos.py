"""Tests de edición segura del Constructor de formatos (SGC-FOR-002).

Un administrador debe poder cambiar "una palabra o una pequeña estructura"
del formato de Control de Distribución sin romper la planilla:

* el Constructor conserva ``max_filas``, la marca ``si_no`` (G/H) y
  ``celda_marca`` (EXT/INT) al guardar;
* renombrar la ``clave`` de un campo o de una columna no vacía la planilla;
* ``max_filas`` gobierna el tamaño de los lotes;
* reemplazar el XLSX invalida (y borra) el preview PDF viejo;
* el comando ``integrar_formatos_sgc`` no pisa ediciones hechas en la UI.

La plantilla se inyecta con ``--plantilla``: si ``documentacion/`` no está
disponible (p. ej. CI) se genera un XLSX con el mismo layout.
"""
import importlib
import io
import json
import os
import tempfile
from io import BytesIO
from unittest.mock import MagicMock, patch

import openpyxl

from django.apps import apps as django_apps
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, override_settings
from django.urls import reverse

from tests_base import BaseDocumentosTest, MONGO_PATCH_TARGET

from documentos import apartados
from documentos.forms import CampoFormatoForm, FormatoForm, validar_respuestas
from documentos.models import (
    CampoFormato, Departamento, DistribucionDocumento, Formato,
    RegistroFormato, SeccionFormato,
)
from documentos.services import distribucion as svc_dist
from documentos.services.validadores_campos import sugerencias_recientes_formato
from documentos.tests_sgc_utils import crear_plantilla_for_002, leer_celda

TEST_MEDIA = tempfile.mkdtemp(prefix='polidoc_media_formatos_')
PLANTILLA_ORIGEN = os.path.join(TEST_MEDIA, 'plantilla_for_002.xlsx')


@override_settings(MEDIA_ROOT=TEST_MEDIA)
class BaseFormato002Test(BaseDocumentosTest):
    """Formato SGC-FOR-002 integrado antes de cada clase de tests."""

    @classmethod
    def setUpTestData(cls):
        with patch(MONGO_PATCH_TARGET, return_value=MagicMock()):
            super().setUpTestData()
        crear_plantilla_for_002(PLANTILLA_ORIGEN)
        with patch('documentos.tasks.convertir_formato_a_pdf.delay',
                   return_value=None):
            call_command(
                'integrar_formatos_sgc', solo='002', apply=True,
                plantilla=PLANTILLA_ORIGEN, stdout=io.StringIO(),
            )
        cls.formato_002 = Formato.objects.get(codigo='SGC-FOR-002')

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.formato_002.refresh_from_db()

    # -- helpers ---------------------------------------------------------
    def _login_admin(self):
        self.client.login(username='admin01', password='testpass123')

    def _campo(self, clave):
        return CampoFormato.objects.get(
            seccion__formato=self.formato_002, clave=clave,
        )

    def _post_campo(self, campo, **extra):
        """POST tal como lo arma el JavaScript del ``campo_form.html``."""
        payload = {
            'clave': campo.clave,
            'etiqueta': campo.etiqueta,
            'tipo': campo.tipo,
            'origen': campo.origen,
            'ayuda': campo.ayuda or '',
            'opciones': json.dumps(campo.opciones or []),
            'config_tabla': json.dumps(campo.config_tabla or {}),
            'ancho': campo.ancho,
            'orden': campo.orden,
            'celda_excel': campo.celda_excel or '',
            'requerido': 'on' if campo.requerido else '',
            'incluir_etiqueta': 'on' if campo.incluir_etiqueta else '',
        }
        payload.update(extra)
        return self.client.post(
            reverse('documentos:campo_editar',
                    args=[self.formato_002.id, campo.id]),
            payload,
        )

    def _distribuir(self, internos):
        svc_dist.crear_distribuciones(
            self.doc_activo, internos=internos,
            distribuido_por=self.user_admin, metodo='sistema',
            tipo='procedimientos_generales',
        )
        return (
            DistribucionDocumento.objects
            .filter(documento=self.doc_activo).order_by('-id').first()
        )


# =============================================================================
# La sección Formatos: lista, constructor y edición de la plantilla
# =============================================================================

class ListaYConstructorTest(BaseFormato002Test):
    def test_for_002_aparece_en_la_lista(self):
        self._login_admin()
        resp = self.client.get(reverse('documentos:formatos_lista'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'SGC-FOR-002')
        self.assertContains(resp, 'Planilla automática')

    def test_constructor_lista_los_campos_del_formato(self):
        self._login_admin()
        resp = self.client.get(
            reverse('documentos:formato_constructor',
                    args=[self.formato_002.id]),
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'destinatarios')
        self.assertContains(resp, 'origen_informacion')

    def test_editor_de_campo_expone_los_controles_nuevos(self):
        """Los controles que sostienen el FOR-002 deben estar en la UI."""
        self._login_admin()
        resp = self.client.get(
            reverse('documentos:campo_editar',
                    args=[self.formato_002.id, self._campo('destinatarios').id]),
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Máx. filas (export)')
        self.assertContains(resp, 'Marca si/no')
        self.assertContains(resp, 'toggle-avanzado')

        resp = self.client.get(
            reverse('documentos:campo_editar',
                    args=[self.formato_002.id,
                          self._campo('origen_informacion').id]),
        )
        self.assertContains(resp, 'Celda marca (X)')

    def test_editar_ofrece_descargar_la_plantilla_actual(self):
        self._login_admin()
        resp = self.client.get(
            reverse('documentos:formato_editar', args=[self.formato_002.id]),
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Descargar plantilla actual')
        self.assertContains(
            resp,
            reverse(
                'documentos:formato_descargar_plantilla',
                args=[self.formato_002.id, 'xlsx'],
            ),
        )

    def test_error_de_validacion_repita_lo_que_se_estaba_editando(self):
        """El form bound re-renderiza con lo enviado, no con la instancia.

        Sin esto, un error (p. ej. clave vacía/duplicada) devolvería la
        configuración guardada y se perdería el mapeo en pantalla.
        """
        self._login_admin()
        campo = self._campo('destinatarios')
        config = {
            'fila_inicio': 19, 'fila_fin': 51, 'max_filas': 33,
            'columnas': [{'rol': 'nombre', 'clave': 'nombre',
                          'etiqueta': 'MARCADOR-RENDER', 'celda': 'A'}],
        }
        resp = self._post_campo(campo, clave='', config_tabla=json.dumps(config))
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.context['form'].errors)
        self.assertIn('MARCADOR-RENDER', resp.content.decode())


# =============================================================================
# Guardar un campo no pierde la configuración avanzada
# =============================================================================

class ConservarConfiguracionTest(BaseFormato002Test):
    def test_editar_destinatarios_conserva_config_avanzada(self):
        self._login_admin()
        campo = self._campo('destinatarios')
        config = {
            'fila_inicio': 19, 'fila_fin': 51, 'max_filas': 33,
            'columnas': [
                {'rol': 'nombre', 'clave': 'nombre', 'etiqueta': 'Nombre',
                 'celda': 'A'},
                {'rol': 'retiro', 'clave': 'retiro', 'etiqueta': 'Retiro',
                 'tipo': 'si_no', 'celda_si': 'G', 'celda_no': 'H'},
                {'rol': 'firma', 'clave': 'firma', 'etiqueta': 'Firma',
                 'celda': 'I'},
            ],
        }
        resp = self._post_campo(campo, config_tabla=json.dumps(config))
        self.assertEqual(resp.status_code, 302)

        campo.refresh_from_db()
        guardado = campo.config_tabla
        self.assertEqual(guardado['fila_inicio'], 19)
        self.assertEqual(guardado['fila_fin'], 51)
        self.assertEqual(guardado['max_filas'], 33)
        retiro = next(c for c in guardado['columnas'] if c['clave'] == 'retiro')
        self.assertEqual(retiro['tipo'], 'si_no')
        self.assertEqual(retiro['celda_si'], 'G')
        self.assertEqual(retiro['celda_no'], 'H')
        self.assertTrue(all('rol' in c for c in guardado['columnas']))

    def test_editar_origen_conserva_celda_marca(self):
        """La marca EXT/INT (C12/D12) debe sobrevivir a una edición."""
        self._login_admin()
        campo = self._campo('origen_informacion')
        opciones = [
            {'valor': 'EXT', 'etiqueta': 'Externa', 'celda_marca': 'C12'},
            {'valor': 'INT', 'etiqueta': 'Interna', 'celda_marca': 'D12'},
        ]
        resp = self._post_campo(
            campo, opciones=json.dumps(opciones),
            etiqueta='Origen de la información documentada',
        )
        self.assertEqual(resp.status_code, 302)

        campo.refresh_from_db()
        self.assertEqual(campo.etiqueta, 'Origen de la información documentada')
        self.assertEqual(
            [o.get('celda_marca') for o in campo.opciones], ['C12', 'D12'],
        )

    def test_editar_tabla_conserva_claves_desconocidas(self):
        """Claves extra del JSON no declaradas en la UI no se pierden."""
        self._login_admin()
        campo = self._campo('destinatarios')
        config = {
            'fila_inicio': 19, 'fila_fin': 51, 'max_filas': 33,
            'totales': ['si'],   # clave que la UI no expone
            'columnas': [{'rol': 'nombre', 'clave': 'nombre',
                          'etiqueta': 'Nombre', 'celda': 'A'}],
        }
        self._post_campo(campo, config_tabla=json.dumps(config))
        campo.refresh_from_db()
        self.assertEqual(campo.config_tabla['totales'], ['si'])


# =============================================================================
# Renombrar claves sin romper la generación de la planilla
# =============================================================================

class RenombrarClavesTest(BaseFormato002Test):
    def test_renombrar_clave_de_cabecera_llena_la_misma_celda(self):
        self._login_admin()
        resp = self._post_campo(self._campo('titulo'), clave='titulo_doc')
        self.assertEqual(resp.status_code, 302)

        dist = self._distribuir([self.user_jefe_ti])
        _fr, respuestas = svc_dist.generar_planilla_lote(dist.lote)
        self.assertEqual(respuestas.get('titulo_doc'), self.doc_activo.nombre)
        self.assertNotIn('titulo', respuestas)

        xlsx = svc_dist.exportar_planilla_lote(dist.lote)
        self.assertEqual(leer_celda(xlsx, 'F12'), self.doc_activo.nombre)

    def test_renombrar_columna_de_tabla_con_rol_conserva_el_valor(self):
        self._login_admin()
        campo = self._campo('destinatarios')
        config = campo.config_tabla
        for columna in config['columnas']:
            if columna['clave'] == 'nombre':
                columna['clave'] = 'usuario_nombre'
        resp = self._post_campo(campo, config_tabla=json.dumps(config))
        self.assertEqual(resp.status_code, 302)

        dist = self._distribuir([self.user_jefe_ti])
        _fr, respuestas = svc_dist.generar_planilla_lote(dist.lote)
        filas = respuestas[campo.clave]
        self.assertEqual(
            filas[0]['usuario_nombre'],
            self.user_jefe_ti.get_full_name() or self.user_jefe_ti.username,
        )
        self.assertNotIn('nombre', filas[0])

        xlsx = svc_dist.exportar_planilla_lote(dist.lote)
        self.assertEqual(
            leer_celda(xlsx, 'A19'),
            self.user_jefe_ti.get_full_name() or self.user_jefe_ti.username,
        )


# =============================================================================
# Máx. filas gobierna los lotes
# =============================================================================

class MaxFilasTest(BaseFormato002Test):
    def test_max_filas_del_formato_redimensiona_los_lotes(self):
        self.assertEqual(svc_dist.filas_por_planilla(), 33)

        self._login_admin()
        campo = self._campo('destinatarios')
        config = campo.config_tabla
        config['max_filas'] = 2
        config['fila_fin'] = 20
        self._post_campo(campo, config_tabla=json.dumps(config))

        self.assertEqual(svc_dist.filas_por_planilla(), 2)
        dist = self._distribuir([
            self.user_admin, self.user_jefe_ti, self.user_jefe_gg,
        ])
        self.assertIsNotNone(dist.lote)
        dists = DistribucionDocumento.objects.filter(documento=self.doc_activo)
        self.assertEqual(dists.count(), 3)
        self.assertEqual(dists.values('lote').distinct().count(), 2)
        self.assertEqual(dists.filter(lote=dist.lote).count(), 1)


# =============================================================================
# Reemplazar la plantilla XLSX
# =============================================================================

class ReemplazarPlantillaTest(BaseFormato002Test):
    def _xlsx_bytes(self):
        buf = BytesIO()
        wb = openpyxl.Workbook()
        wb.active['A1'] = 'Plantilla revisada'
        wb.save(buf)
        return buf.getvalue()

    def test_reemplazar_plantilla_borra_el_pdf_viejo(self):
        formato = self.formato_002
        pdf_relativo = 'formatos/pdf/preview-viejo.pdf'
        ruta_pdf = os.path.join(TEST_MEDIA, pdf_relativo)
        os.makedirs(os.path.dirname(ruta_pdf), exist_ok=True)
        with open(ruta_pdf, 'wb') as fh:
            fh.write(b'%PDF-1.4 viejo')
        formato.plantilla_pdf = pdf_relativo
        formato.save(update_fields=['plantilla_pdf'])

        self._login_admin()
        xlsx = SimpleUploadedFile(
            'plantilla-revisada.xlsx', self._xlsx_bytes(),
            content_type='application/vnd.openxmlformats-officedocument.'
                         'spreadsheetml.sheet',
        )
        with patch('documentos.tasks.convertir_formato_a_pdf_sync') as conv:
            resp = self.client.post(
                reverse('documentos:formato_editar', args=[formato.id]),
                {
                    'codigo': formato.codigo,
                    'nombre': formato.nombre,
                    'version': formato.version,
                    'edicion': formato.edicion,
                    'fecha_vigencia': '',
                    'procedimiento': formato.procedimiento,
                    'instructivo_html': formato.instructivo_html,
                    'plantilla_xlsx': xlsx,
                    'aplica_creacion': '',
                    'aplica_modificacion': '',
                    'aplica_eliminacion': '',
                    'activo': 'on',
                },
            )
        self.assertEqual(resp.status_code, 302)

        formato.refresh_from_db()
        self.assertFalse(os.path.exists(ruta_pdf), 'El PDF viejo debe borrarse')
        self.assertNotEqual(formato.plantilla_pdf, pdf_relativo)
        self.assertTrue(str(formato.plantilla_xlsx).endswith(
            'plantilla-revisada.xlsx',
        ))
        # La preview se regenera en el mismo acto (aquí, con la conversión
        # simulada: solo se comprueba que se intenta).
        self.assertTrue(conv.called)


# =============================================================================
# El comando no pisa ediciones hechas desde la UI
# =============================================================================

class ComandoIntegrationTest(BaseFormato002Test):
    def _ejecutar(self, **kwargs):
        call_command(
            'integrar_formatos_sgc', solo='002', apply=True,
            plantilla=PLANTILLA_ORIGEN, stdout=io.StringIO(), **kwargs,
        )

    def test_reintegrar_conserva_las_ediciones_de_la_ui(self):
        campo = self._campo('titulo')
        campo.etiqueta = 'Título revisado por calidad'
        campo.save(update_fields=['etiqueta'])

        self._ejecutar()

        self.assertTrue(
            CampoFormato.objects.filter(
                seccion__formato=self.formato_002, clave='titulo',
                etiqueta='Título revisado por calidad',
            ).exists(),
        )

    def test_forzar_estructura_recrea_desde_la_especificacion(self):
        campo = self._campo('titulo')
        campo.etiqueta = 'Título revisado por calidad'
        campo.save(update_fields=['etiqueta'])

        self._ejecutar(forzar_estructura=True)

        self.assertTrue(
            CampoFormato.objects.filter(
                seccion__formato=self.formato_002, clave='titulo',
                etiqueta='Título',
            ).exists(),
        )

    def test_sin_plantilla_reporta_error_claro(self):
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError) as ctx:
            call_command(
                'integrar_formatos_sgc', solo='002',
                plantilla='/ruta/que/no/existe.xlsx', stdout=io.StringIO(),
            )
        self.assertIn('--plantilla', str(ctx.exception))


# =============================================================================
# Fase 1 (§36.3 de CONTEXT): apartados por área en Formato
# =============================================================================


@override_settings(MEDIA_ROOT=TEST_MEDIA)
class ApartadosFormatoTest(BaseFormato002Test):
    """`departamento`, `visibilidad` y `requiere_contexto_documento`."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.depto_sgc, _ = Departamento.objects.get_or_create(
            codigo='SGC',
            defaults={'nombre': 'Sistema de Gestión de la Calidad'},
        )

    def _ejecutar_comando(self, **kwargs):
        with patch('documentos.tasks.convertir_formato_a_pdf.delay',
                   return_value=None):
            call_command(
                'integrar_formatos_sgc', solo='002', apply=True,
                plantilla=PLANTILLA_ORIGEN, stdout=io.StringIO(), **kwargs,
            )

    def test_defaults_apartados(self):
        formato = Formato.objects.create(codigo='SGC-FOR-901', nombre='Alta')

        self.assertEqual(formato.visibilidad, 'restringido')
        self.assertTrue(formato.requiere_contexto_documento)
        self.assertIsNone(formato.departamento_id)

    def test_form_expone_apartados(self):
        form = FormatoForm()
        for campo in (
            'departamento', 'visibilidad', 'requiere_contexto_documento',
        ):
            self.assertIn(campo, form.fields)

        invalido = FormatoForm(data={
            'codigo': 'SGC-FOR-902', 'nombre': 'Demo', 'visibilidad': 'x',
        })
        self.assertFalse(invalido.is_valid())
        self.assertIn('visibilidad', invalido.errors)

        depto_inactivo = Departamento.objects.create(
            codigo='ZZZ', nombre='Cerrado', activo=False,
        )
        otro_inactivo = Departamento.objects.create(
            codigo='YYY', nombre='Otro cerrado', activo=False,
        )
        formato = Formato.objects.create(
            codigo='SGC-FOR-903', nombre='Con depto',
            departamento=depto_inactivo,
        )
        queryset = FormatoForm(
            instance=formato,
        ).fields['departamento'].queryset
        self.assertIn(depto_inactivo, queryset)
        self.assertNotIn(otro_inactivo, queryset)
        self.assertIn(self.depto_th, queryset)

    def test_comando_normaliza_al_crear(self):
        Formato.objects.filter(codigo='SGC-FOR-002').delete()

        self._ejecutar_comando()

        formato = Formato.objects.get(codigo='SGC-FOR-002')
        self.assertEqual(formato.departamento_id, self.depto_sgc.pk)
        self.assertEqual(formato.visibilidad, 'jefaturas')

    def test_comando_no_pisa_apartados(self):
        Formato.objects.filter(pk=self.formato_002.pk).update(
            departamento=self.depto_th, visibilidad='todos',
        )

        self._ejecutar_comando()

        self.formato_002.refresh_from_db()
        self.assertEqual(self.formato_002.departamento_id, self.depto_th.pk)
        self.assertEqual(self.formato_002.visibilidad, 'todos')

        self._ejecutar_comando(forzar_estructura=True)

        self.formato_002.refresh_from_db()
        self.assertEqual(self.formato_002.departamento_id, self.depto_sgc.pk)
        self.assertEqual(self.formato_002.visibilidad, 'jefaturas')

    def test_backfill_migracion(self):
        Departamento.objects.get_or_create(
            codigo='SMr',
            defaults={'nombre': 'Servicios Médicos Residentes'},
        )
        smr = Departamento.objects.get(codigo='SMr')
        Formato.objects.create(codigo='SGC-FOR-900', nombre='Uno')
        Formato.objects.create(codigo='TH-FOR-900', nombre='Dos')
        Formato.objects.create(codigo=' smr-for-900 ', nombre='Tres')
        Formato.objects.create(codigo='MANUAL', nombre='Cuatro')

        migracion = importlib.import_module(
            'documentos.migrations.0069_formato_apartados',
        )
        migracion.backfill(django_apps, None)

        self.assertEqual(
            Formato.objects.get(codigo='SGC-FOR-900').departamento_id,
            self.depto_sgc.pk,
        )
        self.assertEqual(
            Formato.objects.get(codigo='TH-FOR-900').departamento_id,
            self.depto_th.pk,
        )
        self.assertEqual(
            Formato.objects.get(codigo=' smr-for-900 ').departamento_id,
            smr.pk,
        )
        self.assertIsNone(
            Formato.objects.get(codigo='MANUAL').departamento_id,
        )

    def test_mapas_sincronizados(self):
        migracion = importlib.import_module(
            'documentos.migrations.0069_formato_apartados',
        )

        self.assertEqual(
            apartados.VISIBILIDAD_POR_CODIGO, migracion.MAPA_CONGELADO,
        )
        self.assertEqual(apartados.VISIBILIDAD_POR_DEFECTO, 'restringido')

    def test_prefijo_departamento(self):
        self.assertEqual(apartados.prefijo_departamento('MANUAL'), '')
        self.assertEqual(apartados.prefijo_departamento(''), '')
        self.assertEqual(apartados.prefijo_departamento(None), '')
        self.assertEqual(apartados.prefijo_departamento(' th-for-001 '), 'th')
        self.assertEqual(apartados.prefijo_departamento('SMR-FOR-1'), 'SMR')


class ConstructorValidacionNumericaFaseBTest(BaseFormato002Test):
    """Pruebas de Fase B: reglas numéricas y sugerencias recientes en Constructor."""

    def test_escalar_numerico_guarda_rangos_y_valida_en_respuestas(self):
        self._login_admin()
        sec = SeccionFormato.objects.create(
            formato=self.formato_002, titulo='Mediciones', orden=9,
        )
        resp_crear = self.client.post(
            reverse('documentos:campo_crear', args=[self.formato_002.id, sec.id]),
            {
                'clave': 'temp_camara',
                'etiqueta': 'Temperatura de cámara',
                'tipo': 'numero',
                'origen': 'usuario',
                'ayuda': '',
                'opciones': '[]',
                'config_tabla': json.dumps({
                    'min_valor': -10,
                    'max_valor': 50,
                    'permitir_negativos': False,
                }),
                'ancho': 'half',
                'orden': 1,
                'celda_excel': '',
                'requerido': 'on',
            },
        )
        self.assertEqual(resp_crear.status_code, 302)

        campo = CampoFormato.objects.get(seccion=sec, clave='temp_camara')
        self.assertEqual(campo.config_tabla['min_valor'], -10)
        self.assertEqual(campo.config_tabla['max_valor'], 50)
        # Mínimo < 0 activa permitir_negativos automáticamente
        self.assertTrue(campo.config_tabla['permitir_negativos'])

        # Verifica GET de edición expone la sección numérica y sus controles
        resp_get = self.client.get(
            reverse('documentos:campo_editar', args=[self.formato_002.id, campo.id]),
        )
        self.assertEqual(resp_get.status_code, 200)
        self.assertContains(resp_get, 'id="numerico-section"')
        self.assertContains(resp_get, 'id="num-min-valor"')
        self.assertContains(resp_get, 'id="num-max-valor"')

        # Validar respuestas escalares con el campo creado
        _, err_bad = validar_respuestas(
            self.formato_002, {'campo_temp_camara': '60'}, parcial=True,
        )
        self.assertTrue(any('60' in e and '-10' in e and '50' in e for e in err_bad), err_bad)

        resp_ok, err_ok = validar_respuestas(
            self.formato_002, {'campo_temp_camara': '-5.5'}, parcial=True,
        )
        self.assertEqual(err_ok, [])
        self.assertEqual(resp_ok['temp_camara'], -5.5)

    def test_campo_form_rechaza_rangos_invalidos(self):
        sec = SeccionFormato.objects.create(
            formato=self.formato_002, titulo='Validaciones', orden=10,
        )
        casos = [
            ('numero', {'min_valor': 50, 'max_valor': 10}, 'no puede ser mayor'),
            ('entero', {'min_valor': 1.5, 'max_valor': 10}, 'número entero'),
            ('numero', {'min_valor': 'abc'}, 'número válido'),
            (
                'tabla',
                {
                    'max_filas': 5,
                    'columnas': [
                        {'clave': 'c', 'etiqueta': 'Cota', 'tipo': 'entero', 'min_valor': 20, 'max_valor': 5},
                    ],
                },
                'no puede ser mayor',
            ),
        ]
        for tipo, cfg, fragmento in casos:
            form = CampoFormatoForm(data={
                'clave': 'campo_err',
                'etiqueta': 'Campo Error',
                'tipo': tipo,
                'origen': 'usuario',
                'opciones': '[]',
                'config_tabla': json.dumps(cfg),
                'ancho': 'half',
                'orden': 1,
            })
            self.assertFalse(form.is_valid(), f'Debió fallar para {tipo}: {cfg}')
            self.assertIn('config_tabla', form.errors)
            self.assertIn(fragmento, ' '.join(form.errors['config_tabla']).lower())

        # Respuesta HTTP 200 en vista con alerta visible cuando falla POST
        self._login_admin()
        resp = self.client.post(
            reverse('documentos:campo_crear', args=[self.formato_002.id, sec.id]),
            {
                'clave': 'campo_bad_http',
                'etiqueta': 'Bad Range',
                'tipo': 'numero',
                'origen': 'usuario',
                'opciones': '[]',
                'config_tabla': json.dumps({'min_valor': 30, 'max_valor': 10}),
                'ancho': 'half',
                'orden': 1,
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'no puede ser mayor')

    def test_tabla_columna_numerica_con_recientes_y_preservacion_matriz(self):
        self._login_admin()
        sec = SeccionFormato.objects.create(
            formato=self.formato_002, titulo='Tablas Numéricas', orden=11,
        )
        resp_post = self.client.post(
            reverse('documentos:campo_crear', args=[self.formato_002.id, sec.id]),
            {
                'clave': 'mediciones',
                'etiqueta': 'Mediciones',
                'tipo': 'tabla',
                'origen': 'usuario',
                'opciones': '[]',
                'config_tabla': json.dumps({
                    'fila_inicio': 10,
                    'fila_fin': 20,
                    'max_filas': 11,
                    'matriz_puntos': {
                        'col_inicio': 'B',
                        'dias_max': 31,
                        'clave_dia': 'dia',
                        'clave_banda': 'lectura',
                        'mapa_filas': {'40': 10, '5': 15},
                    },
                    'columnas': [
                        {'clave': 'dia', 'etiqueta': 'Día', 'tipo': 'entero', 'min_valor': 1, 'max_valor': 31},
                        {
                            'clave': 'lectura',
                            'etiqueta': 'Lectura',
                            'tipo': 'numero',
                            'min_valor': 5,
                            'max_valor': 40,
                            'sugerencias_recientes': True,
                            'opciones': ['40', '20', '5'],
                        },
                    ],
                }),
                'ancho': 'full',
                'orden': 1,
            },
        )
        self.assertEqual(resp_post.status_code, 302)

        campo = CampoFormato.objects.get(seccion=sec, clave='mediciones')
        self.assertIn('matriz_puntos', campo.config_tabla)
        col_lec = campo.config_tabla['columnas'][1]
        self.assertEqual(col_lec['min_valor'], 5)
        self.assertEqual(col_lec['max_valor'], 40)
        self.assertTrue(col_lec['sugerencias_recientes'])
        self.assertEqual(col_lec['opciones'], ['40', '20', '5'])

        # Al crear un registro con ese formato, sugerencias_recientes_formato lo recoge
        RegistroFormato.objects.create(
            formato=self.formato_002,
            formato_codigo=self.formato_002.codigo,
            formato_version=self.formato_002.version,
            formato_edicion=self.formato_002.edicion,
            titulo='Reg Mediciones',
            contexto_tipo='operativo',
            contexto_id=self.formato_002.codigo,
            responsable=self.user_admin,
            respuestas={'mediciones': [{'dia': 1, 'lectura': 23.5}]},
        )
        sugs = sugerencias_recientes_formato(self.formato_002, self.user_admin)
        self.assertEqual(sugs.get('mediciones', {}).get('lectura'), ['23.5'])

        # Constructor y Preview muestran el resumen de reglas numéricas y recientes
        resp_const = self.client.get(
            reverse('documentos:formato_constructor', args=[self.formato_002.id]),
        )
        self.assertEqual(resp_const.status_code, 200)
        self.assertContains(resp_const, '2 columnas')

        resp_prev = self.client.get(
            reverse('documentos:formato_preview', args=[self.formato_002.id]),
        )
        self.assertEqual(resp_prev.status_code, 200)
        self.assertContains(resp_prev, '5..40 · recientes')
