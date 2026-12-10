"""Definiciones declarativas y servicio de digitalización web interactiva (Fase 4).

Convierte formularios oficiales previamente cargados en ``modo_registro='archivo'``
(Fase 3) a modo interactivo (``'hibrido'`` por defecto o ``'digital'``),
creando sus ``SeccionFormato`` y ``CampoFormato`` con mapeo verificado celda a
celda contra los archivos XLSX reales de ``documentacion/``.
"""
import copy

from django.db import transaction

from documentos.models import CampoFormato, SeccionFormato
from documentos.services.validadores_campos import rango_numerico_de_bandas

MESES_ES = [
    'Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio',
    'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre',
]

SEMANAS_ROMANAS = ['I', 'II', 'III', 'IV', 'V']

_COLUMNAS_DIETAS_SND_001 = [
    {'clave': 'completa', 'etiqueta': 'Completa', 'celda': 'B', 'wrap': True},
    {'clave': 'hiposodica', 'etiqueta': 'Hiposódica', 'celda': 'C', 'wrap': True},
    {'clave': 'hipoglucidica', 'etiqueta': 'Hipoglucídica', 'celda': 'D', 'wrap': True},
    {'clave': 'blanda', 'etiqueta': 'Blanda', 'celda': 'E', 'wrap': True},
    {'clave': 'papilla', 'etiqueta': 'Papilla', 'celda': 'F', 'wrap': True},
    {'clave': 'antidiarreica', 'etiqueta': 'Antidiarreica', 'celda': 'G', 'wrap': True},
    {'clave': 'prot_gastrica', 'etiqueta': 'Prot. Gástrica', 'celda': 'H', 'wrap': True},
    {'clave': 'prot_hepatica', 'etiqueta': 'Prot. Hepática', 'celda': 'I', 'wrap': True},
    {'clave': 'prot_renal', 'etiqueta': 'Prot. Renal', 'celda': 'J', 'wrap': True},
    {'clave': 'hipopurinica', 'etiqueta': 'Hipopurínica', 'celda': 'K', 'wrap': True},
    {'clave': 'hipoalergenica', 'etiqueta': 'Hipoalergénica', 'celda': 'L', 'wrap': True},
    {'clave': 'liq_clara', 'etiqueta': 'Líquida Clara', 'celda': 'M', 'wrap': True},
    {'clave': 'liq_licuada', 'etiqueta': 'Líquida Licuada', 'celda': 'N', 'wrap': True},
]


def _tabla_dieta_snd_001(clave, etiqueta, fila_inicio, fila_fin, max_filas):
    return {
        'clave': clave,
        'etiqueta': etiqueta,
        'tipo': 'tabla',
        'requerido': False,
        'ancho': 'full',
        'ayuda': f'Ingrese los platos de {etiqueta.lower()} por tipo de dieta (máximo {max_filas} filas).',
        'config_tabla': {
            'fila_inicio': fila_inicio,
            'fila_fin': fila_fin,
            'max_filas': max_filas,
            'limpiar_filas': True,
            'columnas': copy.deepcopy(_COLUMNAS_DIETAS_SND_001),
        },
    }


def _columnas_entrega_snd_005(turno_a, turno_b):
    return [
        {'clave': 'habitacion', 'etiqueta': 'Nº Habitación', 'celda': 'A', 'merge': 'A:B'},
        {'clave': 'paciente', 'etiqueta': 'Nombre del Paciente', 'celda': 'C', 'merge': 'C:D', 'wrap': True},
        {'clave': 'hora_1', 'etiqueta': f'Hora {turno_a}', 'celda': 'E', 'merge': 'E:F', 'tipo': 'hora'},
        {'clave': 'firma_1', 'etiqueta': f'Confirmación / Firma {turno_a}', 'celda': 'G', 'merge': 'G:I'},
        {'clave': 'obs_1', 'etiqueta': f'Observaciones {turno_a}', 'celda': 'J', 'merge': 'J:L', 'wrap': True},
        {'clave': 'hora_2', 'etiqueta': f'Hora {turno_b}', 'celda': 'M', 'merge': 'M:N', 'tipo': 'hora'},
        {'clave': 'firma_2', 'etiqueta': f'Confirmación / Firma {turno_b}', 'celda': 'O', 'merge': 'O:Q'},
        {'clave': 'obs_2', 'etiqueta': f'Observaciones {turno_b}', 'celda': 'R', 'merge': 'R:S', 'wrap': True},
    ]


# Fila 16 en FS-FOR-001 se omite porque G15:G16 y H15:H16 están combinadas en plantilla.
_ITEMS_FS_FOR_001 = (
    ('nc_01', 11, '1. Se observa la existencia de plagas'),
    ('nc_02', 12, '2. Existen goteras o humedad en el lugar de almacenamiento'),
    ('nc_03', 13, '3. Existen grietas en los pisos que dificultan su limpieza'),
    ('nc_04', 14, '4. Se observa suciedad en los techos'),
    ('nc_05', 15, '5. Los alimentos no se encuentran almacenados respetando las condiciones de temperatura requeridas por los mismos'),
    ('nc_06', 17, '6. Existen alimentos almacenados sin etiquetas'),
    ('nc_07', 18, '7. Existen alimentos almacenados vencidos'),
    ('nc_08', 19, '8. Existen alimentos almacenados con el envase deteriorado'),
    ('nc_09', 20, '9. Existen alimentos almacenados directamente en el suelo'),
    ('nc_10', 21, '10. Existen alimentos almacenados apilados'),
)


def _campos_checklist_fs_for_001():
    return [
        {
            'clave': clave,
            'etiqueta': etiqueta,
            'tipo': 'select',
            'requerido': True,
            'ancho': 'half',
            'celda_excel': '',
            'opciones': [
                {'valor': 'si', 'etiqueta': 'Sí', 'celda_marca': f'G{fila}'},
                {'valor': 'no', 'etiqueta': 'No', 'celda_marca': f'H{fila}'},
            ],
        }
        for clave, fila, etiqueta in _ITEMS_FS_FOR_001
    ]


def _campos_sucursal_fs_for_004(prefijo, num_etiqueta, f_dir, f_geo, f_tel):
    return [
        {
            'clave': f'{prefijo}_direccion',
            'etiqueta': f'Sucursal {num_etiqueta} — Dirección',
            'tipo': 'texto',
            'requerido': False,
            'ancho': 'full',
            'celda_excel': f'A{f_dir}',
        },
        {
            'clave': f'{prefijo}_ciudad',
            'etiqueta': f'Sucursal {num_etiqueta} — Ciudad',
            'tipo': 'texto',
            'requerido': False,
            'ancho': 'half',
            'celda_excel': f'A{f_geo}',
        },
        {
            'clave': f'{prefijo}_estado',
            'etiqueta': f'Sucursal {num_etiqueta} — Estado',
            'tipo': 'texto',
            'requerido': False,
            'ancho': 'half',
            'celda_excel': f'D{f_geo}',
        },
        {
            'clave': f'{prefijo}_pais',
            'etiqueta': f'Sucursal {num_etiqueta} — País',
            'tipo': 'texto',
            'requerido': False,
            'ancho': 'half',
            'celda_excel': f'G{f_geo}',
        },
        {
            'clave': f'{prefijo}_telefono',
            'etiqueta': f'Sucursal {num_etiqueta} — Teléfono',
            'tipo': 'texto',
            'requerido': False,
            'ancho': 'half',
            'celda_excel': f'A{f_tel}',
        },
        {
            'clave': f'{prefijo}_fax',
            'etiqueta': f'Sucursal {num_etiqueta} — Fax',
            'tipo': 'texto',
            'requerido': False,
            'ancho': 'half',
            'celda_excel': f'D{f_tel}',
        },
        {
            'clave': f'{prefijo}_email',
            'etiqueta': f'Sucursal {num_etiqueta} — Email',
            'tipo': 'texto',
            'requerido': False,
            'ancho': 'half',
            'celda_excel': f'F{f_tel}',
        },
    ]


def _cols_vencimiento_fs_for_005():
    pares = (
        ('venc_registro_mercantil', 'Venc. Reg. Mercantil', 'F', 'actualizar_rm', '¿Actualizar RM?', 'G'),
        ('venc_rif', 'Venc. R.I.F.', 'H', 'actualizar_rif', '¿Actualizar R.I.F.?', 'I'),
        ('venc_permiso_sanitario', 'Venc. Permiso Sanitario', 'J', 'actualizar_ps', '¿Actualizar PS?', 'K'),
        ('venc_junta_directiva', 'Venc. Junta Directiva', 'L', 'actualizar_jd', '¿Actualizar JD?', 'M'),
    )
    cols = []
    for cl_f, et_f, col_f, cl_a, et_a, col_a in pares:
        cols.append({'clave': cl_f, 'etiqueta': et_f, 'celda': col_f, 'tipo': 'fecha'})
        cols.append({
            'clave': cl_a, 'etiqueta': et_a, 'celda': col_a,
            'tipo': 'select', 'opciones': ['SI', 'NO'],
        })
    return cols


MESES_ABREV = (
    ('ene', 'Ene'), ('feb', 'Feb'), ('mar', 'Mar'), ('abr', 'Abr'),
    ('may', 'May'), ('jun', 'Jun'), ('jul', 'Jul'), ('ago', 'Ago'),
    ('sep', 'Sep'), ('oct', 'Oct'), ('nov', 'Nov'), ('dic', 'Dic'),
)


def _col_letra(idx):
    """Convierte índice de columna 1-based (1=A, 27=AA) en letra Excel."""
    res = ''
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        res = chr(65 + rem) + res
    return res


def _cols_meses(col_inicio_idx, *, tipo, opciones=None):
    """Genera las 12 columnas mensuales consecutivas desde ``col_inicio_idx``."""
    cols = []
    for offset, (clave, etiqueta) in enumerate(MESES_ABREV):
        col = {
            'clave': clave,
            'etiqueta': etiqueta,
            'celda': _col_letra(col_inicio_idx + offset),
            'tipo': tipo,
        }
        if opciones is not None:
            col['opciones'] = list(opciones)
        cols.append(col)
    return cols


_OPCIONES_PUNTAJE_BASICO_FS_FOR_006 = [
    {'valor': '2', 'etiqueta': '2 — Cumple totalmente', 'valor_numerico': 2},
    {'valor': '1', 'etiqueta': '1 — Cumple parcialmente', 'valor_numerico': 1},
    {'valor': '0', 'etiqueta': '0 — No cumple', 'valor_numerico': 0},
]

_OPCIONES_PUNTAJE_OPCIONAL_FS_FOR_006 = [
    *_OPCIONES_PUNTAJE_BASICO_FS_FOR_006,
    {'valor': '-', 'etiqueta': '- — No aplica'},
]

_CATEGORIAS_FS_FOR_006 = [
    'Fruver',
    'Carnicos',
    'Lacteos y embutidos',
    'Panaderia y Pasteleria',
    'Viveres',
    'Desechable',
    'Confiteria y Bebidas',
    'Papeleria',
    'Provision de ambiente para las operaciones',
    'Servicio de compras de PTH',
    'Provision de Infraestructura',
]


def _campo_puntaje_fs_for_006(clave, etiqueta, celda, *, requerido=False, ayuda=''):
    """Define un criterio de evaluación reutilizable para ``FS-FOR-006``."""
    base = (
        _OPCIONES_PUNTAJE_BASICO_FS_FOR_006
        if requerido
        else _OPCIONES_PUNTAJE_OPCIONAL_FS_FOR_006
    )
    return {
        'clave': clave,
        'etiqueta': etiqueta,
        'tipo': 'select',
        'requerido': requerido,
        'ancho': 'half',
        'celda_excel': celda,
        'ayuda': ayuda,
        'opciones': copy.deepcopy(base),
    }


def _campo_matriz_puntos(
    clave, etiqueta, bandas, fila_inicio, *,
    requerido=True, etiqueta_banda='Temperatura', ayuda=None,
):
    """Define una tabla tipo ``matriz_puntos`` (días 1..31 x banda)."""
    min_val, max_val, permitir_neg = rango_numerico_de_bandas(bandas)
    col_banda = {
        'clave': 'banda',
        'etiqueta': etiqueta_banda,
        'tipo': 'numero',
        'sugerencias_recientes': True,
        'opciones': list(bandas),
        'permitir_negativos': permitir_neg,
    }
    if min_val is not None:
        col_banda['min_valor'] = min_val
    if max_val is not None:
        col_banda['max_valor'] = max_val

    if ayuda is None:
        if min_val is not None and max_val is not None:
            ayuda = (
                f'Indica el día del mes (1–31) y escribe o elige el valor de '
                f'{etiqueta_banda.lower()} entre {min_val} y {max_val}. Abajo puedes '
                f'elegir si en Excel se marca la banda más cercana (•) o se escribe '
                f'el valor exacto.'
            )
        else:
            ayuda = (
                f'Indica el día del mes (1–31) y registra el valor de '
                f'{etiqueta_banda.lower()}.'
            )

    return {
        'clave': clave,
        'etiqueta': etiqueta,
        'tipo': 'tabla',
        'requerido': requerido,
        'ancho': 'full',
        'ayuda': ayuda,
        'config_tabla': {
            'max_filas': 31,
            'matriz_puntos': {
                'col_inicio': 'B',
                'dias_max': 31,
                'marca': '•',
                'clave_dia': 'dia',
                'clave_banda': 'banda',
                'permitir_modo_excel': True,
                'mapa_filas': {
                    banda: fila_inicio + idx for idx, banda in enumerate(bandas)
                },
            },
            'columnas': [
                {
                    'clave': 'dia',
                    'etiqueta': 'Día (1-31)',
                    'tipo': 'entero',
                    'min_valor': 1,
                    'max_valor': 31,
                },
                col_banda,
            ],
        },
    }


def _cols_turnos_fs_for_017():
    """Genera las 9 columnas numéricas (Mañana/Tarde/Cierre) de ``FS-FOR-017``."""
    turnos = (
        ('manana', 'Mañana', 'C', 'D', 'E'),
        ('tarde', 'Tarde', 'F', 'G', 'H'),
        ('cierre', 'Cierre', 'I', 'J', 'K'),
    )
    cols = []
    for pref, titulo, c_cnt, c_sis, c_dif in turnos:
        cols.extend([
            {'clave': f'{pref}_conteo', 'etiqueta': f'{titulo} Conteo', 'celda': c_cnt, 'tipo': 'numero'},
            {'clave': f'{pref}_sistema', 'etiqueta': f'{titulo} Sistema', 'celda': c_sis, 'tipo': 'numero'},
            {
                'clave': f'{pref}_diferencia',
                'etiqueta': f'{titulo} Diferencia',
                'celda': c_dif,
                'tipo': 'numero',
                'permitir_negativos': True,
            },
        ])
    return cols


def _cols_req_fs_for_015(c_cod, c_desc, c_stk, c_cant):
    """Genera las 4 columnas de requisición de insumos para un bloque de ``FS-FOR-015``."""
    return [
        {'clave': 'codigo', 'etiqueta': 'Código', 'celda': c_cod, 'wrap': True},
        {'clave': 'descripcion', 'etiqueta': 'Descripción', 'celda': c_desc, 'wrap': True},
        {'clave': 'stock', 'etiqueta': 'Stock', 'celda': c_stk, 'wrap': True},
        {'clave': 'cantidad', 'etiqueta': 'Cantidad', 'celda': c_cant, 'tipo': 'numero'},
    ]


DEFINICIONES_DIGITALES = {
    'SNd-FOR-001': {
        'lote': 2,
        'secciones': [
            {
                'titulo': 'Encabezado del Plan',
                'descripcion': 'Periodo y fecha de vigencia semanal del menú hospitalario.',
                'campos': [
                    {
                        'clave': 'mes',
                        'etiqueta': 'Mes',
                        'tipo': 'select',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'B8',
                        'opciones': list(MESES_ES),
                        'ayuda': 'Mes correspondiente al plan de dietas.',
                    },
                    {
                        'clave': 'semana',
                        'etiqueta': 'Semana',
                        'tipo': 'select',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'D8',
                        'opciones': list(SEMANAS_ROMANAS),
                        'ayuda': 'Número de semana dentro del mes (I a V).',
                    },
                    {
                        'clave': 'fecha',
                        'etiqueta': 'Fecha',
                        'tipo': 'fecha',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'F8',
                    },
                ],
            },
            {
                'titulo': 'Desayuno',
                'campos': [_tabla_dieta_snd_001('desayuno', 'Desayuno', 12, 19, 8)],
            },
            {
                'titulo': 'Almuerzo',
                'campos': [_tabla_dieta_snd_001('almuerzo', 'Almuerzo', 21, 26, 6)],
            },
            {
                'titulo': 'Merienda',
                'campos': [_tabla_dieta_snd_001('merienda', 'Merienda', 28, 31, 4)],
            },
            {
                'titulo': 'Cena',
                'campos': [_tabla_dieta_snd_001('cena', 'Cena', 33, 38, 6)],
            },
            {
                'titulo': 'Elaboración y Aprobación',
                'campos': [
                    {
                        'clave': 'elaborado_por',
                        'etiqueta': 'Elaborado por (Nutricionista)',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'C40',
                    },
                    {
                        'clave': 'aprobado_por',
                        'etiqueta': 'Aprobado por (Administrador)',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'I40',
                    },
                ],
            },
        ],
    },
    'SNd-FOR-005': {
        'lote': 2,
        'secciones': [
            {
                'titulo': 'Datos Generales',
                'campos': [
                    {
                        'clave': 'fecha',
                        'etiqueta': 'Fecha de entrega',
                        'tipo': 'fecha',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'L9',
                    },
                ],
            },
            {
                'titulo': 'Desayuno y Almuerzo',
                'campos': [
                    {
                        'clave': 'desayuno_almuerzo',
                        'etiqueta': 'Confirmación de entrega — Desayuno y Almuerzo',
                        'tipo': 'tabla',
                        'requerido': False,
                        'ancho': 'full',
                        'ayuda': 'Máximo 15 registros de pacientes para el bloque Desayuno/Almuerzo.',
                        'config_tabla': {
                            'fila_inicio': 13,
                            'fila_fin': 27,
                            'max_filas': 15,
                            'limpiar_filas': True,
                            'columnas': _columnas_entrega_snd_005('Desayuno', 'Almuerzo'),
                        },
                    },
                ],
            },
            {
                'titulo': 'Merienda y Cena',
                'campos': [
                    {
                        'clave': 'merienda_cena',
                        'etiqueta': 'Confirmación de entrega — Merienda y Cena',
                        'tipo': 'tabla',
                        'requerido': False,
                        'ancho': 'full',
                        'ayuda': 'Máximo 16 registros de pacientes para el bloque Merienda/Cena.',
                        'config_tabla': {
                            'fila_inicio': 37,
                            'fila_fin': 52,
                            'max_filas': 16,
                            'limpiar_filas': True,
                            'columnas': _columnas_entrega_snd_005('Merienda', 'Cena'),
                        },
                    },
                ],
            },
        ],
    },
    'FS-FOR-001': {
        'lote': 2,
        'secciones': [
            {
                'titulo': 'Fecha de Verificación',
                'campos': [
                    {
                        'clave': 'fecha',
                        'etiqueta': 'Fecha',
                        'tipo': 'fecha',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'A8',
                    },
                ],
            },
            {
                'titulo': 'Lista de Verificación (No Conformidades)',
                'descripcion': 'Indique Sí o No para cada condición observada en almacén.',
                'campos': _campos_checklist_fs_for_001(),
            },
            {
                'titulo': 'Responsables',
                'campos': [
                    {
                        'clave': 'cargo_inventario',
                        'etiqueta': 'Cargo — Responsable del inventario',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'B24',
                    },
                    {
                        'clave': 'firma_inventario',
                        'etiqueta': 'Firma / Nombre — Responsable del inventario',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'B25',
                    },
                    {
                        'clave': 'cargo_verificacion',
                        'etiqueta': 'Cargo — Responsable de la verificación',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'F24',
                    },
                    {
                        'clave': 'firma_verificacion',
                        'etiqueta': 'Firma / Nombre — Responsable de la verificación',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'F25',
                    },
                ],
            },
        ],
    },
    'FS-FOR-002': {
        'lote': 2,
        'secciones': [
            {
                'titulo': 'Control Diario de Almuerzos',
                'campos': [
                    {
                        'clave': 'fecha',
                        'etiqueta': 'Fecha',
                        'tipo': 'fecha',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'D8',
                    },
                    {
                        'clave': 'almuerzos',
                        'etiqueta': 'Pesaje y control de almuerzos',
                        'tipo': 'tabla',
                        'requerido': True,
                        'ancho': 'full',
                        'ayuda': 'Máximo 12 platos o componentes del menú diario.',
                        'config_tabla': {
                            'fila_inicio': 11,
                            'fila_fin': 22,
                            'max_filas': 12,
                            'limpiar_filas': True,
                            'columnas': [
                                {'clave': 'menu', 'etiqueta': 'Menú', 'celda': 'A', 'wrap': True},
                                {'clave': 'peso_total', 'etiqueta': 'Peso Total', 'celda': 'B', 'tipo': 'numero'},
                                {'clave': 'menos_molde', 'etiqueta': 'Menos Molde', 'celda': 'C', 'tipo': 'numero'},
                                {'clave': 'peso_neto', 'etiqueta': 'Peso Neto', 'celda': 'D', 'tipo': 'numero'},
                                {'clave': 'sobrante', 'etiqueta': 'Sobrante', 'celda': 'E', 'tipo': 'numero'},
                                {'clave': 'observaciones', 'etiqueta': 'Observaciones', 'celda': 'F', 'merge': 'F:I', 'wrap': True},
                            ],
                        },
                    },
                    {
                        'clave': 'total_comida_pesada',
                        'etiqueta': 'Total comida pesada',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'D23',
                    },
                ],
            },
            {
                'titulo': 'Responsables',
                'campos': [
                    {
                        'clave': 'coordinador',
                        'etiqueta': 'Coordinador de Fuente de Soda',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'B26',
                    },
                    {
                        'clave': 'asistente',
                        'etiqueta': 'Asistente de Fuente de Soda',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'F26',
                    },
                ],
            },
        ],
    },
    'FS-FOR-030': {
        'lote': 2,
        'secciones': [
            {
                'titulo': 'Matriz de Plan de Comunicación',
                'campos': [
                    {
                        'clave': 'comunicaciones',
                        'etiqueta': 'Comunicaciones planificadas',
                        'tipo': 'tabla',
                        'requerido': True,
                        'ancho': 'full',
                        'ayuda': 'Máximo 5 filas por hoja según plantilla oficial.',
                        'config_tabla': {
                            'fila_inicio': 9,
                            'fila_fin': 13,
                            'max_filas': 5,
                            'limpiar_filas': True,
                            'estilo_fila': 9,
                            'columnas': [
                                {'clave': 'parte_interesada', 'etiqueta': '¿A quién? Parte Interesada', 'celda': 'A', 'wrap': True},
                                {'clave': 'necesidad_expectativa', 'etiqueta': 'Necesidad y Expectativa', 'celda': 'B', 'wrap': True},
                                {'clave': 'requisito_especifico', 'etiqueta': 'Requisito Específico', 'celda': 'C', 'wrap': True},
                                {'clave': 'responsable', 'etiqueta': '¿Quién? Responsable', 'celda': 'D', 'wrap': True},
                                {'clave': 'que_comunicar', 'etiqueta': 'Qué Comunicar', 'celda': 'E', 'wrap': True},
                                {'clave': 'canal_medio', 'etiqueta': '¿Cómo? Canal / Medio', 'celda': 'F', 'wrap': True},
                                {'clave': 'frecuencia', 'etiqueta': '¿Cuándo? Frecuencia', 'celda': 'G', 'wrap': True},
                            ],
                        },
                    },
                ],
            },
        ],
    },
    'FS-FOR-032': {
        'lote': 2,
        'secciones': [
            {
                'titulo': 'Datos del Cliente',
                'campos': [
                    {
                        'clave': 'nombre',
                        'etiqueta': 'Nombre',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'A16',
                    },
                    {
                        'clave': 'telefono',
                        'etiqueta': 'Teléfono',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'D16',
                    },
                    {
                        'clave': 'email',
                        'etiqueta': 'Email',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'G16',
                    },
                    {
                        'clave': 'motivo_seleccion',
                        'etiqueta': '¿Por qué seleccionó a Fuente de Soda Policlínica?',
                        'tipo': 'select',
                        'requerido': False,
                        'ancho': 'full',
                        'celda_excel': 'F20',
                        'opciones': [
                            'Por Referencia',
                            'Por Reconocimiento de la Marca',
                            'Redes Sociales/ Paginas Web',
                        ],
                    },
                ],
            },
            {
                'titulo': 'Evaluación del Servicio',
                'campos': [
                    {
                        'clave': 'evaluacion',
                        'etiqueta': 'Ítems evaluados',
                        'tipo': 'tabla',
                        'requerido': True,
                        'ancho': 'full',
                        'ayuda': 'Máximo 6 aspectos evaluados (escala 5 a 1).',
                        'config_tabla': {
                            'fila_inicio': 24,
                            'fila_fin': 29,
                            'max_filas': 6,
                            'limpiar_filas': True,
                            'columnas': [
                                {'clave': 'item', 'etiqueta': 'Ítem', 'celda': 'A', 'merge': 'A:D', 'wrap': True},
                                {
                                    'clave': 'calificacion',
                                    'etiqueta': 'Nivel de Satisfacción',
                                    'tipo': 'marca_opciones',
                                    'celdas_marca': {'5': 'E', '4': 'F', '3': 'G', '2': 'H', '1': 'I'},
                                    'opciones': [
                                        {'valor': '5', 'etiqueta': 'Totalmente Satisfecho (5)'},
                                        {'valor': '4', 'etiqueta': 'Muy Satisfecho (4)'},
                                        {'valor': '3', 'etiqueta': 'Neutral (3)'},
                                        {'valor': '2', 'etiqueta': 'Poco Satisfecho (2)'},
                                        {'valor': '1', 'etiqueta': 'Nunca Satisfecho (1)'},
                                    ],
                                },
                            ],
                        },
                    },
                ],
            },
            {
                'titulo': 'Observaciones y Sugerencias',
                'campos': [
                    {
                        'clave': 'observaciones',
                        'etiqueta': 'Observaciones y Sugerencias',
                        'tipo': 'textarea',
                        'requerido': False,
                        'ancho': 'full',
                        'celda_excel': 'A30',
                    },
                ],
            },
        ],
    },
    'FS-FOR-004': {
        'lote': 3,
        'secciones': [
            {
                'titulo': 'A.1 Información General de la Empresa',
                'campos': [
                    {
                        'clave': 'razon_social',
                        'etiqueta': '1. Razón Social',
                        'tipo': 'texto',
                        'requerido': True,
                        'ancho': 'full',
                        'celda_excel': 'A9',
                    },
                    {
                        'clave': 'direccion',
                        'etiqueta': '2. Dirección',
                        'tipo': 'texto',
                        'requerido': True,
                        'ancho': 'full',
                        'celda_excel': 'A10',
                    },
                    {
                        'clave': 'rif',
                        'etiqueta': '3. RIF',
                        'tipo': 'texto',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'A11',
                    },
                    {
                        'clave': 'nit',
                        'etiqueta': '4. NIT',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'E11',
                    },
                    {
                        'clave': 'ciudad',
                        'etiqueta': '5. Ciudad',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'A12',
                    },
                    {
                        'clave': 'estado',
                        'etiqueta': '6. Estado',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'D12',
                    },
                    {
                        'clave': 'pais',
                        'etiqueta': '7. País',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'G12',
                    },
                    {
                        'clave': 'telefono',
                        'etiqueta': '8. Teléfono',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'A13',
                    },
                    {
                        'clave': 'fax',
                        'etiqueta': '9. Fax',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'D13',
                    },
                    {
                        'clave': 'email',
                        'etiqueta': '10. Email',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'F13',
                    },
                ],
            },
            {
                'titulo': 'A.2 Sucursales (opcional)',
                'campos': (
                    _campos_sucursal_fs_for_004('suc1', 1, 15, 16, 17)
                    + _campos_sucursal_fs_for_004('suc2', 2, 18, 19, 20)
                ),
            },
            {
                'titulo': 'A.3 Representantes Legales y A.4 Personas Contacto de Ventas',
                'campos': [
                    {
                        'clave': 'representantes',
                        'etiqueta': 'A.3 Representante(s) Legal(es)',
                        'tipo': 'tabla',
                        'requerido': False,
                        'ancho': 'full',
                        'ayuda': 'Máximo 2 representantes legales.',
                        'config_tabla': {
                            'fila_inicio': 23,
                            'fila_fin': 24,
                            'max_filas': 2,
                            'limpiar_filas': True,
                            'columnas': [
                                {'clave': 'nombre', 'etiqueta': 'Nombre y Apellido', 'celda': 'A', 'merge': 'A:B', 'wrap': True},
                                {'clave': 'ci', 'etiqueta': 'C.I.', 'celda': 'C', 'merge': 'C:D'},
                                {'clave': 'nacionalidad', 'etiqueta': 'Nacionalidad', 'celda': 'E', 'merge': 'E:F'},
                                {'clave': 'cargo', 'etiqueta': 'Cargo', 'celda': 'G', 'merge': 'G:H', 'wrap': True},
                            ],
                        },
                    },
                    {
                        'clave': 'contactos_ventas',
                        'etiqueta': 'A.4 Persona(s) Contacto de Ventas',
                        'tipo': 'tabla',
                        'requerido': False,
                        'ancho': 'full',
                        'ayuda': 'Máximo 2 contactos de ventas.',
                        'config_tabla': {
                            'fila_inicio': 27,
                            'fila_fin': 28,
                            'max_filas': 2,
                            'limpiar_filas': True,
                            'columnas': [
                                {'clave': 'nombre', 'etiqueta': 'Nombre y Apellido', 'celda': 'A', 'merge': 'A:D', 'wrap': True},
                                {'clave': 'telefono_ext', 'etiqueta': 'Teléfono y Extensión', 'celda': 'E', 'merge': 'E:H', 'wrap': True},
                            ],
                        },
                    },
                ],
            },
            {
                'titulo': 'B. Productos, Control de Calidad y Reclamos',
                'campos': [
                    {
                        'clave': 'productos',
                        'etiqueta': '1. Productos que suministra (Relacione)',
                        'tipo': 'textarea',
                        'requerido': False,
                        'ancho': 'full',
                        'celda_excel': 'A31:H31',
                    },
                    {
                        'clave': 'control_fabricante',
                        'etiqueta': '1.1 Si es fabricante: actividades de control de calidad',
                        'tipo': 'textarea',
                        'requerido': False,
                        'ancho': 'full',
                        'celda_excel': 'A33:H33',
                    },
                    {
                        'clave': 'control_no_fabricante',
                        'etiqueta': '1.2 Si no es fabricante: actividades de control para productos suministrados',
                        'tipo': 'textarea',
                        'requerido': False,
                        'ancho': 'full',
                        'celda_excel': 'A35:H35',
                    },
                    {
                        'clave': 'certificacion_calidad',
                        'etiqueta': '1.3.1 ¿Posee certificación de calidad? ¿Cuál?',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'full',
                        'celda_excel': 'A36',
                        'ayuda': 'Indique la certificación vigente (dejar vacío si no aplica).',
                    },
                    {
                        'clave': 'proceso_implantacion',
                        'etiqueta': '1.3.2 En proceso de implantación: ¿Cuál?',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'full',
                        'celda_excel': 'A37',
                        'ayuda': 'Indique la norma en implantación (dejar vacío si no aplica).',
                    },
                    {
                        'clave': 'sin_certificacion',
                        'etiqueta': '1.3.3 No posee certificación',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'full',
                        'celda_excel': 'A38',
                        'ayuda': 'Escriba Sí/X u observación si no posee certificación.',
                    },
                    {
                        'clave': 'capacidad_reclamos',
                        'etiqueta': '2.1 Capacidad de respuesta ante solución de reclamos',
                        'tipo': 'textarea',
                        'requerido': False,
                        'ancho': 'full',
                        'celda_excel': 'A41:H44',
                    },
                ],
            },
            {
                'titulo': 'Condiciones Comerciales y Firma',
                'campos': [
                    {
                        'clave': 'tiempo_entrega',
                        'etiqueta': '3. Tiempo de entrega',
                        'tipo': 'select',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': '',
                        'opciones': [
                            {'valor': '15_30', 'etiqueta': '3.1 Entre 15 y 30 días', 'celda_marca': 'D52'},
                            {'valor': '8_14', 'etiqueta': '3.2 Entre 8 y 14 días', 'celda_marca': 'D53'},
                            {'valor': 'menor_8', 'etiqueta': '3.3 Menor a 8 días', 'celda_marca': 'D54'},
                        ],
                    },
                    {
                        'clave': 'obs_tiempo_entrega',
                        'etiqueta': 'Observaciones (Tiempo de entrega)',
                        'tipo': 'textarea',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'E52:H54',
                    },
                    {
                        'clave': 'condiciones_pago',
                        'etiqueta': '4. Condiciones de pago',
                        'tipo': 'select',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': '',
                        'opciones': [
                            {'valor': 'pronto_pago', 'etiqueta': '4.1 Pronto Pago', 'celda_marca': 'D56'},
                            {'valor': 'credito_15_30', 'etiqueta': '4.2 Crédito entre 15 y 30 días', 'celda_marca': 'D57'},
                            {'valor': 'credito_8_15', 'etiqueta': '4.3 Crédito entre 8 y 15 días', 'celda_marca': 'D58'},
                            {'valor': 'contado', 'etiqueta': '4.4 De contado', 'celda_marca': 'D59'},
                        ],
                    },
                    {
                        'clave': 'obs_condiciones_pago',
                        'etiqueta': 'Observaciones (Condiciones de pago)',
                        'tipo': 'textarea',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'E56:H59',
                    },
                    {
                        'clave': 'suministrado_nombre',
                        'etiqueta': 'Información suministrada por (Nombre)',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'A62',
                    },
                    {
                        'clave': 'suministrado_firma',
                        'etiqueta': 'Firma / Sello del proveedor',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'E61',
                    },
                ],
            },
        ],
    },
    'FS-FOR-005': {
        'lote': 3,
        'secciones': [
            {
                'titulo': 'Registro de Proveedores',
                'campos': [
                    {
                        'clave': 'proveedores',
                        'etiqueta': 'Listado de proveedores registrados',
                        'tipo': 'tabla',
                        'requerido': True,
                        'ancho': 'full',
                        'ayuda': 'Máximo 19 proveedores por hoja. Se limpian fechas y fórmulas de ejemplo de la plantilla.',
                        'config_tabla': {
                            'fila_inicio': 9,
                            'fila_fin': 27,
                            'max_filas': 19,
                            'limpiar_filas': True,
                            'estilo_fila': 9,
                            'estilo_fila_forzar': True,
                            'columnas': [
                                {'clave': 'razon_social', 'etiqueta': 'Razón Social', 'celda': 'A', 'wrap': True},
                                {
                                    'clave': 'tipo_proveedor',
                                    'etiqueta': 'Tipo de Proveedor',
                                    'celda': 'B',
                                    'tipo': 'select',
                                    'opciones': ['CRITICO', 'NO CRITICO'],
                                },
                                {'clave': 'direccion', 'etiqueta': 'Dirección', 'celda': 'C', 'wrap': True},
                                {'clave': 'telefono', 'etiqueta': 'Teléfono', 'celda': 'D'},
                                {'clave': 'persona_contacto', 'etiqueta': 'Persona Contacto', 'celda': 'E', 'wrap': True},
                            ] + _cols_vencimiento_fs_for_005(),
                        },
                    },
                ],
            },
        ],
    },
    'FS-FOR-028': {
        'lote': 3,
        'secciones': [
            {
                'titulo': 'Registro de Llamadas al Cliente',
                'campos': [
                    {
                        'clave': 'llamadas',
                        'etiqueta': 'Llamadas de postventa realizadas',
                        'tipo': 'tabla',
                        'requerido': True,
                        'ancho': 'full',
                        'ayuda': 'Máximo 50 llamadas por registro. La exportación PDF se ajusta dinámicamente a las filas usadas.',
                        'config_tabla': {
                            'fila_inicio': 9,
                            'fila_fin': 58,
                            'max_filas': 50,
                            'limpiar_filas': True,
                            'columnas': [
                                {'clave': 'fecha_llamada', 'etiqueta': 'Fecha de la Llamada', 'celda': 'A', 'tipo': 'fecha'},
                                {'clave': 'hora_llamada', 'etiqueta': 'Hora de Llamada', 'celda': 'B', 'tipo': 'hora'},
                                {'clave': 'correo_cliente', 'etiqueta': 'Correo Electrónico', 'celda': 'C'},
                                {'clave': 'telefono_cliente', 'etiqueta': 'Teléfono del Cliente', 'celda': 'D'},
                                {
                                    'clave': 'responsable',
                                    'etiqueta': 'Responsable',
                                    'celda': 'E',
                                    'tipo': 'combo',
                                    'opciones': ['ADMINISTRADOR'],
                                },
                                {
                                    'clave': 'observaciones',
                                    'etiqueta': 'Observaciones',
                                    'celda': 'F',
                                    'tipo': 'combo',
                                    'wrap': True,
                                    'opciones': [
                                        'CLIENTE CONFORME',
                                        'CLIENTE NO UBICADO',
                                        'CLIENTE EXCLUIDO DE POSTVENTA',
                                    ],
                                },
                            ],
                        },
                    },
                ],
            },
        ],
    },
    # -----------------------------------------------------------------
    # LOTE 4: 5 formatos tabulares limpios
    # -----------------------------------------------------------------
    'FS-FOR-014': {
        'lote': 4,
        'secciones': [
            {
                'titulo': 'Identificación del Plan',
                'campos': [
                    {
                        'clave': 'anio',
                        'etiqueta': 'Año',
                        'tipo': 'entero',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'B9',
                        'ayuda': 'Año del plan (ej. 2026)',
                    },
                ],
            },
            {
                'titulo': 'Cronograma Mensual por Proveedor',
                'campos': [
                    {
                        'clave': 'proveedores',
                        'etiqueta': 'Plan de control de plagas y roedores',
                        'tipo': 'tabla',
                        'requerido': True,
                        'ancho': 'full',
                        'config_tabla': {
                            'fila_inicio': 11,
                            'fila_fin': 11,
                            'max_filas': 25,
                            'limpiar_filas': True,
                            'estilo_fila': 11,
                            'estilo_fila_forzar': True,
                            'columnas': [
                                {
                                    'clave': 'proveedor',
                                    'etiqueta': 'Proveedor',
                                    'celda': 'A',
                                    'wrap': True,
                                },
                                *_cols_meses(2, tipo='select', opciones=['X']),
                            ],
                        },
                    },
                ],
            },
        ],
    },
    'FS-FOR-021': {
        'lote': 4,
        'secciones': [
            {
                'titulo': 'Registro de Desinfección de Utensilios',
                'campos': [
                    {
                        'clave': 'registros',
                        'etiqueta': 'Registros diarios de desinfección',
                        'tipo': 'tabla',
                        'requerido': True,
                        'ancho': 'full',
                        'config_tabla': {
                            'fila_inicio': 11,
                            'fila_fin': 41,
                            'max_filas': 31,
                            'limpiar_filas': True,
                            'columnas': [
                                {
                                    'clave': 'dia',
                                    'etiqueta': 'Día',
                                    'celda': 'A',
                                    'tipo': 'fecha',
                                },
                                {
                                    'clave': 'turno',
                                    'etiqueta': 'Turno',
                                    'celda': 'B',
                                    'tipo': 'marca_opciones',
                                    'opciones': ['M', 'T'],
                                    'celdas_marca': {'M': 'B', 'T': 'C'},
                                },
                                {
                                    'clave': 'temp_c',
                                    'etiqueta': 'T °C (o N/A)',
                                    'celda': 'D',
                                    'wrap': True,
                                },
                                {
                                    'clave': 'metodo',
                                    'etiqueta': 'Método (Manual/Máquina)',
                                    'celda': 'E',
                                    'merge': 'E:I',
                                    'wrap': True,
                                    'tipo': 'combo',
                                    'opciones': ['MANUAL', 'MAQUINA'],
                                },
                                {
                                    'clave': 'quimico',
                                    'etiqueta': 'Químico usado',
                                    'celda': 'J',
                                    'merge': 'J:K',
                                    'wrap': True,
                                    'tipo': 'combo',
                                    'opciones': [
                                        'CLORO',
                                        'AMONIO CUATERNARIO (QUATS)',
                                        'N/A',
                                    ],
                                },
                                {
                                    'clave': 'secado',
                                    'etiqueta': 'Secado',
                                    'celda': 'L',
                                    'tipo': 'si_no',
                                    'celda_si': 'L',
                                    'celda_no': 'M',
                                    'marca': 'X',
                                },
                                {
                                    'clave': 'firma',
                                    'etiqueta': 'Firma',
                                    'celda': 'N',
                                    'merge': 'N:O',
                                    'wrap': True,
                                },
                            ],
                        },
                    },
                ],
            },
        ],
    },
    'FS-FOR-027': {
        'lote': 4,
        'secciones': [
            {
                'titulo': 'Requisitos de las Partes Interesadas',
                'campos': [
                    {
                        'clave': 'requisitos',
                        'etiqueta': 'Partes interesadas y requisitos pertinentes',
                        'tipo': 'tabla',
                        'requerido': True,
                        'ancho': 'full',
                        'config_tabla': {
                            'fila_inicio': 11,
                            'fila_fin': 25,
                            'max_filas': 15,
                            'limpiar_filas': True,
                            'columnas': [
                                {
                                    'clave': 'partes_interesadas',
                                    'etiqueta': 'Partes interesadas',
                                    'celda': 'A',
                                    'wrap': True,
                                },
                                {
                                    'clave': 'necesidades_expectativas',
                                    'etiqueta': 'Necesidades y expectativas',
                                    'celda': 'B',
                                    'merge': 'B:C',
                                    'wrap': True,
                                },
                                {
                                    'clave': 'requisitos',
                                    'etiqueta': 'Requisitos',
                                    'celda': 'D',
                                    'merge': 'D:F',
                                    'wrap': True,
                                },
                                {
                                    'clave': 'responsable',
                                    'etiqueta': 'Responsable de cumplimiento',
                                    'celda': 'G',
                                    'merge': 'G:H',
                                    'wrap': True,
                                },
                            ],
                        },
                    },
                ],
            },
        ],
    },
    'FS-FOR-010': {
        'lote': 4,
        'secciones': [
            {
                'titulo': 'Datos de la Solicitud',
                'campos': [
                    {
                        'clave': 'fecha',
                        'etiqueta': 'Fecha',
                        'tipo': 'fecha',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'F8',
                    },
                ],
            },
            {
                'titulo': 'Productos Solicitados',
                'campos': [
                    {
                        'clave': 'requerimientos',
                        'etiqueta': 'Lista de requerimientos',
                        'tipo': 'tabla',
                        'requerido': True,
                        'ancho': 'full',
                        'config_tabla': {
                            'fila_inicio': 11,
                            'fila_fin': 27,
                            'max_filas': 17,
                            'limpiar_filas': True,
                            'columnas': [
                                {
                                    'clave': 'item',
                                    'etiqueta': 'Ítem',
                                    'celda': 'A',
                                    'tipo': 'entero',
                                },
                                {
                                    'clave': 'codigo',
                                    'etiqueta': 'Código del producto',
                                    'celda': 'B',
                                },
                                {
                                    'clave': 'descripcion',
                                    'etiqueta': 'Descripción del producto',
                                    'celda': 'C',
                                    'merge': 'C:D',
                                    'wrap': True,
                                },
                                {
                                    'clave': 'cantidad',
                                    'etiqueta': 'Cantidad',
                                    'celda': 'E',
                                    'tipo': 'numero',
                                },
                                {
                                    'clave': 'observacion',
                                    'etiqueta': 'Observación',
                                    'celda': 'F',
                                    'merge': 'F:G',
                                    'wrap': True,
                                },
                            ],
                        },
                    },
                ],
            },
            {
                'titulo': 'Responsables',
                'campos': [
                    {
                        'clave': 'realizado_por',
                        'etiqueta': 'Realizado por',
                        'tipo': 'texto',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'B29',
                    },
                    {
                        'clave': 'revisado_por',
                        'etiqueta': 'Revisado por',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'E29',
                    },
                ],
            },
        ],
    },
    'FS-FOR-007': {
        'lote': 4,
        'secciones': [
            {
                'titulo': 'Política de la Calidad',
                'campos': [
                    {
                        'clave': 'politica_calidad',
                        'etiqueta': 'Política de la calidad',
                        'tipo': 'textarea',
                        'requerido': True,
                        'ancho': 'full',
                        'celda_excel': 'A11:B14',
                    },
                ],
            },
            {
                'titulo': 'Objetivos e Indicadores Mensuales',
                'campos': [
                    {
                        'clave': 'objetivos',
                        'etiqueta': 'Matriz de objetivos e indicadores',
                        'tipo': 'tabla',
                        'requerido': True,
                        'ancho': 'full',
                        'config_tabla': {
                            'fila_inicio': 11,
                            'fila_fin': 14,
                            'max_filas': 4,
                            'limpiar_filas': True,
                            'columnas': [
                                {
                                    'clave': 'objetivo_general',
                                    'etiqueta': 'Objetivo general',
                                    'celda': 'C',
                                    'merge': 'C:D',
                                    'wrap': True,
                                },
                                {
                                    'clave': 'objetivo_especifico',
                                    'etiqueta': 'Objetivo específico',
                                    'celda': 'E',
                                    'merge': 'E:F',
                                    'wrap': True,
                                },
                                {
                                    'clave': 'procesos',
                                    'etiqueta': 'Procesos',
                                    'celda': 'G',
                                    'merge': 'G:H',
                                    'wrap': True,
                                },
                                {
                                    'clave': 'responsable',
                                    'etiqueta': 'Responsable',
                                    'celda': 'I',
                                    'merge': 'I:J',
                                    'wrap': True,
                                },
                                {
                                    'clave': 'nombre_indicador',
                                    'etiqueta': 'Nombre del indicador',
                                    'celda': 'K',
                                    'merge': 'K:L',
                                    'wrap': True,
                                },
                                {
                                    'clave': 'formula_indicador',
                                    'etiqueta': 'Fórmula del indicador',
                                    'celda': 'M',
                                    'merge': 'M:N',
                                    'wrap': True,
                                },
                                {
                                    'clave': 'meta',
                                    'etiqueta': 'Meta',
                                    'celda': 'O',
                                    'wrap': True,
                                },
                                {
                                    'clave': 'frecuencia',
                                    'etiqueta': 'Frecuencia',
                                    'celda': 'P',
                                    'wrap': True,
                                },
                                *_cols_meses(17, tipo='numero'),
                            ],
                        },
                    },
                ],
            },
        ],
    },
    # -----------------------------------------------------------------
    # LOTE 5: 6 formatos con fórmulas
    # -----------------------------------------------------------------
    'FS-FOR-003': {
        'lote': 5,
        'secciones': [
            {
                'titulo': 'Tabulación Mensual de Consulta de Coincidencia',
                'campos': [
                    {
                        'clave': 'consulta_coincidencia',
                        'etiqueta': 'Respuestas y clientes atendidos por mes',
                        'tipo': 'tabla',
                        'requerido': True,
                        'ancho': 'full',
                        'config_tabla': {
                            'fila_inicio': 10,
                            'fila_fin': 21,
                            'max_filas': 12,
                            'limpiar_filas': False,
                            'columna_fija': 'mes',
                            'filas_fijas': [m.upper() for m in MESES_ES],
                            'columnas': [
                                {
                                    'clave': 'mes',
                                    'etiqueta': 'Mes',
                                    'celda': 'B',
                                    'solo_lectura': True,
                                },
                                {
                                    'clave': 'si',
                                    'etiqueta': 'Respuestas SÍ',
                                    'celda': 'C',
                                    'tipo': 'entero',
                                },
                                {
                                    'clave': 'no',
                                    'etiqueta': 'Respuestas NO',
                                    'celda': 'D',
                                    'tipo': 'entero',
                                },
                                {
                                    'clave': 'clientes_atendidos',
                                    'etiqueta': 'Clientes atendidos según sistema (N)',
                                    'celda': 'E',
                                    'tipo': 'entero',
                                },
                            ],
                        },
                    },
                ],
            },
        ],
    },
    'FS-FOR-031': {
        'lote': 5,
        'secciones': [
            {
                'titulo': 'Identificación',
                'campos': [
                    {
                        'clave': 'anio',
                        'etiqueta': 'Año',
                        'tipo': 'entero',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'A31',
                    },
                ],
            },
            {
                'titulo': 'Medición Mensual de Muestra',
                'campos': [
                    {
                        'clave': 'muestra_mensual',
                        'etiqueta': 'Clientes atendidos del mismo mes del año anterior',
                        'tipo': 'tabla',
                        'requerido': True,
                        'ancho': 'full',
                        'config_tabla': {
                            'fila_inicio': 32,
                            'fila_fin': 43,
                            'max_filas': 12,
                            'limpiar_filas': False,
                            'columna_fija': 'mes',
                            'filas_fijas': [m.upper() for m in (MESES_ES[9:] + MESES_ES[:9])],
                            'columnas': [
                                {
                                    'clave': 'mes',
                                    'etiqueta': 'Mes',
                                    'celda': 'A',
                                    'solo_lectura': True,
                                },
                                {
                                    'clave': 'clientes_atendidos',
                                    'etiqueta': 'Clientes atendidos año anterior (N)',
                                    'celda': 'B',
                                    'merge': 'B:C',
                                    'tipo': 'entero',
                                },
                            ],
                        },
                    },
                ],
            },
        ],
    },
    'FS-FOR-006': {
        'lote': 5,
        'secciones': [
            {
                'titulo': 'Datos del Proveedor',
                'campos': [
                    {
                        'clave': 'razon_social',
                        'etiqueta': 'Razón social del proveedor',
                        'tipo': 'texto',
                        'requerido': True,
                        'ancho': 'full',
                        'celda_excel': 'A9',
                    },
                    {
                        'clave': 'rif',
                        'etiqueta': 'Nº de R.I.F.',
                        'tipo': 'texto',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'G9',
                    },
                    {
                        'clave': 'categoria',
                        'etiqueta': 'Categoría que provee',
                        'tipo': 'select',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'D10',
                        'opciones': list(_CATEGORIAS_FS_FOR_006),
                    },
                ],
            },
            {
                'titulo': 'Criterios de Evaluación',
                'campos': [
                    _campo_puntaje_fs_for_006(
                        'criterio_1',
                        'Criterio 1 (Cantidades solicitadas / Plazos de entrega)',
                        'H12',
                        requerido=True,
                    ),
                    _campo_puntaje_fs_for_006(
                        'criterio_2',
                        'Criterio 2 (Plazos de entrega / Calidad de servicio)',
                        'H13',
                        requerido=True,
                    ),
                    _campo_puntaje_fs_for_006(
                        'criterio_3',
                        'Criterio 3 (Condiciones de entrega)',
                        'H14',
                        ayuda="Dejar vacío o '-' para Provisión de Infraestructura.",
                    ),
                    _campo_puntaje_fs_for_006(
                        'criterio_4',
                        'Criterio 4 (Calidad de servicio)',
                        'H15',
                        ayuda="Dejar vacío o '-' para Provisión de Infraestructura.",
                    ),
                    _campo_puntaje_fs_for_006(
                        'criterio_5',
                        'Criterio 5 (Garantía de servicio)',
                        'H16',
                        ayuda=(
                            "Solo aplica para Fruver, Carnicos, Lacteos y embutidos, "
                            "Panaderia y Pasteleria, Viveres, Desechable y Confiteria y "
                            "Bebidas; dejar vacío o '-' para las demás categorías."
                        ),
                    ),
                ],
            },
            {
                'titulo': 'Observaciones y Evaluador',
                'campos': [
                    {
                        'clave': 'observaciones',
                        'etiqueta': 'Observaciones / Seguimiento a acciones',
                        'tipo': 'textarea',
                        'requerido': False,
                        'ancho': 'full',
                        'celda_excel': 'A23:H28',
                    },
                    {
                        'clave': 'evaluador_nombre',
                        'etiqueta': 'Nombre del evaluador',
                        'tipo': 'texto',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'A31',
                    },
                    {
                        'clave': 'evaluador_firma',
                        'etiqueta': 'Firma del evaluador',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'E31',
                    },
                    {
                        'clave': 'fecha_evaluacion',
                        'etiqueta': 'Fecha de evaluación',
                        'tipo': 'fecha',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'G30',
                    },
                ],
            },
        ],
    },
    'FS-FOR-008': {
        'lote': 5,
        'secciones': [
            {
                'titulo': 'Datos del Presupuesto y Cliente',
                'campos': [
                    {
                        'clave': 'fecha',
                        'etiqueta': 'Fecha',
                        'tipo': 'fecha',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'E9',
                    },
                    {
                        'clave': 'num_presupuesto',
                        'etiqueta': 'Nº de Presupuesto',
                        'tipo': 'texto',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'E10',
                    },
                    {
                        'clave': 'codigo_cliente',
                        'etiqueta': 'Código del cliente',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'D12',
                    },
                    {
                        'clave': 'cliente',
                        'etiqueta': 'Nombre o razón social del cliente',
                        'tipo': 'texto',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'E12',
                    },
                    {
                        'clave': 'rif_cliente',
                        'etiqueta': 'R.I.F. del cliente',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'E13',
                    },
                    {
                        'clave': 'correo_cliente',
                        'etiqueta': 'Correo electrónico',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'E14',
                    },
                    {
                        'clave': 'direccion_cliente',
                        'etiqueta': 'Dirección del cliente',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'full',
                        'celda_excel': 'E15',
                    },
                    {
                        'clave': 'telefono_cliente',
                        'etiqueta': 'Teléfono',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'E18',
                    },
                ],
            },
            {
                'titulo': 'Detalle de Artículos',
                'campos': [
                    {
                        'clave': 'articulos',
                        'etiqueta': 'Artículos cotizados',
                        'tipo': 'tabla',
                        'requerido': True,
                        'ancho': 'full',
                        'config_tabla': {
                            'fila_inicio': 20,
                            'fila_fin': 40,
                            'max_filas': 21,
                            'limpiar_filas': True,
                            'columnas': [
                                {
                                    'clave': 'articulo',
                                    'etiqueta': 'Artículo / Código',
                                    'celda': 'A',
                                    'wrap': True,
                                },
                                {
                                    'clave': 'unidades',
                                    'etiqueta': 'Unidades',
                                    'celda': 'B',
                                    'tipo': 'numero',
                                },
                                {
                                    'clave': 'descripcion',
                                    'etiqueta': 'Descripción',
                                    'celda': 'C',
                                    'merge': 'C:F',
                                    'wrap': True,
                                },
                                {
                                    'clave': 'precio',
                                    'etiqueta': 'Precio unitario',
                                    'celda': 'G',
                                    'tipo': 'numero',
                                },
                            ],
                        },
                    },
                ],
            },
            {
                'titulo': 'Observaciones',
                'campos': [
                    {
                        'clave': 'observaciones',
                        'etiqueta': 'Observaciones',
                        'tipo': 'textarea',
                        'requerido': False,
                        'ancho': 'full',
                        'celda_excel': 'A48:H53',
                    },
                ],
            },
        ],
    },
    'FS-FOR-009': {
        'lote': 5,
        'secciones': [
            {
                'titulo': 'Datos de la Orden y Proveedor',
                'campos': [
                    {
                        'clave': 'fecha',
                        'etiqueta': 'Fecha',
                        'tipo': 'fecha',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'F10',
                    },
                    {
                        'clave': 'num_orden',
                        'etiqueta': 'Orden de Compra Nº',
                        'tipo': 'texto',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'F12',
                    },
                    {
                        'clave': 'codigo_empresa',
                        'etiqueta': 'Código de la empresa',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'C14',
                    },
                    {
                        'clave': 'empresa_proveedora',
                        'etiqueta': 'Empresa proveedora',
                        'tipo': 'texto',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'C16',
                    },
                    {
                        'clave': 'direccion_proveedor',
                        'etiqueta': 'Dirección del proveedor',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'full',
                        'celda_excel': 'C18',
                    },
                    {
                        'clave': 'condiciones_compra',
                        'etiqueta': 'Condiciones de compra',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'full',
                        'celda_excel': 'C20',
                    },
                ],
            },
            {
                'titulo': 'Productos Solicitados',
                'campos': [
                    {
                        'clave': 'productos',
                        'etiqueta': 'Detalle de productos',
                        'tipo': 'tabla',
                        'requerido': True,
                        'ancho': 'full',
                        'config_tabla': {
                            'fila_inicio': 23,
                            'fila_fin': 30,
                            'max_filas': 8,
                            'limpiar_filas': True,
                            'columnas': [
                                {
                                    'clave': 'item',
                                    'etiqueta': 'Ítem',
                                    'celda': 'A',
                                    'tipo': 'entero',
                                },
                                {
                                    'clave': 'codigo',
                                    'etiqueta': 'Código del producto',
                                    'celda': 'B',
                                    'wrap': True,
                                },
                                {
                                    'clave': 'descripcion',
                                    'etiqueta': 'Descripción del producto',
                                    'celda': 'C',
                                    'merge': 'C:D',
                                    'wrap': True,
                                },
                                {
                                    'clave': 'cantidad',
                                    'etiqueta': 'Cantidad',
                                    'celda': 'E',
                                    'tipo': 'numero',
                                },
                                {
                                    'clave': 'costo_unitario',
                                    'etiqueta': 'Costo unitario',
                                    'celda': 'F',
                                    'tipo': 'numero',
                                },
                            ],
                        },
                    },
                ],
            },
            {
                'titulo': 'Observaciones y Firmas',
                'campos': [
                    {
                        'clave': 'observaciones',
                        'etiqueta': 'Observaciones',
                        'tipo': 'textarea',
                        'requerido': False,
                        'ancho': 'full',
                        'celda_excel': 'A38:G45',
                    },
                    {
                        'clave': 'realizado_por',
                        'etiqueta': 'Realizado por',
                        'tipo': 'texto',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'B47',
                    },
                    {
                        'clave': 'revisado_por',
                        'etiqueta': 'Revisado por',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'E47',
                    },
                ],
            },
        ],
    },
    'FS-FOR-019': {
        'lote': 5,
        'secciones': [
            {
                'titulo': 'Datos de la Requisición',
                'campos': [
                    {
                        'clave': 'fecha',
                        'etiqueta': 'Fecha',
                        'tipo': 'fecha',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'F10',
                    },
                    {
                        'clave': 'num_requisicion',
                        'etiqueta': 'Requisición Nº',
                        'tipo': 'texto',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'F12',
                    },
                    {
                        'clave': 'unidad_solicitante',
                        'etiqueta': 'Unidad solicitante',
                        'tipo': 'texto',
                        'requerido': True,
                        'ancho': 'full',
                        'celda_excel': 'C14',
                    },
                    {
                        'clave': 'persona_entrega',
                        'etiqueta': 'Persona que entrega en Dto. de Servicios Generales',
                        'tipo': 'texto',
                        'requerido': True,
                        'ancho': 'full',
                        'celda_excel': 'C16',
                    },
                ],
            },
            {
                'titulo': 'Insumos Solicitados',
                'campos': [
                    {
                        'clave': 'insumos',
                        'etiqueta': 'Detalle de insumos',
                        'tipo': 'tabla',
                        'requerido': True,
                        'ancho': 'full',
                        'config_tabla': {
                            'fila_inicio': 21,
                            'fila_fin': 24,
                            'max_filas': 4,
                            'limpiar_filas': True,
                            'columnas': [
                                {
                                    'clave': 'item',
                                    'etiqueta': 'Ítem',
                                    'celda': 'A',
                                    'tipo': 'entero',
                                },
                                {
                                    'clave': 'codigo',
                                    'etiqueta': 'Código del producto',
                                    'celda': 'B',
                                    'wrap': True,
                                },
                                {
                                    'clave': 'descripcion',
                                    'etiqueta': 'Descripción del producto',
                                    'celda': 'C',
                                    'merge': 'C:D',
                                    'wrap': True,
                                },
                                {
                                    'clave': 'cantidad',
                                    'etiqueta': 'Cantidad',
                                    'celda': 'E',
                                    'tipo': 'numero',
                                },
                                {
                                    'clave': 'entregado',
                                    'etiqueta': 'Entregado',
                                    'celda': 'F',
                                    'tipo': 'si_no',
                                    'celda_si': 'F',
                                    'celda_no': 'G',
                                    'marca': 'X',
                                },
                            ],
                        },
                    },
                ],
            },
            {
                'titulo': 'Fechas de Autorización y Entrega',
                'campos': [
                    {
                        'clave': 'fecha_autorizado',
                        'etiqueta': 'Fecha de autorización',
                        'tipo': 'fecha',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'A29',
                    },
                    {
                        'clave': 'fecha_entregado',
                        'etiqueta': 'Fecha de entrega',
                        'tipo': 'fecha',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'D29',
                    },
                ],
            },
        ],
    },
    # -----------------------------------------------------------------
    # LOTE 6: 6 formatos operativos
    # -----------------------------------------------------------------
    'FS-FOR-011': {
        'lote': 6,
        'secciones': [
            {
                'titulo': 'Control de Temperatura Ambiental',
                'campos': [
                    {
                        'clave': 'area',
                        'etiqueta': 'Área',
                        'tipo': 'select',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'B8',
                        'opciones': ['Deposito Principal', 'Despensa'],
                    },
                    {
                        'clave': 'turno',
                        'etiqueta': 'Turno',
                        'tipo': 'texto',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'A9',
                    },
                    {
                        'clave': 'mes_temp',
                        'etiqueta': 'Mes (Temperatura)',
                        'tipo': 'select',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'Q10',
                        'opciones': list(MESES_ES),
                    },
                    _campo_matriz_puntos(
                        'temp_registros',
                        'Registro diario de temperatura (°C)',
                        ['40', '35', '30', '25', '20', '15', '10', '5'],
                        12,
                        requerido=True,
                        etiqueta_banda='Temperatura (°C)',
                    ),
                ],
            },
            {
                'titulo': 'Control de Humedad Relativa',
                'campos': [
                    {
                        'clave': 'mes_hum',
                        'etiqueta': 'Mes (Humedad)',
                        'tipo': 'select',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'Q23',
                        'opciones': list(MESES_ES),
                    },
                    _campo_matriz_puntos(
                        'hum_registros',
                        'Registro diario de humedad relativa (%)',
                        ['80', '75', '70', '65', '60', '55', '50', '45', '40', '35'],
                        25,
                        requerido=True,
                        etiqueta_banda='Humedad relativa (%)',
                    ),
                ],
            },
        ],
    },
    'FS-FOR-012': {
        'lote': 6,
        'secciones': [
            {
                'titulo': 'Equipo y Turno 1',
                'campos': [
                    {
                        'clave': 'refrigerador',
                        'etiqueta': 'Refrigerador',
                        'tipo': 'select',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'B8',
                        'opciones': ['Refrigerador 1', 'Refrigerador 2', 'Refrigerador 3'],
                    },
                    {
                        'clave': 'turno_1',
                        'etiqueta': 'Turno 1',
                        'tipo': 'texto',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'A9',
                    },
                    {
                        'clave': 'mes_1',
                        'etiqueta': 'Mes (Turno 1)',
                        'tipo': 'select',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'Q10',
                        'opciones': list(MESES_ES),
                    },
                    _campo_matriz_puntos(
                        'registros_1',
                        'Temperaturas diarias Turno 1 (°C)',
                        ['12°', '10°', '8°', '6°', '4°', '2°', '0°', '(-2°)'],
                        12,
                        requerido=True,
                    ),
                ],
            },
            {
                'titulo': 'Turno 2 (Opcional)',
                'campos': [
                    {
                        'clave': 'turno_2',
                        'etiqueta': 'Turno 2',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'A22',
                    },
                    {
                        'clave': 'mes_2',
                        'etiqueta': 'Mes (Turno 2)',
                        'tipo': 'select',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'Q24',
                        'opciones': list(MESES_ES),
                    },
                    _campo_matriz_puntos(
                        'registros_2',
                        'Temperaturas diarias Turno 2 (°C)',
                        ['12°', '10°', '8°', '6°', '4°', '2°', '0°', '(-2°)'],
                        26,
                        requerido=False,
                    ),
                ],
            },
        ],
    },
    'FS-FOR-013': {
        'lote': 6,
        'secciones': [
            {
                'titulo': 'Equipo y Turno 1',
                'campos': [
                    {
                        'clave': 'congelador',
                        'etiqueta': 'Congelador',
                        'tipo': 'select',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'B8',
                        'opciones': ['Congelador 1', 'Congelador 2', 'Congelador 3'],
                    },
                    {
                        'clave': 'turno_1',
                        'etiqueta': 'Turno 1',
                        'tipo': 'texto',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'A9',
                    },
                    {
                        'clave': 'mes_1',
                        'etiqueta': 'Mes (Turno 1)',
                        'tipo': 'select',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'Q10',
                        'opciones': list(MESES_ES),
                    },
                    _campo_matriz_puntos(
                        'registros_1',
                        'Temperaturas diarias Turno 1 (°C)',
                        ['5°C', '0°C', '(-5°C)', '(-10°C)', '(-15°C)', '(-20°C)', '(-25°C)', '(-30°C)'],
                        12,
                        requerido=True,
                    ),
                ],
            },
            {
                'titulo': 'Turno 2 (Opcional)',
                'campos': [
                    {
                        'clave': 'turno_2',
                        'etiqueta': 'Turno 2',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'A23',
                    },
                    {
                        'clave': 'mes_2',
                        'etiqueta': 'Mes (Turno 2)',
                        'tipo': 'select',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'Q24',
                        'opciones': list(MESES_ES),
                    },
                    _campo_matriz_puntos(
                        'registros_2',
                        'Temperaturas diarias Turno 2 (°C)',
                        ['5°C', '0°C', '(-5°C)', '(-10°C)', '(-15°C)', '(-20°C)', '(-25°C)', '(-30°C)'],
                        26,
                        requerido=False,
                    ),
                ],
            },
        ],
    },
    'FS-FOR-015': {
        'lote': 6,
        'secciones': [
            {
                'titulo': 'Fecha de la Requisición',
                'campos': [
                    {
                        'clave': 'fecha',
                        'etiqueta': 'Fecha',
                        'tipo': 'fecha',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'B8',
                    },
                ],
            },
            {
                'titulo': 'Insumos Requeridos',
                'campos': [
                    {
                        'clave': 'items',
                        'etiqueta': 'Detalle de insumos solicitados',
                        'tipo': 'tabla',
                        'requerido': True,
                        'ancho': 'full',
                        'config_tabla': {
                            'max_filas': 96,
                            'columnas': _cols_req_fs_for_015('A', 'B', 'C', 'D'),
                            'bloques_columnas': [
                                {
                                    'fila_inicio': 11,
                                    'fila_fin': 58,
                                    'max_filas': 48,
                                    'limpiar_filas': True,
                                    'columnas': _cols_req_fs_for_015('A', 'B', 'C', 'D'),
                                },
                                {
                                    'fila_inicio': 11,
                                    'fila_fin': 58,
                                    'max_filas': 48,
                                    'limpiar_filas': True,
                                    'columnas': _cols_req_fs_for_015('F', 'G', 'H', 'I'),
                                },
                            ],
                        },
                    },
                ],
            },
            {
                'titulo': 'Responsables',
                'campos': [
                    {
                        'clave': 'solicitado_por',
                        'etiqueta': 'Persona que realiza la requisición',
                        'tipo': 'texto',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'A65',
                    },
                    {
                        'clave': 'recibido_por',
                        'etiqueta': 'Persona que confirma la recepción',
                        'tipo': 'texto',
                        'requerido': False,
                        'ancho': 'half',
                        'celda_excel': 'F65',
                    },
                ],
            },
        ],
    },
    'FS-FOR-017': {
        'lote': 6,
        'secciones': [
            {
                'titulo': 'Encabezado de Entrega de Guardia',
                'campos': [
                    {
                        'clave': 'fecha',
                        'etiqueta': 'Fecha',
                        'tipo': 'fecha',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'B8',
                    },
                    {
                        'clave': 'area',
                        'etiqueta': 'Área del piso de venta',
                        'tipo': 'texto',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'I8',
                    },
                ],
            },
            {
                'titulo': 'Conteo por Turno',
                'campos': [
                    {
                        'clave': 'conteo',
                        'etiqueta': 'Conteo diario de piso de venta',
                        'tipo': 'tabla',
                        'requerido': True,
                        'ancho': 'full',
                        'config_tabla': {
                            'fila_inicio': 12,
                            'fila_fin': 33,
                            'max_filas': 22,
                            'limpiar_filas': True,
                            'columnas': [
                                {'clave': 'codigo', 'etiqueta': 'Código', 'celda': 'A', 'wrap': True},
                                {'clave': 'descripcion', 'etiqueta': 'Descripción', 'celda': 'B', 'wrap': True},
                                *_cols_turnos_fs_for_017(),
                            ],
                        },
                    },
                ],
            },
            {
                'titulo': 'Observaciones y Responsables',
                'campos': [
                    {
                        'clave': 'observaciones',
                        'etiqueta': 'Observaciones',
                        'tipo': 'textarea',
                        'requerido': False,
                        'ancho': 'full',
                        'celda_excel': 'A35:K37',
                    },
                    {'clave': 'cargo_manana', 'etiqueta': 'Cargo (Mañana)', 'tipo': 'texto', 'requerido': False, 'ancho': 'half', 'celda_excel': 'D40'},
                    {'clave': 'firma_manana', 'etiqueta': 'Firma (Mañana)', 'tipo': 'texto', 'requerido': False, 'ancho': 'half', 'celda_excel': 'D41'},
                    {'clave': 'cargo_tarde', 'etiqueta': 'Cargo (Tarde)', 'tipo': 'texto', 'requerido': False, 'ancho': 'half', 'celda_excel': 'G40'},
                    {'clave': 'firma_tarde', 'etiqueta': 'Firma (Tarde)', 'tipo': 'texto', 'requerido': False, 'ancho': 'half', 'celda_excel': 'G41'},
                    {'clave': 'cargo_cierre', 'etiqueta': 'Cargo (Cierre)', 'tipo': 'texto', 'requerido': False, 'ancho': 'half', 'celda_excel': 'J40'},
                    {'clave': 'firma_cierre', 'etiqueta': 'Firma (Cierre)', 'tipo': 'texto', 'requerido': False, 'ancho': 'half', 'celda_excel': 'J41'},
                    {'clave': 'cargo_verificador', 'etiqueta': 'Cargo (Verificador al Cierre)', 'tipo': 'texto', 'requerido': False, 'ancho': 'half', 'celda_excel': 'J45'},
                    {'clave': 'firma_verificador', 'etiqueta': 'Firma (Verificador al Cierre)', 'tipo': 'texto', 'requerido': False, 'ancho': 'half', 'celda_excel': 'J46'},
                ],
            },
        ],
    },
    'FS-FOR-018': {
        'lote': 6,
        'secciones': [
            {
                'titulo': 'Encabezado de Reposición',
                'campos': [
                    {
                        'clave': 'fecha',
                        'etiqueta': 'Fecha',
                        'tipo': 'fecha',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'B8',
                    },
                    {
                        'clave': 'area',
                        'etiqueta': 'Área del piso de venta',
                        'tipo': 'select',
                        'requerido': True,
                        'ancho': 'half',
                        'celda_excel': 'I8',
                        'opciones': ['CAJA', 'LONCHERIA', 'SELF SERVICE'],
                    },
                ],
            },
            {
                'titulo': 'Control de Existencias',
                'campos': [
                    {
                        'clave': 'existencias',
                        'etiqueta': 'Existencias en piso de venta (Mañana y Tarde)',
                        'tipo': 'tabla',
                        'requerido': True,
                        'ancho': 'full',
                        'config_tabla': {
                            'fila_inicio': 12,
                            'fila_fin': 48,
                            'max_filas': 37,
                            'limpiar_filas': True,
                            'columnas': [
                                {'clave': 'codigo', 'etiqueta': 'Código', 'celda': 'A', 'wrap': True},
                                {'clave': 'descripcion', 'etiqueta': 'Descripción', 'celda': 'B', 'wrap': True},
                                {'clave': 'stock', 'etiqueta': 'Stock', 'celda': 'C', 'wrap': True},
                                {'clave': 'manana_inicial', 'etiqueta': 'Mañana Inv. Inicial', 'celda': 'D', 'tipo': 'numero'},
                                {'clave': 'manana_reposicion', 'etiqueta': 'Mañana Reposición', 'celda': 'E', 'tipo': 'numero'},
                                {'clave': 'manana_final', 'etiqueta': 'Mañana Inv. Final', 'celda': 'F', 'tipo': 'numero'},
                                {'clave': 'tarde_inicial', 'etiqueta': 'Tarde Inv. Inicial', 'celda': 'H', 'tipo': 'numero'},
                                {'clave': 'tarde_reposicion', 'etiqueta': 'Tarde Reposición', 'celda': 'I', 'tipo': 'numero'},
                                {'clave': 'tarde_final', 'etiqueta': 'Tarde Inv. Final', 'celda': 'J', 'tipo': 'numero'},
                            ],
                        },
                    },
                ],
            },
            {
                'titulo': 'Traslados, Consumos y Firmas',
                'campos': [
                    {'clave': 'traslado_manana', 'etiqueta': 'N° de Traslado (Mañana)', 'tipo': 'texto', 'requerido': False, 'ancho': 'half', 'celda_excel': 'E52'},
                    {'clave': 'consumo_manana', 'etiqueta': 'N° de Consumo (Mañana)', 'tipo': 'texto', 'requerido': False, 'ancho': 'half', 'celda_excel': 'E53'},
                    {'clave': 'cargo_manana', 'etiqueta': 'Cargo (Mañana)', 'tipo': 'texto', 'requerido': False, 'ancho': 'half', 'celda_excel': 'E56'},
                    {'clave': 'firma_manana', 'etiqueta': 'Firma (Mañana)', 'tipo': 'texto', 'requerido': False, 'ancho': 'half', 'celda_excel': 'E57'},
                    {'clave': 'traslado_tarde', 'etiqueta': 'N° de Traslado (Tarde)', 'tipo': 'texto', 'requerido': False, 'ancho': 'half', 'celda_excel': 'I52'},
                    {'clave': 'consumo_tarde', 'etiqueta': 'N° de Consumo (Tarde)', 'tipo': 'texto', 'requerido': False, 'ancho': 'half', 'celda_excel': 'I53'},
                    {'clave': 'cargo_tarde', 'etiqueta': 'Cargo (Tarde)', 'tipo': 'texto', 'requerido': False, 'ancho': 'half', 'celda_excel': 'I56'},
                    {'clave': 'firma_tarde', 'etiqueta': 'Firma (Tarde)', 'tipo': 'texto', 'requerido': False, 'ancho': 'half', 'celda_excel': 'I57'},
                ],
            },
        ],
    },
}


def aplicar_estructura_digital(
    formato, definicion, *, forzar_estructura=False, modo='hibrido',
):
    """Aplica la estructura digital al ``formato`` y actualiza ``modo_registro``.

    Conserva secciones/campos previos si ya existían salvo que
    ``forzar_estructura=True`` (respeta ediciones desde el Constructor).

    Returns:
        str: ``'digitalizado'`` (se crearon secciones), ``'conservado'``
        (se conservaron secciones previas pero se actualizó el modo), u
        ``'omitido'`` (sin cambios).
    """
    if modo not in ('hibrido', 'digital'):
        raise ValueError(f'Modo de registro inválido: {modo!r}.')

    with transaction.atomic():
        cache_pref = getattr(formato, '_prefetched_objects_cache', None) or {}
        if 'secciones' in cache_pref:
            ya_tiene_estructura = len(cache_pref['secciones']) > 0
        else:
            ya_tiene_estructura = formato.secciones.exists()
        recrear = forzar_estructura or not ya_tiene_estructura
        cambio_modo = formato.modo_registro != modo

        if not recrear and not cambio_modo:
            return 'omitido'

        if recrear:
            if forzar_estructura and ya_tiene_estructura:
                formato.secciones.all().delete()
            for idx_sec, sec_def in enumerate(definicion.get('secciones') or [], start=1):
                seccion = SeccionFormato.objects.create(
                    formato=formato,
                    titulo=sec_def['titulo'],
                    descripcion=sec_def.get('descripcion', ''),
                    orden=idx_sec,
                )
                for idx_cmp, cmp_def in enumerate(sec_def.get('campos') or [], start=1):
                    CampoFormato.objects.create(
                        seccion=seccion,
                        clave=cmp_def['clave'],
                        etiqueta=cmp_def['etiqueta'],
                        tipo=cmp_def['tipo'],
                        origen=cmp_def.get('origen', 'usuario'),
                        ayuda=cmp_def.get('ayuda', ''),
                        opciones=copy.deepcopy(cmp_def.get('opciones', [])),
                        requerido=bool(cmp_def.get('requerido', False)),
                        ancho=cmp_def.get('ancho', 'full'),
                        orden=idx_cmp,
                        celda_excel=cmp_def.get('celda_excel', ''),
                        config_tabla=copy.deepcopy(cmp_def.get('config_tabla', {})),
                        incluir_etiqueta=bool(cmp_def.get('incluir_etiqueta', False)),
                    )

        if cambio_modo:
            formato.modo_registro = modo
            formato._omitir_preview_pdf = True
            formato._omitir_lista_maestra = True
            formato.save(update_fields=['modo_registro', 'fecha_modificacion'])

        if hasattr(formato, '_secciones_precargadas'):
            delattr(formato, '_secciones_precargadas')
        if hasattr(formato, '_prefetched_objects_cache'):
            formato._prefetched_objects_cache.pop('secciones', None)

        return 'digitalizado' if recrear else 'conservado'
