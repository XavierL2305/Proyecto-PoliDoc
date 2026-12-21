"""Tests del módulo de Resultados de Indicadores (ISO 9001:2015 cl. 9.1, 6.2 y 10.2)."""
import io
import json
from decimal import Decimal

from django.test import Client
from django.urls import reverse
from openpyxl import load_workbook

from autenticacion.models import Notificacion
from documentos.models import (
    Departamento,
    Documento,
    Empresa,
    Formato,
    Indicador,
    IndicadorDPR,
    MatrizObjetivosCalidad,
    MedicionIndicador,
    RegistroFormato,
    TipoDocumento,
)
from documentos.services.indicadores_export import (
    generar_matriz_objetivos_pdf,
    generar_matriz_objetivos_xlsx,
    generar_sgc_for_018_pdf,
    generar_sgc_for_018_xlsx,
)
from documentos.services.indicadores_resultados import (
    crear_nc_sgc_for_010_desde_indicador,
    evaluar_racha_rojos,
    obtener_datos_matriz_objetivos,
    periodos_frecuencia,
    registrar_medicion_periodo,
)
from tests_base import BaseDocumentosTest


class IndicadoresResultadosISO9001Test(BaseDocumentosTest):
    def setUp(self):
        super().setUp()
        self.client = Client()
        self.emp_pth, _ = Empresa.objects.get_or_create(
            codigo='PTH', defaults={'nombre': 'Policlínica Táchira Hospitalización', 'activo': True},
        )
        self.emp_fs, _ = Empresa.objects.get_or_create(
            codigo='FS', defaults={'nombre': 'Fuente de Soda', 'activo': True},
        )
        self.depto_ti.empresa = self.emp_pth
        self.depto_ti.save(update_fields=['empresa'])
        self.depto_th.empresa = self.emp_pth
        self.depto_th.save(update_fields=['empresa'])

        self.tipo_dpr, _ = TipoDocumento.objects.get_or_create(
            key='descripcion_procesos',
            defaults={'nombre': 'Descripción de Procesos', 'codigo': 'DPR', 'activo': True},
        )
        self.fmt_010, _ = Formato.objects.get_or_create(
            codigo='SGC-FOR-010',
            defaults={
                'nombre': 'Plan de Acción ante No Conformidades',
                'version': '1',
                'edicion': '1',
                'permite_registros': True,
                'activo': True,
            },
        )
        self.ind_gte = Indicador.objects.create(
            nombre='% de Cumplimiento TI',
            objetivo='Cumplir entregas planificadas',
            tipo_calculo='porcentaje',
            etiqueta_numerador='Entregas a tiempo',
            etiqueta_denominador='Total entregas',
            unidad='%',
            meta_operador='gte',
            meta_valor=Decimal('95.00'),
            umbral_amarillo=Decimal('90.00'),
            frecuencia='mensual',
            responsable_cargo='Jefe de TI',
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        self.dpr_ti = Documento.objects.create(
            tipo=self.tipo_dpr,
            nombre='Soporte Tecnológico',
            codigo='PTH-DPR-701',
            empresa='PTH',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            version_actual='1',
        )
        IndicadorDPR.objects.create(documento=self.dpr_ti, indicador=self.ind_gte, orden=0)

    def test_semaforo_y_alertas_estrategicas(self):
        # gte (mayor es mejor): verde >= 95, amarillo 90..94.99, rojo < 90
        self.assertEqual(self.ind_gte.evaluar_semaforo(Decimal('95')), 'verde')
        self.assertEqual(self.ind_gte.evaluar_semaforo(Decimal('98.5')), 'verde')
        self.assertEqual(self.ind_gte.evaluar_semaforo(Decimal('90')), 'amarillo')
        self.assertEqual(self.ind_gte.evaluar_semaforo(Decimal('94.99')), 'amarillo')
        self.assertEqual(self.ind_gte.evaluar_semaforo(Decimal('89.99')), 'rojo')
        self.assertEqual(self.ind_gte.rango_display(), '90% — 95%')
        al = self.ind_gte.alertas_estrategicas()
        self.assertEqual(al['verde'], 'x ≥ 95%')
        self.assertEqual(al['amarillo'], '90% ≤ x < 95%')
        self.assertEqual(al['rojo'], 'x < 90%')

        # lte (menor es mejor): meta <= 5, amarillo <= 10
        ind_lte = Indicador(
            meta_operador='lte',
            meta_valor=Decimal('5'),
            umbral_amarillo=Decimal('10'),
            unidad='%',
        )
        self.assertEqual(ind_lte.evaluar_semaforo(Decimal('4')), 'verde')
        self.assertEqual(ind_lte.evaluar_semaforo(Decimal('8')), 'amarillo')
        self.assertEqual(ind_lte.evaluar_semaforo(Decimal('11')), 'rojo')

        # eq sin umbral_amarillo -> 2 colores
        ind_eq = Indicador(meta_operador='eq', meta_valor=Decimal('100'), unidad='%')
        self.assertEqual(ind_eq.evaluar_semaforo(Decimal('100')), 'verde')
        self.assertEqual(ind_eq.evaluar_semaforo(Decimal('99')), 'rojo')
        self.assertEqual(ind_eq.alertas_estrategicas()['amarillo'], '—')

    def test_periodos_frecuencia(self):
        self.assertEqual(len(periodos_frecuencia('mensual', 2026)), 12)
        self.assertEqual(len(periodos_frecuencia('bimestral', 2026)), 6)
        self.assertEqual(len(periodos_frecuencia('trimestral', 2026)), 4)
        self.assertEqual(len(periodos_frecuencia('semestral', 2026)), 2)
        self.assertEqual(len(periodos_frecuencia('anual', 2026)), 1)
        self.assertEqual(periodos_frecuencia('trimestral', 2026)[0]['mes_cierre'], 3)
        self.assertEqual(periodos_frecuencia('semestral', 2026)[0]['mes_cierre'], 6)

    def test_api_mediciones_permisos_y_division_cero(self):
        url_save = reverse('documentos:api_indicador_medicion_guardar', args=[self.ind_gte.uuid])

        # Jefe de otro departamento -> 403
        self.client.force_login(self.user_jefe_th)
        r_403 = self.client.post(
            url_save,
            data=json.dumps({'anio': 2026, 'numero_periodo': 1, 'valor_numerador': 9, 'valor_denominador': 10}),
            content_type='application/json',
        )
        self.assertEqual(r_403.status_code, 403)

        # Trabajador -> 403
        self.client.force_login(self.user_trabajador)
        r_trab = self.client.post(
            url_save,
            data=json.dumps({'anio': 2026, 'numero_periodo': 1, 'valor_numerador': 9, 'valor_denominador': 10}),
            content_type='application/json',
        )
        self.assertEqual(r_trab.status_code, 403)

        # Jefe dueño -> división entre 0 -> 400
        self.client.force_login(self.user_jefe_ti)
        r_zero = self.client.post(
            url_save,
            data=json.dumps({'anio': 2026, 'numero_periodo': 1, 'valor_numerador': 5, 'valor_denominador': 0}),
            content_type='application/json',
        )
        self.assertEqual(r_zero.status_code, 400)

        # Período inválido -> 400
        r_bad = self.client.post(
            url_save,
            data=json.dumps({'anio': 2026, 'numero_periodo': 15, 'valor_numerador': 5, 'valor_denominador': 10}),
            content_type='application/json',
        )
        self.assertEqual(r_bad.status_code, 400)

        # Guardado válido -> 200 (92% = amarillo)
        r_ok = self.client.post(
            url_save,
            data=json.dumps({'anio': 2026, 'numero_periodo': 1, 'valor_numerador': 92, 'valor_denominador': 100}),
            content_type='application/json',
        )
        self.assertEqual(r_ok.status_code, 200)
        data = r_ok.json()
        self.assertTrue(data['ok'])
        self.assertEqual(data['medicion']['semaforo'], 'amarillo')

        # Actualizar mismo período (upsert) -> 96% = verde
        r_upd = self.client.post(
            url_save,
            data=json.dumps({'anio': 2026, 'numero_periodo': 1, 'valor_numerador': 96, 'valor_denominador': 100}),
            content_type='application/json',
        )
        self.assertEqual(r_upd.status_code, 200)
        self.assertEqual(r_upd.json()['medicion']['semaforo'], 'verde')
        self.assertEqual(MedicionIndicador.objects.filter(indicador=self.ind_gte).count(), 1)

        # Eliminar medición
        med_id = r_upd.json()['medicion']['id']
        r_del = self.client.post(
            reverse('documentos:api_indicador_medicion_eliminar', args=[self.ind_gte.uuid, med_id]),
        )
        self.assertEqual(r_del.status_code, 200)
        self.assertEqual(MedicionIndicador.objects.filter(indicador=self.ind_gte).count(), 0)

    def test_racha_3_rojos_cruce_anio_notificacion_y_apertura_nc(self):
        # Nov 2026 (rojo), Dic 2026 (rojo), Ene 2027 (rojo) -> activa alerta y notificación
        registrar_medicion_periodo(
            self.ind_gte, usuario=self.user_jefe_ti,
            anio=2026, numero_periodo=11, valor_numerador=80, valor_denominador=100, empresa='PTH',
        )
        _, racha2 = registrar_medicion_periodo(
            self.ind_gte, usuario=self.user_jefe_ti,
            anio=2026, numero_periodo=12, valor_numerador=75, valor_denominador=100, empresa='PTH',
        )
        self.assertFalse(racha2['en_alerta'])
        self.assertEqual(racha2['racha_rojos'], 2)

        _, racha3 = registrar_medicion_periodo(
            self.ind_gte, usuario=self.user_jefe_ti,
            anio=2027, numero_periodo=1, valor_numerador=70, valor_denominador=100, empresa='PTH',
        )
        self.assertTrue(racha3['en_alerta'])
        self.assertTrue(racha3['requiere_nc'])
        self.assertEqual(racha3['racha_rojos'], 3)
        self.assertTrue(
            Notificacion.objects.filter(
                usuario=self.user_jefe_ti,
                titulo__startswith='Alerta 3 rojos:',
            ).exists()
        )

        # Abrir SGC-FOR-010 prellenado desde el indicador
        nc = crear_nc_sgc_for_010_desde_indicador(self.ind_gte, self.user_jefe_ti, empresa='PTH')
        self.assertEqual(nc.formato_codigo, 'SGC-FOR-010')
        self.assertEqual(nc.contexto_tipo, 'indicador')
        self.assertEqual(nc.contexto_id, str(self.ind_gte.uuid))
        self.assertEqual(nc.respuestas['deteccion'], ['otros'])
        self.assertIn('PTH-DPR-701', nc.respuestas['proceso_origen'])
        self.assertIn('3 revisiones', nc.respuestas['descripcion_nc'])

        # Con NC activa, evaluar_racha_rojos ya no marca requiere_nc
        info_post = evaluar_racha_rojos(self.ind_gte, empresa='PTH')
        self.assertTrue(info_post['en_alerta'])
        self.assertFalse(info_post['requiere_nc'])
        self.assertEqual(info_post['nc_activa'].id, nc.id)

        # Una medición verde reinicia la racha
        _, racha_verde = registrar_medicion_periodo(
            self.ind_gte, usuario=self.user_jefe_ti,
            anio=2027, numero_periodo=2, valor_numerador=97, valor_denominador=100, empresa='PTH',
        )
        self.assertFalse(racha_verde['en_alerta'])
        self.assertEqual(racha_verde['racha_rojos'], 0)

    def test_exportaciones_sgc_for_018_pth_for_010_y_fs_for_007(self):
        registrar_medicion_periodo(
            self.ind_gte, usuario=self.user_jefe_ti,
            anio=2026, numero_periodo=1, valor_numerador=96, valor_denominador=100, empresa='PTH',
        )
        registrar_medicion_periodo(
            self.ind_gte, usuario=self.user_jefe_ti,
            anio=2026, numero_periodo=2, valor_numerador=91, valor_denominador=100, empresa='PTH',
        )

        # SGC-FOR-018 XLSX + PDF
        xlsx_018 = generar_sgc_for_018_xlsx(self.ind_gte, 2026, empresa='PTH')
        self.assertTrue(xlsx_018.startswith(b'PK'))
        wb_018 = load_workbook(io.BytesIO(xlsx_018))
        ws_018 = wb_018['SGC-FOR-018']
        self.assertEqual(ws_018['B5'].value, 'SGC-FOR-018')
        self.assertEqual(ws_018['F22'].value, 'x ≥ 95%')
        self.assertEqual(ws_018['F23'].value, '90% ≤ x < 95%')
        self.assertEqual(ws_018['F24'].value, 'x < 90%')
        self.assertEqual(len(ws_018._charts), 1)
        pdf_018 = generar_sgc_for_018_pdf(self.ind_gte, 2026, empresa='PTH')
        self.assertTrue(pdf_018.startswith(b'%PDF-'))

        # PTH-FOR-010 (empresa PTH)
        datos_pth = obtener_datos_matriz_objetivos(2026, 'PTH', departamento=self.depto_ti)
        self.assertEqual(datos_pth['codigo_formato'], 'PTH-FOR-010')
        xlsx_pth = generar_matriz_objetivos_xlsx(datos_pth)
        wb_pth = load_workbook(io.BytesIO(xlsx_pth))
        self.assertIn('PTH-FOR-010', wb_pth.sheetnames)
        self.assertIn('PTH-FOR-010', str(wb_pth['PTH-FOR-010']['A6'].value))
        pdf_pth = generar_matriz_objetivos_pdf(datos_pth)
        self.assertTrue(pdf_pth.startswith(b'%PDF-'))

        # FS-FOR-007 (empresa FS)
        depto_fs = Departamento.objects.create(
            nombre='Fuente de Soda', codigo='FS', empresa=self.emp_fs, activo=True,
        )
        ind_fs = Indicador.objects.create(
            nombre='Satisfacción Clientes FS',
            objetivo='Medir satisfacción',
            tipo_calculo='porcentaje',
            etiqueta_numerador='Satisfechos',
            etiqueta_denominador='Encuestados',
            unidad='%',
            meta_operador='gte',
            meta_valor=Decimal('90'),
            frecuencia='trimestral',
            departamento=depto_fs,
        )
        registrar_medicion_periodo(
            ind_fs, usuario=self.user_admin,
            anio=2026, numero_periodo=1, valor_numerador=92, valor_denominador=100, empresa='FS',
        )
        datos_fs = obtener_datos_matriz_objetivos(2026, 'FS', departamento=depto_fs)
        self.assertEqual(datos_fs['codigo_formato'], 'FS-FOR-007')
        # Trimestral T1 se refleja en mes de cierre MAR (index 2)
        self.assertEqual(datos_fs['filas'][0]['meses'][2]['valor'], 92.0)
        xlsx_fs = generar_matriz_objetivos_xlsx(datos_fs)
        wb_fs = load_workbook(io.BytesIO(xlsx_fs))
        self.assertIn('FS-FOR-007', wb_fs.sheetnames)
        pdf_fs = generar_matriz_objetivos_pdf(datos_fs)
        self.assertTrue(pdf_fs.startswith(b'%PDF-'))

        # Vista detalle y matriz responden 200
        self.client.force_login(self.user_jefe_ti)
        self.assertEqual(
            self.client.get(reverse('documentos:indicador_detalle', args=[self.ind_gte.uuid])).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(reverse('documentos:indicadores_matriz_objetivos')).status_code,
            200,
        )

    def test_validaciones_seguridad_y_formula_injection_deepseek(self):
        # 1. Overflow numérico y tipos JSON no-string -> 400 (no 500)
        self.client.force_login(self.user_jefe_ti)
        url_save = reverse('documentos:api_indicador_medicion_guardar', args=[self.ind_gte.uuid])
        r_ovf = self.client.post(
            url_save,
            data=json.dumps({'anio': 2026, 'numero_periodo': 1, 'valor_numerador': '1e30', 'valor_denominador': '1'}),
            content_type='application/json',
        )
        self.assertEqual(r_ovf.status_code, 400)

        r_bad_tipo = self.client.post(
            url_save,
            data=json.dumps({'anio': 2026, 'numero_periodo': 1, 'valor_numerador': 10, 'valor_denominador': 10, 'empresa': {'x': 1}}),
            content_type='application/json',
        )
        self.assertEqual(r_bad_tipo.status_code, 400)

        # 2. Umbral amarillo incoherente con meta_valor (gte: 95, umbral 100) -> 400
        url_ficha = reverse('documentos:api_indicador_ficha_018_guardar', args=[self.ind_gte.uuid])
        r_umb = self.client.post(
            url_ficha,
            data=json.dumps({'umbral_amarillo': '100', 'anio': 2026, 'empresa': 'PTH'}),
            content_type='application/json',
        )
        self.assertEqual(r_umb.status_code, 400)

        # 3. Neutralización de fórmulas en XLSX exportado
        self.ind_gte.fuente_datos = '=SUM(A1:A5)'
        self.ind_gte.save(update_fields=['fuente_datos'])
        wb = load_workbook(io.BytesIO(generar_sgc_for_018_xlsx(self.ind_gte, 2026, empresa='PTH')))
        self.assertEqual(wb['SGC-FOR-018']['A26'].value, "'=SUM(A1:A5)")

        # 4. POST de Matriz 6.2 ignora indicador de otro departamento
        from documentos.models import FilaMatrizObjetivos

        ind_th = Indicador.objects.create(
            nombre='Indicador Ajeno TH',
            objetivo='Solo TH',
            tipo_calculo='porcentaje',
            etiqueta_numerador='A',
            etiqueta_denominador='B',
            departamento=self.depto_th,
        )
        r_mx = self.client.post(reverse('documentos:indicadores_matriz_objetivos'), {
            'anio': '2026',
            'empresa': 'PTH',
            'departamento': str(self.depto_ti.id),
            'politica_calidad': 'Política de prueba',
            f'obj_gen_{self.ind_gte.id}': 'Objetivo TI válido',
            f'obj_esp_{self.ind_gte.id}': 'Específico TI válido',
            f'obj_gen_{ind_th.id}': 'Intento cruzado TH',
            f'obj_esp_{ind_th.id}': 'Intento cruzado TH',
        })
        self.assertEqual(r_mx.status_code, 302)
        self.assertTrue(FilaMatrizObjetivos.objects.filter(indicador=self.ind_gte).exists())
        self.assertFalse(FilaMatrizObjetivos.objects.filter(indicador=ind_th).exists())


class IndicadoresSeguimientoYFicha018Tests(BaseDocumentosTest):
    def setUp(self):
        super().setUp()
        self.client = Client()
        self.emp_pth, _ = Empresa.objects.get_or_create(
            codigo='PTH', defaults={'nombre': 'Policlínica Táchira Hospitalización', 'activo': True},
        )
        self.depto_ti.empresa = self.emp_pth
        self.depto_ti.save(update_fields=['empresa'])
        self.depto_th.empresa = self.emp_pth
        self.depto_th.save(update_fields=['empresa'])

        self.ind_incompleto = Indicador.objects.create(
            nombre='Disponibilidad Servidores TI',
            objetivo='Mantener disponibilidad',
            tipo_calculo='porcentaje',
            etiqueta_numerador='Horas arriba',
            etiqueta_denominador='Horas totales',
            unidad='%',
            meta_operador='gte',
            meta_valor=Decimal('99.00'),
            umbral_amarillo=None,
            frecuencia='mensual',
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        self.ind_completo = Indicador.objects.create(
            nombre='Tiempo Respuesta Soporte',
            objetivo='Responder tickets rápido',
            tipo_calculo='numero',
            unidad='min',
            meta_operador='none',
            frecuencia='mensual',
            tendencia_esperada='Menor es mejor',
            objetivo_que='Tiempo de respuesta',
            objetivo_como='Promedio de atención',
            objetivo_para_que='Mejorar servicio interno',
            glosario='T = tiempo promedio',
            fuente_datos='Mesa de ayuda',
            responsable_planes_accion='Jefe de TI',
            impacto_resultado='Operación clínica',
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        self.ind_ajeno = Indicador.objects.create(
            nombre='Rotación Personal TH',
            objetivo='Controlar rotación',
            tipo_calculo='porcentaje',
            etiqueta_numerador='Salidas',
            etiqueta_denominador='Plantilla',
            unidad='%',
            meta_operador='lte',
            meta_valor=Decimal('5.00'),
            frecuencia='mensual',
            departamento=self.depto_th,
            creado_por=self.user_jefe_th,
        )

    def test_evaluar_completitud_y_api_ficha_018(self):
        from documentos.services.indicadores_resultados import evaluar_completitud_ficha_018

        info_inc = evaluar_completitud_ficha_018(self.ind_incompleto)
        self.assertFalse(info_inc['completa'])
        self.assertEqual(info_inc['total'], 9)
        self.assertEqual(info_inc['total_faltantes'], 9)
        self.assertEqual(info_inc['primer_input_id'], 'f018_umbral')

        # meta_operador='none' no exige umbral_amarillo
        info_comp = evaluar_completitud_ficha_018(self.ind_completo)
        self.assertTrue(info_comp['completa'])
        self.assertEqual(info_comp['total'], 8)
        self.assertEqual(info_comp['total_faltantes'], 0)

        # Completar vía API devuelve ficha_018.completa == True
        self.client.force_login(self.user_jefe_ti)
        resp = self.client.post(
            reverse('documentos:api_indicador_ficha_018_guardar', args=[self.ind_incompleto.uuid]),
            data=json.dumps({
                'anio': 2026,
                'empresa': 'PTH',
                'umbral_amarillo': '95',
                'tendencia_esperada': 'Mayor es mejor',
                'objetivo_que': 'Disponibilidad',
                'objetivo_como': 'Monitoreo continuo',
                'objetivo_para_que': 'Continuidad operativa',
                'glosario': 'A / B * 100',
                'fuente_datos': 'Zabbix',
                'responsable_planes_accion': 'Jefe TI',
                'impacto_resultado': 'Sistemas críticos',
            }),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data['ok'])
        self.assertTrue(data['ficha_018']['completa'])
        self.assertEqual(data['ficha_018']['total_faltantes'], 0)

    def test_detalle_fab_visible_e_inactivo(self):
        self.client.force_login(self.user_jefe_ti)

        r_inc = self.client.get(reverse('documentos:indicador_detalle', args=[self.ind_incompleto.uuid]))
        self.assertEqual(r_inc.status_code, 200)
        html_inc = r_inc.content.decode('utf-8')
        self.assertIn('id="ind-fab-ficha-wrap"', html_inc)
        self.assertIn('href="#sec-ficha-018"', html_inc)
        self.assertIn('data-completa="false"', html_inc)

        r_comp = self.client.get(reverse('documentos:indicador_detalle', args=[self.ind_completo.uuid]))
        self.assertEqual(r_comp.status_code, 200)
        html_comp = r_comp.content.decode('utf-8')
        self.assertIn('id="ind-fab-ficha-wrap"', html_comp)
        self.assertIn('data-completa="true"', html_comp)
        self.assertIn('Completa ✓', html_comp)

    def test_lista_filtro_ficha_y_aislamiento(self):
        self.client.force_login(self.user_jefe_ti)
        url_lista = reverse('documentos:indicadores_lista')

        r_inc = self.client.get(url_lista, {'ficha': 'incompleta'})
        self.assertEqual(r_inc.status_code, 200)
        self.assertContains(r_inc, self.ind_incompleto.nombre)
        self.assertNotContains(r_inc, self.ind_completo.nombre)
        self.assertNotContains(r_inc, self.ind_ajeno.nombre)

        r_comp = self.client.get(url_lista, {'ficha': 'completa'})
        self.assertEqual(r_comp.status_code, 200)
        self.assertContains(r_comp, self.ind_completo.nombre)
        self.assertNotContains(r_comp, self.ind_incompleto.nombre)
        self.assertNotContains(r_comp, self.ind_ajeno.nombre)

    def test_dashboard_inicio_jefe_y_trabajador(self):
        from django.utils import timezone

        hoy = timezone.localdate()
        # Crear racha de 3 rojos en ind_incompleto (meses previos o año anterior para no chocar)
        anio_prev = hoy.year - 1
        for mes, val in ((10, 80), (11, 78), (12, 75)):
            registrar_medicion_periodo(
                self.ind_incompleto,
                usuario=self.user_jefe_ti,
                anio=anio_prev,
                numero_periodo=mes,
                valor_numerador=val,
                valor_denominador=100,
                empresa='PTH',
            )

        self.client.force_login(self.user_jefe_ti)
        r_jefe = self.client.get(reverse('autenticacion:dashboard'))
        self.assertEqual(r_jefe.status_code, 200)
        pendientes = r_jefe.context['pendientes_items']
        claves_pend = [p['clave'] for p in pendientes]
        self.assertIn('ind_racha_critica', claves_pend)
        self.assertIn('ind_pendientes_medir', claves_pend)
        self.assertNotIn('ind_fichas_incompletas', claves_pend)
        self.assertContains(r_jefe, 'Seguimiento de Indicadores')
        self.assertContains(r_jefe, '?ficha=incompleta')
        self.assertNotContains(r_jefe, self.ind_ajeno.nombre)

        # Usuario trabajador sin jefatura no ve seguimiento ni indicadores ajenos
        self.client.force_login(self.user_trabajador)
        r_trab = self.client.get(reverse('autenticacion:dashboard'))
        self.assertEqual(r_trab.status_code, 200)
        self.assertIsNone(r_trab.context['seguimiento_indicadores'])
        self.assertNotContains(r_trab, 'Seguimiento de Indicadores')
        self.assertNotContains(r_trab, self.ind_ajeno.nombre)
        self.assertNotContains(r_trab, self.ind_incompleto.nombre)

    def test_ficha_solo_espacios_y_porcentajes_sin_barra_fantasma(self):
        from documentos.services.indicadores_resultados import (
            _porcentajes_enteros_exactos,
            evaluar_completitud_ficha_018,
            q_ficha_018_incompleta,
        )

        self.ind_completo.glosario = '   '
        self.ind_completo.save(update_fields=['glosario'])

        self.assertFalse(evaluar_completitud_ficha_018(self.ind_completo)['completa'])
        self.assertTrue(
            Indicador.objects.filter(q_ficha_018_incompleta(), pk=self.ind_completo.pk).exists()
        )

        p1 = _porcentajes_enteros_exactos((1, 1, 1, 0))
        self.assertEqual(sum(p1), 100)
        self.assertEqual(p1[3], 0)

        p2 = _porcentajes_enteros_exactos((2, 2, 2, 0))
        self.assertEqual(sum(p2), 100)
        self.assertEqual(p2[3], 0)

        self.assertEqual(_porcentajes_enteros_exactos((0, 0, 0, 0)), (0, 0, 0, 0))
