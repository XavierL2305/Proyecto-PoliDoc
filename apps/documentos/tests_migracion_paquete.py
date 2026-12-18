"""Tests del exportador/importador selectivo de paquete portable de producción (.zip)."""
import json
import tempfile
import zipfile
from decimal import Decimal
from pathlib import Path

from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.test import override_settings

from autenticacion.models import PerfilUsuario
from documentos.models import (
    CampoFormato,
    Departamento,
    Documento,
    Empresa,
    Formato,
    Indicador,
    IndicadorDPR,
    Periodo,
    ReferenciaDocumento,
    SeccionFormato,
    SecuenciaCodigo,
    SubArea,
    TipoDocumento,
    VersionDocumento,
)
from documentos.services.configuracion_acceso import obtener_configuracion_acceso
from documentos.services.configuracion_ia import obtener_configuracion_ia
from documentos.services.migracion_paquete import (
    exportar_paquete_zip,
    importar_paquete_zip,
)
from tests_base import BaseDocumentosTest


class MigracionPaqueteProduccionTest(BaseDocumentosTest):
    """Verifica exportación selectiva, limpieza de pruebas, importación AD-only e idempotencia."""

    def test_roundtrip_export_import_idempotente_sin_contrasenas(self):
        with tempfile.TemporaryDirectory() as tmp_src, tempfile.TemporaryDirectory() as tmp_dst:
            with override_settings(MEDIA_ROOT=tmp_src):
                emp_fs, _ = Empresa.objects.get_or_create(
                    codigo='FS',
                    defaults={'nombre': 'Fuente de Soda', 'orden': 1, 'activo': True},
                )
                emp_corp, _ = Empresa.objects.get_or_create(
                    codigo='CORP',
                    defaults={'nombre': 'Corporativo', 'es_corporativo': True, 'orden': 2, 'activo': True},
                )
                depto_fs, _ = Departamento.objects.get_or_create(
                    codigo='FS',
                    defaults={'nombre': 'Fuente de Soda', 'empresa': emp_fs, 'activo': True},
                )
                if depto_fs.empresa_id != emp_fs.id:
                    depto_fs.empresa = emp_fs
                    depto_fs.save(update_fields=['empresa'])
                depto_sgc, _ = Departamento.objects.get_or_create(
                    codigo='SGC',
                    defaults={'nombre': 'Sistema de Gestión de Calidad', 'empresa': emp_corp, 'activo': True},
                )
                SubArea.objects.get_or_create(nombre='Barra', departamento=depto_fs, defaults={'activo': True})
                Periodo.objects.get_or_create(nombre='1 año', defaults={'meses': 12, 'activo': True, 'orden': 1})

                user_acast = User.objects.create(
                    username='acastellano', first_name='Anna', last_name='Castellano',
                    email='acastellano@policlinica.local',
                )
                user_acast.set_password('ClaveSecretaLocal123!')
                user_acast.save()
                PerfilUsuario.objects.create(
                    usuario=user_acast, rol='jefe_departamento',
                    grupo_ldap='doc_jefes', departamento=depto_sgc,
                )
                depto_sgc.jefe = user_acast
                depto_sgc.save(update_fields=['jefe'])

                user_prueba = User.objects.create(username='test_jefe_fs')
                user_prueba.set_password('clave_prueba')
                user_prueba.save()
                PerfilUsuario.objects.create(
                    usuario=user_prueba, rol='jefe_departamento',
                    grupo_ldap='doc_jefes', departamento=depto_fs,
                )

                tipo_dpr, _ = TipoDocumento.objects.get_or_create(
                    key='descripcion_procesos',
                    defaults={
                        'nombre': 'Descripción de Procesos',
                        'codigo': 'DPR',
                        'activo': True,
                        'usa_prefijo_empresa': True,
                    },
                )
                tipo_org, _ = TipoDocumento.objects.get_or_create(
                    key='organigrama',
                    defaults={'nombre': 'Organigrama', 'codigo': 'ORG', 'activo': True},
                )
                tipo_map, _ = TipoDocumento.objects.get_or_create(
                    key='mapa_procesos',
                    defaults={'nombre': 'Mapa de Procesos', 'codigo': 'MAP', 'activo': True},
                )

                fmt = Formato.objects.create(
                    codigo='SGC-FOR-017',
                    nombre='Descripción de Procesos',
                    departamento=depto_sgc,
                    activo=True,
                )
                fmt.plantilla_xlsx.save('SGC-FOR-017.xlsx', ContentFile(b'PK-FAKE-XLSX'), save=True)
                sec = SeccionFormato.objects.create(formato=fmt, titulo='General', orden=1)
                CampoFormato.objects.create(
                    seccion=sec, clave='objetivo', etiqueta='Objetivo', tipo='textarea', orden=1,
                )

                # Documentos a migrar: FS-PRE-001, FS-DPR-001, PTH-DPR-001 (borrador acastellano), SGC-ORG-001, FS-MAP-001
                doc_fs_pre = Documento.objects.create(
                    tipo=self.tipo_procedimiento, nombre='Atención FS', codigo='FS-PRE-001',
                    estado='activo', propietario=self.user_admin, departamento=depto_fs,
                )
                doc_fs_pre.archivo.save('FS-PRE-001.pdf', ContentFile(b'%PDF-FS-PRE'), save=True)
                v_pre = VersionDocumento.objects.create(
                    documento=doc_fs_pre, numero_version='1', creado_por=self.user_admin, activa=True,
                )
                v_pre.archivo.save('FS-PRE-001_v1.pdf', ContentFile(b'%PDF-FS-PRE-V1'), save=True)

                doc_fs_dpr = Documento.objects.create(
                    tipo=tipo_dpr, nombre='DPR Fuente de Soda', codigo='FS-DPR-001',
                    estado='activo', propietario=self.user_admin, departamento=depto_fs, empresa='FS',
                    datos_dpr={'objetivo_general': 'Servir alimentos con calidad'},
                )
                doc_fs_dpr.archivo.save('FS-DPR-001.pdf', ContentFile(b'%PDF-FS-DPR'), save=True)
                doc_fs_dpr.documentos_relacionados.add(doc_fs_pre)
                doc_fs_dpr.departamentos_afectados.add(depto_fs)

                doc_acast = Documento.objects.create(
                    tipo=tipo_dpr, nombre='Planificación Estratégica', codigo='PTH-DPR-001',
                    estado='borrador', propietario=user_acast, departamento=depto_sgc, empresa='PTH',
                    datos_dpr={'objetivo_general': 'Planificar estrategia SGC'},
                )
                doc_acast.archivo.save('PTH-DPR-001.pdf', ContentFile(b'%PDF-PTH-DPR'), save=True)
                VersionDocumento.objects.create(
                    documento=doc_acast, numero_version='1', creado_por=user_acast,
                    datos_dpr=doc_acast.datos_dpr, activa=True,
                )

                doc_org = Documento.objects.create(
                    tipo=tipo_org, nombre='Organigrama Oficial', codigo='SGC-ORG-001',
                    estado='activo', propietario=self.user_admin, departamento=depto_sgc,
                )
                VersionDocumento.objects.create(
                    documento=doc_org, numero_version='1', creado_por=self.user_admin,
                    datos_organigrama={'nodes': [{'id': 'n1', 'label': 'GG'}], 'edges': []},
                    activa=True,
                )

                doc_map = Documento.objects.create(
                    tipo=tipo_map, nombre='Mapa FS', codigo='FS-MAP-001',
                    estado='activo', propietario=self.user_admin, departamento=depto_fs,
                )
                VersionDocumento.objects.create(
                    documento=doc_map, numero_version='1', creado_por=self.user_admin,
                    datos_organigrama={'nodes': [{'id': 'm1', 'label': 'FS'}], 'edges': []},
                    activa=True,
                )

                ReferenciaDocumento.objects.create(
                    documento=doc_fs_dpr, codigo_destino='FS-PRE-001',
                    documento_destino=doc_fs_pre, creado_por=self.user_admin,
                )
                ReferenciaDocumento.objects.create(
                    documento=doc_acast, codigo_destino='PTH-PRG-999',
                    documento_destino=None, creado_por=user_acast,
                )

                ind_fs = Indicador.objects.create(
                    nombre='Satisfacción FS', objetivo='Medir clientes',
                    tipo_calculo='porcentaje', meta_operador='gte', meta_valor=Decimal('95'),
                    departamento=depto_fs, creado_por=user_acast,
                )
                IndicadorDPR.objects.create(documento=doc_fs_dpr, indicador=ind_fs, orden=1)

                # Documento de prueba en TI (debe excluirse del paquete)
                Documento.objects.create(
                    tipo=tipo_dpr, nombre='Prueba Interna TI', codigo='TI-DPR-999',
                    estado='borrador', propietario=self.user_jefe_ti, departamento=self.depto_ti,
                )

                zip_path = Path(tmp_src) / 'paquete_test.zip'
                res_exp = exportar_paquete_zip(zip_path)

                self.assertEqual(res_exp['documentos'], 5)
                self.assertEqual(res_exp['indicadores'], 1)
                self.assertTrue(zip_path.is_file())

                with zipfile.ZipFile(zip_path, 'r') as zf:
                    datos = json.loads(zf.read('datos.json').decode('utf-8'))
                    codigos_exp = {d['codigo'] for d in datos['documentos']}
                    self.assertEqual(
                        codigos_exp,
                        {'FS-PRE-001', 'FS-DPR-001', 'PTH-DPR-001', 'SGC-ORG-001', 'FS-MAP-001'},
                    )
                    self.assertNotIn('TI-DPR-999', codigos_exp)
                    usernames_stub = {u['username'] for u in datos['usuarios_stub']}
                    self.assertEqual(usernames_stub, {'admin01', 'acastellano'})
                    self.assertNotIn('test_jefe_fs', usernames_stub)
                    for u in datos['usuarios_stub']:
                        self.assertNotIn('password', u)

            # Simular entorno destino limpio con nuevo MEDIA_ROOT
            IndicadorDPR.objects.all().delete()
            Indicador.objects.all().delete()
            ReferenciaDocumento.objects.all().delete()
            VersionDocumento.objects.all().delete()
            Documento.objects.all().delete()
            CampoFormato.objects.all().delete()
            SeccionFormato.objects.all().delete()
            Formato.objects.all().delete()
            SecuenciaCodigo.objects.all().delete()
            Departamento.objects.filter(codigo__in=('FS', 'SGC')).delete()
            Empresa.objects.all().delete()
            User.objects.filter(username__in=('acastellano', 'test_jefe_fs')).delete()

            with override_settings(MEDIA_ROOT=tmp_dst):
                # Dry-run no debe modificar nada
                res_dry = importar_paquete_zip(zip_path, dry_run=True)
                self.assertTrue(res_dry['dry_run'])
                self.assertEqual(Documento.objects.count(), 0)

                # Importación real + activación de Piloto Jefaturas
                res_imp = importar_paquete_zip(zip_path, dry_run=False, activar_piloto=True)
                self.assertEqual(res_imp['documentos'], 5)
                self.assertEqual(res_imp['indicadores'], 1)
                self.assertEqual(res_imp['indicadores_dpr'], 1)
                self.assertEqual(res_imp['referencias'], 2)

                # Verificar stubs sin contraseña local (AD-first)
                acast_imp = User.objects.get(username='acastellano')
                self.assertFalse(acast_imp.has_usable_password())
                self.assertEqual(acast_imp.perfil.rol, 'jefe_departamento')
                self.assertEqual(
                    Departamento.objects.get(codigo='SGC').jefe_id,
                    acast_imp.id,
                )

                # Verificar estados, JSONs, relaciones, secuencias y archivos en nuevo MEDIA_ROOT
                pth1 = Documento.objects.get(codigo='PTH-DPR-001')
                self.assertEqual(pth1.estado, 'borrador')
                self.assertEqual(pth1.datos_dpr['objetivo_general'], 'Planificar estrategia SGC')
                self.assertTrue(Path(pth1.archivo.path).is_file())
                self.assertEqual(
                    pth1.referencias_salientes.filter(documento_destino__isnull=True).first().codigo_destino,
                    'PTH-PRG-999',
                )

                fs_dpr = Documento.objects.get(codigo='FS-DPR-001')
                self.assertIn(doc_fs_pre.codigo, [d.codigo for d in fs_dpr.documentos_relacionados.all()])
                self.assertEqual(fs_dpr.indicadores_dpr.count(), 1)
                self.assertTrue(
                    SecuenciaCodigo.objects.filter(clave='EMP:FS:descripcion_procesos:0', ultimo__gte=1).exists()
                )

                org_imp = Documento.objects.get(codigo='SGC-ORG-001')
                self.assertEqual(org_imp.versiones.first().datos_organigrama['nodes'][0]['id'], 'n1')

                # Piloto Jefaturas e IA activos tras importar
                self.assertTrue(obtener_configuracion_acceso(usar_cache=False).es_piloto_restringido)
                self.assertTrue(obtener_configuracion_ia(usar_cache=False).ia_habilitada)

                # Segunda importación idempotente -> mismos conteos sin duplicar
                res_imp2 = importar_paquete_zip(zip_path, dry_run=False, activar_piloto=True)
                self.assertEqual(res_imp2['documentos'], 5)
                self.assertEqual(Documento.objects.count(), 5)
                self.assertEqual(Indicador.objects.count(), 1)
                self.assertEqual(IndicadorDPR.objects.count(), 1)
                self.assertEqual(ReferenciaDocumento.objects.count(), 2)

    def test_referencia_destino_mayor_50_caracteres_en_paquete_y_servicio(self):
        from documentos.services.referencias import asegurar_referencia_pendiente

        emp_corp, _ = Empresa.objects.get_or_create(
            codigo='CORP',
            defaults={'nombre': 'Corporativo', 'es_corporativo': True, 'orden': 1, 'activo': True},
        )
        depto_sgc, _ = Departamento.objects.get_or_create(
            codigo='SGC',
            defaults={'nombre': 'Sistema de Gestión de Calidad', 'empresa': emp_corp, 'activo': True},
        )
        user_acast, _ = User.objects.get_or_create(
            username='acastellano',
            defaults={'first_name': 'Anna', 'last_name': 'Castellano'},
        )
        PerfilUsuario.objects.get_or_create(
            usuario=user_acast,
            defaults={'rol': 'jefe_departamento', 'grupo_ldap': 'doc_jefes', 'departamento': depto_sgc},
        )
        tipo_dpr, _ = TipoDocumento.objects.get_or_create(
            key='descripcion_procesos',
            defaults={
                'nombre': 'Descripción de Procesos',
                'codigo': 'DPR',
                'activo': True,
                'usa_prefijo_empresa': True,
            },
        )

        ref_larga = (
            'FACTURAS, FLUJO DE CAJA PROYECTADO, PRESUPUESTOS POR DEPARTAMENTO, '
            'REPORTES DE LOS SISTEMAS DE INFORMACIÓN'
        )
        self.assertEqual(len(ref_larga), 106)

        with tempfile.TemporaryDirectory() as tmp_src, tempfile.TemporaryDirectory() as tmp_dst:
            with override_settings(MEDIA_ROOT=tmp_src):
                doc_dpr = Documento.objects.create(
                    tipo=tipo_dpr,
                    nombre='Gestión Financiera Test',
                    codigo='PTH-DPR-003',
                    estado='borrador',
                    propietario=user_acast,
                    departamento=depto_sgc,
                    empresa='PTH',
                )
                ref_obj, creada = asegurar_referencia_pendiente(
                    doc_dpr,
                    ref_larga,
                    creado_por=user_acast,
                )
                self.assertTrue(creada)
                self.assertEqual(ref_obj.codigo_destino, ref_larga)

                # Cadenas >255 se recortan de forma segura al límite del campo PostgreSQL
                ref_extra = 'X' * 280
                ref_extra_obj, _ = asegurar_referencia_pendiente(
                    doc_dpr,
                    ref_extra,
                    creado_por=user_acast,
                )
                self.assertEqual(len(ref_extra_obj.codigo_destino), 255)

                zip_path = Path(tmp_src) / 'paquete_ref_larga.zip'
                exportar_paquete_zip(zip_path)

            ReferenciaDocumento.objects.all().delete()
            Documento.objects.all().delete()

            with override_settings(MEDIA_ROOT=tmp_dst):
                res = importar_paquete_zip(zip_path, dry_run=False, activar_piloto=False)
                self.assertEqual(res['referencias'], 2)
                doc_imp = Documento.objects.get(codigo='PTH-DPR-003')
                self.assertTrue(
                    doc_imp.referencias_salientes.filter(codigo_destino=ref_larga).exists(),
                )
