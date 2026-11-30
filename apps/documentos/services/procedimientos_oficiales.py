"""Catálogo oficial de los 21 procedimientos PDF (Fase 2).

Incluye:
- ``SGC-PRG-001`` (Procedimiento General de Control de Documentos).
- ``FAC-PRE-004`` (Facturación y Caja de Fuente de Soda).
- ``FS-PRE-001`` .. ``FS-PRE-015`` (Operación integral de Fuente de Soda).
- ``SNd-PRE-001`` .. ``SNd-PRE-004`` (Servicio de Nutrición y Dietética).

Las referencias se dividen en ``referencias_documentos`` (únicamente
documentos controlados ``Documento``) y ``formatos_referenciados`` (metadato
declarativo de ``Formato`` para enlazar ``documento_procedimiento`` en Fase 3,
evitando ``ReferenciaDocumento`` huérfanos).
"""
from pathlib import Path
import unicodedata


PROCEDIMIENTOS_OFICIALES = (
    {
        'codigo': 'SGC-PRG-001',
        'nombre': 'Control de la Información Documentada',
        'tipo_key': 'procedimientos_generales',
        'departamento_codigo': 'SGC',
        'departamentos_afectados': (),
        'afecta_todos': True,
        'empresa': '',
        'clasificacion': 'publico',
        'version': '1',
        'revision': '1',
        'fecha_vigencia': '2026-08-11',
        'clausula_iso': '7.5.2/7.5.3',
        'descripcion': (
            'Procedimiento general del Sistema de Gestión de la Calidad que '
            'establece la creación, actualización, codificación, revisión, '
            'aprobación, distribución, retención y preservación de la '
            'información documentada.'
        ),
        'archivo_relativo': 'SGC-PRG-001 Control de Documentos.pdf',
        'referencias_documentos': (),
        'formatos_referenciados': (
            'SGC-FOR-001', 'SGC-FOR-002', 'SGC-FOR-003',
            'SGC-FOR-006', 'SGC-FOR-010',
        ),
        'nota_encabezado': '',
    },
    {
        'codigo': 'FAC-PRE-004',
        'nombre': (
            'Facturación de Clientes de Fuente de Soda Policlínica y '
            'Funcionamiento de Caja'
        ),
        'tipo_key': 'procedimientos_especificos',
        'departamento_codigo': 'FAC',
        'departamentos_afectados': ('FAC', 'FS'),
        'afecta_todos': False,
        'empresa': 'FS',
        'clasificacion': 'interno',
        'version': '1',
        'revision': '1',
        'fecha_vigencia': '2026-05-28',
        'clausula_iso': '8.5.1',
        'descripcion': (
            'Procedimiento para la facturación de clientes de Fuente de Soda '
            'Policlínica Táchira, C.A., operación de caja, cierres de puntos '
            'de venta y traslado controlado de valijas de efectivo.'
        ),
        'archivo_relativo': 'Procedimientos Fuente de soda/FAC-PRE-004 Facturaciòn y Caja.pdf',
        'referencias_documentos': ('SGC-PRG-001',),
        'formatos_referenciados': (),
        'nota_encabezado': 'Título normalizado sin errata tipográfica del encabezado ("POLICNICA").',
    },
    {
        'codigo': 'FS-PRE-001',
        'nombre': 'Provisión Externa — Fuente de Soda',
        'tipo_key': 'procedimientos_especificos',
        'departamento_codigo': 'FS',
        'departamentos_afectados': ('FS',),
        'afecta_todos': False,
        'empresa': 'FS',
        'clasificacion': 'publico',
        'version': '1',
        'revision': '1',
        'fecha_vigencia': '2026-07-15',
        'clausula_iso': '8.4',
        'descripcion': (
            'Procedimiento de selección, registro, reevaluación y seguimiento '
            'de proveedores de Fuente de Soda Policlínica Táchira, C.A. '
            '(Nota: portada impresa dice FP-PRE-001 por error de plantilla; '
            'código oficial FS-PRE-001).'
        ),
        'archivo_relativo': 'Procedimientos Fuente de soda/FS-PRE-001 Provision Externa Fuente de Soda.pdf',
        'referencias_documentos': ('SGC-PRG-001', 'FS-PRE-002'),
        'formatos_referenciados': ('FS-FOR-004', 'FS-FOR-005', 'FS-FOR-006'),
        'nota_encabezado': 'Portada impresa dice FP-PRE-001 por error de plantilla; código oficial FS-PRE-001.',
    },
    {
        'codigo': 'FS-PRE-002',
        'nombre': 'Ejecución de Compras',
        'tipo_key': 'procedimientos_especificos',
        'departamento_codigo': 'FS',
        'departamentos_afectados': ('FS',),
        'afecta_todos': False,
        'empresa': 'FS',
        'clasificacion': 'publico',
        'version': '1',
        'revision': '1',
        'fecha_vigencia': '2026-07-15',
        'clausula_iso': '8.4',
        'descripcion': (
            'Procedimiento para la solicitud de requerimientos, emisión de '
            'órdenes de compra y coordinación de adquisiciones de insumos y '
            'productos para Fuente de Soda y Dietética.'
        ),
        'archivo_relativo': 'Procedimientos Fuente de soda/FS-PRE-002 Ejecución de Compras.pdf',
        'referencias_documentos': ('SGC-PRG-001', 'FS-PRE-007'),
        'formatos_referenciados': (
            'FS-FOR-001', 'FS-FOR-009', 'FS-FOR-010', 'SNd-FOR-001',
        ),
        'nota_encabezado': '',
    },
    {
        'codigo': 'FS-PRE-003',
        'nombre': 'Recepción del Cliente Self Service',
        'tipo_key': 'procedimientos_especificos',
        'departamento_codigo': 'FS',
        'departamentos_afectados': ('FS',),
        'afecta_todos': False,
        'empresa': 'FS',
        'clasificacion': 'publico',
        'version': '1',
        'revision': '1',
        'fecha_vigencia': '2026-06-05',
        'clausula_iso': '8.2',
        'descripcion': (
            'Procedimiento de atención y servicio al cliente en la modalidad '
            'Self Service de Fuente de Soda. '
            '(Nota: portada impresa dice FP-PRE-003 por error de plantilla; '
            'código oficial FS-PRE-003).'
        ),
        'archivo_relativo': 'Procedimientos Fuente de soda/FS-PRE-003 Recepción del Cliente Self Service.pdf',
        'referencias_documentos': ('SGC-PRG-001', 'FAC-PRE-004'),
        'formatos_referenciados': (),
        'nota_encabezado': 'Portada impresa dice FP-PRE-003 por error de plantilla; código oficial FS-PRE-003.',
    },
    {
        'codigo': 'FS-PRE-004',
        'nombre': 'Recepción del Cliente de Lonchería y Mesas',
        'tipo_key': 'procedimientos_especificos',
        'departamento_codigo': 'FS',
        'departamentos_afectados': ('FS',),
        'afecta_todos': False,
        'empresa': 'FS',
        'clasificacion': 'publico',
        'version': '1',
        'revision': '1',
        'fecha_vigencia': '2026-06-05',
        'clausula_iso': '8.2',
        'descripcion': (
            'Procedimiento de atención y toma de pedidos para clientes de '
            'lonchería y mesas. '
            '(Nota: portada impresa dice FP-PRE-004 por error de plantilla; '
            'código oficial FS-PRE-004).'
        ),
        'archivo_relativo': 'Procedimientos Fuente de soda/FS-PRE-004 Recepción del Cliente Loncheria y mesas.pdf',
        'referencias_documentos': ('SGC-PRG-001', 'FAC-PRE-004'),
        'formatos_referenciados': (),
        'nota_encabezado': 'Portada impresa dice FP-PRE-004 por error de plantilla; código oficial FS-PRE-004.',
    },
    {
        'codigo': 'FS-PRE-005',
        'nombre': 'Recepción del Cliente Caja',
        'tipo_key': 'procedimientos_especificos',
        'departamento_codigo': 'FS',
        'departamentos_afectados': ('FS',),
        'afecta_todos': False,
        'empresa': 'FS',
        'clasificacion': 'publico',
        'version': '1',
        'revision': '1',
        'fecha_vigencia': '2026-06-05',
        'clausula_iso': '8.2',
        'descripcion': (
            'Procedimiento de recepción, verificación y cobro de clientes en '
            'el área de caja de Fuente de Soda. '
            '(Nota: portada impresa dice FP-PRE-005 por error de plantilla; '
            'código oficial FS-PRE-005).'
        ),
        'archivo_relativo': 'Procedimientos Fuente de soda/FS-PRE-005 Recepción del Cliente Caja.pdf',
        'referencias_documentos': ('SGC-PRG-001', 'FAC-PRE-004'),
        'formatos_referenciados': (),
        'nota_encabezado': 'Portada impresa dice FP-PRE-005 por error de plantilla; código oficial FS-PRE-005.',
    },
    {
        'codigo': 'FS-PRE-006',
        'nombre': 'Recepción del Cliente Corporativo',
        'tipo_key': 'procedimientos_especificos',
        'departamento_codigo': 'FS',
        'departamentos_afectados': ('FS',),
        'afecta_todos': False,
        'empresa': 'FS',
        'clasificacion': 'publico',
        'version': '1',
        'revision': '1',
        'fecha_vigencia': '2026-06-05',
        'clausula_iso': '8.2',
        'descripcion': (
            'Procedimiento de coordinación y recepción de solicitudes para '
            'servicios de clientes corporativos y eventos. '
            '(Nota: portada impresa dice FP-PRE-006 por error de plantilla; '
            'código oficial FS-PRE-006).'
        ),
        'archivo_relativo': 'Procedimientos Fuente de soda/FS-PRE-006 Recepción del Cliente Corporativo.pdf',
        'referencias_documentos': ('SGC-PRG-001', 'FAC-PRE-004'),
        'formatos_referenciados': ('FS-FOR-008',),
        'nota_encabezado': 'Portada impresa dice FP-PRE-006 por error de plantilla; código oficial FS-PRE-006.',
    },
    {
        'codigo': 'FS-PRE-007',
        'nombre': 'Recepción de Mercancías en Almacén',
        'tipo_key': 'procedimientos_especificos',
        'departamento_codigo': 'FS',
        'departamentos_afectados': ('FS',),
        'afecta_todos': False,
        'empresa': 'FS',
        'clasificacion': 'publico',
        'version': '1',
        'revision': '1',
        'fecha_vigencia': '2026-06-15',
        'clausula_iso': '8.4',
        'descripcion': (
            'Procedimiento de inspección física, verificación contra orden de '
            'compra y aceptación o rechazo de mercancías en el almacén de '
            'Fuente de Soda.'
        ),
        'archivo_relativo': 'Procedimientos Fuente de soda/FS-PRE-007 Recepciòn de almacèn.pdf',
        'referencias_documentos': ('SGC-PRG-001',),
        'formatos_referenciados': ('FS-FOR-004', 'FS-FOR-009', 'SGC-FOR-010'),
        'nota_encabezado': '',
    },
    {
        'codigo': 'FS-PRE-008',
        'nombre': 'Almacenamiento',
        'tipo_key': 'procedimientos_especificos',
        'departamento_codigo': 'FS',
        'departamentos_afectados': ('FS',),
        'afecta_todos': False,
        'empresa': 'FS',
        'clasificacion': 'publico',
        'version': '1',
        'revision': '1',
        'fecha_vigencia': '2026-05-20',
        'clausula_iso': '8.5.4',
        'descripcion': (
            'Procedimiento de preservación, rotación PEPS, control de '
            'temperaturas/humedades y resguardo higiénico en almacén y cavas.'
        ),
        'archivo_relativo': 'Procedimientos Fuente de soda/FS-PRE-008 Almacenamiento.pdf',
        'referencias_documentos': ('SGC-PRG-001',),
        'formatos_referenciados': (
            'FS-FOR-001', 'FS-FOR-011', 'FS-FOR-012',
            'FS-FOR-013', 'FS-FOR-014', 'SGC-FOR-010',
        ),
        'nota_encabezado': '',
    },
    {
        'codigo': 'FS-PRE-009',
        'nombre': 'Control de Mercancía a través de Inventarios',
        'tipo_key': 'procedimientos_especificos',
        'departamento_codigo': 'FS',
        'departamentos_afectados': ('FS',),
        'afecta_todos': False,
        'empresa': 'FS',
        'clasificacion': 'publico',
        'version': '1',
        'revision': '1',
        'fecha_vigencia': '2026-06-15',
        'clausula_iso': '8.5.4',
        'descripcion': (
            'Procedimiento de requisiciones internas, registro de consumos de '
            'producción, conteo por entrega de guardia, reposición de mercancía '
            'e inventario de utensilios.'
        ),
        'archivo_relativo': 'Procedimientos Fuente de soda/FS-PRE-009 Control de mercancía a través de inventarios.pdf',
        'referencias_documentos': ('SGC-PRG-001',),
        'formatos_referenciados': (
            'FS-FOR-015', 'FS-FOR-016', 'FS-FOR-017',
            'FS-FOR-018', 'FS-FOR-029', 'SGC-FOR-010',
        ),
        'nota_encabezado': '',
    },
    {
        'codigo': 'FS-PRE-010',
        'nombre': 'Procedimiento Operativo Estandarizado de Saneamiento (POES)',
        'tipo_key': 'procedimientos_especificos',
        'departamento_codigo': 'FS',
        'departamentos_afectados': ('FS',),
        'afecta_todos': False,
        'empresa': 'FS',
        'clasificacion': 'publico',
        'version': '1',
        'revision': '1',
        'fecha_vigencia': '2026-06-17',
        'clausula_iso': '8.5.1',
        'descripcion': (
            'Procedimiento de limpieza, desinfección, saneamiento operativo '
            'y control de plagas y roedores en áreas de cocina y servicio.'
        ),
        'archivo_relativo': 'Procedimientos Fuente de soda/FS-PRE-010 POES.pdf',
        'referencias_documentos': ('SGC-PRG-001', 'SG-IT-001'),
        'formatos_referenciados': ('FS-FOR-014', 'FS-FOR-019', 'SG-FOR-001'),
        'nota_encabezado': '',
    },
    {
        'codigo': 'FS-PRE-011',
        'nombre': 'Preparación de Alimentos',
        'tipo_key': 'procedimientos_especificos',
        'departamento_codigo': 'FS',
        'departamentos_afectados': ('FS',),
        'afecta_todos': False,
        'empresa': 'FS',
        'clasificacion': 'publico',
        'version': '1',
        'revision': '1',
        'fecha_vigencia': '2026-06-17',
        'clausula_iso': '8.5.1',
        'descripcion': (
            'Procedimiento de planificación de menú, preparación culinaria, '
            'consumos de producción y control diario de almuerzos.'
        ),
        'archivo_relativo': 'Procedimientos Fuente de soda/FS-PRE-011 Preparación de alimentos.pdf',
        'referencias_documentos': ('SGC-PRG-001',),
        'formatos_referenciados': ('FS-FOR-002', 'FS-FOR-016', 'FS-FOR-020'),
        'nota_encabezado': 'Anexo 2 imprime FS-PRE-016 por errata de FS-FOR-016.',
    },
    {
        'codigo': 'FS-PRE-012',
        'nombre': 'Lavado de Utensilios',
        'tipo_key': 'procedimientos_especificos',
        'departamento_codigo': 'FS',
        'departamentos_afectados': ('FS',),
        'afecta_todos': False,
        'empresa': 'FS',
        'clasificacion': 'publico',
        'version': '1',
        'revision': '1',
        'fecha_vigencia': '2026-06-17',
        'clausula_iso': '8.5.1',
        'descripcion': (
            'Procedimiento para la limpieza y desinfección de utensilios, '
            'vajilla y menaje de Fuente de Soda.'
        ),
        'archivo_relativo': 'Procedimientos Fuente de soda/FS-PRE-012 Lavado de utensilios.pdf',
        'referencias_documentos': ('SGC-PRG-001',),
        'formatos_referenciados': ('FS-FOR-021',),
        'nota_encabezado': '',
    },
    {
        'codigo': 'FS-PRE-013',
        'nombre': 'Entrega de Alimentos',
        'tipo_key': 'procedimientos_especificos',
        'departamento_codigo': 'FS',
        'departamentos_afectados': ('FS',),
        'afecta_todos': False,
        'empresa': 'FS',
        'clasificacion': 'publico',
        'version': '1',
        'revision': '1',
        'fecha_vigencia': '2026-06-17',
        'clausula_iso': '8.6',
        'descripcion': (
            'Procedimiento de verificación final y liberación/entrega de '
            'alimentos preparados a los clientes de Fuente de Soda.'
        ),
        'archivo_relativo': 'Procedimientos Fuente de soda/FS-PRE-013 Entrega de alimentos.pdf',
        'referencias_documentos': ('SGC-PRG-001',),
        'formatos_referenciados': (),
        'nota_encabezado': '',
    },
    {
        'codigo': 'FS-PRE-014',
        'nombre': 'Medición de la Satisfacción del Cliente',
        'tipo_key': 'procedimientos_especificos',
        'departamento_codigo': 'FS',
        'departamentos_afectados': ('FS',),
        'afecta_todos': False,
        'empresa': 'FS',
        'clasificacion': 'publico',
        'version': '1',
        'revision': '1',
        'fecha_vigencia': '2026-06-17',
        'clausula_iso': '9.1.2',
        'descripcion': (
            'Procedimiento de aplicación, tabulación y análisis mensual de '
            'encuestas de satisfacción al cliente en Fuente de Soda.'
        ),
        'archivo_relativo': 'Procedimientos Fuente de soda/FS-PRE-014 Procedimiento para medir la satisfacción al cliente.pdf',
        'referencias_documentos': ('SGC-PRG-001', 'FS-DPR-013', 'FS-PRE-015'),
        'formatos_referenciados': (
            'FS-FOR-031', 'FS-FOR-032', 'FS-FOR-033',
            'SGC-FOR-010', 'SGC-FOR-018',
        ),
        'nota_encabezado': '',
    },
    {
        'codigo': 'FS-PRE-015',
        'nombre': 'Post Venta — Fuente de Soda Policlínica',
        'tipo_key': 'procedimientos_especificos',
        'departamento_codigo': 'FS',
        'departamentos_afectados': ('FS',),
        'afecta_todos': False,
        'empresa': 'FS',
        'clasificacion': 'publico',
        'version': '1',
        'revision': '1',
        'fecha_vigencia': '2026-06-30',
        'clausula_iso': '9.1.2',
        'descripcion': (
            'Procedimiento de seguimiento post venta, llamadas al cliente y '
            'atención de quejas o novedades de servicio.'
        ),
        'archivo_relativo': 'Procedimientos Fuente de soda/FS-PRE-015 Procedimiento de post venta.pdf',
        'referencias_documentos': ('SGC-PRG-001',),
        'formatos_referenciados': ('FS-FOR-028', 'SGC-FOR-010'),
        'nota_encabezado': '',
    },
    {
        'codigo': 'SNd-PRE-001',
        'nombre': 'Planificación del Menú de Dietas para Pacientes',
        'tipo_key': 'procedimientos_especificos',
        'departamento_codigo': 'SNd',
        'departamentos_afectados': ('SNd', 'FS'),
        'afecta_todos': False,
        'empresa': '',
        'clasificacion': 'publico',
        'version': '1',
        'revision': '1',
        'fecha_vigencia': '2025-10-29',
        'clausula_iso': '8.5.1',
        'descripcion': (
            'Procedimiento del Servicio de Nutrición y Dietética para la '
            'planificación nutricional de menús terapéuticos coordinados con '
            'Fuente de Soda.'
        ),
        'archivo_relativo': 'Procedimientos Fuente de soda/Servicio de Dietetica/SNd-PRE-001 Planificacion de Dietas.pdf',
        'referencias_documentos': ('SGC-PRG-001',),
        'formatos_referenciados': ('SNd-FOR-001', 'SNd-FOR-002'),
        'nota_encabezado': '',
    },
    {
        'codigo': 'SNd-PRE-002',
        'nombre': 'Solicitud de Dietas',
        'tipo_key': 'procedimientos_especificos',
        'departamento_codigo': 'SNd',
        'departamentos_afectados': ('SNd', 'FS'),
        'afecta_todos': False,
        'empresa': '',
        'clasificacion': 'publico',
        'version': '1',
        'revision': '1',
        'fecha_vigencia': '2025-12-03',
        'clausula_iso': '8.5.1',
        'descripcion': (
            'Procedimiento para la solicitud diaria de dietas e insumos de '
            'pacientes entre Servicio de Nutrición y Dietética y Fuente de Soda.'
        ),
        'archivo_relativo': 'Procedimientos Fuente de soda/Servicio de Dietetica/SNd-PRE-002 Solicitud de dietas.pdf',
        'referencias_documentos': ('SGC-PRG-001',),
        'formatos_referenciados': ('SNd-FOR-002',),
        'nota_encabezado': '',
    },
    {
        'codigo': 'SNd-PRE-003',
        'nombre': 'Servir Dietas para Pacientes',
        'tipo_key': 'procedimientos_especificos',
        'departamento_codigo': 'SNd',
        'departamentos_afectados': ('SNd', 'FS'),
        'afecta_todos': False,
        'empresa': '',
        'clasificacion': 'publico',
        'version': '1',
        'revision': '1',
        'fecha_vigencia': '2025-10-29',
        'clausula_iso': '8.5.1',
        'descripcion': (
            'Procedimiento para el servido, porcionado y verificación previa '
            'de las bandejas de dietas de pacientes.'
        ),
        'archivo_relativo': 'Procedimientos Fuente de soda/Servicio de Dietetica/SNd-PRE-003 Servir Dietas.pdf',
        'referencias_documentos': ('SGC-PRG-001',),
        'formatos_referenciados': ('SNd-FOR-003',),
        'nota_encabezado': '',
    },
    {
        'codigo': 'SNd-PRE-004',
        'nombre': 'Entregar Dietas para Pacientes',
        'tipo_key': 'procedimientos_especificos',
        'departamento_codigo': 'SNd',
        'departamentos_afectados': ('SNd', 'FS'),
        'afecta_todos': False,
        'empresa': '',
        'clasificacion': 'publico',
        'version': '1',
        'revision': '1',
        'fecha_vigencia': '2025-10-29',
        'clausula_iso': '8.5.1',
        'descripcion': (
            'Procedimiento para la entrega en piso de dietas a pacientes y '
            'registro de novedades por alta médica.'
        ),
        'archivo_relativo': 'Procedimientos Fuente de soda/Servicio de Dietetica/SNd-PRE-004 Entregar Dietas.pdf',
        'referencias_documentos': ('SGC-PRG-001',),
        'formatos_referenciados': ('SNd-FOR-004', 'SNd-FOR-005'),
        'nota_encabezado': '',
    },
)


def resolver_ruta_pdf(fuente_dir, item):
    """Resuelve la ruta del PDF fuente tolerando normalización NFC/NFD de acentos."""
    base = Path(fuente_dir)
    directa = base / item['archivo_relativo']
    if directa.is_file():
        return directa

    subcarpeta = directa.parent
    if not subcarpeta.is_dir():
        return None

    objetivo_nfc = unicodedata.normalize('NFC', directa.name).casefold()
    prefijo = unicodedata.normalize('NFC', item['codigo']).casefold()
    candidatos = sorted(
        p for p in subcarpeta.iterdir()
        if p.is_file() and p.suffix.lower() == '.pdf'
    )
    for candidato in candidatos:
        nombre_nfc = unicodedata.normalize('NFC', candidato.name).casefold()
        if nombre_nfc == objetivo_nfc:
            return candidato
    for candidato in candidatos:
        nombre_nfc = unicodedata.normalize('NFC', candidato.name).casefold()
        if nombre_nfc.startswith(f'{prefijo} ') or nombre_nfc == f'{prefijo}.pdf':
            return candidato
    return None
