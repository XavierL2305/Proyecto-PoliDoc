"""Catálogo oficial de Descripciones de Procesos (DPR / SGC-FOR-017) por empresa.

Contiene la definición estructural digital (metadatos, SIPOC, flujograma
compatible con ``organigrama_router``, referencias documentales e indicadores)
extraída de los DPR oficiales de Fuente de Soda Policlínica Táchira, C.A.
(``FS-DPR-001`` .. ``FS-DPR-013``).
"""
import copy

from .dpr import validar_datos_dpr


def _node(
    nid,
    text,
    x,
    y,
    *,
    shape='rounded',
    w=180,
    h=64,
    bg='#EFF6FF',
    border='#2563EB',
    bold=False,
    font_size=11,
):
    radius = 24 if shape == 'pill' else 8
    return {
        'id': nid,
        'section_id': None,
        'shape': shape,
        'x': x,
        'y': y,
        'w': w,
        'h': h,
        'text': text,
        'zIndex': 2,
        'style': {
            'bgColor': bg,
            'textColor': '#0F172A',
            'borderColor': border,
            'borderWidth': 2,
            'borderStyle': 'solid',
            'borderRadius': radius,
            'fontWeight': 'bold' if bold else 'normal',
            'fontStyle': 'normal',
            'fontSize': font_size,
            'textAlign': 'center',
        },
    }


def _inicio(x=180, y=20, nid='n_inicio'):
    return _node(
        nid, 'Inicio', x, y,
        shape='pill', w=140, h=48, bg='#F8FAFC', border='#334155', bold=True,
    )


def _fin(x=180, y=500, nid='n_fin'):
    return _node(
        nid, 'Fin', x, y,
        shape='pill', w=140, h=48, bg='#F8FAFC', border='#334155', bold=True,
    )


def _paso(nid, text, x=150, y=100, w=200, h=64):
    return _node(nid, text, x, y, shape='rounded', w=w, h=h)


def _decision(nid, text, x=150, y=180, w=200, h=88):
    return _node(
        nid, text, x, y,
        shape='diamond', w=w, h=h, bg='#FEFCE8', border='#CA8A04', bold=True,
    )


def _edge(eid, src, dst, *, src_anchor='bottom', dst_anchor='top', label=''):
    return {
        'id': eid,
        'from': src,
        'to': dst,
        'fromAnchor': src_anchor,
        'toAnchor': dst_anchor,
        'routing': 'orthogonal',
        'color': '#334155',
        'width': 2,
        'style': 'solid',
        'arrowEnd': True,
        'label': label,
    }


def _flujograma(nodes, edges):
    return {
        'schema_version': 1,
        'settings': {'gridSize': 20, 'snapToGrid': True},
        'sections': [],
        'nodes': nodes,
        'edges': edges,
    }


def _flujograma_lineal(pasos):
    """Genera un flujo vertical limpio Inicio -> pasos -> Fin."""
    nodes = [_inicio(x=160, y=20)]
    edges = []
    cur_y = 100
    prev_id = 'n_inicio'
    for idx, texto in enumerate(pasos, start=1):
        nid = f'n_p{idx}'
        h = 72 if len(texto) > 36 or '\n' in texto else 56
        nodes.append(_paso(nid, texto, x=120, y=cur_y, w=220, h=h))
        edges.append(_edge(f'e_{idx}', prev_id, nid))
        prev_id = nid
        cur_y += h + 32
    nodes.append(_fin(x=160, y=cur_y))
    edges.append(_edge(f'e_{len(pasos) + 1}', prev_id, 'n_fin'))
    return _flujograma(nodes, edges)


# ---------------------------------------------------------------------------
# Flujogramas específicos de procesos con ramificación / decisiones
# ---------------------------------------------------------------------------

def _flujo_dpr_01():
    return _flujograma(
        [
            _inicio(x=240, y=20),
            _paso('n_conv', 'Convocatoria de\nla Reunión', x=200, y=96, w=220, h=60),
            _paso('n_foda', 'Determinar la matriz\nFODA de la empresa', x=200, y=184, w=220, h=60),
            _decision('n_deb', '¿Análisis de\nDebilidades y\nAmenazas?', x=200, y=276, w=220, h=96),
            _decision('n_riesgo', '¿Riesgos\nExtremos?', x=20, y=288, w=150, h=84),
            _paso('n_plan_r', 'Elaborar Plan para\ntratamiento de riesgos', x=200, y=408, w=220, h=64),
            _paso('n_ind', 'Determinar indicadores\nde gestión por proceso', x=200, y=500, w=220, h=64),
            _paso('n_obj', 'Determinar objetivos\nde los indicadores', x=200, y=592, w=220, h=60),
            _paso('n_oport', 'Análisis y Plan para\nabordar Oportunidades', x=460, y=296, w=200, h=68),
            _paso('n_rev', 'Revisión por la\nDirección', x=200, y=680, w=220, h=56),
            _decision('n_camb', '¿Existen\nCambios?', x=210, y=764, w=200, h=88),
            _paso('n_ctrl', 'Elaborar Plan de\nControl de Cambios', x=450, y=776, w=200, h=64),
            _fin(x=240, y=888),
        ],
        [
            _edge('e1', 'n_inicio', 'n_conv'),
            _edge('e2', 'n_conv', 'n_foda'),
            _edge('e3', 'n_foda', 'n_deb'),
            _edge('e4', 'n_deb', 'n_riesgo', src_anchor='left', dst_anchor='right', label='Sí'),
            _edge('e5', 'n_deb', 'n_oport', src_anchor='right', dst_anchor='left', label='No'),
            _edge('e6', 'n_riesgo', 'n_plan_r', src_anchor='bottom', dst_anchor='left', label='Sí'),
            _edge('e7', 'n_plan_r', 'n_ind'),
            _edge('e8', 'n_riesgo', 'n_ind', src_anchor='left', dst_anchor='left', label='No'),
            _edge('e9', 'n_oport', 'n_ind', src_anchor='bottom', dst_anchor='right'),
            _edge('e10', 'n_ind', 'n_obj'),
            _edge('e11', 'n_obj', 'n_rev'),
            _edge('e12', 'n_rev', 'n_camb'),
            _edge('e13', 'n_camb', 'n_ctrl', src_anchor='right', dst_anchor='left', label='Sí'),
            _edge('e14', 'n_ctrl', 'n_fin', src_anchor='bottom', dst_anchor='right', label='Aprobado'),
            _edge('e15', 'n_camb', 'n_fin', label='No'),
        ],
    )


def _flujo_dpr_03():
    return _flujograma(
        [
            _inicio(x=190, y=20),
            _paso('n_recop', 'Recopilar información', x=150, y=96, w=220, h=56),
            _paso('n_flujo', 'Elaborar el flujo\nde caja proyectado', x=150, y=180, w=220, h=60),
            _paso('n_comite', 'Revisar y validar a través\ndel Comité Financiero', x=150, y=268, w=220, h=64),
            _decision('n_aprob', '¿Aprobación?', x=170, y=360, w=180, h=84),
            _paso('n_otorg', 'Otorgar Recursos\nFinancieros', x=150, y=476, w=220, h=60),
            _fin(x=190, y=568),
        ],
        [
            _edge('e1', 'n_inicio', 'n_recop'),
            _edge('e2', 'n_recop', 'n_flujo'),
            _edge('e3', 'n_flujo', 'n_comite'),
            _edge('e4', 'n_comite', 'n_aprob'),
            _edge('e5', 'n_aprob', 'n_otorg', label='Sí'),
            _edge('e6', 'n_aprob', 'n_flujo', src_anchor='left', dst_anchor='left', label='No'),
            _edge('e7', 'n_otorg', 'n_fin'),
        ],
    )


def _flujo_dpr_04():
    return _flujograma(
        [
            _inicio(x=240, y=20),
            _paso('n_sol', 'Solicitud de Personal', x=200, y=96, w=220, h=56),
            _paso('n_recl', 'Reclutamiento y Selección\nde Personal', x=200, y=180, w=220, h=60),
            _paso('n_cont', 'Contratación e Inducción\nde Personal', x=200, y=268, w=220, h=60),
            _decision('n_tipo', 'Tipo de\nRequerimiento', x=210, y=356, w=200, h=88),
            _paso('n_sol_ad', 'Solicitud de\nAdiestramiento', x=450, y=368, w=190, h=60),
            _decision('n_ad_int', '¿Adiestramiento\nInterno?', x=450, y=456, w=190, h=84),
            _paso('n_cap_int', 'Capacitación interna\no buscar curso externo', x=450, y=568, w=190, h=64),
            _paso('n_eval', 'Seguimiento y\nEvaluación de desempeño', x=200, y=480, w=220, h=64),
            _decision('n_ent', '¿Cambio en\nel entorno?', x=210, y=572, w=200, h=84),
            _paso('n_desv', 'Cambio de cargo /\nDesvinculación laboral', x=10, y=584, w=170, h=64),
            _fin(x=240, y=688),
        ],
        [
            _edge('e1', 'n_inicio', 'n_sol'),
            _edge('e2', 'n_sol', 'n_recl'),
            _edge('e3', 'n_recl', 'n_cont'),
            _edge('e4', 'n_cont', 'n_tipo'),
            _edge('e5', 'n_tipo', 'n_sol_ad', src_anchor='right', dst_anchor='left', label='Adiestramiento'),
            _edge('e6', 'n_sol_ad', 'n_ad_int'),
            _edge('e7', 'n_ad_int', 'n_cap_int', label='Sí / No'),
            _edge('e8', 'n_cap_int', 'n_eval', src_anchor='left', dst_anchor='right'),
            _edge('e9', 'n_tipo', 'n_eval', label='Seguimiento'),
            _edge('e10', 'n_eval', 'n_ent'),
            _edge('e11', 'n_ent', 'n_desv', src_anchor='left', dst_anchor='right', label='Sí'),
            _edge('e12', 'n_desv', 'n_fin', src_anchor='bottom', dst_anchor='left'),
            _edge('e13', 'n_ent', 'n_fin', label='No'),
        ],
    )


def _flujo_dpr_05():
    return _flujograma(
        [
            _inicio(x=240, y=20),
            _decision('n_tipo', '¿Tipo de\nServicio?', x=210, y=96, w=200, h=88),
            _paso('n_maq', 'Mantenimiento de\nMáquinas e Infraestructura', x=10, y=216, w=190, h=64),
            _paso('n_ti', 'Mantenimiento de\nTecnología', x=220, y=216, w=180, h=64),
            _paso('n_limp', 'Limpieza y\nLavandería', x=420, y=216, w=180, h=64),
            _decision('n_plan', '¿Planificado?', x=220, y=312, w=180, h=84),
            _paso('n_prev', 'Realizar mantenimiento\npreventivo programado', x=40, y=428, w=210, h=68),
            _paso('n_corr', 'Recibir requerimientos y\nejecutar correctivos', x=370, y=428, w=210, h=68),
            _fin(x=240, y=532),
        ],
        [
            _edge('e1', 'n_inicio', 'n_tipo'),
            _edge('e2', 'n_tipo', 'n_maq', src_anchor='left', dst_anchor='top'),
            _edge('e3', 'n_tipo', 'n_ti'),
            _edge('e4', 'n_tipo', 'n_limp', src_anchor='right', dst_anchor='top'),
            _edge('e5', 'n_maq', 'n_plan', src_anchor='bottom', dst_anchor='left'),
            _edge('e6', 'n_ti', 'n_plan'),
            _edge('e7', 'n_limp', 'n_plan', src_anchor='bottom', dst_anchor='right'),
            _edge('e8', 'n_plan', 'n_prev', src_anchor='left', dst_anchor='top', label='Sí'),
            _edge('e9', 'n_plan', 'n_corr', src_anchor='right', dst_anchor='top', label='No'),
            _edge('e10', 'n_prev', 'n_fin', src_anchor='bottom', dst_anchor='left'),
            _edge('e11', 'n_corr', 'n_fin', src_anchor='bottom', dst_anchor='right'),
        ],
    )


def _flujo_dpr_06():
    return _flujograma(
        [
            _inicio(x=200, y=20),
            _paso('n_insp', 'Inspeccionar las áreas\n(Plan de inspecciones)', x=160, y=96, w=220, h=64),
            _decision('n_cond', 'Identificar la\ncondición', x=170, y=188, w=200, h=88),
            _paso('n_riesgo', 'Realizar Evaluación de\nRiesgo (Insegura)', x=20, y=308, w=200, h=64),
            _paso('n_vig', 'Realizar vigilancia\nepidemiológica (Insalubre)', x=300, y=308, w=220, h=64),
            _paso('n_corr', 'Tomar acciones correctivas\npara el medio ambiente laboral', x=150, y=404, w=240, h=68),
            _paso('n_mon', 'Realizar monitoreo y control', x=160, y=500, w=220, h=56),
            _fin(x=200, y=584),
        ],
        [
            _edge('e1', 'n_inicio', 'n_insp'),
            _edge('e2', 'n_insp', 'n_cond'),
            _edge('e3', 'n_cond', 'n_riesgo', src_anchor='left', dst_anchor='top', label='Insegura'),
            _edge('e4', 'n_cond', 'n_vig', src_anchor='right', dst_anchor='top', label='Insalubre'),
            _edge('e5', 'n_riesgo', 'n_corr', src_anchor='bottom', dst_anchor='left'),
            _edge('e6', 'n_vig', 'n_corr', src_anchor='bottom', dst_anchor='right'),
            _edge('e7', 'n_corr', 'n_mon'),
            _edge('e8', 'n_mon', 'n_fin'),
        ],
    )


def _flujo_dpr_08():
    return _flujograma(
        [
            _inicio(x=220, y=20),
            _paso('n_rec', 'Recepción y verificación de\nmateria prima e insumos', x=180, y=96, w=220, h=64),
            _paso('n_ing', 'Ingreso al sistema', x=180, y=188, w=220, h=56),
            _decision('n_tipo', 'Tipo de\nRecepción', x=190, y=272, w=200, h=88),
            _paso('n_venta', 'Almacenar en piso\nde venta', x=20, y=388, w=190, h=64),
            _paso('n_tras', 'Trasladar materia prima\ne insumos', x=360, y=388, w=200, h=64),
            _decision('n_ref', '¿Requiere condiciones\nrefrigeradas?', x=360, y=480, w=200, h=92),
            _paso('n_frio', 'Almacenar en Despensa\ny Cuarto Frío', x=160, y=600, w=200, h=64),
            _paso('n_dep', 'Almacenar en Depósito\nPrincipal', x=400, y=600, w=200, h=64),
            _fin(x=220, y=696),
        ],
        [
            _edge('e1', 'n_inicio', 'n_rec'),
            _edge('e2', 'n_rec', 'n_ing'),
            _edge('e3', 'n_ing', 'n_tipo'),
            _edge('e4', 'n_tipo', 'n_venta', src_anchor='left', dst_anchor='top', label='Venta directa'),
            _edge('e5', 'n_tipo', 'n_tras', src_anchor='right', dst_anchor='top', label='Materia prima'),
            _edge('e6', 'n_tras', 'n_ref'),
            _edge('e7', 'n_ref', 'n_frio', src_anchor='left', dst_anchor='top', label='Sí'),
            _edge('e8', 'n_ref', 'n_dep', src_anchor='right', dst_anchor='top', label='No'),
            _edge('e9', 'n_venta', 'n_fin', src_anchor='bottom', dst_anchor='left'),
            _edge('e10', 'n_frio', 'n_fin', src_anchor='bottom', dst_anchor='top'),
            _edge('e11', 'n_dep', 'n_fin', src_anchor='bottom', dst_anchor='right'),
        ],
    )


def _flujo_dpr_09():
    return _flujograma(
        [
            _inicio(x=230, y=20),
            _decision('n_serv', 'Tipo de Servicio\nOfrecido', x=200, y=96, w=200, h=88),
            _paso('n_hosp', 'Hospitalario:\nInformar dietas servidas', x=10, y=216, w=180, h=64),
            _paso('n_rest', 'Restaurante / Self Service:\nRecibir Pedido', x=210, y=216, w=190, h=64),
            _paso('n_even', 'Eventos:\nEmitir Presupuesto Solicitado', x=420, y=216, w=190, h=64),
            _paso('n_fact', 'Facturar y registrar pago', x=200, y=316, w=200, h=56),
            _fin(x=230, y=404),
        ],
        [
            _edge('e1', 'n_inicio', 'n_serv'),
            _edge('e2', 'n_serv', 'n_hosp', src_anchor='left', dst_anchor='top'),
            _edge('e3', 'n_serv', 'n_rest'),
            _edge('e4', 'n_serv', 'n_even', src_anchor='right', dst_anchor='top'),
            _edge('e5', 'n_hosp', 'n_fact', src_anchor='bottom', dst_anchor='left'),
            _edge('e6', 'n_rest', 'n_fact'),
            _edge('e7', 'n_even', 'n_fact', src_anchor='bottom', dst_anchor='right'),
            _edge('e8', 'n_fact', 'n_fin'),
        ],
    )


def _flujo_dpr_11():
    return _flujograma(
        [
            _inicio(x=220, y=20),
            _decision('n_tcli', '¿Tipo de\nCliente?', x=190, y=96, w=200, h=88),
            _paso('n_cont', 'De Contado:\nRecibir factura del cliente', x=20, y=216, w=210, h=64),
            _paso('n_cred', 'A Crédito:\nInformar pedido / factura', x=350, y=216, w=210, h=64),
            _decision('n_tserv', '¿Tipo de\nServicio?', x=190, y=312, w=200, h=88),
            _paso('n_mod', 'Self Service / Eventos /\nLonchería / Mesas', x=170, y=428, w=240, h=60),
            _paso('n_desp', 'Despachar los alimentos\ny productos', x=180, y=516, w=220, h=60),
            _fin(x=220, y=604),
        ],
        [
            _edge('e1', 'n_inicio', 'n_tcli'),
            _edge('e2', 'n_tcli', 'n_cont', src_anchor='left', dst_anchor='top', label='Contado'),
            _edge('e3', 'n_tcli', 'n_cred', src_anchor='right', dst_anchor='top', label='Crédito'),
            _edge('e4', 'n_cont', 'n_tserv', src_anchor='bottom', dst_anchor='left'),
            _edge('e5', 'n_cred', 'n_tserv', src_anchor='bottom', dst_anchor='right'),
            _edge('e6', 'n_tserv', 'n_mod'),
            _edge('e7', 'n_mod', 'n_desp'),
            _edge('e8', 'n_desp', 'n_fin'),
        ],
    )


def _flujo_dpr_13():
    return _flujograma(
        [
            _inicio(x=200, y=20),
            _paso('n_enc', 'Realizar encuesta\npersonalizada', x=160, y=96, w=220, h=60),
            _decision('n_sat', '¿Cliente\nSatisfecho?', x=170, y=184, w=200, h=88),
            _paso('n_llam', 'Realizar llamada para\nescuchar al cliente', x=410, y=196, w=200, h=64),
            _paso('n_tab', 'Tabular encuesta', x=160, y=304, w=220, h=56),
            _paso('n_ent', 'Entregar resultados', x=160, y=388, w=220, h=56),
            _fin(x=200, y=476),
        ],
        [
            _edge('e1', 'n_inicio', 'n_enc'),
            _edge('e2', 'n_enc', 'n_sat'),
            _edge('e3', 'n_sat', 'n_llam', src_anchor='right', dst_anchor='left', label='No'),
            _edge('e4', 'n_llam', 'n_tab', src_anchor='bottom', dst_anchor='right'),
            _edge('e5', 'n_sat', 'n_tab', label='Sí'),
            _edge('e6', 'n_tab', 'n_ent'),
            _edge('e7', 'n_ent', 'n_fin'),
        ],
    )


# ---------------------------------------------------------------------------
# Definición oficial de los 13 DPR de Fuente de Soda (FS-DPR-001..FS-DPR-013)
# ---------------------------------------------------------------------------

DPRS_OFICIALES_FS = [
    {
        'codigo': 'FS-DPR-001',
        'nombre': 'Planificación Estratégica',
        'descripcion': 'Planificación estratégica del Sistema de Gestión de la Calidad de Fuente de Soda.',
        'fecha_vigencia': '2025-10-31',
        'afecta_todos': True,
        'referencias_sgc': ['SGC-PRG-003', 'SGC-PRG-007', 'SGC-PRG-008'],
        'indicadores': [
            {
                'nombre': '% de Cumplimiento de la Planificación',
                'objetivo': 'Realizar seguimiento a los planes de acción determinados a fin de aumentar la eficacia en la ejecución de las acciones.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Planes de acción ejecutados',
                'etiqueta_denominador': 'Total de Planes de acción',
                'unidad': '%',
                'frecuencia': 'trimestral',
                'responsable_cargo': 'Gerencia General',
            },
        ],
        'datos_dpr': {
            'schema_version': 1,
            'tipo_proceso': 'no_contratado',
            'dueno_proceso': 'Junta Directiva (JD)',
            'participa': ['Gerencia General (GG)', 'Líderes de Procesos (LD)'],
            'cliente': 'Cliente',
            'objetivo_general': (
                'Planificar las estrategias a seguir de la empresa tomando en cuenta la misión, visión '
                'y objetivos de la misma para lograr un sistema de gestión de la calidad que satisfaga a los clientes.'
            ),
            'alcance': (
                'Aplica a todos los departamentos y áreas que conforman la estructura organizativa de la empresa. '
                'Inicia con una convocatoria a la reunión y finaliza con el seguimiento de la planificación en el proceso de revisión por la dirección.'
            ),
            'entradas_sipoc': [
                {
                    'fuente': 'Líderes de Procesos; Entorno legal, tecnológico, competitivo, cultural, social y económico',
                    'entrada': 'Contexto interno y externo de la Organización y comprensión de necesidades de partes interesadas',
                },
                {'fuente': 'Junta Directiva', 'entrada': 'Política de la Calidad y análisis de riesgos y oportunidades'},
                {'fuente': 'Infraestructura / Servicios Generales / SSL', 'entrada': 'Ambiente Limpio'},
                {'fuente': 'Departamento de Tecnología de la Información', 'entrada': 'Equipos Tecnológicos'},
            ],
            'flujograma': _flujo_dpr_01(),
            'responsables_proceso': ['Junta Directiva', 'Gerencia General', 'Líderes del Proceso'],
            'salidas_proceso': (
                'Los objetivos de la Calidad y la planificación para lograrlos; acciones para abordar riesgos y oportunidades; solicitudes de cambio.'
            ),
            'receptores_proceso': 'Toda la estructura organizativa de las empresas del grupo.',
            'recursos': 'Recursos Humanos, Recursos Materiales, Recursos Financieros, Recursos Tecnológicos',
            'informacion_documentada_extra': ['Política de la Calidad', 'Objetivos de la Calidad'],
            'interaccion_procesos': 'Todos los procesos interactúan',
            'indicadores_vinc': [],
            'firmas': {
                'elaborado_nombre': 'Sheyla Cárdenas',
                'elaborado_cargo': 'Gerente General',
                'elaborado_fecha': '31/10/2025',
                'revisado_nombre': '',
                'revisado_cargo': 'Representante de la Junta Directiva',
                'revisado_fecha': '31/10/2025',
                'aprobado_nombre': 'Sheyla Cárdenas',
                'aprobado_cargo': 'Gerente General',
                'aprobado_fecha': '31/10/2025',
            },
        },
    },
    {
        'codigo': 'FS-DPR-002',
        'nombre': 'Revisión por la Dirección',
        'descripcion': 'Revisión periódica de la gestión del SGC para asegurar conveniencia, adecuación y alineación continua.',
        'fecha_vigencia': '2025-10-31',
        'afecta_todos': True,
        'referencias_sgc': ['SGC-PRG-007', 'SGC-FOR-007', 'SGC-FOR-009', 'SGC-FOR-017'],
        'indicadores': [
            {
                'nombre': '% de Avance de los compromisos acordados',
                'objetivo': 'Realizar seguimiento al sistema de gestión para asegurar que se cumplen con los compromisos acordados para su conveniencia y adecuación.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Total de Compromisos Cerrados',
                'etiqueta_denominador': 'Total de Compromisos Acordados',
                'unidad': '%',
                'frecuencia': 'semestral',
                'responsable_cargo': 'Gerencia General',
            },
            {
                'nombre': '% de Cumplimiento en los proyectos de diseños y desarrollo de servicios',
                'objetivo': 'Evaluar el cumplimiento de los proyectos de diseño y desarrollo de servicios para determinar la eficacia en la ejecución de los proyectos.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Proyectos Realizados',
                'etiqueta_denominador': 'Total de Proyectos Planificados',
                'unidad': '%',
                'frecuencia': 'semestral',
                'responsable_cargo': 'Gerencia General',
            },
            {
                'nombre': '% de Cumplimiento de los indicadores de desempeño en los procesos',
                'objetivo': 'Evaluar el desempeño de los procesos del sistema de gestión para determinar sus fallas y establecer acciones oportunas.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Total de Indicadores de Gestión dentro de meta',
                'etiqueta_denominador': 'Total de Indicadores de Gestión en el periodo',
                'unidad': '%',
                'frecuencia': 'semestral',
                'responsable_cargo': 'Gerencia General',
            },
        ],
        'datos_dpr': {
            'schema_version': 1,
            'tipo_proceso': 'no_contratado',
            'dueno_proceso': 'Junta Directiva (JD)',
            'participa': ['Gerencia General (GG)', 'Líderes de Procesos (LD)'],
            'cliente': 'Accionistas',
            'objetivo_general': (
                'Revisar la gestión de la organización para asegurar que se cumple con la planificación estratégica '
                'estableciendo mejoras, adecuaciones y alineaciones continuas.'
            ),
            'alcance': (
                'Revisar acciones de revisiones previas, cambios FODA, satisfacción del cliente, logro de objetivos, '
                'desempeño de procesos, no conformidades, auditorías, proveedores externos, adecuación de recursos y eficacia ante riesgos. '
                'Inicia con la convocatoria de la reunión y finaliza con la minuta de la reunión.'
            ),
            'entradas_sipoc': [
                {'fuente': 'Líderes de Procesos / Entorno', 'entrada': 'Contexto externo e interno, indicadores de gestión y desempeño de procesos'},
                {'fuente': 'Junta Directiva / Gerencia General', 'entrada': 'Minutas previas, informes de auditoría, no conformidades y planes de riesgos/oportunidades'},
                {'fuente': 'Infraestructura / Servicios Generales / SSL', 'entrada': 'Ambiente Limpio'},
                {'fuente': 'Departamento de Tecnología de la Información', 'entrada': 'Equipos Tecnológicos'},
            ],
            'flujograma': _flujograma_lineal([
                'Convocar a la Reunión',
                'Revisar los puntos a tratar\nde acuerdo al cronograma',
                'Toma de decisiones',
                'Elaborar Minuta',
            ]),
            'responsables_proceso': [
                'Junta Directiva',
                'Gerencia General',
                'Líderes de Procesos',
                'Responsables de los Indicadores',
            ],
            'salidas_proceso': (
                'Aprobación de planes de acción, aprobación de recursos, cambios en el SGC, aprobación de proyectos de mejora o diseño y desarrollo de servicios, y Minuta.'
            ),
            'receptores_proceso': 'Toda la estructura organizativa de las empresas del grupo.',
            'recursos': 'Recursos Humanos, Recursos Financieros, Recursos Materiales, Recursos Tecnológicos',
            'informacion_documentada_extra': [],
            'interaccion_procesos': 'Todos los procesos interactúan',
            'indicadores_vinc': [],
            'firmas': {
                'elaborado_nombre': 'Sheyla Cárdenas',
                'elaborado_cargo': 'Gerente General',
                'elaborado_fecha': '31/10/2025',
                'revisado_nombre': '',
                'revisado_cargo': 'Representante de la Junta Directiva',
                'revisado_fecha': '31/10/2025',
                'aprobado_nombre': 'Sheyla Cárdenas',
                'aprobado_cargo': 'Gerente General',
                'aprobado_fecha': '31/10/2025',
            },
        },
    },
    {
        'codigo': 'FS-DPR-003',
        'nombre': 'Provisión de Recursos Financieros',
        'descripcion': 'Determinación, evaluación y asignación de recursos financieros y presupuestos operativos.',
        'fecha_vigencia': '2025-10-31',
        'afecta_todos': True,
        'referencias_sgc': [],
        'indicadores': [
            {
                'nombre': '% de Cumplimiento promedio del presupuesto',
                'objetivo': 'Hacer seguimiento al cumplimiento del presupuesto para mejorar la eficiencia en el cumplimiento.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Total Recursos Empleados',
                'etiqueta_denominador': 'Total Recursos Presupuestados',
                'unidad': '%',
                'frecuencia': 'mensual',
                'responsable_cargo': 'Gerente de Administración y Finanzas (GAF)',
            },
            {
                'nombre': 'Rentabilidad Mensual',
                'objetivo': 'Determinar la ganancia del mes para mejorar la eficiencia en la toma de decisiones.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Utilidad Neta',
                'etiqueta_denominador': 'Ingresos',
                'unidad': '%',
                'frecuencia': 'mensual',
                'responsable_cargo': 'Gerencia de Contabilidad y Tributos',
            },
            {
                'nombre': 'Liquidez Mensual',
                'objetivo': 'Determinar la liquidez para verificar la capacidad financiera para hacer frente a las obligaciones financieras.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Activos Corrientes',
                'etiqueta_denominador': 'Pasivos Corrientes',
                'unidad': '%',
                'frecuencia': 'mensual',
                'responsable_cargo': 'Gerencia de Contabilidad y Tributos',
            },
        ],
        'datos_dpr': {
            'schema_version': 1,
            'tipo_proceso': 'no_contratado',
            'dueno_proceso': 'Gerencia de Administración y Finanzas (GAF)',
            'participa': [
                'Junta Directiva (JD)', 'Gerencia General (GG)', 'Gerencia de Contabilidad y Tributos (GCT)',
                'Analista administrativo de pagos y bancos (AAPB)', 'Analista administrativo de honorarios médicos (AAHM)',
                'Analista administrativo de caja (AAC)', 'Auxiliar administrativo de servicios (AAS)',
                'Tesorería (TES)', 'Contador Adjunto (COA)', 'Analista contable (ANC)',
                'Asistente contable (ASC)', 'Analista de costos (ADC)', 'Asistente de tributos (AST)',
            ],
            'cliente': 'Cliente',
            'objetivo_general': (
                'Determinar y proporcionar los recursos necesarios para el establecimiento, implementación, mantenimiento y mejora continua '
                'de los departamentos, áreas y servicios en la organización, tomando en cuenta las capacidades y limitaciones internas.'
            ),
            'alcance': (
                'Aplica a todas las áreas que conforman la estructura organizativa de la empresa. '
                'Inicia con el flujo de caja proyectado y finaliza con la asignación del recurso.'
            ),
            'entradas_sipoc': [
                {'fuente': 'Junta Directiva / Gerencia General', 'entrada': 'Minutas de Revisión por la Dirección y presupuestos aprobados'},
                {'fuente': 'Departamento de Talento Humano', 'entrada': 'Personal Capacitado'},
                {'fuente': 'Departamento de Compras y Almacén / Sistemas contables', 'entrada': 'Balance, auxiliares y relación de egresos de la gestión anterior'},
                {'fuente': 'Infraestructura / Servicios Generales / SSL / TI', 'entrada': 'Ambiente Limpio, condiciones de seguridad y Equipos Tecnológicos'},
            ],
            'flujograma': _flujo_dpr_03(),
            'responsables_proceso': [
                'Gerencia de Administración y Finanzas',
                'Gerencia de Contabilidad y Tributos',
                'Analista Administrativo de Pagos y Bancos',
                'Tesorero y Contador Adjunto',
            ],
            'salidas_proceso': (
                'Presupuestos para la operatividad de los procesos, planes de acción, compras de activos y mejora de infraestructura.'
            ),
            'receptores_proceso': 'Toda la estructura organizativa de las empresas del grupo.',
            'recursos': 'Recursos Humanos, Recursos Financieros, Recursos Materiales, Recursos Tecnológicos',
            'informacion_documentada_extra': [
                'Facturas',
                'Balance y auxiliares',
                'Informe estadístico del ejercicio fiscal en curso',
                'Flujo de Caja Proyectado',
                'Reportes de los sistemas de información',
            ],
            'interaccion_procesos': 'Todos los procesos interactúan',
            'indicadores_vinc': [],
            'firmas': {
                'elaborado_nombre': 'Sheyla Cárdenas',
                'elaborado_cargo': 'Gerente General',
                'elaborado_fecha': '31/10/2025',
                'revisado_nombre': 'Janeth Vanegas',
                'revisado_cargo': 'Gerente de Administración y Finanzas',
                'revisado_fecha': '31/10/2025',
                'aprobado_nombre': 'Sheyla Cárdenas',
                'aprobado_cargo': 'Gerente General',
                'aprobado_fecha': '31/10/2025',
            },
        },
    },
    {
        'codigo': 'FS-DPR-004',
        'nombre': 'Provisión de Recursos Humanos',
        'descripcion': 'Reclutamiento, selección, contratación, inducción, adiestramiento y evaluación del talento humano.',
        'fecha_vigencia': '2025-10-31',
        'afecta_todos': True,
        'referencias_sgc': ['TH-PRE-001', 'TH-PRE-002', 'TH-PRE-003', 'TH-PRE-004'],
        'indicadores': [
            {
                'nombre': '% de Rotación del personal',
                'objetivo': 'Determinar el porcentaje de rotación del personal para mejorar la retención y aumentar la satisfacción del cliente.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Cantidad de trabajadores egresados en 6 meses',
                'etiqueta_denominador': 'Promedio de trabajadores en nómina en 6 meses',
                'unidad': '%',
                'frecuencia': 'semestral',
                'responsable_cargo': 'Analista de Talento Humano',
            },
            {
                'nombre': '% de Eficiencia del proceso de Adiestramiento',
                'objetivo': 'Determinar el porcentaje de eficiencia en la planificación de capacitaciones para garantizar que el personal está capacitado.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Cantidad de Trabajadores Adiestrados',
                'etiqueta_denominador': 'Total de Trabajadores Planificados para el adiestramiento',
                'unidad': '%',
                'frecuencia': 'trimestral',
                'responsable_cargo': 'Analista de Parafiscales',
            },
            {
                'nombre': '% de ausentismo por área',
                'objetivo': 'Determinar el porcentaje de ausentismo para minimizar la falta de personal.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Total de inasistencia del personal',
                'etiqueta_denominador': 'Total de trabajadores',
                'unidad': '%',
                'frecuencia': 'mensual',
                'responsable_cargo': 'Analista de Nómina',
            },
        ],
        'datos_dpr': {
            'schema_version': 1,
            'tipo_proceso': 'no_contratado',
            'dueno_proceso': 'Gerente de Talento Humano (GTH)',
            'participa': [
                'Gerencia General (GG)', 'Líderes de Procesos', 'Analista de Nómina (AN)',
                'Analista de Contribuciones Parafiscales (ACP)', 'Analista de Talento Humano (ATH)',
            ],
            'cliente': 'Cliente',
            'objetivo_general': (
                'Determinar y proporcionar el talento humano necesario, con las competencias y conocimientos requeridos '
                'para la operación y control de sus procesos en las diversas áreas.'
            ),
            'alcance': (
                'Aplica a todas las áreas que conforman la estructura organizativa de la empresa. '
                'Inicia con la solicitud de personal hasta la contratación y desarrollo de competencias detectadas.'
            ),
            'entradas_sipoc': [
                {'fuente': 'Jefes o Gerentes de Departamento / Área / Servicio / Gerencia General', 'entrada': 'Solicitud de Talento Humano y Evaluación de desempeño'},
                {'fuente': 'Proveedores Externos', 'entrada': 'Facilitadores externos para adquisición de nuevos conocimientos'},
                {'fuente': 'Departamento de Administración y Finanzas', 'entrada': 'Recursos Financieros'},
                {'fuente': 'Infraestructura / Servicios Generales / SSL / TI', 'entrada': 'Ambiente Limpio y Equipos Tecnológicos'},
                {'fuente': 'Organismos Públicos', 'entrada': 'Leyes, Reglamentos y Normas'},
            ],
            'flujograma': _flujo_dpr_04(),
            'responsables_proceso': [
                'Gerente de Talento Humano',
                'Analista de Talento Humano',
                'Analista de Nómina',
                'Analista de Contribuciones Parafiscales',
                'Jefes o Gerentes de Departamento/Área/Servicio',
            ],
            'salidas_proceso': 'Talento Humano con las competencias requeridas para operar los procesos de la organización.',
            'receptores_proceso': 'Toda la estructura organizativa de las empresas del grupo.',
            'recursos': 'Recursos Humanos, Recursos Financieros, Recursos Materiales y Recursos Tecnológicos',
            'informacion_documentada_extra': [
                'Descripción de Cargos',
                'Código de Conducta',
                'LOTTT',
                'LOPCYMAT',
                'Reglamento del IVSS',
                'Reglamento de la LOTTT',
            ],
            'interaccion_procesos': 'Todos los procesos interactúan',
            'indicadores_vinc': [],
            'firmas': {
                'elaborado_nombre': 'Lic. Sheyla Cárdenas',
                'elaborado_cargo': 'Gerente General',
                'elaborado_fecha': '31/10/2025',
                'revisado_nombre': 'Ing. Ana Cristancho',
                'revisado_cargo': 'Gerente de Talento Humano',
                'revisado_fecha': '31/10/2025',
                'aprobado_nombre': 'Lic. Sheyla Cárdenas',
                'aprobado_cargo': 'Gerente General',
                'aprobado_fecha': '31/10/2025',
            },
        },
    },
    {
        'codigo': 'FS-DPR-005',
        'nombre': 'Provisión de Infraestructura',
        'descripcion': 'Mantenimiento preventivo y correctivo de máquinas, infraestructura, limpieza y tecnología.',
        'fecha_vigencia': '2026-01-21',
        'afecta_todos': True,
        'referencias_sgc': [
            'MIR-PRE-001', 'MIR-PRE-002', 'MIR-PRE-003',
            'SG-PRE-001', 'SG-PRE-002', 'LA-PRE-001', 'LA-PRE-002',
            'TI-PRE-001', 'TI-PRE-002', 'TI-PRE-003', 'TI-PRE-004',
            'TI-NOR-001', 'TI-NOR-002',
        ],
        'indicadores': [
            {
                'nombre': '% de Cumplimiento del Programa de Mantenimiento de Máquinas',
                'objetivo': 'Determinar el porcentaje de cumplimiento del programa de mantenimientos para máquinas a fin de garantizar la operación de los procesos.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Total de Equipos Mantenidos',
                'etiqueta_denominador': 'Total Equipos Programados',
                'unidad': '%',
                'frecuencia': 'mensual',
                'responsable_cargo': 'Gerente de Mantenimiento de Infraestructura y Resguardo (GMIR)',
            },
            {
                'nombre': '% De Cumplimiento del programa de limpieza de espacios de trabajo',
                'objetivo': 'Determinar el porcentaje de cumplimiento del programa de limpieza para los espacios de trabajo a fin de garantizar un ambiente limpio.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Cantidad de áreas limpiadas',
                'etiqueta_denominador': 'Total de áreas programadas',
                'unidad': '%',
                'frecuencia': 'mensual',
                'responsable_cargo': 'Coordinador de Servicios Generales',
            },
            {
                'nombre': '% de Cumplimiento del Programa de Mantenimiento de Equipos tecnológicos',
                'objetivo': 'Determinar el porcentaje de cumplimiento del programa de mantenimiento de equipos tecnológicos para garantizar la operación de los procesos.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Total de Equipos Tecnológicos Mantenidos',
                'etiqueta_denominador': 'Total de Equipos Tecnológicos Programados',
                'unidad': '%',
                'frecuencia': 'semestral',
                'responsable_cargo': 'Coordinador de Infraestructura',
            },
            {
                'nombre': '% de Eficacia en la atención al cliente (TI)',
                'objetivo': 'Determinar el porcentaje de eficacia en la atención al cliente para mejorar la calidad del servicio.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Total de Solicitudes Cerradas',
                'etiqueta_denominador': 'Total de Solicitudes Recibidas',
                'unidad': '%',
                'frecuencia': 'mensual',
                'responsable_cargo': 'Analista de Sistemas',
            },
            {
                'nombre': '% de Eficiencia en la atención al cliente (TI)',
                'objetivo': 'Determinar el porcentaje de eficiencia en la atención al cliente para mejorar la calidad del servicio.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Total de Solicitudes cerradas en un lapso inferior a 8 horas',
                'etiqueta_denominador': 'Total de solicitudes recibidas',
                'unidad': '%',
                'frecuencia': 'mensual',
                'responsable_cargo': 'Analista de Sistemas',
            },
        ],
        'datos_dpr': {
            'schema_version': 1,
            'tipo_proceso': 'no_contratado',
            'dueno_proceso': 'Gerente de Mantenimiento de Infraestructura y Resguardo (GMI) / Jefe de Servicios Generales (JSG) / Gerente de Tecnología de la Información (GTI)',
            'participa': [
                'Coordinador de Mantenimiento y Resguardo (CMR)', 'Técnicos de Mantenimiento (TMT)',
                'Auxiliar de Mantenimiento (AUM)', 'Coordinador de Servicios Generales (CSG)',
                'Auxiliar de Limpieza (AXL)', 'Coordinador de Infraestructura (CIF)',
                'Coordinador de Sistemas y Aplicaciones (CSA)', 'Técnico de Infraestructura (TIN)',
                'Analista Programador (APG)', 'Analista de Sistemas (ANS)', 'Proveedores Externos (PEX)',
            ],
            'cliente': 'Cliente',
            'objetivo_general': (
                'Determinar, proporcionar y mantener la infraestructura necesaria para la operación de sus procesos '
                'y lograr la confiabilidad de los servicios.'
            ),
            'alcance': (
                'Aplica a todas las áreas que conforman la estructura organizativa de la empresa. '
                'Inicia con la planificación o un requerimiento y finaliza con la ejecución y control de los mismos.'
            ),
            'entradas_sipoc': [
                {'fuente': 'Programa de Mantenimientos preventivos / Intranet', 'entrada': 'Planificación de mantenimientos preventivos/correctivos y órdenes de trabajo'},
                {'fuente': 'Departamento de Talento Humano', 'entrada': 'Personal Capacitado'},
                {'fuente': 'Departamento de Compras y Almacén', 'entrada': 'Máquinas, herramientas, materiales, repuestos, insumos, equipos tecnológicos y lencería'},
                {'fuente': 'Departamentos / Áreas / Servicios', 'entrada': 'Requerimientos de mantenimiento'},
            ],
            'flujograma': _flujo_dpr_05(),
            'responsables_proceso': [
                'Gerente de Infraestructura y Resguardo',
                'Jefe de Servicios Generales',
                'Gerente de Tecnología de la Información',
                'Coordinadores y Técnicos de Mantenimiento / TI / Servicios Generales',
            ],
            'salidas_proceso': 'Infraestructura en óptimo estado; máquinas, equipos, sistemas y telecomunicaciones actualizados con vida útil prolongada.',
            'receptores_proceso': 'Toda la estructura organizativa de las empresas del grupo.',
            'recursos': 'Recursos Humanos, Recursos Financieros, Recursos Materiales, Recursos Tecnológicos',
            'informacion_documentada_extra': [],
            'interaccion_procesos': 'Todos los procesos interactúan',
            'indicadores_vinc': [],
            'firmas': {
                'elaborado_nombre': 'Sheyla Cárdenas',
                'elaborado_cargo': 'Gerente General',
                'elaborado_fecha': '21/01/2026',
                'revisado_nombre': 'Nelson Simancas, Rosalinda Bitriaga, María Teresa Rodríguez',
                'revisado_cargo': 'Gerente MIR / Jefe SG / Gerente TI',
                'revisado_fecha': '21/01/2026',
                'aprobado_nombre': 'Sheyla Cárdenas',
                'aprobado_cargo': 'Gerente General',
                'aprobado_fecha': '21/01/2026',
            },
        },
    },
    {
        'codigo': 'FS-DPR-006',
        'nombre': 'Provisión de Ambiente para la Operación',
        'descripcion': 'Seguridad y salud laboral, inspecciones de áreas, vigilancia epidemiológica y capacitación SSL.',
        'fecha_vigencia': '2025-10-31',
        'afecta_todos': True,
        'referencias_sgc': ['SSS-PSS-001', 'SSS-FOR-001'],
        'indicadores': [
            {
                'nombre': '% De cumplimiento del programa de adiestramiento en materia de seguridad',
                'objetivo': 'Determinar el porcentaje de cumplimiento del programa de adiestramiento en materia de seguridad para garantizar el cumplimiento de ley.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Cantidad de adiestramientos realizados',
                'etiqueta_denominador': 'Total adiestramientos Programados',
                'unidad': '%',
                'frecuencia': 'trimestral',
                'responsable_cargo': 'Jefe de Servicio de Seguridad y Salud Laboral',
            },
            {
                'nombre': '% de Accidentes laborales',
                'objetivo': 'Determinar el porcentaje de accidentes laborales para disminuir la ocurrencia.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Nº de Accidentes',
                'etiqueta_denominador': 'Promedio de Trabajadores',
                'unidad': '%',
                'frecuencia': 'trimestral',
                'responsable_cargo': 'Jefe de Servicio de Seguridad y Salud Laboral',
            },
            {
                'nombre': '% Nº de Días sin accidente',
                'objetivo': 'Determinar el porcentaje de Nº de Días sin accidente para reducir riesgos y prevenir accidentes laborales.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Nº de días sin accidente',
                'etiqueta_denominador': 'Nº de días transcurridos',
                'unidad': '%',
                'frecuencia': 'anual',
                'responsable_cargo': 'Jefe de Servicio de Seguridad y Salud Laboral',
            },
            {
                'nombre': '% de Cumplimiento en la realización de exámenes pre empleo y post vacacional',
                'objetivo': 'Determinar el porcentaje de realización de exámenes pre empleo y post vacacional de los trabajadores para aumentar el cumplimiento.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Nº de Trabajadores que se realizaron exámenes pre y post vacacional',
                'etiqueta_denominador': 'Nº de Trabajadores planificados para exámenes pre y post vacacional',
                'unidad': '%',
                'frecuencia': 'trimestral',
                'responsable_cargo': 'Jefe de Servicio de Seguridad y Salud Laboral',
            },
            {
                'nombre': '% de Incidentes',
                'objetivo': 'Determinar el porcentaje de incidentes por trabajador para disminuir la incidencia.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Nº de incidentes',
                'etiqueta_denominador': 'Promedio de Trabajadores',
                'unidad': '%',
                'frecuencia': 'mensual',
                'responsable_cargo': 'Jefe de Seguridad y Salud Laboral',
            },
            {
                'nombre': '% de Cumplimiento en actividades recreativas planificadas',
                'objetivo': 'Determinar el porcentaje de cumplimiento de actividades recreativas para mejorar el equilibrio físico y mental de los trabajadores.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Nº de actividades recreativas ejecutadas',
                'etiqueta_denominador': 'Total de actividades recreativas programadas',
                'unidad': '%',
                'frecuencia': 'trimestral',
                'responsable_cargo': 'Jefe de Seguridad y Salud Laboral',
            },
        ],
        'datos_dpr': {
            'schema_version': 1,
            'tipo_proceso': 'no_contratado',
            'dueno_proceso': 'Jefe de Servicios de Seguridad y Salud Laboral (JSL)',
            'participa': ['Médico Ocupacional (MEO)', 'Enfermero Ocupacional (ENO)', 'Gerente General (GG)'],
            'cliente': 'Cliente',
            'objetivo_general': (
                'Determinar, proporcionar y mantener el ambiente necesario (combinación de factores físicos, psicológicos y sociales) '
                'para la operación de sus procesos y para lograr la conformidad de los productos y servicios.'
            ),
            'alcance': (
                'Aplica a todas las áreas que conforman la estructura organizativa de la empresa. '
                'Inicia con el plan de inspección de las áreas y finaliza con el seguimiento de los planes para minimizar los riesgos.'
            ),
            'entradas_sipoc': [
                {'fuente': 'Departamento de Talento Humano', 'entrada': 'Personal capacitado'},
                {'fuente': 'Comité SSL / Médico Ocupacional / Departamentos', 'entrada': 'Requerimientos del médico ocupacional, delegados y áreas'},
                {'fuente': 'Gobierno', 'entrada': 'Requerimientos de la Ley, Reglamentos y Normas'},
                {'fuente': 'Departamento de Administración y Finanzas / Junta Directiva', 'entrada': 'Recursos Financieros'},
            ],
            'flujograma': _flujo_dpr_06(),
            'responsables_proceso': [
                'Jefe del Servicio de Seguridad y Salud Laboral',
                'Médico Ocupacional',
                'Enfermero Ocupacional',
                'Jefes y Gerentes de Departamentos, Áreas o Servicios',
            ],
            'salidas_proceso': 'Ambiente físico, social y psicológico conforme para la operación de los procesos.',
            'receptores_proceso': 'Todos los empleados, departamentos, áreas y servicios de la estructura organizativa.',
            'recursos': 'Recursos Humanos, Recursos Financieros, Recursos Materiales (Material de oficina, EPP, uniformes), Recursos Tecnológicos',
            'informacion_documentada_extra': [
                'LOPCYMAT y Reglamento Parcial de la LOPCYMAT',
                'Guía Técnica para elección de delegados',
                'Vigilancia Epidemiológica de Accidentes y Enfermedades Ocupacionales',
                'Plan de respuesta a emergencias y Plan de inspecciones',
                'Notificación de principios de prevención de condiciones peligrosas e insalubres',
            ],
            'interaccion_procesos': 'Todos los procesos interactúan',
            'indicadores_vinc': [],
            'firmas': {
                'elaborado_nombre': 'Sheyla Cárdenas',
                'elaborado_cargo': 'Gerente General',
                'elaborado_fecha': '31/10/2025',
                'revisado_nombre': 'Juan Marcano',
                'revisado_cargo': 'Jefe de Servicio de Seguridad y Salud Laboral',
                'revisado_fecha': '31/10/2025',
                'aprobado_nombre': 'Sheyla Cárdenas',
                'aprobado_cargo': 'Gerente General',
                'aprobado_fecha': '31/10/2025',
            },
        },
    },
    {
        'codigo': 'FS-DPR-007',
        'nombre': 'Provisión Externa',
        'descripcion': 'Gestión de compras, selección de proveedores, pedidos, recepción y evaluación en Fuente de Soda.',
        'fecha_vigencia': '2025-10-31',
        'afecta_todos': False,
        'referencias_sgc': ['FS-PRE-001', 'FS-PRE-002'],
        'indicadores': [
            {
                'nombre': '% De Cumplimiento en la entrega de las compras realizadas',
                'objetivo': 'Determinar el porcentaje de cumplimiento en la entrega de los productos realizadas para aumentar la eficacia en las compras.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Cantidad de productos comprados por requerimiento',
                'etiqueta_denominador': 'Total de Productos solicitados en los requerimientos',
                'unidad': '%',
                'frecuencia': 'mensual',
                'responsable_cargo': 'Administrador',
            },
            {
                'nombre': '% de requerimientos entregados dentro del tiempo de entrega acordado',
                'objetivo': 'Determinar el porcentaje de requerimientos entregados a tiempo para aumentar la calidad de servicio.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Cantidad de requerimientos recibidos a tiempo',
                'etiqueta_denominador': 'Cantidad de requerimientos solicitados a los proveedores',
                'unidad': '%',
                'frecuencia': 'mensual',
                'responsable_cargo': 'Administrador',
            },
        ],
        'datos_dpr': {
            'schema_version': 1,
            'tipo_proceso': 'no_contratado',
            'dueno_proceso': 'Administrador (ADM)',
            'participa': [
                'Asistente de Fuente de Soda (AFS)', 'Nutricionista (NUT)',
                'Auxiliar Administrativo Contable (AAC)', 'Coordinador de Almacén (COA)',
                'Jefe de Compras y Almacén de PTH (JCA)', 'Gerente General (GG)',
                'Junta Directiva (JD)', 'Proveedores Externos (PXET)',
            ],
            'cliente': 'Todas las áreas y servicios de Fuente de Soda',
            'objetivo_general': (
                'Asegurarse de que los procesos, productos y servicios suministrados externamente no afecten de manera adversa '
                'la entrega de servicios conformes con los requisitos del cliente.'
            ),
            'alcance': (
                'Aplica a todas las áreas que conforman la estructura organizativa de la empresa. '
                'Se inicia con el requerimiento de productos y finaliza con la evaluación de los proveedores.'
            ),
            'entradas_sipoc': [
                {'fuente': 'Nutricionista / Asistente de Fuente de Soda', 'entrada': 'Requerimiento Interno, Existencia del Inventario y Planificación del Menú'},
                {'fuente': 'Proveedores Externos', 'entrada': 'Cotizaciones'},
                {'fuente': 'Departamento de Talento Humano', 'entrada': 'Personal Capacitado'},
                {'fuente': 'Departamento de Administración y Finanzas', 'entrada': 'Dinero'},
                {'fuente': 'Infraestructura / Servicios Generales / SSL / TI', 'entrada': 'Ambiente Limpio, Equipos Tecnológicos y Sistemas Informáticos'},
            ],
            'flujograma': _flujograma_lineal([
                'Requerimiento de Productos',
                'Solicitar precios y seleccionar\nel proveedor',
                'Realizar Pedido',
                'Recepción del producto',
                'Evaluar el proveedor',
            ]),
            'responsables_proceso': [
                'Administrador',
                'Asistente de Fuente de Soda',
                'Auxiliar Administrativo Contable',
                'Coordinador de Fuente de Soda',
            ],
            'salidas_proceso': 'Productos suministrados conforme a requerimiento.',
            'receptores_proceso': 'Todas las áreas y servicios de la estructura organizativa.',
            'recursos': 'Recursos Humanos, Recursos Financieros, Recursos Materiales, Recursos Tecnológicos, entre otros',
            'informacion_documentada_extra': [],
            'interaccion_procesos': 'Todos los procesos interactúan',
            'indicadores_vinc': [],
            'firmas': {
                'elaborado_nombre': 'Sheyla Cárdenas',
                'elaborado_cargo': 'Gerente General',
                'elaborado_fecha': '31/10/2025',
                'revisado_nombre': 'Karem Torrealba',
                'revisado_cargo': 'Administrador',
                'revisado_fecha': '31/10/2025',
                'aprobado_nombre': 'Sheyla Cárdenas',
                'aprobado_cargo': 'Gerente General',
                'aprobado_fecha': '31/10/2025',
            },
        },
    },
    {
        'codigo': 'FS-DPR-008',
        'nombre': 'Almacenamiento',
        'descripcion': 'Recepción, ingreso al sistema, resguardo y despacho de alimentos e insumos de Fuente de Soda.',
        'fecha_vigencia': '2025-10-31',
        'afecta_todos': False,
        'referencias_sgc': ['FS-PRE-007', 'FS-PRE-008', 'FS-PRE-009'],
        'indicadores': [
            {
                'nombre': '% De productos Vencidos por almacén',
                'objetivo': 'Determinar el porcentaje de productos que se encuentran vencidos en cada uno de los almacenes para disminuir las pérdidas por vencimientos.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Total de productos Vencidos por almacén',
                'etiqueta_denominador': 'Total de Productos',
                'unidad': '%',
                'frecuencia': 'mensual',
                'responsable_cargo': 'Asistente de Fuente de Soda',
            },
            {
                'nombre': '% Contracción del inventario',
                'objetivo': 'Determinar el porcentaje de contracción de inventario para disminuir la merma de productos y asegurar su calidad.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Kilos registrados en la factura - kilos de los productos luego de la limpieza',
                'etiqueta_denominador': 'Kilos registrados en la factura',
                'unidad': '%',
                'frecuencia': 'mensual',
                'responsable_cargo': 'Asistente de Fuente de Soda',
            },
            {
                'nombre': '% de No conformidades al momento de levantar inventarios',
                'objetivo': 'Determinar el porcentaje de no conformidades vistas al momento de realizar los inventarios para garantizar la calidad de los productos.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Número de No conformidades levantadas al momento de realizar el inventario',
                'etiqueta_denominador': 'Total de No conformidades establecidas',
                'unidad': '%',
                'frecuencia': 'mensual',
                'responsable_cargo': 'Asistente de Fuente de Soda',
            },
        ],
        'datos_dpr': {
            'schema_version': 1,
            'tipo_proceso': 'no_contratado',
            'dueno_proceso': 'Administrador (ADM)',
            'participa': [
                'Coordinador de Fuente de Soda (CFS)',
                'Asistente de Fuente de Soda (AFS)',
                'Auxiliar Administrativo Contable (AAC)',
            ],
            'cliente': 'Todos los almacenes que se requieran para la continuidad de los procesos de preparación de alimentos y atención al cliente',
            'objetivo_general': (
                'Asegurar el abastecimiento continuo, oportuno y adecuado de todos los alimentos por preparar o preparados '
                'para garantizar los servicios de manera constante y optimizar la eficiencia en las operaciones de Fuente de Soda.'
            ),
            'alcance': (
                'Aplica a todos los productos comprados y preparados en Fuente de Soda Policlínica. '
                'Inicia con la recepción de materia prima e insumos adquiridos y finaliza con el despacho de los mismos.'
            ),
            'entradas_sipoc': [
                {'fuente': 'Departamento de Talento Humano', 'entrada': 'Personal Capacitado'},
                {'fuente': 'Proveedor Externo', 'entrada': 'Alimentos y Facturas'},
                {'fuente': 'Infraestructura / Servicios Generales / SSL', 'entrada': 'Ambiente Limpio y Condiciones Controladas'},
                {'fuente': 'Departamento de Tecnología de la Información', 'entrada': 'Equipos Tecnológicos y Sistemas Informáticos'},
            ],
            'flujograma': _flujo_dpr_08(),
            'responsables_proceso': [
                'Asistente de Fuente de Soda',
                'Auxiliar Administrativo Contable',
                'Coordinador de Fuente de Soda',
                'Auxiliar de Self Service',
            ],
            'salidas_proceso': 'Productos almacenados',
            'receptores_proceso': 'Todos los almacenes que se requieran para la continuidad de los procesos de preparación de alimentos y atención al cliente.',
            'recursos': 'Recursos Humanos, Recursos Financieros, Recursos Materiales, Recursos Tecnológicos, entre otros',
            'informacion_documentada_extra': [],
            'interaccion_procesos': 'Todos los procesos interactúan',
            'indicadores_vinc': [],
            'firmas': {
                'elaborado_nombre': 'Sheyla Cárdenas',
                'elaborado_cargo': 'Gerente General',
                'elaborado_fecha': '31/10/2025',
                'revisado_nombre': 'Karem Torrealba',
                'revisado_cargo': 'Administrador',
                'revisado_fecha': '31/10/2025',
                'aprobado_nombre': 'Sheyla Cárdenas',
                'aprobado_cargo': 'Gerente General',
                'aprobado_fecha': '31/10/2025',
            },
        },
    },
    {
        'codigo': 'FS-DPR-009',
        'nombre': 'Recepción del Cliente y Facturación',
        'descripcion': 'Atención al cliente en restaurante, eventos y dietas hospitalarias hasta su facturación.',
        'fecha_vigencia': '2025-03-18',
        'afecta_todos': False,
        'referencias_sgc': ['FS-PRE-003', 'FS-PRE-004', 'FS-PRE-005', 'FS-PRE-006', 'FAC-PRE-004'],
        'indicadores': [
            {
                'nombre': '% Facturas con errores',
                'objetivo': 'Determinar el porcentaje de error en las facturas para aumentar la eficiencia.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Cantidad de Notas de Crédito',
                'etiqueta_denominador': 'Total de Facturas Elaboradas',
                'unidad': '%',
                'frecuencia': 'mensual',
                'responsable_cargo': 'Auxiliar Administrativo Contable',
            },
        ],
        'datos_dpr': {
            'schema_version': 1,
            'tipo_proceso': 'no_contratado',
            'dueno_proceso': 'Administrador de Fuente de Soda (AFS)',
            'participa': [
                'Asistente de Fuente de Soda (AFS)', 'Cajero (CAJ)', 'Mesonero (MES)',
                'Auxiliar de Self Service (ASS)', 'Auxiliar de Nutrición y Dietética (AND)',
                'Auxiliar Administrativo Contable (AAC)',
            ],
            'cliente': 'Cliente',
            'objetivo_general': 'Asegurar que el cliente obtenga un servicio oportuno y se registre el pago.',
            'alcance': (
                'Aplica a todos los clientes que ingresan a Fuente de Soda. '
                'Inicia con la solicitud de información o pedido del cliente y finaliza con la facturación.'
            ),
            'entradas_sipoc': [
                {'fuente': 'Cliente', 'entrada': 'Requisitos o Necesidades de Clientes'},
                {'fuente': 'Departamento de Talento Humano', 'entrada': 'Personal Capacitado'},
                {'fuente': 'Infraestructura / Servicios Generales / SSL', 'entrada': 'Ambiente Limpio y Mobiliario'},
                {'fuente': 'Departamento de Tecnología de la Información', 'entrada': 'Equipos de Tecnología y Sistemas Informáticos'},
                {'fuente': 'Departamento de Administración y Finanzas', 'entrada': 'Fondo de Caja'},
            ],
            'flujograma': _flujo_dpr_09(),
            'responsables_proceso': [
                'Auxiliar de Nutrición y Dietética',
                'Administrador',
                'Cajero',
                'Auxiliar de Self Service',
                'Mesonero',
                'Lonchero',
                'Auxiliar Administrativo Contable',
            ],
            'salidas_proceso': 'Factura',
            'receptores_proceso': 'Cliente',
            'recursos': 'Recursos Humanos, Recursos Financieros, Recursos Materiales, Recursos Tecnológicos, entre otros',
            'informacion_documentada_extra': [],
            'interaccion_procesos': 'Todos los procesos interactúan',
            'indicadores_vinc': [],
            'firmas': {
                'elaborado_nombre': 'Sheyla Cárdenas',
                'elaborado_cargo': 'Gerente General',
                'elaborado_fecha': '18/03/2025',
                'revisado_nombre': 'Karem Torrealba',
                'revisado_cargo': 'Administrador',
                'revisado_fecha': '18/03/2025',
                'aprobado_nombre': 'Sheyla Cárdenas',
                'aprobado_cargo': 'Gerente General',
                'aprobado_fecha': '18/03/2025',
            },
        },
    },
    {
        'codigo': 'FS-DPR-010',
        'nombre': 'Preparación de Alimentos',
        'descripcion': 'Planificación, preparación higiénica y supervisión de alimentos y dietas en Fuente de Soda.',
        'fecha_vigencia': '2025-10-31',
        'afecta_todos': False,
        'referencias_sgc': ['FS-PRE-010', 'FS-PRE-011', 'FS-PRE-012'],
        'indicadores': [
            {
                'nombre': '% de desperdicio en alimentos preparados',
                'objetivo': 'Determinar el porcentaje de desperdicio en alimentos preparados para mejorar las proporciones servidas.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Kilos de desperdicio en alimentos preparados',
                'etiqueta_denominador': 'Total de kilos preparados',
                'unidad': '%',
                'frecuencia': 'mensual',
                'responsable_cargo': 'Asistente de Fuente de Soda',
            },
        ],
        'datos_dpr': {
            'schema_version': 1,
            'tipo_proceso': 'no_contratado',
            'dueno_proceso': 'Administrador (ADM)',
            'participa': [
                'Nutricionista (NUT)', 'Coordinador de Fuente de Soda (CFS)',
                'Auxiliar de nutrición y dietética (AND)', 'Auxiliar de cocina (AUC)', 'Lonchero (LON)',
            ],
            'cliente': 'Paciente / Cliente',
            'objetivo_general': (
                'Preparar alimentos con estándares de calidad y buenas prácticas para brindar al cliente '
                'un servicio que aporte alimentos balanceados.'
            ),
            'alcance': (
                'Aplica a todos los alimentos preparados para consumo de los clientes. '
                'Inicia con la solicitud de la preparación del menú o dieta y finaliza con servir el alimento.'
            ),
            'entradas_sipoc': [
                {'fuente': 'Paciente / Cliente', 'entrada': 'Requerimientos o necesidades del paciente o cliente'},
                {'fuente': 'Nutricionista', 'entrada': 'Planificación del Menú y Dietas'},
                {'fuente': 'Departamento de Talento Humano', 'entrada': 'Personal Capacitado'},
                {'fuente': 'Administración / Mantenimiento', 'entrada': 'Materia prima, insumos, equipos y utensilios de cocina'},
                {'fuente': 'Infraestructura / Servicios Generales / SSL / TI', 'entrada': 'Ambiente Inocuo, sanitizado y seguro; Equipos Tecnológicos y Sistemas Informáticos'},
            ],
            'flujograma': _flujograma_lineal([
                'Solicitar la preparación del menú\no dieta planificado',
                'Entregar Materia Prima',
                'Preparar alimentos',
                'Supervisar el estado del alimento\npreparado',
                'Servir',
            ]),
            'responsables_proceso': [
                'Coordinador de Fuente de Soda',
                'Nutricionista',
                'Auxiliar de Nutrición y Dietética',
                'Auxiliar de Cocina',
            ],
            'salidas_proceso': 'Alimentos servidos',
            'receptores_proceso': 'Pacientes / clientes',
            'recursos': 'Recursos Humanos, Recursos Financieros, Recursos Materiales, Recursos Tecnológicos, entre otros',
            'informacion_documentada_extra': [],
            'interaccion_procesos': 'Todos los procesos interactúan',
            'indicadores_vinc': [],
            'firmas': {
                'elaborado_nombre': 'Sheyla Cárdenas',
                'elaborado_cargo': 'Gerente General',
                'elaborado_fecha': '31/10/2025',
                'revisado_nombre': 'Karem Torrealba',
                'revisado_cargo': 'Administrador',
                'revisado_fecha': '31/10/2025',
                'aprobado_nombre': 'Sheyla Cárdenas',
                'aprobado_cargo': 'Gerente General',
                'aprobado_fecha': '31/10/2025',
            },
        },
    },
    {
        'codigo': 'FS-DPR-011',
        'nombre': 'Entrega de Alimentos',
        'descripcion': 'Despacho y entrega de alimentos balanceados y productos en todas las modalidades de Fuente de Soda.',
        'fecha_vigencia': '2026-05-18',
        'afecta_todos': False,
        'referencias_sgc': ['FS-PRE-013'],
        'indicadores': [
            {
                'nombre': '% de Precisión del pedido',
                'objetivo': 'Determinar el porcentaje de precisión del pedido para aumentar la eficiencia del servicio.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Cantidad de quejas recibidas por errores en los pedidos',
                'etiqueta_denominador': 'Total de clientes atendidos',
                'unidad': '%',
                'frecuencia': 'mensual',
                'responsable_cargo': 'Asistente de Fuente de Soda',
            },
        ],
        'datos_dpr': {
            'schema_version': 1,
            'tipo_proceso': 'no_contratado',
            'dueno_proceso': 'Administrador (ADM)',
            'participa': [
                'Cajero (CAJ)', 'Mesonero (MES)', 'Coordinador de Fuente de Soda (CFS)',
                'Auxiliar de Self Service (ASS)', 'Lonchero (LON)',
            ],
            'cliente': 'Cliente',
            'objetivo_general': 'Entregar alimentos balanceados y productos al cliente de Fuente de Soda Policlínica para satisfacer sus necesidades.',
            'alcance': (
                'Aplica a todos los alimentos preparados para consumo de los clientes. '
                'Inicia con la toma de factura hasta la entrega del alimento y productos en cualquiera de las modalidades de la empresa.'
            ),
            'entradas_sipoc': [
                {'fuente': 'Sistema Administrativo / Historias Médicas', 'entrada': 'Factura y Comanda'},
                {'fuente': 'Departamento de Talento Humano', 'entrada': 'Personal Capacitado'},
                {'fuente': 'Departamento de Administración y Finanzas', 'entrada': 'Alimentos y Utensilios de Cocina'},
                {'fuente': 'Infraestructura / Servicios Generales / SSL', 'entrada': 'Ambiente Inocuo y seguro'},
                {'fuente': 'Departamento de Tecnología de la Información', 'entrada': 'Equipos Tecnológicos y Sistemas'},
            ],
            'flujograma': _flujo_dpr_11(),
            'responsables_proceso': [
                'Mesonero',
                'Lonchero',
                'Auxiliar de Self Service',
                'Administrador',
            ],
            'salidas_proceso': 'Alimentos y productos entregados',
            'receptores_proceso': 'Clientes',
            'recursos': 'Recursos Humanos, Recursos Financieros, Recursos Materiales, Recursos Tecnológicos, entre otros',
            'informacion_documentada_extra': [],
            'interaccion_procesos': 'Todos los procesos interactúan',
            'indicadores_vinc': [],
            'firmas': {
                'elaborado_nombre': 'Sheila Cárdenas',
                'elaborado_cargo': 'Gerente General',
                'elaborado_fecha': '18/05/2026',
                'revisado_nombre': 'Karem Torrealba',
                'revisado_cargo': 'Administrador',
                'revisado_fecha': '18/05/2026',
                'aprobado_nombre': 'Sheila Cárdenas',
                'aprobado_cargo': 'Gerente General',
                'aprobado_fecha': '18/05/2026',
            },
        },
    },
    {
        'codigo': 'FS-DPR-012',
        'nombre': 'Gestión de la Mejora Continua',
        'descripcion': 'Detección de necesidades y desarrollo de proyectos para crear o mejorar servicios.',
        'fecha_vigencia': '2025-11-24',
        'afecta_todos': True,
        'referencias_sgc': ['SGC-PRG-004'],
        'indicadores': [
            {
                'nombre': '% de cumplimiento de las etapas del diseño y desarrollo del servicio',
                'objetivo': 'Determinar el porcentaje de cumplimiento en las etapas del diseño y desarrollo del servicio para determinar la eficacia del proceso.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Nº de Fases desarrolladas',
                'etiqueta_denominador': 'Total de fases planificadas en la etapa',
                'unidad': '%',
                'frecuencia': 'semestral',
                'responsable_cargo': 'Gerente de Infraestructura y Resguardo',
            },
        ],
        'datos_dpr': {
            'schema_version': 1,
            'tipo_proceso': 'no_contratado',
            'dueno_proceso': 'Gerencia General (GG)',
            'participa': ['Administrador (ADM)', 'Junta Directiva (JD)'],
            'cliente': 'Cliente',
            'objetivo_general': 'Crear y mejorar los servicios que satisfagan las necesidades de los clientes.',
            'alcance': (
                'Aplica a todos los departamentos, áreas y servicios de Fuente de Soda Policlínica. '
                'Se inicia con la identificación de las necesidades del cliente y termina con la elaboración del proyecto.'
            ),
            'entradas_sipoc': [
                {'fuente': 'Cliente / Proveedor Externo', 'entrada': 'Requisitos o necesidades del Cliente'},
                {'fuente': 'Gobierno', 'entrada': 'Leyes, Reglamentos y Normas'},
                {'fuente': 'Departamento de Talento Humano', 'entrada': 'Personal Capacitado'},
                {'fuente': 'Departamento de Administración y Finanzas / Contabilidad / JD', 'entrada': 'Recursos Financieros'},
                {'fuente': 'Infraestructura / Servicios Generales / SSL / TI', 'entrada': 'Ambiente Limpio y Recursos Tecnológicos'},
            ],
            'flujograma': _flujograma_lineal([
                'Detectar las necesidades del\nCliente/paciente',
                'Informar las necesidades',
                'Planificar el proyecto de mejora,\nmodificación o servicio nuevo',
                'Aprobar el Proyecto',
                'Asignar partida del presupuesto\npara desarrollo del proyecto',
                'Desarrollar el proyecto',
            ]),
            'responsables_proceso': [
                'Junta Directiva',
                'Gerente General',
                'Gerente de Administración y Finanzas',
                'Administrador',
            ],
            'salidas_proceso': 'Servicio mejorado, modificado o nuevo',
            'receptores_proceso': 'Para el Cliente',
            'recursos': 'Recursos Humanos, Recursos Financieros, Recursos Materiales, Recursos Tecnológicos, entre otros',
            'informacion_documentada_extra': ['Leyes y regulaciones del servicio'],
            'interaccion_procesos': 'Todos los procesos interactúan',
            'indicadores_vinc': [],
            'firmas': {
                'elaborado_nombre': 'Lcda. Sheyla Cárdenas',
                'elaborado_cargo': 'Gerente General',
                'elaborado_fecha': '24/11/2025',
                'revisado_nombre': 'Lcda. Sheyla Cárdenas',
                'revisado_cargo': 'Gerente General',
                'revisado_fecha': '24/11/2025',
                'aprobado_nombre': 'Lcda. Sheyla Cárdenas',
                'aprobado_cargo': 'Gerente General',
                'aprobado_fecha': '24/11/2025',
            },
        },
    },
    {
        'codigo': 'FS-DPR-013',
        'nombre': 'Satisfacción al Cliente',
        'descripcion': 'Medición, tabulación y seguimiento telefónico de encuestas de satisfacción en Fuente de Soda.',
        'fecha_vigencia': '2025-11-24',
        'afecta_todos': False,
        'referencias_sgc': ['FS-PRE-014', 'FS-PRE-015'],
        'indicadores': [
            {
                'nombre': '% de Pacientes o Clientes totalmente satisfechos o muy satisfechos',
                'objetivo': 'Determinar el porcentaje de pacientes o clientes totalmente satisfechos o muy satisfechos para aumentarlo.',
                'tipo_calculo': 'porcentaje',
                'etiqueta_numerador': 'Σ Nº de respuestas de pacientes satisfechos + Nº de respuestas muy satisfechos',
                'etiqueta_denominador': 'Total de personas encuestadas',
                'unidad': '%',
                'frecuencia': 'mensual',
                'responsable_cargo': 'Administrador',
            },
        ],
        'datos_dpr': {
            'schema_version': 1,
            'tipo_proceso': 'no_contratado',
            'dueno_proceso': 'Administrador',
            'participa': [
                'Auxiliar administrativo contable',
                'Junta Directiva / Gerente General',
                'Cajero',
            ],
            'cliente': 'Cliente',
            'objetivo_general': 'Medir la satisfacción del cliente para verificar el cumplimiento de los requisitos mínimos exigidos.',
            'alcance': (
                'Aplica a todos los clientes que ingresen a Fuente de Soda Policlínica que requieren de los servicios que se ofrecen. '
                'Se inicia con la entrega de la encuesta de satisfacción al cliente y se finaliza con la entrega de resultados de la misma.'
            ),
            'entradas_sipoc': [
                {'fuente': 'Departamento de Talento Humano', 'entrada': 'Personal capacitado'},
                {'fuente': 'Cliente / Encuestas', 'entrada': 'Requisitos o necesidades de los Clientes y Encuestas'},
                {'fuente': 'Infraestructura / Servicios Generales / SSL', 'entrada': 'Ambiente Limpio'},
                {'fuente': 'Departamento de Tecnología de la Información', 'entrada': 'Equipos de Tecnología'},
            ],
            'flujograma': _flujo_dpr_13(),
            'responsables_proceso': [
                'Asistente de Fuente de Soda',
                'Auxiliar Administrativo Contable',
                'Administrador',
            ],
            'salidas_proceso': 'Resultado de la Encuesta',
            'receptores_proceso': 'Junta Directiva / Gerente General',
            'recursos': 'Recursos Humanos, Recursos Financieros, Recursos Materiales (Material de oficina), Recursos Tecnológicos (hardware y software), entre otros',
            'informacion_documentada_extra': [],
            'interaccion_procesos': 'Todos los procesos interactúan',
            'indicadores_vinc': [],
            'firmas': {
                'elaborado_nombre': 'Sheyla Cárdenas',
                'elaborado_cargo': 'Gerente General',
                'elaborado_fecha': '24/11/2025',
                'revisado_nombre': 'Karem Torrealba',
                'revisado_cargo': 'Administrador',
                'revisado_fecha': '24/11/2025',
                'aprobado_nombre': 'Sheyla Cárdenas',
                'aprobado_cargo': 'Gerente General',
                'aprobado_fecha': '24/11/2025',
            },
        },
    },
]

DPRS_OFICIALES_POR_EMPRESA = {
    'FS': DPRS_OFICIALES_FS,
}


def construir_dprs_oficiales(empresa='FS'):
    """Valida y devuelve la lista normalizada de DPRs oficiales para ``empresa``."""
    emp = (empresa or '').strip().upper()
    crudos = DPRS_OFICIALES_POR_EMPRESA.get(emp)
    if crudos is None:
        disponibles = ', '.join(sorted(DPRS_OFICIALES_POR_EMPRESA))
        raise ValueError(f'Empresa no soportada: {emp!r}. Disponibles: {disponibles}')

    salida = []
    nombres_ind = set()
    for item in crudos:
        datos_validados, errores = validar_datos_dpr(
            copy.deepcopy(item['datos_dpr']),
            parcial=False,
            exigir_riesgos_oportunidades=False,
            exigir_responsables_actividades=False,
        )
        if errores:
            raise ValueError(f'{item["codigo"]} inválido: {"; ".join(errores)}')
        for ind in item.get('indicadores') or []:
            clave_ind = ind['nombre'].strip().lower()
            if clave_ind in nombres_ind:
                raise ValueError(f'Nombre de indicador duplicado en {item["codigo"]}: {ind["nombre"]!r}')
            nombres_ind.add(clave_ind)
        copia = copy.deepcopy(item)
        copia['datos_dpr'] = datos_validados
        salida.append(copia)
    return salida
