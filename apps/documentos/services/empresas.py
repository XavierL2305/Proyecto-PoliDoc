"""Servicios de dominio para Empresas y agrupación jerárquica Empresa -> Departamento."""

EMPRESAS_OFICIALES = (
    {
        'codigo': 'CORP',
        'nombre': 'Corporativo / Empresas del Grupo',
        'color': '#475569',
        'es_corporativo': True,
        'orden': 1,
    },
    {
        'codigo': 'PTCA',
        'nombre': 'Policlínica Táchira, C.A.',
        'color': '#0284C7',
        'es_corporativo': False,
        'orden': 2,
    },
    {
        'codigo': 'PTH',
        'nombre': 'Policlínica Táchira Hospitalización, C.A.',
        'color': '#D97706',
        'es_corporativo': False,
        'orden': 3,
    },
    {
        'codigo': 'FP',
        'nombre': 'Farmacia Policlínica, C.A.',
        'color': '#CA8A04',
        'es_corporativo': False,
        'orden': 4,
    },
    {
        'codigo': 'FS',
        'nombre': 'Fuente de Soda Policlínica Táchira, C.A.',
        'color': '#0891B2',
        'es_corporativo': False,
        'orden': 5,
    },
)

#: Mapeo oficial de departamentos por empresa extraído del Organigrama SGC-ORG-001.
MAPA_EMPRESA_POR_DEPTO = {
    # Corporativo / Gobernanza y Staff (6)
    'GG': 'CORP',
    'AI': 'CORP',
    'CJ': 'CORP',
    'SSS': 'CORP',
    'CHS': 'CORP',
    'SGC': 'CORP',
    # PTCA — Policlínica Táchira, C.A. (2)
    'PT': 'PTCA',
    'MIR': 'PTCA',
    # PTH — Policlínica Táchira Hospitalización, C.A. (27)
    'PTH': 'PTH',
    'AF': 'PTH',
    'CYT': 'PTH',
    'ACC': 'PTH',
    'AD': 'PTH',
    'CO': 'PTH',
    'FAC': 'PTH',
    'TH': 'PTH',
    'SG': 'PTH',
    'LA': 'PTH',
    'CA': 'PTH',
    'AL': 'PTH',
    'COM': 'PTH',
    'TI': 'PTH',
    'CM': 'PTH',
    'SMr': 'PTH',
    'SMe': 'PTH',
    'SMh': 'PTH',
    'SMg': 'PTH',
    'SMq': 'PTH',
    'SMu': 'PTH',
    'SMt': 'PTH',
    'SFh': 'PTH',
    'SIM': 'PTH',
    'LAB': 'PTH',
    'SFR': 'PTH',
    'SOD': 'PTH',
    # FP — Farmacia Policlínica, C.A. (1)
    'FP': 'FP',
    # FS — Fuente de Soda Policlínica Táchira, C.A. (2)
    'FS': 'FS',
    'SNd': 'FS',
}


def resolver_empresa_indicador(indicador, empresas_por_codigo=None):
    """Determina la ``Empresa`` de un indicador priorizando su departamento."""
    depto = getattr(indicador, 'departamento', None)
    if depto is not None:
        return getattr(depto, 'empresa', None)

    mapa_emp = empresas_por_codigo or {}
    if mapa_emp:
        empresas_dpr = {
            (getattr(uso.documento, 'empresa', '') or '').strip().upper()
            for uso in indicador.usos_dpr.all()
            if getattr(uso, 'documento', None) and getattr(uso.documento, 'empresa', '')
        }
        if len(empresas_dpr) == 1:
            codigo = next(iter(empresas_dpr))
            if codigo in mapa_emp:
                return mapa_emp[codigo]
    return None


def agrupar_indicadores_por_empresa_y_depto(indicadores, empresas_por_codigo=None):
    """Agrupa una secuencia de indicadores en jerarquía ``Empresa -> Departamento``.

    Ordena empresas por ``(orden, nombre)`` dejando al final un único bloque
    ``Sin empresa asignada`` cuando existen departamentos huérfanos o sin depto.
    """
    mapa_emp = dict(empresas_por_codigo or {})
    grupos_emp = {}

    for ind in indicadores:
        depto = getattr(ind, 'departamento', None)
        empresa = resolver_empresa_indicador(ind, mapa_emp)
        emp_key = empresa.id if empresa is not None else '__sin_empresa__'

        if emp_key not in grupos_emp:
            if empresa is not None:
                grupos_emp[emp_key] = {
                    'empresa': empresa,
                    'codigo': empresa.codigo,
                    'nombre': empresa.nombre,
                    'color': empresa.color or '#0284C7',
                    'es_corporativo': bool(empresa.es_corporativo),
                    'es_sin_empresa': False,
                    'orden': empresa.orden,
                    'deptos_map': {},
                }
            else:
                grupos_emp[emp_key] = {
                    'empresa': None,
                    'codigo': 'SIN_EMPRESA',
                    'nombre': 'Sin empresa asignada',
                    'color': '#64748B',
                    'es_corporativo': False,
                    'es_sin_empresa': True,
                    'orden': 9999,
                    'deptos_map': {},
                }

        emp_bucket = grupos_emp[emp_key]
        depto_key = depto.id if depto is not None else '__sin_depto__'
        if depto_key not in emp_bucket['deptos_map']:
            if depto is not None:
                emp_bucket['deptos_map'][depto_key] = {
                    'departamento': depto,
                    'codigo': depto.codigo,
                    'nombre': depto.nombre,
                    'indicadores': [],
                }
            else:
                emp_bucket['deptos_map'][depto_key] = {
                    'departamento': None,
                    'codigo': 'GENERAL',
                    'nombre': 'Sin departamento asignado',
                    'indicadores': [],
                }
        emp_bucket['deptos_map'][depto_key]['indicadores'].append(ind)

    resultado = []
    for emp_bucket in sorted(
        grupos_emp.values(),
        key=lambda g: (1 if g['es_sin_empresa'] else 0, g['orden'], g['nombre'].lower()),
    ):
        deptos_list = sorted(
            emp_bucket.pop('deptos_map').values(),
            key=lambda d: (1 if d['departamento'] is None else 0, d['nombre'].lower(), d['codigo']),
        )
        emp_bucket['departamentos'] = deptos_list
        emp_bucket['total_departamentos'] = len(deptos_list)
        emp_bucket['total_indicadores'] = sum(len(d['indicadores']) for d in deptos_list)
        resultado.append(emp_bucket)
    return resultado
