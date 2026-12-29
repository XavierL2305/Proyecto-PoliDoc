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

        # Verificar persistencia real en BD tras upsert (update_or_create en Django 6)
        med_id = r_upd.json()['medicion']['id']
        med_db = MedicionIndicador.objects.get(pk=med_id)
        self.assertEqual(med_db.valor_calculado, Decimal('96.0000'))
        self.assertIs(med_db.cumple_meta, True)
        self.assertEqual(med_db.semaforo, 'verde')

        # Eliminar medición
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

    def test_actualizar_medicion_persiste_calculo_semaforo_y_racha_en_bd(self):
        # 1) Crear medición verde (98%) y actualizar mismo período a roja (80%)
        med, racha_ini = registrar_medicion_periodo(
            self.ind_gte, usuario=self.user_jefe_ti,
            anio=2026, numero_periodo=1, valor_numerador=98, valor_denominador=100, empresa='PTH',
        )
        self.assertEqual(racha_ini['racha_rojos'], 0)

        med_rojo, racha_rojo = registrar_medicion_periodo(
            self.ind_gte, usuario=self.user_jefe_ti,
            anio=2026, numero_periodo=1, valor_numerador=80, valor_denominador=100, empresa='PTH',
        )
        self.assertEqual(med_rojo.id, med.id)
        self.assertEqual(racha_rojo['racha_rojos'], 1)
        med_db = MedicionIndicador.objects.get(pk=med.id)
        self.assertEqual(med_db.valor_calculado, Decimal('80.0000'))
        self.assertIs(med_db.cumple_meta, False)
        self.assertEqual(med_db.semaforo, 'rojo')

        # 2) Actualizar de vuelta a verde (96%) y verificar en BD y racha
        _, racha_verde = registrar_medicion_periodo(
            self.ind_gte, usuario=self.user_jefe_ti,
            anio=2026, numero_periodo=1, valor_numerador=96, valor_denominador=100, empresa='PTH',
        )
        self.assertEqual(racha_verde['racha_rojos'], 0)
        med_db.refresh_from_db()
        self.assertEqual(med_db.valor_calculado, Decimal('96.0000'))
        self.assertIs(med_db.cumple_meta, True)
        self.assertEqual(med_db.semaforo, 'verde')

        # 3) Fórmula compuesta (config_formula): crear y actualizar valores_variables
        ind_comp = Indicador.objects.create(
            nombre='Índice Compuesto Regresión',
            objetivo='Validar persistencia de fórmula compuesta al actualizar',
            tipo_calculo='formula_libre',
            config_formula={
                'expresion': '(A / B) * 100',
                'variables': [
                    {'clave': 'A', 'etiqueta': 'Cumplidos'},
                    {'clave': 'B', 'etiqueta': 'Totales'},
                ],
            },
            unidad='%',
            meta_operador='gte',
            meta_valor=Decimal('90.00'),
            umbral_amarillo=Decimal('80.00'),
            frecuencia='anual',
            responsable_cargo='Jefe de TI',
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        IndicadorDPR.objects.create(documento=self.dpr_ti, indicador=ind_comp, orden=1)
        mc1, _ = registrar_medicion_periodo(
            ind_comp, usuario=self.user_jefe_ti,
            anio=2026, numero_periodo=1, valores_variables={'A': '95', 'B': '100'}, empresa='PTH',
        )
        mc1_db = MedicionIndicador.objects.get(pk=mc1.id)
        self.assertEqual(mc1_db.valor_calculado, Decimal('95.0000'))
        self.assertEqual(mc1_db.semaforo, 'verde')

        registrar_medicion_periodo(
            ind_comp, usuario=self.user_jefe_ti,
            anio=2026, numero_periodo=1, valores_variables={'A': '70', 'B': '100'}, empresa='PTH',
        )
        mc1_db.refresh_from_db()
        self.assertEqual(mc1_db.valor_calculado, Decimal('70.0000'))
        self.assertIs(mc1_db.cumple_meta, False)
        self.assertEqual(mc1_db.semaforo, 'rojo')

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
        dpr_fs = Documento.objects.create(
            tipo=self.tipo_dpr,
            nombre='Operaciones FS',
            codigo='FS-DPR-701',
            empresa='FS',
            estado='activo',
            propietario=self.user_admin,
            departamento=depto_fs,
            version_actual='1',
        )
        IndicadorDPR.objects.create(documento=dpr_fs, indicador=ind_fs, orden=0)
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
        self.tipo_dpr, _ = TipoDocumento.objects.get_or_create(
            key='descripcion_procesos',
            defaults={'nombre': 'Descripción de Procesos', 'codigo': 'DPR', 'activo': True},
        )
        self.dpr_ti = Documento.objects.create(
            tipo=self.tipo_dpr,
            nombre='Soporte TI Vigente',
            codigo='PTH-DPR-801',
            empresa='PTH',
            estado='activo',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            version_actual='1',
        )
        self.dpr_th = Documento.objects.create(
            tipo=self.tipo_dpr,
            nombre='Gestión TH Vigente',
            codigo='PTH-DPR-802',
            empresa='PTH',
            estado='activo',
            propietario=self.user_jefe_th,
            departamento=self.depto_th,
            version_actual='1',
        )
        self._vincular_dpr_activo(self.ind_incompleto, self.dpr_ti)
        self._vincular_dpr_activo(self.ind_completo, self.dpr_ti)
        self._vincular_dpr_activo(self.ind_ajeno, self.dpr_th)

    def _vincular_dpr_activo(self, indicador, dpr=None):
        doc = dpr or self.dpr_ti
        orden = IndicadorDPR.objects.filter(documento=doc).count()
        IndicadorDPR.objects.get_or_create(
            documento=doc,
            indicador=indicador,
            defaults={'orden': orden},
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
        from datetime import timedelta
        from django.utils import timezone

        hoy = timezone.localdate()
        # Simular que ind_incompleto existía antes del cierre del período anterior
        Indicador.objects.filter(pk=self.ind_incompleto.pk).update(
            fecha_creacion=timezone.now() - timedelta(days=90),
        )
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

    def test_mismo_nombre_multi_formula_detalle_y_dashboard(self):
        from documentos.services.indicadores_resultados import (
            construir_seguimiento_indicadores_dashboard,
        )

        nombre_grupo = 'Eficiencia Operativa TI'
        ind_f1 = Indicador.objects.create(
            nombre=nombre_grupo,
            objetivo='Fórmula 1 por porcentaje',
            tipo_calculo='porcentaje',
            etiqueta_numerador='Casos resueltos',
            etiqueta_denominador='Casos recibidos',
            unidad='%',
            meta_operador='gte',
            meta_valor=Decimal('90.00'),
            frecuencia='mensual',
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        ind_f2 = Indicador.objects.create(
            nombre=nombre_grupo,
            objetivo='Fórmula 2 por ratio',
            tipo_calculo='ratio',
            etiqueta_numerador='Incidentes críticos',
            etiqueta_denominador='Equipos activos',
            unidad='inc/eq',
            meta_operador='lte',
            meta_valor=Decimal('2.00'),
            frecuencia='mensual',
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        self._vincular_dpr_activo(ind_f1)
        self._vincular_dpr_activo(ind_f2)

        # Detalle enlaza a fórmula hermana
        self.client.force_login(self.user_jefe_ti)
        r_det = self.client.get(reverse('documentos:indicador_detalle', args=[ind_f1.uuid]))
        self.assertEqual(r_det.status_code, 200)
        hermanos = r_det.context['hermanos_mismo_nombre']
        self.assertEqual([h.id for h in hermanos], [ind_f2.id])
        self.assertContains(r_det, 'ind-tabs-bar')
        self.assertContains(r_det, 'Fórmula 2')

        # Dashboard desambigua con la fórmula en detalle_txt
        seg = construir_seguimiento_indicadores_dashboard(self.user_jefe_ti, self.user_jefe_ti.perfil)
        detalles_grupo = [
            it['detalle_txt'] for it in seg['prioritarios'] if it['nombre'] == nombre_grupo
        ]
        self.assertTrue(detalles_grupo)
        self.assertTrue(
            any('Casos resueltos' in d or 'Incidentes críticos' in d for d in detalles_grupo)
        )

        # Fichas SGC-FOR-018 independientes y 2 filas en Matriz 6.2
        xlsx_1 = generar_sgc_for_018_xlsx(ind_f1, 2026, empresa='PTH')
        xlsx_2 = generar_sgc_for_018_xlsx(ind_f2, 2026, empresa='PTH')
        ws_1 = load_workbook(io.BytesIO(xlsx_1))['SGC-FOR-018']
        ws_2 = load_workbook(io.BytesIO(xlsx_2))['SGC-FOR-018']
        self.assertNotEqual(ws_1['A17'].value, ws_2['A17'].value)

        datos_mx = obtener_datos_matriz_objetivos(2026, 'PTH', departamento=self.depto_ti)
        filas_grupo = [f for f in datos_mx['filas'] if f['nombre_indicador'] == nombre_grupo]
        self.assertEqual(len(filas_grupo), 2)

    def test_fase1_tabs_grupo_y_fase2_formulas_multivariables_ast(self):
        from documentos.services.indicadores_formulas import validar_config_formula

        # 1. Fase 1: Pestañas compactas en detalle (sin botón + Añadir fórmula) + Fórmula X de N en lista
        nombre_grp = 'Grupo Multi Pestaña'
        ind_1 = Indicador.objects.create(
            nombre=nombre_grp,
            objetivo='F1',
            tipo_calculo='porcentaje',
            etiqueta_numerador='A1',
            etiqueta_denominador='B1',
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        ind_2 = Indicador.objects.create(
            nombre=nombre_grp,
            objetivo='F2',
            tipo_calculo='porcentaje',
            etiqueta_numerador='A2',
            etiqueta_denominador='B2',
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        self.client.force_login(self.user_jefe_ti)
        r_det = self.client.get(reverse('documentos:indicador_detalle', args=[ind_1.uuid]) + '?anio=2025')
        self.assertEqual(r_det.status_code, 200)
        self.assertContains(r_det, 'ind-tabs-bar')
        self.assertContains(r_det, 'Fórmula 1')
        self.assertContains(r_det, 'Fórmula 2')
        self.assertContains(r_det, '?anio=2025')
        self.assertNotContains(r_det, 'Añadir fórmula')
        self.assertNotContains(r_det, 'Añadir otra fórmula')

        r_lista = self.client.get(reverse('documentos:indicadores_lista'))
        self.assertEqual(r_lista.status_code, 200)
        self.assertContains(r_lista, 'Fórmula 1 de 2')
        self.assertContains(r_lista, 'Fórmula 2 de 2')

        # 2. Fase 2: Seguridad AST en validar_config_formula
        for expr_mala in (
            "__import__('os').system('ls')",
            "open('/etc/passwd')",
            'A ** 2',
            'A + True',
            'A + Z',
            ' + '.join(['A'] * 40),
        ):
            _, errs = validar_config_formula({
                'variables': [{'clave': 'A', 'etiqueta': 'Var A'}],
                'expresion': expr_mala,
            })
            self.assertTrue(errs, f'Debió rechazar expresión insegura: {expr_mala}')

        # 3. Creación vía API con ((A - B) / A) * 100 (Contracción de inventario)
        cfg_contraccion = {
            'variables': [
                {'clave': 'A', 'etiqueta': 'Kilos factura'},
                {'clave': 'B', 'etiqueta': 'Kilos limpieza'},
            ],
            'expresion': '((A - B) / A) * 100',
        }
        r_api_cr = self.client.post(
            reverse('documentos:api_indicador_crear'),
            data=json.dumps({
                'nombre': 'Contracción Test MV',
                'objetivo': 'Merma',
                'tipo_calculo': 'porcentaje',
                'config_formula': cfg_contraccion,
                'unidad': '%',
                'meta_operador': 'lte',
                'meta_valor': '12',
                'frecuencia': 'mensual',
            }),
            content_type='application/json',
        )
        self.assertEqual(r_api_cr.status_code, 201)
        ind_mv = Indicador.objects.get(uuid=r_api_cr.json()['indicador']['uuid'])
        self._vincular_dpr_activo(ind_mv)
        self.assertTrue(ind_mv.tiene_formula_compuesta)

        # Medición válida: (200 - 180) / 200 * 100 = 10% (verde <= 12)
        url_med = reverse('documentos:api_indicador_medicion_guardar', args=[ind_mv.uuid])
        r_m_ok = self.client.post(
            url_med,
            data=json.dumps({
                'anio': 2026,
                'numero_periodo': 1,
                'empresa': 'PTH',
                'valores_variables': {'A': '200', 'B': '180'},
            }),
            content_type='application/json',
        )
        self.assertEqual(r_m_ok.status_code, 200)
        self.assertAlmostEqual(r_m_ok.json()['medicion']['valor_calculado'], 10.0, places=2)
        self.assertEqual(r_m_ok.json()['medicion']['semaforo'], 'verde')

        # División entre cero: A=0 -> 400
        r_m_zero = self.client.post(
            url_med,
            data=json.dumps({
                'anio': 2026,
                'numero_periodo': 2,
                'empresa': 'PTH',
                'valores_variables': {'A': '0', 'B': '10'},
            }),
            content_type='application/json',
        )
        self.assertEqual(r_m_zero.status_code, 400)

        # Detalle renderiza etiquetas reales de variables y SGC-FOR-018 muestra fórmula legible
        r_det_mv = self.client.get(reverse('documentos:indicador_detalle', args=[ind_mv.uuid]))
        self.assertEqual(r_det_mv.status_code, 200)
        self.assertContains(r_det_mv, 'Kilos factura')
        self.assertContains(r_det_mv, 'Kilos limpieza')
        wb_mv = load_workbook(io.BytesIO(generar_sgc_for_018_xlsx(ind_mv, 2026, empresa='PTH')))
        self.assertIn('Kilos factura', str(wb_mv['SGC-FOR-018']['A17'].value))

        # 4. Fórmula de 3 variables: ((A + B) / C) * 100
        ind_3v = Indicador.objects.create(
            nombre='Satisfacción 3 Variables',
            objetivo='3 vars',
            tipo_calculo='porcentaje',
            config_formula={
                'variables': [
                    {'clave': 'A', 'etiqueta': 'Satisfechos'},
                    {'clave': 'B', 'etiqueta': 'Muy satisfechos'},
                    {'clave': 'C', 'etiqueta': 'Encuestados'},
                ],
                'expresion': '((A + B) / C) * 100',
            },
            unidad='%',
            meta_operador='gte',
            meta_valor=Decimal('85'),
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        self._vincular_dpr_activo(ind_3v)
        med_3v, _ = registrar_medicion_periodo(
            ind_3v,
            usuario=self.user_jefe_ti,
            anio=2026,
            numero_periodo=1,
            empresa='PTH',
            valores_variables={'A': '40', 'B': '50', 'C': '100'},
        )
        self.assertEqual(med_3v.valor_calculado, Decimal('90.0000'))
        self.assertEqual(med_3v.semaforo, 'verde')
        r_det_3v = self.client.get(reverse('documentos:indicador_detalle', args=[ind_3v.uuid]))
        self.assertContains(r_det_3v, 'Satisfechos')
        self.assertContains(r_det_3v, 'Muy satisfechos')
        self.assertContains(r_det_3v, 'Encuestados')

    def test_bordes_deepseek_overflow_hash_unicode_import_y_formula_flowable(self):
        from documentos.services.dpr_pdf import FormulaFlowable
        from documentos.services.indicadores_formulas import evaluar_expresion_decimal
        from documentos.services.migracion_paquete import _resolver_indicador_para_import

        # 1. Overflow Decimal y redondeo al borde 1e10
        with self.assertRaises(ValueError):
            evaluar_expresion_decimal('A * A', {'A': Decimal('1e1000000')})
        with self.assertRaises(ValueError):
            evaluar_expresion_decimal('A', {'A': Decimal('9999999999.99999')})

        ind_ovf = Indicador.objects.create(
            nombre='Overflow Guard MV',
            objetivo='Prueba overflow',
            tipo_calculo='porcentaje',
            config_formula={
                'variables': [{'clave': 'A', 'etiqueta': 'Val A'}],
                'expresion': 'A * A',
            },
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        self.assertEqual(ind_ovf.evaluar(valores_variables={'A': '1e1000000'}), (None, None))

        # 2. Normalización Unicode en calcular_formula_hash
        cfg_uni = {
            'variables': [{'clave': 'A', 'etiqueta': 'X'}, {'clave': 'B', 'etiqueta': 'Y'}],
            'expresion': '((A − B) ÷ A) × 100',
        }
        cfg_asc = {
            'variables': [{'clave': 'A', 'etiqueta': 'X'}, {'clave': 'B', 'etiqueta': 'Y'}],
            'expresion': '((A - B) / A) * 100',
        }
        self.assertEqual(
            Indicador.calcular_formula_hash('porcentaje', config_formula=cfg_uni),
            Indicador.calcular_formula_hash('porcentaje', config_formula=cfg_asc),
        )

        # 3. _resolver_indicador_para_import distingue estándar vs multivariable con mismo nombre
        nombre_mix = 'Indicador Mix Import'
        ind_std = Indicador.objects.create(
            nombre=nombre_mix,
            objetivo='Std',
            tipo_calculo='porcentaje',
            etiqueta_numerador='N',
            etiqueta_denominador='D',
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        ind_mv = Indicador.objects.create(
            nombre=nombre_mix,
            objetivo='MV',
            tipo_calculo='porcentaje',
            config_formula=cfg_asc,
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        self.assertEqual(
            _resolver_indicador_para_import(
                {'nombre': nombre_mix, 'tipo_calculo': 'porcentaje', 'etiqueta_numerador': 'N', 'etiqueta_denominador': 'D'},
                self.depto_ti,
            ),
            ind_std,
        )
        self.assertEqual(
            _resolver_indicador_para_import(
                {'nombre': nombre_mix, 'tipo_calculo': 'porcentaje', 'config_formula': cfg_uni},
                self.depto_ti,
            ),
            ind_mv,
        )

        # 4. FormulaFlowable prioriza formula_legible compuesta sobre fracción heredada
        ff = FormulaFlowable({
            'tipo_calculo': 'porcentaje',
            'etiqueta_numerador': 'Viejo A',
            'etiqueta_denominador': 'Viejo B',
            'tiene_formula_compuesta': True,
            'formula_legible': '((Kilos factura − Kilos limpieza) / Kilos factura) × 100',
        })
        self.assertFalse(ff.es_fraccion)
        self.assertIn('Kilos factura', ff.libre)

    def test_operadores_gt_lt_between_y_semaforo_rango(self):
        ind_gt = Indicador.objects.create(
            nombre='Operador Mayor Estricto',
            objetivo='Prueba >',
            tipo_calculo='valor_directo',
            unidad='%',
            meta_operador='gt',
            meta_valor=Decimal('80'),
            umbral_amarillo=Decimal('70'),
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        self.assertEqual(ind_gt.meta_display(), '> 80 %')
        self.assertEqual(ind_gt.evaluar_semaforo(80), 'amarillo')
        self.assertEqual(ind_gt.evaluar_semaforo(80.1), 'verde')
        self.assertEqual(ind_gt.evaluar_semaforo(69), 'rojo')
        self.assertEqual(ind_gt.alertas_estrategicas()['verde'], 'x > 80%')

        ind_lt = Indicador.objects.create(
            nombre='Operador Menor Estricto',
            objetivo='Prueba <',
            tipo_calculo='valor_directo',
            unidad='%',
            meta_operador='lt',
            meta_valor=Decimal('5'),
            umbral_amarillo=Decimal('8'),
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        self.assertEqual(ind_lt.meta_display(), '< 5 %')
        self.assertEqual(ind_lt.evaluar_semaforo(4.9), 'verde')
        self.assertEqual(ind_lt.evaluar_semaforo(5), 'amarillo')
        self.assertEqual(ind_lt.evaluar_semaforo(9), 'rojo')
        self.assertEqual(ind_lt.alertas_estrategicas()['rojo'], 'x > 8%')

        ind_bt = Indicador.objects.create(
            nombre='Operador Rango Laboratorio',
            objetivo='Prueba rango',
            tipo_calculo='valor_directo',
            unidad='%',
            meta_operador='between',
            meta_valor=Decimal('95'),
            meta_valor_max=Decimal('100'),
            umbral_amarillo=Decimal('90'),
            umbral_amarillo_max=Decimal('105'),
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        self.assertEqual(ind_bt.meta_display(), '95 ≤ x ≤ 100 %')
        self.assertEqual(ind_bt.evaluar(97)[1], True)
        self.assertEqual(ind_bt.evaluar(106)[1], False)
        self.assertEqual(ind_bt.evaluar_semaforo(95), 'verde')
        self.assertEqual(ind_bt.evaluar_semaforo(100), 'verde')
        self.assertEqual(ind_bt.evaluar_semaforo(92), 'amarillo')
        self.assertEqual(ind_bt.evaluar_semaforo(103), 'amarillo')
        self.assertEqual(ind_bt.evaluar_semaforo(89), 'rojo')
        self.assertEqual(ind_bt.evaluar_semaforo(106), 'rojo')
        alertas_bt = ind_bt.alertas_estrategicas()
        self.assertEqual(alertas_bt['verde'], '95% ≤ x ≤ 100%')
        self.assertIn('90%', alertas_bt['amarillo'])
        self.assertIn('105%', alertas_bt['rojo'])

    def test_areas_medicion_metas_propias_racha_y_nc_independiente(self):
        ind = Indicador.objects.create(
            nombre='% Distribución por especialidad referida',
            objetivo='Medir distribución por especialidad',
            tipo_calculo='porcentaje',
            etiqueta_numerador='Pacientes por especialidad',
            etiqueta_denominador='Total pacientes',
            unidad='%',
            meta_operador='gte',
            meta_valor=Decimal('10'),
            areas_medicion=[
                {
                    'nombre': 'Neurología',
                    'meta_operador': 'gte',
                    'meta_valor': '4',
                    'umbral_amarillo': '2',
                },
                {
                    'nombre': 'Traumatología',
                    'meta_operador': 'gte',
                    'meta_valor': '16',
                    'umbral_amarillo': '12',
                },
                {
                    'nombre': 'Otras',
                    'meta_operador': '',
                },
            ],
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        self._vincular_dpr_activo(ind)
        self.assertEqual(ind.meta_display('Neurología'), '≥ 4 %')
        self.assertEqual(ind.meta_display('Traumatología'), '≥ 16 %')
        self.assertEqual(ind.meta_display('Otras'), '≥ 10 %')

        # Mismo período (2026, mes 1) para ambas áreas sin colisión de unicidad
        m_n, _ = registrar_medicion_periodo(
            ind, usuario=self.user_jefe_ti, anio=2026, numero_periodo=1,
            valor_numerador=5, valor_denominador=100, empresa='PTH', area_medicion='Neurología',
        )
        m_t, _ = registrar_medicion_periodo(
            ind, usuario=self.user_jefe_ti, anio=2026, numero_periodo=1,
            valor_numerador=5, valor_denominador=100, empresa='PTH', area_medicion='Traumatología',
        )
        self.assertEqual(m_n.semaforo, 'verde')  # 5 >= 4
        self.assertEqual(m_t.semaforo, 'rojo')   # 5 < 12

        # Racha de 3 rojos solo en Traumatología
        registrar_medicion_periodo(
            ind, usuario=self.user_jefe_ti, anio=2026, numero_periodo=2,
            valor_numerador=8, valor_denominador=100, empresa='PTH', area_medicion='Traumatología',
        )
        _, racha_t = registrar_medicion_periodo(
            ind, usuario=self.user_jefe_ti, anio=2026, numero_periodo=3,
            valor_numerador=10, valor_denominador=100, empresa='PTH', area_medicion='Traumatología',
        )
        racha_n = evaluar_racha_rojos(ind, empresa='PTH', area_medicion='Neurología')
        self.assertTrue(racha_t['en_alerta'])
        self.assertEqual(racha_t['racha_rojos'], 3)
        self.assertFalse(racha_n['en_alerta'])
        self.assertEqual(racha_n['racha_rojos'], 0)

        # Abrir NC específica para Traumatología
        from documentos.models import Formato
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
        self.client.force_login(self.user_jefe_ti)
        r_nc = self.client.post(
            reverse('documentos:indicador_abrir_nc', args=[ind.uuid]),
            {'area_medicion': 'Traumatología'},
        )
        self.assertEqual(r_nc.status_code, 302)
        nc = RegistroFormato.objects.filter(formato_codigo='SGC-FOR-010', contexto_id=str(ind.uuid)).first()
        self.assertIsNotNone(nc)
        self.assertEqual(nc.respuestas.get('area_medicion'), 'Traumatología')
        self.assertIn('Traumatología', nc.titulo)

    def test_sgc_for_018_por_area_color_semaforo_y_consolidado_xlsx(self):
        ind_a = Indicador.objects.create(
            nombre='Distribución Especialidad',
            objetivo='Obj',
            tipo_calculo='valor_directo',
            unidad='%',
            meta_operador='gte',
            meta_valor=Decimal('4'),
            umbral_amarillo=Decimal('2'),
            areas_medicion=[{'nombre': 'Neurología'}, {'nombre': 'Cardiología'}],
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        self._vincular_dpr_activo(ind_a)
        registrar_medicion_periodo(
            ind_a, usuario=self.user_jefe_ti, anio=2026, numero_periodo=10,
            valor_directo=2, empresa='PTH', area_medicion='Neurología',
        )
        registrar_medicion_periodo(
            ind_a, usuario=self.user_jefe_ti, anio=2026, numero_periodo=10,
            valor_directo=6, empresa='PTH', area_medicion='Cardiología',
        )

        # Export individual Neurología
        xlsx_n = generar_sgc_for_018_xlsx(ind_a, 2026, empresa='PTH', area_medicion='Neurología')
        ws_n = load_workbook(io.BytesIO(xlsx_n)).active
        self.assertEqual(ws_n['I17'].value, 'FRECUENCIA')
        self.assertEqual(ws_n['J17'].value, 'ESTADO\nNEUROLOGÍA')
        # Octubre es fila 18 + 9 = 27
        self.assertEqual(ws_n['J27'].value, 2)
        self.assertIn('FEF9C3', str(ws_n['J27'].fill.fgColor.rgb or '').upper())

        # Export todas las áreas de un indicador
        self.client.force_login(self.user_jefe_ti)
        r_todas = self.client.get(
            reverse('documentos:indicador_descargar_for_018', args=[ind_a.uuid, 'xlsx'])
            + '?anio=2026&todas_areas=1'
        )
        self.assertEqual(r_todas.status_code, 200)
        wb_todas = load_workbook(io.BytesIO(r_todas.content))
        self.assertEqual(len(wb_todas.sheetnames), 2)

        # Export consolidado de todos los indicadores visibles
        ind_extra = Indicador.objects.create(
            nombre='Indicador Simple Extra',
            objetivo='Simple',
            tipo_calculo='valor_directo',
            unidad='%',
            meta_operador='gte',
            meta_valor=Decimal('90'),
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        self._vincular_dpr_activo(ind_extra)
        r_cons = self.client.get(reverse('documentos:indicadores_for_018_consolidado_xlsx') + '?anio=2026')
        self.assertEqual(r_cons.status_code, 200)
        wb_cons = load_workbook(io.BytesIO(r_cons.content))
        self.assertGreaterEqual(len(wb_cons.sheetnames), 3)

    def test_matriz_62_desglose_areas_y_mes_inicio_solo_admin(self):
        ind_m = Indicador.objects.create(
            nombre='Tiempo Entrega Lab',
            objetivo='Lab',
            tipo_calculo='valor_directo',
            unidad='%',
            meta_operador='between',
            meta_valor=Decimal('95'),
            meta_valor_max=Decimal('100'),
            areas_medicion=[
                {'nombre': 'Hematología', 'meta_operador': 'gte', 'meta_valor': '90'},
                {'nombre': 'Química'},
            ],
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        self._vincular_dpr_activo(ind_m)
        registrar_medicion_periodo(
            ind_m, usuario=self.user_jefe_ti, anio=2026, numero_periodo=10,
            valor_directo=96.5, empresa='PTH', area_medicion='Hematología',
        )
        registrar_medicion_periodo(
            ind_m, usuario=self.user_jefe_ti, anio=2027, numero_periodo=1,
            valor_directo=98, empresa='PTH', area_medicion='Hematología',
        )

        url_mx = reverse('documentos:indicadores_matriz_objetivos')
        # Jefe no-admin intenta cambiar mes_inicio -> debe ser ignorado
        self.client.force_login(self.user_jefe_ti)
        self.client.post(url_mx, {
            'anio': '2026', 'empresa': 'PTH', 'departamento': str(self.depto_ti.id),
            'politica_calidad': 'Política TI', 'mes_inicio': '10',
        })
        mx = MatrizObjetivosCalidad.objects.get(anio=2026, empresa='PTH', departamento=self.depto_ti)
        self.assertEqual(mx.mes_inicio, 1)

        # Admin cambia mes_inicio a 10 (OCT 26..SEP 27)
        self.client.force_login(self.user_admin)
        r_adm = self.client.post(url_mx, {
            'anio': '2026', 'empresa': 'PTH', 'departamento': str(self.depto_ti.id),
            'politica_calidad': 'Política TI', 'mes_inicio': '10',
        })
        self.assertEqual(r_adm.status_code, 302)
        mx.refresh_from_db()
        self.assertEqual(mx.mes_inicio, 10)

        datos_mx = obtener_datos_matriz_objetivos(2026, 'PTH', departamento=self.depto_ti)
        self.assertEqual(datos_mx['meses_cabecera'][0], 'OCT 26')
        self.assertEqual(datos_mx['meses_cabecera'][3], 'ENE 27')
        self.assertEqual(datos_mx['meses_cabecera'][-1], 'SEP 27')
        filas_lab = [f for f in datos_mx['filas'] if f['indicador_id'] == ind_m.id]
        self.assertEqual(len(filas_lab), 2)
        self.assertEqual(filas_lab[0]['area_label'], 'Hematología')
        self.assertEqual(filas_lab[0]['meta_display'], '≥ 90 %')
        self.assertEqual(filas_lab[0]['meses'][0]['valor'], 96.5)
        self.assertEqual(filas_lab[0]['meses'][3]['valor'], 98.0)
        self.assertEqual(filas_lab[1]['area_label'], 'Química')
        self.assertEqual(filas_lab[1]['meta_display'], '95 ≤ x ≤ 100 %')

        # XLSX rotado contiene encabezado OCT 26 y etiqueta de área
        xlsx_mx = generar_matriz_objetivos_xlsx(datos_mx)
        ws_mx = load_workbook(io.BytesIO(xlsx_mx)).active
        self.assertEqual(ws_mx['Q10'].value, 'OCT 26')
        self.assertEqual(ws_mx['T10'].value, 'ENE 27')

    def test_api_inline_dpr_areas_y_rango_preserva_metas_por_area(self):
        self.client.force_login(self.user_jefe_ti)
        r_cr = self.client.post(
            reverse('documentos:api_indicador_crear'),
            data=json.dumps({
                'nombre': 'Indicador DPR Áreas',
                'objetivo': 'Probar tags desde DPR',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Ejecutado',
                'etiqueta_denominador': 'Total',
                'unidad': '%',
                'meta_operador': 'between',
                'meta_valor': '90',
                'meta_valor_max': '100',
                'areas_medicion': [
                    {'nombre': 'Neurología', 'meta_operador': 'gte', 'meta_valor': '4'},
                    {'nombre': 'Cardiología'},
                ],
                'frecuencia': 'mensual',
            }),
            content_type='application/json',
        )
        self.assertEqual(r_cr.status_code, 201)
        ind_data = r_cr.json()['indicador']
        self.assertEqual(Decimal(str(ind_data['meta_valor_max'])), Decimal('100'))
        self.assertEqual(ind_data['nombres_areas'], ['Neurología', 'Cardiología'])

        # Editar desde API inline DPR preservando meta específica de Neurología
        r_ed = self.client.post(
            reverse('documentos:api_indicador_editar', args=[ind_data['uuid']]),
            data=json.dumps({
                'nombre': 'Indicador DPR Áreas',
                'objetivo': 'Objetivo actualizado',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Ejecutado',
                'etiqueta_denominador': 'Total',
                'unidad': '%',
                'meta_operador': 'between',
                'meta_valor': '90',
                'meta_valor_max': '100',
                'areas_medicion': ind_data['areas_medicion'],
                'frecuencia': 'mensual',
            }),
            content_type='application/json',
        )
        self.assertEqual(r_ed.status_code, 200)
        ind_obj = Indicador.objects.get(uuid=ind_data['uuid'])
        self.assertEqual(ind_obj.meta_display('Neurología'), '≥ 4 %')
        self.assertEqual(ind_obj.meta_display('Cardiología'), '90 ≤ x ≤ 100 %')

    def test_regresion_auditoria_deepseek_areas_meta_cero_y_dashboard_nc(self):
        from urllib.parse import quote
        from documentos.models import Formato
        from documentos.services.indicadores_resultados import (
            construir_seguimiento_indicadores_dashboard,
            crear_nc_sgc_for_010_desde_indicador,
        )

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

        # 1. Dashboard: NC activa en Área A no debe ocultar alerta crítica de Área B
        ind_2a = Indicador.objects.create(
            nombre='Regresión NC Por Área',
            objetivo='Obj 2 áreas',
            tipo_calculo='valor_directo',
            unidad='%',
            meta_operador='gte',
            meta_valor=Decimal('80'),
            areas_medicion=[{'nombre': 'Área A'}, {'nombre': 'Área B'}],
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        self._vincular_dpr_activo(ind_2a)
        for mes in (1, 2, 3):
            registrar_medicion_periodo(
                ind_2a, usuario=self.user_jefe_ti, anio=2026, numero_periodo=mes,
                valor_directo=50, empresa='PTH', area_medicion='Área A',
            )
            registrar_medicion_periodo(
                ind_2a, usuario=self.user_jefe_ti, anio=2026, numero_periodo=mes,
                valor_directo=40, empresa='PTH', area_medicion='Área B',
            )
        crear_nc_sgc_for_010_desde_indicador(
            ind_2a, self.user_jefe_ti, empresa='PTH', area_medicion='Área A',
        )
        seg = construir_seguimiento_indicadores_dashboard(self.user_jefe_ti, self.user_jefe_ti.perfil)
        self.assertGreaterEqual(seg['en_racha_critica'], 1)
        item_2a = next(it for it in seg['prioritarios'] if it['uuid'] == str(ind_2a.uuid))
        self.assertEqual(item_2a['accion_label'], 'Abrir NC')
        self.assertIn(f"?area={quote('Área B')}", item_2a['accion_url'])

        # 2. API Ficha 018 rechaza operador gte/gt/lte/lt/eq sin meta_valor
        self.client.force_login(self.user_jefe_ti)
        r_bad = self.client.post(
            reverse('documentos:api_indicador_ficha_018_guardar', args=[ind_2a.uuid]),
            data=json.dumps({
                'areas_medicion': [
                    {'nombre': 'Área A', 'meta_operador': 'gte', 'meta_valor': None},
                ],
            }),
            content_type='application/json',
        )
        self.assertEqual(r_bad.status_code, 400)

        # 3. detalle.html preserva valor 0 en data-meta-val
        ind_cero = Indicador.objects.create(
            nombre='Accidentes Cero',
            objetivo='Cero accidentes',
            tipo_calculo='valor_directo',
            unidad='%',
            meta_operador='eq',
            meta_valor=Decimal('0'),
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        r_det = self.client.get(reverse('documentos:indicador_detalle', args=[ind_cero.uuid]))
        self.assertEqual(r_det.status_code, 200)
        self.assertContains(r_det, 'data-meta-val="0')

    def test_indicador_sin_dpr_aprobado_bloquea_medicion_export_matriz_y_dashboard(self):
        from openpyxl.drawing.spreadsheet_drawing import TwoCellAnchor
        from documentos.services.indicadores_resultados import (
            construir_seguimiento_indicadores_dashboard,
        )

        # DPR en borrador (ej. PTH-DPR-006)
        dpr_borr = Documento.objects.create(
            tipo=self.tipo_dpr,
            nombre='Provisión de ambiente',
            codigo='PTH-DPR-006',
            empresa='PTH',
            estado='borrador',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            version_actual='1',
        )
        ind_borr = Indicador.objects.create(
            nombre='Ind Borrador DPR006',
            objetivo='Solo en borrador',
            tipo_calculo='porcentaje',
            etiqueta_numerador='A',
            etiqueta_denominador='B',
            unidad='%',
            meta_operador='gte',
            meta_valor=Decimal('90'),
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        IndicadorDPR.objects.create(documento=dpr_borr, indicador=ind_borr, orden=0)

        # Indicador suelto sin ningún DPR vinculado
        ind_suelto = Indicador.objects.create(
            nombre='Ind Suelto Sin DPR',
            objetivo='Sin DPR',
            tipo_calculo='valor_directo',
            unidad='%',
            meta_operador='gte',
            meta_valor=Decimal('80'),
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )

        # DPR en revisión
        dpr_rev = Documento.objects.create(
            tipo=self.tipo_dpr,
            nombre='Proceso En Revisión',
            codigo='PTH-DPR-099',
            empresa='PTH',
            estado='en_revision',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            version_actual='1',
        )
        ind_rev = Indicador.objects.create(
            nombre='Ind En Revision',
            objetivo='En revisión',
            tipo_calculo='valor_directo',
            unidad='%',
            meta_operador='gte',
            meta_valor=Decimal('85'),
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        IndicadorDPR.objects.create(documento=dpr_rev, indicador=ind_rev, orden=0)

        self.client.force_login(self.user_jefe_ti)

        # 1. Listado los muestra con sus badges respectivos
        r_lista = self.client.get(reverse('documentos:indicadores_lista'))
        self.assertEqual(r_lista.status_code, 200)
        self.assertContains(r_lista, ind_borr.nombre)
        self.assertContains(r_lista, 'DPR pendiente de aprobación')
        self.assertContains(r_lista, ind_suelto.nombre)
        self.assertContains(r_lista, 'Sin DPR aprobado')

        # 2. Detalle muestra bloqueo y oculta controles de medición y descarga SGC-FOR-018
        for ind_bloq in (ind_borr, ind_suelto, ind_rev):
            r_det = self.client.get(reverse('documentos:indicador_detalle', args=[ind_bloq.uuid]))
            self.assertEqual(r_det.status_code, 200)
            self.assertContains(r_det, 'Medición y exportación bloqueadas')
            self.assertNotContains(r_det, 'js-btn-save-med')
            self.assertNotContains(r_det, 'SGC-FOR-018 PDF')

            # 3. Bloquea medición en servicio y API
            with self.assertRaises(ValueError):
                registrar_medicion_periodo(
                    ind_bloq,
                    usuario=self.user_jefe_ti,
                    anio=2026,
                    numero_periodo=1,
                    valor_numerador=95,
                    valor_denominador=100,
                    valor_directo=95,
                    empresa='PTH',
                )
            r_api = self.client.post(
                reverse('documentos:api_indicador_medicion_guardar', args=[ind_bloq.uuid]),
                data=json.dumps({'anio': 2026, 'numero_periodo': 1, 'valor_numerador': 95, 'valor_denominador': 100, 'valor_directo': 95}),
                content_type='application/json',
            )
            self.assertEqual(r_api.status_code, 400)

            # 4. Bloquea descargas individuales SGC-FOR-018 (xlsx y pdf)
            for fmt in ('xlsx', 'pdf'):
                r_dl = self.client.get(reverse('documentos:indicador_descargar_for_018', args=[ind_bloq.uuid, fmt]))
                self.assertEqual(r_dl.status_code, 302)

        # 5. Consolidado XLSX excluye los bloqueados e incluye los activos
        r_cons = self.client.get(reverse('documentos:indicadores_for_018_consolidado_xlsx') + '?anio=2026')
        self.assertEqual(r_cons.status_code, 200)
        wb_cons = load_workbook(io.BytesIO(r_cons.content))
        titulos_hojas = ' '.join(wb_cons.sheetnames)
        self.assertNotIn('Ind Borrador', titulos_hojas)
        self.assertNotIn('Ind Suelto', titulos_hojas)
        self.assertNotIn('Ind En Revision', titulos_hojas)
        self.assertGreaterEqual(len(wb_cons.sheetnames), 2)

        # 6. Matriz 6.2 y dashboard /inicio/ los excluyen
        datos_mx = obtener_datos_matriz_objetivos(2026, 'PTH', departamento=self.depto_ti)
        ids_mx = {f['indicador_id'] for f in datos_mx['filas']}
        self.assertIn(self.ind_completo.id, ids_mx)
        self.assertNotIn(ind_borr.id, ids_mx)
        self.assertNotIn(ind_suelto.id, ids_mx)
        self.assertNotIn(ind_rev.id, ids_mx)

        seg = construir_seguimiento_indicadores_dashboard(self.user_jefe_ti, self.user_jefe_ti.perfil)
        uuids_dash = {it['uuid'] for it in seg['prioritarios']}
        self.assertNotIn(str(ind_borr.uuid), uuids_dash)
        self.assertNotIn(str(ind_suelto.uuid), uuids_dash)
        self.assertNotIn(str(ind_rev.uuid), uuids_dash)

        # 7. Al aprobar el DPR (activo), se habilita todo
        dpr_borr.estado = 'activo'
        dpr_borr.save(update_fields=['estado'])
        med_ok, _ = registrar_medicion_periodo(
            ind_borr,
            usuario=self.user_jefe_ti,
            anio=2026,
            numero_periodo=1,
            valor_numerador=92,
            valor_denominador=100,
            empresa='PTH',
        )
        self.assertEqual(med_ok.valor_calculado, Decimal('92.0000'))
        r_dl_ok = self.client.get(reverse('documentos:indicador_descargar_for_018', args=[ind_borr.uuid, 'xlsx']) + '?anio=2026')
        self.assertEqual(r_dl_ok.status_code, 200)
        wb_ok = load_workbook(io.BytesIO(r_dl_ok.content))
        ws_ok = wb_ok.active
        self.assertEqual(ws_ok.print_area, "'SGC-FOR-018'!$A$1:$P$29")
        self.assertEqual(len(ws_ok._charts), 1)
        anchor = ws_ok._charts[0].anchor
        self.assertIsInstance(anchor, TwoCellAnchor)
        self.assertEqual(anchor._from.col, 10)
        self.assertEqual(anchor._from.row, 16)
        self.assertEqual(anchor.to.col, 16)
        self.assertEqual(anchor.to.row, 29)

        datos_mx_post = obtener_datos_matriz_objetivos(2026, 'PTH', departamento=self.depto_ti)
        self.assertIn(ind_borr.id, {f['indicador_id'] for f in datos_mx_post['filas']})

    def test_calendario_recordatorios_correo_escalado_gg_y_filtro_carga(self):
        from datetime import date, datetime, timezone as dt_tz
        from unittest.mock import patch

        from autenticacion.models import Notificacion
        from documentos.services.indicadores_resultados import (
            fecha_limite_carga_periodo,
            procesar_recordatorios_carga_indicadores,
        )

        # 1. Regla día 5 del mes siguiente + ajuste sábado/domingo -> lunes
        self.assertEqual(fecha_limite_carga_periodo(date(2026, 1, 31)), date(2026, 2, 5))   # jue 5 feb
        self.assertEqual(fecha_limite_carga_periodo(date(2026, 3, 31)), date(2026, 4, 6))   # dom 5 abr -> lun 6
        self.assertEqual(fecha_limite_carga_periodo(date(2026, 8, 31)), date(2026, 9, 7))   # sáb 5 sep -> lun 7
        self.assertEqual(fecha_limite_carga_periodo(date(2026, 12, 31)), date(2027, 1, 5))  # mar 5 ene

        # Preparar 2 indicadores mensuales activos (creados en 2025) + 1 de DPR borrador
        fecha_2025 = datetime(2025, 11, 15, 12, 0, tzinfo=dt_tz.utc)
        self.user_jefe_ti.email = 'jefe.ti@policlinica.test'
        self.user_jefe_ti.save(update_fields=['email'])
        Indicador.objects.filter(pk__in=[self.ind_incompleto.pk, self.ind_completo.pk]).update(
            fecha_creacion=fecha_2025,
        )
        # Asegurar que no haya otros indicadores mensuales activos de TI interfiriendo
        Indicador.objects.filter(pk=self.ind_ajeno.pk).update(fecha_creacion=fecha_2025)

        dpr_borr = Documento.objects.create(
            tipo=self.tipo_dpr,
            nombre='DPR Borrador Recordatorio',
            codigo='PTH-DPR-006',
            empresa='PTH',
            estado='borrador',
            propietario=self.user_jefe_ti,
            departamento=self.depto_ti,
            version_actual='1',
        )
        ind_borr = Indicador.objects.create(
            nombre='Ind Borrador No Notificar',
            objetivo='Borrador',
            tipo_calculo='valor_directo',
            unidad='%',
            meta_operador='gte',
            meta_valor=Decimal('90'),
            frecuencia='mensual',
            departamento=self.depto_ti,
            creado_por=self.user_jefe_ti,
        )
        IndicadorDPR.objects.create(documento=dpr_borr, indicador=ind_borr, orden=0)
        Indicador.objects.filter(pk=ind_borr.pk).update(fecha_creacion=fecha_2025)

        # 2. Hito 3 días antes (2026-02-02): 1 notificación consolidada, 0 correos, sin borrador
        with patch('documentos.services.canales.CanalCorreo.enviar', return_value=(True, '')) as mock_mail:
            r1 = procesar_recordatorios_carga_indicadores(fecha_ref=date(2026, 2, 2))
            self.assertEqual(r1['recordatorios'], 2)  # jefe TI + jefe TH
            self.assertEqual(r1['vencimientos'], 0)
            self.assertEqual(r1['correos'], 0)
            self.assertEqual(mock_mail.call_count, 0)

        notif_ti = Notificacion.objects.get(usuario=self.user_jefe_ti, tipo='indicador_recordatorio')
        self.assertIn('ENE 2026', notif_ti.titulo)
        self.assertIn(self.ind_incompleto.nombre, notif_ti.mensaje)
        self.assertIn(self.ind_completo.nombre, notif_ti.mensaje)
        self.assertNotIn(ind_borr.nombre, notif_ti.mensaje)

        # Marcar leída y re-ejecutar al día siguiente -> NO duplica
        notif_ti.marcar_como_leida()
        with patch('documentos.services.canales.CanalCorreo.enviar', return_value=(True, '')) as mock_mail:
            r2 = procesar_recordatorios_carga_indicadores(fecha_ref=date(2026, 2, 3))
            self.assertEqual(r2['recordatorios'], 0)
            self.assertEqual(mock_mail.call_count, 0)

        # 3. Hito día límite (2026-02-05): 1 notif vencimiento + 1 correo consolidado por jefe
        with patch('documentos.services.canales.CanalCorreo.enviar', return_value=(True, '')) as mock_mail:
            r3 = procesar_recordatorios_carga_indicadores(fecha_ref=date(2026, 2, 5))
            self.assertEqual(r3['vencimientos'], 2)
            self.assertEqual(r3['correos'], 1)  # solo jefe_ti tiene email configurado arriba
            self.assertEqual(mock_mail.call_count, 1)
            kw_mail = mock_mail.call_args.kwargs
            self.assertEqual(kw_mail['destinatario'], 'jefe.ti@policlinica.test')
            self.assertIn(self.ind_incompleto.nombre, kw_mail['cuerpo'])
            self.assertIn(self.ind_completo.nombre, kw_mail['cuerpo'])
            self.assertNotIn(ind_borr.nombre, kw_mail['cuerpo'])

        # Re-ejecutar el mismo día -> 0 duplicados y 0 correos extra
        with patch('documentos.services.canales.CanalCorreo.enviar', return_value=(True, '')) as mock_mail:
            r4 = procesar_recordatorios_carga_indicadores(fecha_ref=date(2026, 2, 5))
            self.assertEqual(r4['vencimientos'], 0)
            self.assertEqual(r4['correos'], 0)
            self.assertEqual(mock_mail.call_count, 0)

        # 4. Hito 3 días de atraso (2026-02-08): 1 notificación consolidada a Gerencia General
        with patch('documentos.services.canales.CanalCorreo.enviar', return_value=(True, '')):
            r5 = procesar_recordatorios_carga_indicadores(fecha_ref=date(2026, 2, 8))
            self.assertEqual(r5['escalados_gg'], 1)
        notif_gg = Notificacion.objects.get(usuario=self.user_jefe_gg, tipo='indicador_escalado_gg')
        self.assertIn('(ENE 2026)', notif_gg.titulo)
        self.assertIn('TI (2)', notif_gg.mensaje)
        self.assertIn('TH (1)', notif_gg.mensaje)

        # Re-ejecutar al día siguiente -> NO duplica escalado GG
        with patch('documentos.services.canales.CanalCorreo.enviar', return_value=(True, '')):
            r6 = procesar_recordatorios_carga_indicadores(fecha_ref=date(2026, 2, 9))
            self.assertEqual(r6['escalados_gg'], 0)

        # 5. Auto-limpieza de notificación de vencimiento al cargar ambos indicadores del depto TI
        #    (usando un período real cerrado con timezone.now() mockeado a 2026-02-06)
        notif_venc_ti = Notificacion.objects.get(usuario=self.user_jefe_ti, tipo='indicador_vencimiento')
        self.assertFalse(notif_venc_ti.leida)
        # Medición en otra empresa (FS) no debe cerrar el pendiente consolidado de PTH
        MedicionIndicador.objects.create(
            indicador=self.ind_completo,
            empresa='FS',
            anio=2026,
            numero_periodo=1,
            periodo_inicio=date(2026, 1, 1),
            periodo_fin=date(2026, 1, 31),
            valor_numerador=Decimal('15'),
        )
        with patch('django.utils.timezone.localdate', return_value=date(2026, 2, 6)):
            registrar_medicion_periodo(
                self.ind_incompleto, usuario=self.user_jefe_ti,
                anio=2026, numero_periodo=1, valor_numerador=99, valor_denominador=100, empresa='PTH',
            )
            notif_venc_ti.refresh_from_db()
            self.assertFalse(notif_venc_ti.leida)  # todavía falta ind_completo
            registrar_medicion_periodo(
                self.ind_completo, usuario=self.user_jefe_ti,
                anio=2026, numero_periodo=1, valor_directo=15, empresa='PTH',
            )
            notif_venc_ti.refresh_from_db()
            self.assertTrue(notif_venc_ti.leida)

        # 6. Filtro ?carga=pendiente / ?carga=atrasado / ?carga=al_dia en /documentos/indicadores/
        self.client.force_login(self.user_jefe_ti)
        with patch('django.utils.timezone.localdate', return_value=date(2026, 2, 8)):
            r_al_dia = self.client.get(reverse('documentos:indicadores_lista'), {'carga': 'al_dia'})
            self.assertEqual(r_al_dia.status_code, 200)
            self.assertContains(r_al_dia, self.ind_incompleto.nombre)
            self.assertContains(r_al_dia, self.ind_completo.nombre)

            r_atr = self.client.get(reverse('documentos:indicadores_lista'), {'carga': 'atrasado'})
            self.assertEqual(r_atr.status_code, 200)
            self.assertNotContains(r_atr, self.ind_incompleto.nombre)

            # Verificar aviso en detalle para otro jefe con indicador atrasado (TH)
            self.client.force_login(self.user_jefe_th)
            r_det_th = self.client.get(reverse('documentos:indicador_detalle', args=[self.ind_ajeno.uuid]))
            self.assertEqual(r_det_th.status_code, 200)
            self.assertContains(r_det_th, 'Atrasado 3 d')
            self.assertContains(r_det_th, '05/02/2026')
