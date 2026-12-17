"""Servicio de dominio para el Contexto de la Organización Anual (SGC-IDL-001..004).

Implementa la metodología oficial de Policlínica Táchira:
1. 5 Fuerzas de Porter y Análisis PESTEL (SGC-IDL-001) -> Matriz FODA.
2. Análisis de Riesgos sobre Debilidades y Amenazas (SGC-IDL-002, Tablas 1-5).
3. Plan para Tratamiento de Riesgos PTR (SGC-IDL-003) para severidad Alto/Extremo.
4. Plan para Abordar Oportunidades PAO (SGC-IDL-004) para cada Oportunidad.
"""
import re
from datetime import date

from django.db import IntegrityError, transaction
from django.utils import timezone


DIMENSIONES_PORTER = [
    {
        'clave': 'nuevos_competidores',
        'nombre': 'Nuevos Competidores',
        'preguntas': [
            '¿Qué inversiones de capital necesitan estos nuevos competidores para entrar en el mercado?',
            '¿Tienen acceso fácil a los canales de distribución y los canales de venta?',
            '¿Cuentan con economías de escala significativas?',
            '¿Cuál es la fortaleza de su imagen de marca?',
            '¿Tienen fácil acceso a las materias primas?',
        ],
    },
    {
        'clave': 'poder_clientes',
        'nombre': 'Capacidad Negociadora de los Clientes',
        'preguntas': [
            '¿Qué volumen de compra afectan los clientes?',
            '¿Pueden mis clientes acudir a otro tipo de productos sustitutos?',
            '¿Se puede dar la negociación de precios entre cliente y proveedor?',
        ],
    },
    {
        'clave': 'productos_sustitutos',
        'nombre': 'Productos o Servicios Sustitutos',
        'preguntas': [
            '¿Están ya disponibles estos productos para todo el mercado o solo para una parte del mismo?',
            '¿Cuál es la relación calidad/precio del producto sustituto?',
            '¿Incorpora algún valor añadido que no tiene nuestro producto o servicio?',
        ],
    },
    {
        'clave': 'rivalidad_competidores',
        'nombre': 'Rivalidad entre Competidores',
        'preguntas': [
            '¿Pueden los competidores bajar los precios fácilmente?',
            '¿Cuáles son los objetivos estratégicos de la competencia?',
            '¿Cuál es la estructura de costes de la industria?',
            '¿Cómo se diferencian los productos?',
            '¿Cuál es la tasa de crecimiento del sector?',
        ],
    },
    {
        'clave': 'poder_proveedores',
        'nombre': 'Capacidad Negociadora de los Proveedores',
        'preguntas': [
            '¿Les resulta fácil a mis proveedores encontrar clientes?',
            '¿Están obligados a subir los precios?',
            '¿Está la industria de los proveedores más concentrada que mi industria?',
        ],
    },
]

DIMENSIONES_PESTEL = [
    {
        'clave': 'politico',
        'nombre': 'Político',
        'preguntas': [
            '¿Estamos en un momento de estabilidad política o existe inestabilidad y demasiados cambios?',
            '¿Las exportaciones o importaciones son favorecidas por políticas gubernamentales?',
            '¿Existen acuerdos comerciales internacionales que puedan influir en nuestra empresa?',
        ],
    },
    {
        'clave': 'economico',
        'nombre': 'Económico',
        'preguntas': [
            '¿Cuál es la tasa de crecimiento económico del país o región donde opera nuestra empresa?',
            '¿Estamos en fase de crecimiento, desaceleración o estabilidad?',
            '¿Hay cambios en los tipos de cambio que podrían afectar el coste de nuestros productos o servicios?',
            '¿Cómo son las tasas de inflación y cómo podrían afectar costos de materias primas y precios?',
        ],
    },
    {
        'clave': 'social',
        'nombre': 'Social',
        'preguntas': [
            '¿Cómo son los patrones de consumo, estructura familiar y estilo de vida de nuestro público objetivo?',
            '¿Existen cambios demográficos que podrían afectar a nuestra empresa?',
            '¿Cómo afectan las tendencias culturales y sociales y cuál es el nivel de educación de la audiencia?',
            '¿Cuáles son las expectativas de los consumidores en términos de calidad, precio y servicio?',
        ],
    },
    {
        'clave': 'tecnologico',
        'nombre': 'Tecnológico',
        'preguntas': [
            '¿En qué momento tecnológico se encuentra nuestra industria (tradicional o evolución rápida)?',
            '¿Se está adaptando a nuevas tecnologías (IA, Cloud, automatización)?',
            '¿Existen nuevas tecnologías que puedan representar oportunidad o afectar costos operativos?',
        ],
    },
    {
        'clave': 'ecologico',
        'nombre': 'Ecológico',
        'preguntas': [
            '¿Cuáles son las regulaciones medioambientales vigentes y qué tan difícil es cumplir con ellas?',
            '¿Existe una creciente demanda de productos o servicios ecológicos en nuestro sector?',
            '¿El cambio climático podría tener un impacto en nuestros recursos o en las operaciones?',
        ],
    },
    {
        'clave': 'legal',
        'nombre': 'Legal',
        'preguntas': [
            '¿Cuál es la legislación actual en el sector y existen cambios legislativos en el horizonte?',
            '¿Cómo afectan las leyes laborales, de salud y seguridad, protección al consumidor o datos?',
            '¿Existen regulaciones o fiscalizaciones operativas que debamos vigilar?',
        ],
    },
]

_ORDEN_PORTER = {d['clave']: i for i, d in enumerate(DIMENSIONES_PORTER)}
_ORDEN_PESTEL = {d['clave']: i for i, d in enumerate(DIMENSIONES_PESTEL)}
_NOMBRE_DIMENSION = {
    **{d['clave']: d['nombre'] for d in DIMENSIONES_PORTER},
    **{d['clave']: d['nombre'] for d in DIMENSIONES_PESTEL},
    'riesgo': 'Riesgo del Proceso (DPR)',
    'oportunidad': 'Oportunidad del Proceso (DPR)',
}

TIPOS_RIESGO = [
    {
        'clave': 'ESTRATEGICO',
        'nombre': 'Estratégico',
        'categoria': 'Estratégico',
        'definicion': 'Relacionados con los objetivos estratégicos de la organización (competencia, mercado, precios, alianzas).',
    },
    {
        'clave': 'TECNOLOGICOS',
        'nombre': 'Tecnológicos',
        'categoria': 'Operacionales',
        'definicion': 'Seguridad de la información, fallas de sistemas, obsolescencia o falta de integración.',
    },
    {
        'clave': 'FINANCIEROS',
        'nombre': 'Financieros',
        'categoria': 'Operacionales',
        'definicion': 'Flujo de caja, liquidez, costos, márgenes, endeudamiento y desviaciones presupuestarias.',
    },
    {
        'clave': 'LEGALES',
        'nombre': 'Legales',
        'categoria': 'Operacionales',
        'definicion': 'Incumplimiento normativo, sanciones, cambios legislativos, contratos y regulaciones operativas.',
    },
    {
        'clave': 'REPUTACIONALES',
        'nombre': 'Reputacionales',
        'categoria': 'Operacionales',
        'definicion': 'Imagen institucional, reseñas negativas, ética, transparencia o calidad percibida.',
    },
    {
        'clave': 'INFRAESTRUCTURA',
        'nombre': 'Infraestructura',
        'categoria': 'Operacionales',
        'definicion': 'Mantenimiento, resguardo de bienes, equipos o condiciones inseguras de trabajo.',
    },
    {
        'clave': 'SOCIALES',
        'nombre': 'Sociales',
        'categoria': 'Operacionales',
        'definicion': 'Cambios en preferencias del consumidor, demografía o fuerza laboral.',
    },
    {
        'clave': 'MEDIO_AMBIENTE',
        'nombre': 'Medio Ambiente',
        'categoria': 'Operacionales',
        'definicion': 'Uso de energía, eventos climáticos o catástrofes naturales e impacto ambiental.',
    },
    {
        'clave': 'PROCESOS',
        'nombre': 'Procesos',
        'categoria': 'Procesos',
        'definicion': 'Cadena de suministro, errores humanos, capacitación, plazos, stock o rotación de personal.',
    },
]
_TIPOS_RIESGO_VALIDOS = {t['clave'] for t in TIPOS_RIESGO}
_NOMBRE_TIPO_RIESGO = {t['clave']: t['nombre'] for t in TIPOS_RIESGO}

ESCALA_PROBABILIDAD = [
    {'valor': 5, 'nombre': 'Casi Certeza', 'porcentaje': '90% a 100%', 'descripcion': 'Riesgo cuya probabilidad de ocurrencia es muy alta.'},
    {'valor': 4, 'nombre': 'Probable', 'porcentaje': '66% a 89%', 'descripcion': 'Riesgo cuya probabilidad de ocurrencia es alta.'},
    {'valor': 3, 'nombre': 'Moderado', 'porcentaje': '31% a 65%', 'descripcion': 'Riesgo cuya probabilidad de ocurrencia es media.'},
    {'valor': 2, 'nombre': 'Improbable', 'porcentaje': '11% a 30%', 'descripcion': 'Riesgo cuya probabilidad de ocurrencia es baja.'},
    {'valor': 1, 'nombre': 'Muy Improbable', 'porcentaje': '1% a 10%', 'descripcion': 'Riesgo cuya probabilidad de ocurrencia es muy baja.'},
]
_PROB_POR_VALOR = {p['valor']: p for p in ESCALA_PROBABILIDAD}

ESCALA_IMPACTO = [
    {'valor': 5, 'nombre': 'Catastrófico', 'porcentaje': '90% a 100%', 'descripcion': 'Pérdidas financieras catastróficas o compromiso total de imagen y objetivos.'},
    {'valor': 4, 'nombre': 'Mayores', 'porcentaje': '66% a 89%', 'descripcion': 'Impacto importante en presupuesto, imagen o desarrollo normal del proceso.'},
    {'valor': 3, 'nombre': 'Moderado', 'porcentaje': '31% a 65%', 'descripcion': 'Deterioro moderado que dificulta o retrasa el cumplimiento de objetivos.'},
    {'valor': 2, 'nombre': 'Menores', 'porcentaje': '11% a 30%', 'descripcion': 'Bajo daño en el proceso; no afecta el cumplimiento de objetivos en curso.'},
    {'valor': 1, 'nombre': 'Insignificante', 'porcentaje': '1% a 10%', 'descripcion': 'Efecto pequeño o nulo sobre finanzas, imagen y objetivos.'},
]
_IMP_POR_VALOR = {i['valor']: i for i in ESCALA_IMPACTO}

# Tabla Nº4: Severidad del Riesgo (probabilidad 5..1 x impacto 1..5)
MATRIZ_SEVERIDAD = {
    5: {1: 'ALTO', 2: 'ALTO', 3: 'EXTREMO', 4: 'EXTREMO', 5: 'EXTREMO'},
    4: {1: 'MODERADO', 2: 'ALTO', 3: 'ALTO', 4: 'EXTREMO', 5: 'EXTREMO'},
    3: {1: 'BAJO', 2: 'MODERADO', 3: 'ALTO', 4: 'EXTREMO', 5: 'EXTREMO'},
    2: {1: 'BAJO', 2: 'BAJO', 3: 'MODERADO', 4: 'ALTO', 5: 'EXTREMO'},
    1: {1: 'BAJO', 2: 'BAJO', 3: 'MODERADO', 4: 'ALTO', 5: 'ALTO'},
}

OPCIONES_TRATAMIENTO = [
    {'clave': 'EVITAR RIESGO', 'nombre': 'Evitar Riesgo', 'descripcion': 'No involucrarse o retirarse de la actividad para no exponerse al riesgo.'},
    {'clave': 'ACEPTAR RIESGO', 'nombre': 'Aceptar Riesgo', 'descripcion': 'Asumir el riesgo bajo seguimiento y revisión periódica.'},
    {'clave': 'ELIMINAR EL RIESGO', 'nombre': 'Eliminar el Riesgo', 'descripcion': 'Suprimir la causa que da lugar al efecto no deseado.'},
    {'clave': 'MODIFICAR LA PROBABILIDAD', 'nombre': 'Modificar la Probabilidad', 'descripcion': 'Reducir la probabilidad de que el hecho ocurra.'},
    {'clave': 'MODIFICAR LAS CONSECUENCIAS', 'nombre': 'Modificar las Consecuencias', 'descripcion': 'Atenuar el impacto en caso de materializarse (ej. Plan B).'},
    {'clave': 'COMPARTIR EL RIESGO', 'nombre': 'Compartir el Riesgo', 'descripcion': 'Distribuir el riesgo con terceros (seguros, contratos, acuerdos).'},
    {'clave': 'RETENER RIESGO', 'nombre': 'Retener Riesgo', 'descripcion': 'Asumir internamente un riesgo cuyo costo de tratamiento es mayor al impacto.'},
]
_TRATAMIENTOS_VALIDOS = {t['clave'] for t in OPCIONES_TRATAMIENTO}

RECURSOS_PLAN = ['HUMANOS', 'FINANCIEROS', 'MATERIALES', 'TECNOLOGICOS']
_RECURSOS_VALIDOS = set(RECURSOS_PLAN)

FRECUENCIAS_SEGUIMIENTO = ['Mensual', 'Trimestral', 'Semestral', 'Anual']
_FRECUENCIAS_VALIDAS = {f.lower(): f for f in FRECUENCIAS_SEGUIMIENTO}

CRUCES_PTR = [
    {'clave': 'DO', 'nombre': 'DO (Desgaste)', 'descripcion': 'Se superan las debilidades aprovechando las oportunidades.'},
    {'clave': 'FA', 'nombre': 'FA (Ilusión)', 'descripcion': 'Se utilizan las fortalezas para enfrentar las amenazas.'},
    {'clave': 'DA', 'nombre': 'DA (Vulnerable)', 'descripcion': 'Se evitan las amenazas que puedan afectar las debilidades.'},
]
CRUCE_PAO = [
    {'clave': 'FO', 'nombre': 'FO (Éxito)', 'descripcion': 'Se utilizan las fortalezas para aprovechar y potenciar las oportunidades.'},
]

_RE_ENTERO = re.compile(r'-?\d+')


def _parse_int_rango(valor, minimo, maximo, *, permitir_vacio=False, nombre='valor'):
    """Convierte ``valor`` en entero estricto dentro de ``[minimo, maximo]``."""
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        if permitir_vacio:
            return None
        raise ValueError(f'{nombre} es obligatorio.')
    if isinstance(valor, (bool, float)):
        raise ValueError(f'{nombre} debe ser un entero entre {minimo} y {maximo}.')
    if isinstance(valor, int):
        numero = valor
    else:
        texto = str(valor).strip()
        if not _RE_ENTERO.fullmatch(texto):
            raise ValueError(f'{nombre} debe ser un entero entre {minimo} y {maximo}.')
        numero = int(texto)
    if not minimo <= numero <= maximo:
        raise ValueError(f'{nombre} debe estar entre {minimo} y {maximo}.')
    return numero


def calcular_severidad(probabilidad, impacto):
    """Devuelve ``(severidad, nivel_severidad)`` según Tabla Nº4 SGC-IDL-002."""
    p = _parse_int_rango(
        probabilidad, 1, 5, permitir_vacio=True, nombre='Probabilidad',
    )
    imp = _parse_int_rango(
        impacto, 1, 5, permitir_vacio=True, nombre='Impacto',
    )
    if p is None or imp is None:
        return '', None
    return MATRIZ_SEVERIDAD[p][imp], p * imp


def _borrar_en_storage(rutas):
    for storage, nombre in rutas:
        try:
            storage.delete(nombre)
        except Exception:  # noqa: BLE001
            pass


def invalidar_archivos(analisis):
    """Limpia referencias XLSX/PDF y borra del storage al confirmar transacción."""
    cambiados = []
    por_borrar = []
    for campo in ('archivo_xlsx', 'archivo_pdf'):
        archivo = getattr(analisis, campo)
        if archivo and archivo.name:
            por_borrar.append((archivo.storage, archivo.name))
            setattr(analisis, campo, '')
            cambiados.append(campo)
    if cambiados:
        cambiados.append('actualizado')
        analisis.save(update_fields=cambiados)
    if por_borrar:
        transaction.on_commit(lambda rutas=por_borrar: _borrar_en_storage(rutas))


def _clave_orden_factor(factor):
    if factor.herramienta == 'porter':
        grupo = (0, _ORDEN_PORTER.get(factor.dimension, 99))
    elif factor.herramienta == 'pestel':
        grupo = (1, _ORDEN_PESTEL.get(factor.dimension, 99))
    else:
        grupo = (2, 0 if factor.dimension == 'riesgo' else 1)
    return (grupo[0], grupo[1], factor.orden, factor.id)


def renumerar_factores_foda(analisis, factores=None):
    """Asigna códigos consecutivos F1..Fn, D1..Dm, O1..Op, A1..Aq (SGC-IDL-001)."""
    if factores is None:
        factores = sorted(analisis.factores.all(), key=_clave_orden_factor)
    contadores = {'F': 0, 'D': 0, 'O': 0, 'A': 0}
    por_actualizar = []
    for factor in factores:
        clasif = (factor.clasificacion or '').upper()
        if clasif in contadores:
            contadores[clasif] += 1
            nuevo_codigo = f'{clasif}{contadores[clasif]}'
        else:
            nuevo_codigo = ''
        if factor.codigo_foda != nuevo_codigo:
            factor.codigo_foda = nuevo_codigo
            por_actualizar.append(factor)
    if por_actualizar:
        from ..models import FactorContexto
        FactorContexto.objects.bulk_update(por_actualizar, ['codigo_foda'])
    return contadores


def _calcular_avance_acciones(acciones):
    if not acciones:
        return 0
    total = 0
    for acc in acciones:
        try:
            total += int(acc.get('avance') or 0)
        except (TypeError, ValueError):
            pass
    return round(total / len(acciones))


def sincronizar_riesgos_y_planes(analisis):
    """Sincroniza EvaluacionRiesgo (D/A), PTR (Alto/Extremo) y PAO (O) sin destruir trabajo previo."""
    from ..models import EvaluacionRiesgo, PlanTratamientoContexto

    factores = sorted(analisis.factores.all(), key=_clave_orden_factor)
    renumerar_factores_foda(analisis, factores=factores)

    ids_riesgo_validos = set()
    factores_oportunidad = []

    riesgos_existentes = {r.factor_id: r for r in analisis.riesgos.all()}
    riesgos_nuevos = []
    riesgos_actualizar = []

    for factor in factores:
        if factor.clasificacion in ('D', 'A'):
            ids_riesgo_validos.add(factor.id)
            origen = 'interno' if factor.clasificacion == 'D' else 'externo'
            riesgo = riesgos_existentes.get(factor.id)
            if riesgo is None:
                riesgos_nuevos.append(
                    EvaluacionRiesgo(
                        analisis=analisis, factor=factor, origen=origen, activo=True,
                    )
                )
            elif not riesgo.activo or riesgo.origen != origen:
                riesgo.activo = True
                riesgo.origen = origen
                riesgos_actualizar.append(riesgo)
        elif factor.clasificacion == 'O':
            factores_oportunidad.append(factor)

    if riesgos_nuevos:
        EvaluacionRiesgo.objects.bulk_create(riesgos_nuevos)
        for creado in EvaluacionRiesgo.objects.filter(
            analisis=analisis, factor_id__in=[r.factor_id for r in riesgos_nuevos],
        ):
            riesgos_existentes[creado.factor_id] = creado
    if riesgos_actualizar:
        EvaluacionRiesgo.objects.bulk_update(riesgos_actualizar, ['activo', 'origen'])

    EvaluacionRiesgo.objects.filter(analisis=analisis, activo=True).exclude(
        factor_id__in=ids_riesgo_validos,
    ).update(activo=False)

    # Factores que requieren PTR (riesgo activo Alto o Extremo)
    ids_ptr_validos = [
        f.id for f in factores
        if f.id in ids_riesgo_validos
        and riesgos_existentes[f.id].activo
        and riesgos_existentes[f.id].severidad in ('ALTO', 'EXTREMO')
    ]
    PlanTratamientoContexto.objects.filter(
        analisis=analisis, tipo='PTR', activo=True,
    ).exclude(factor_id__in=ids_ptr_validos).update(activo=False)

    ptr_existentes = {
        p.factor_id: p
        for p in PlanTratamientoContexto.objects.filter(analisis=analisis, tipo='PTR')
    }
    ptrs_nuevos = []
    ptrs_actualizar = []
    for idx, factor_id in enumerate(ids_ptr_validos, start=1):
        plan = ptr_existentes.get(factor_id)
        if plan is None:
            ptrs_nuevos.append(
                PlanTratamientoContexto(
                    analisis=analisis, tipo='PTR', factor_id=factor_id,
                    numero=idx, activo=True,
                )
            )
        elif not plan.activo or plan.numero != idx:
            plan.activo = True
            plan.numero = idx
            ptrs_actualizar.append(plan)
    if ptrs_nuevos:
        PlanTratamientoContexto.objects.bulk_create(ptrs_nuevos)
    if ptrs_actualizar:
        PlanTratamientoContexto.objects.bulk_update(ptrs_actualizar, ['activo', 'numero'])

    # Factores que requieren PAO (clasificacion == 'O')
    ids_pao_validos = [f.id for f in factores_oportunidad]
    PlanTratamientoContexto.objects.filter(
        analisis=analisis, tipo='PAO', activo=True,
    ).exclude(factor_id__in=ids_pao_validos).update(activo=False)

    pao_existentes = {
        p.factor_id: p
        for p in PlanTratamientoContexto.objects.filter(analisis=analisis, tipo='PAO')
    }
    paos_nuevos = []
    paos_actualizar = []
    for idx, factor in enumerate(factores_oportunidad, start=1):
        plan = pao_existentes.get(factor.id)
        if plan is None:
            paos_nuevos.append(
                PlanTratamientoContexto(
                    analisis=analisis, tipo='PAO', factor=factor,
                    numero=idx, tipo_cruce='FO', activo=True,
                )
            )
        elif not plan.activo or plan.numero != idx or plan.tipo_cruce != 'FO':
            plan.activo = True
            plan.numero = idx
            plan.tipo_cruce = 'FO'
            paos_actualizar.append(plan)
    if paos_nuevos:
        PlanTratamientoContexto.objects.bulk_create(paos_nuevos)
    if paos_actualizar:
        PlanTratamientoContexto.objects.bulk_update(
            paos_actualizar, ['activo', 'numero', 'tipo_cruce'],
        )


def _validar_anio(anio):
    return _parse_int_rango(anio, 2000, 2100, nombre='El año')


def _codigos_por_defecto(departamento):
    prefijo = (getattr(departamento, 'codigo', '') or 'SGC').strip()
    return {
        'codigo_contexto': f'{prefijo}-FOR-022',
        'codigo_riesgos': f'{prefijo}-FOR-023',
        'codigo_ptr': f'{prefijo}-FOR-024',
        'codigo_pao': f'{prefijo}-FOR-025',
    }


def copiar_desde_anio_anterior(analisis_origen, nuevo_anio, usuario):
    """Clona factores, evaluación de riesgos activos y estrategias PTR/PAO al nuevo año."""
    from ..models import (
        AnalisisContextoAnual, Departamento, EvaluacionRiesgo, FactorContexto,
        PlanTratamientoContexto,
    )

    anio_int = _validar_anio(nuevo_anio)
    try:
        with transaction.atomic():
            Departamento.objects.select_for_update().get(pk=analisis_origen.departamento_id)
            if AnalisisContextoAnual.objects.filter(
                departamento=analisis_origen.departamento,
                anio=anio_int,
                ambito='departamental',
            ).exists():
                raise ValueError(
                    f'Ya existe un análisis para {analisis_origen.departamento.codigo} en {anio_int}.',
                )
            nuevo = AnalisisContextoAnual.objects.create(
                departamento=analisis_origen.departamento,
                anio=anio_int,
                ambito='departamental',
                codigo_contexto=analisis_origen.codigo_contexto,
                codigo_riesgos=analisis_origen.codigo_riesgos,
                codigo_ptr=analisis_origen.codigo_ptr,
                codigo_pao=analisis_origen.codigo_pao,
                notas_contexto=analisis_origen.notas_contexto,
                creado_por=usuario,
                actualizado_por=usuario,
            )
            mapa_factores = {}
            for factor in analisis_origen.factores.all().order_by('id'):
                copia = FactorContexto.objects.create(
                    analisis=nuevo,
                    herramienta=factor.herramienta,
                    dimension=factor.dimension,
                    clasificacion=factor.clasificacion,
                    codigo_foda=factor.codigo_foda,
                    descripcion=factor.descripcion,
                    orden=factor.orden,
                )
                mapa_factores[factor.id] = copia

            for riesgo in analisis_origen.riesgos.filter(activo=True):
                factor_nuevo = mapa_factores.get(riesgo.factor_id)
                if factor_nuevo is None:
                    continue
                EvaluacionRiesgo.objects.create(
                    analisis=nuevo,
                    factor=factor_nuevo,
                    origen=riesgo.origen,
                    tipo_riesgo=riesgo.tipo_riesgo,
                    probabilidad=riesgo.probabilidad,
                    impacto=riesgo.impacto,
                    severidad=riesgo.severidad,
                    nivel_severidad=riesgo.nivel_severidad,
                    opcion_tratamiento=riesgo.opcion_tratamiento,
                    accion_abordar=riesgo.accion_abordar,
                    activo=True,
                )

            for plan in analisis_origen.planes.filter(activo=True):
                factor_nuevo = mapa_factores.get(plan.factor_id)
                if factor_nuevo is None:
                    continue
                acciones_reiniciadas = [
                    {
                        'descripcion': str(a.get('descripcion') or ''),
                        'frecuencia': str(a.get('frecuencia') or 'Trimestral'),
                        'avance': 0,
                    }
                    for a in (plan.acciones or []) if isinstance(a, dict)
                ]
                PlanTratamientoContexto.objects.create(
                    analisis=nuevo,
                    tipo=plan.tipo,
                    numero=plan.numero,
                    factor=factor_nuevo,
                    tipo_cruce=plan.tipo_cruce,
                    factores_relacionados=plan.factores_relacionados,
                    estrategia=plan.estrategia,
                    recursos=list(plan.recursos or []),
                    responsables=plan.responsables,
                    acciones=acciones_reiniciadas,
                    avance_promedio=0,
                    activo=True,
                )

            sincronizar_riesgos_y_planes(nuevo)
        return nuevo
    except IntegrityError:
        raise ValueError(
            f'Ya existe un análisis para {analisis_origen.departamento.codigo} en {anio_int}.',
        ) from None


def obtener_o_crear_analisis(departamento, anio, usuario=None, copiar_de=None):
    """Obtiene el análisis anual existente o crea uno nuevo de forma segura ante concurrencia."""
    from ..models import AnalisisContextoAnual, Departamento

    anio_int = _validar_anio(anio)
    with transaction.atomic():
        Departamento.objects.select_for_update().get(pk=departamento.pk)
        existente = AnalisisContextoAnual.objects.filter(
            departamento=departamento, anio=anio_int, ambito='departamental',
        ).first()
        if existente is not None:
            return existente, False

        if copiar_de is not None:
            return copiar_desde_anio_anterior(copiar_de, anio_int, usuario), True

        codigos = _codigos_por_defecto(departamento)
        try:
            analisis = AnalisisContextoAnual.objects.create(
                departamento=departamento,
                anio=anio_int,
                ambito='departamental',
                **codigos,
                creado_por=usuario,
                actualizado_por=usuario,
            )
            return analisis, True
        except IntegrityError:
            return AnalisisContextoAnual.objects.get(
                departamento=departamento, anio=anio_int, ambito='departamental',
            ), False


def _validar_items_factores(items):
    if not isinstance(items, list):
        raise ValueError('El listado de factores debe ser una lista JSON.')
    limpios = []
    for idx, raw in enumerate(items, start=1):
        if not isinstance(raw, dict):
            raise ValueError('Cada factor debe ser un objeto JSON válido.')
        herramienta = str(raw.get('herramienta') or '').strip().lower()
        dimension = str(raw.get('dimension') or '').strip().lower()
        clasificacion = str(raw.get('clasificacion') or '').strip().upper()
        descripcion = str(raw.get('descripcion') or '').strip()

        raw_id = raw.get('id')
        factor_id = None
        if raw_id not in (None, ''):
            factor_id = _parse_int_rango(raw_id, 1, 10**9, nombre='ID de factor')

        if not descripcion:
            if factor_id is not None:
                raise ValueError(
                    'La descripción de un factor existente no puede quedar vacía; '
                    'elimínalo explícitamente si deseas quitarlo.',
                )
            continue

        if herramienta == 'porter' and dimension not in _ORDEN_PORTER:
            raise ValueError(f'Dimensión de Porter inválida: {dimension}')
        if herramienta == 'pestel' and dimension not in _ORDEN_PESTEL:
            raise ValueError(f'Dimensión PESTEL inválida: {dimension}')
        if herramienta not in ('porter', 'pestel'):
            raise ValueError(f'Herramienta inválida: {herramienta}')
        if clasificacion not in ('', 'F', 'D', 'O', 'A'):
            raise ValueError(f'Clasificación FODA inválida: {clasificacion}')

        limpios.append({
            'id': factor_id,
            'herramienta': herramienta,
            'dimension': dimension,
            'clasificacion': clasificacion,
            'descripcion': descripcion,
            'orden': idx,
        })
    return limpios


def _verificar_bloqueo_edicion(analisis, usuario):
    from .cambios_estado import es_jefe_gg

    es_admin = bool(getattr(getattr(usuario, 'perfil', None), 'es_administrador', False))
    es_gg = es_jefe_gg(usuario)
    if analisis.estado == 'aprobado':
        raise PermissionError('El análisis está aprobado; devuélvelo a borrador antes de editar.')
    if not (es_admin or es_gg) and analisis.estado != 'borrador':
        raise PermissionError('El análisis está en revisión y bloqueado para edición.')


def guardar_factores(analisis, items, usuario=None):
    """Guarda causas de Porter y PESTEL, renumera FODA y sincroniza Riesgos/PTR/PAO."""
    from ..models import AnalisisContextoAnual, FactorContexto

    limpios = _validar_items_factores(items)
    with transaction.atomic():
        analisis = AnalisisContextoAnual.objects.select_for_update().get(pk=analisis.pk)
        if usuario is not None:
            _verificar_bloqueo_edicion(analisis, usuario)

        existentes = {f.id: f for f in analisis.factores.all()}
        conservados = set()
        for item in limpios:
            fid = item['id']
            if fid is not None and fid in existentes:
                factor = existentes[fid]
                factor.herramienta = item['herramienta']
                factor.dimension = item['dimension']
                factor.clasificacion = item['clasificacion']
                factor.descripcion = item['descripcion']
                factor.orden = item['orden']
                update_cols = [
                    'herramienta', 'dimension', 'clasificacion',
                    'descripcion', 'orden', 'actualizado',
                ]
                if not factor.origen_departamento_id:
                    factor.origen_departamento = analisis.departamento
                    update_cols.append('origen_departamento')
                if usuario is not None:
                    if not factor.creado_por_id:
                        factor.creado_por = usuario
                        update_cols.append('creado_por')
                    factor.actualizado_por = usuario
                    update_cols.append('actualizado_por')
                factor.save(update_fields=update_cols)
                conservados.add(fid)
            else:
                creado = FactorContexto.objects.create(
                    analisis=analisis,
                    herramienta=item['herramienta'],
                    dimension=item['dimension'],
                    clasificacion=item['clasificacion'],
                    descripcion=item['descripcion'],
                    orden=item['orden'],
                    creado_por=usuario,
                    actualizado_por=usuario,
                    origen_departamento=analisis.departamento,
                )
                conservados.add(creado.id)
        FactorContexto.objects.filter(
            analisis=analisis, herramienta__in=('porter', 'pestel'),
        ).exclude(
            id__in=conservados,
        ).delete()
        sincronizar_riesgos_y_planes(analisis)
        if usuario is not None:
            analisis.actualizado_por = usuario
            analisis.save(update_fields=['actualizado_por', 'actualizado'])
        invalidar_archivos(analisis)
    return analisis


def guardar_riesgos(analisis, items, usuario=None):
    """Actualiza evaluaciones de riesgos activos (SGC-IDL-002) y sincroniza PTR."""
    from ..models import AnalisisContextoAnual

    if not isinstance(items, list):
        raise ValueError('El listado de riesgos debe ser una lista JSON.')

    with transaction.atomic():
        analisis = AnalisisContextoAnual.objects.select_for_update().get(pk=analisis.pk)
        if usuario is not None:
            _verificar_bloqueo_edicion(analisis, usuario)

        riesgos = {r.id: r for r in analisis.riesgos.filter(activo=True)}
        for raw in items:
            if not isinstance(raw, dict):
                raise ValueError('Cada riesgo debe ser un objeto JSON.')
            rid = _parse_int_rango(
                raw.get('id'), 1, 10**9, permitir_vacio=True, nombre='ID de riesgo',
            )
            if rid is None:
                continue
            riesgo = riesgos.get(rid)
            if riesgo is None:
                continue

            tipo = str(raw.get('tipo_riesgo') or '').strip().upper()
            if tipo and tipo not in _TIPOS_RIESGO_VALIDOS:
                raise ValueError(f'Tipo de riesgo inválido: {tipo}')
            prob = _parse_int_rango(
                raw.get('probabilidad'), 1, 5, permitir_vacio=True, nombre='Probabilidad',
            )
            imp = _parse_int_rango(
                raw.get('impacto'), 1, 5, permitir_vacio=True, nombre='Impacto',
            )
            severidad, nivel = calcular_severidad(prob, imp)
            trat = str(raw.get('opcion_tratamiento') or '').strip().upper()
            if trat and trat not in _TRATAMIENTOS_VALIDOS:
                raise ValueError(f'Opción de tratamiento inválida: {trat}')
            accion = str(raw.get('accion_abordar') or '').strip()

            riesgo.tipo_riesgo = tipo
            riesgo.probabilidad = prob
            riesgo.impacto = imp
            riesgo.severidad = severidad
            riesgo.nivel_severidad = nivel
            riesgo.opcion_tratamiento = trat
            riesgo.accion_abordar = accion
            if usuario is not None:
                riesgo.actualizado_por = usuario
            riesgo.save(update_fields=[
                'tipo_riesgo', 'probabilidad', 'impacto', 'severidad',
                'nivel_severidad', 'opcion_tratamiento', 'accion_abordar',
                'actualizado_por', 'actualizado',
            ])
        sincronizar_riesgos_y_planes(analisis)
        if usuario is not None:
            analisis.actualizado_por = usuario
            analisis.save(update_fields=['actualizado_por', 'actualizado'])
        invalidar_archivos(analisis)
    return analisis


def _normalizar_acciones(raw_acciones):
    if not isinstance(raw_acciones, list):
        raise ValueError('Las acciones de seguimiento deben enviarse como lista.')
    acciones = []
    for raw in raw_acciones:
        if not isinstance(raw, dict):
            raise ValueError('Cada acción debe ser un objeto JSON.')
        desc = str(raw.get('descripcion') or '').strip()
        freq_raw = str(raw.get('frecuencia') or 'Trimestral').strip().lower()
        frecuencia = _FRECUENCIAS_VALIDAS.get(freq_raw, 'Trimestral')
        raw_av = raw.get('avance')
        avance = _parse_int_rango(
            0 if raw_av in (None, '') else raw_av,
            0, 100, nombre='% Avance',
        )
        if avance > 0 and not desc:
            raise ValueError('Una acción con porcentaje de avance debe tener descripción.')
        if desc:
            acciones.append({
                'descripcion': desc,
                'frecuencia': frecuencia,
                'avance': avance,
            })
    return acciones


def guardar_planes(analisis, items, usuario=None):
    """Actualiza planes activos PTR (DO/FA/DA) y PAO (FO) con validación estricta."""
    from ..models import AnalisisContextoAnual

    if not isinstance(items, list):
        raise ValueError('El listado de planes debe ser una lista JSON.')

    with transaction.atomic():
        analisis = AnalisisContextoAnual.objects.select_for_update().get(pk=analisis.pk)
        if usuario is not None:
            _verificar_bloqueo_edicion(analisis, usuario)

        planes = {p.id: p for p in analisis.planes.filter(activo=True)}
        for raw in items:
            if not isinstance(raw, dict):
                raise ValueError('Cada plan debe ser un objeto JSON.')
            pid = _parse_int_rango(
                raw.get('id'), 1, 10**9, permitir_vacio=True, nombre='ID de plan',
            )
            if pid is None:
                continue
            plan = planes.get(pid)
            if plan is None:
                continue

            cruce = str(raw.get('tipo_cruce') or '').strip().upper()
            if plan.tipo == 'PAO':
                cruce = 'FO'
            elif cruce and cruce not in ('DO', 'FA', 'DA'):
                raise ValueError(f'Cruce de estrategia inválido para PTR: {cruce}')

            recursos_raw = raw.get('recursos')
            if recursos_raw is None:
                recursos_raw = []
            if not isinstance(recursos_raw, list):
                raise ValueError('Los recursos deben enviarse como lista.')
            recursos = []
            for rec in recursos_raw:
                r_norm = str(rec or '').strip().upper()
                if r_norm in _RECURSOS_VALIDOS and r_norm not in recursos:
                    recursos.append(r_norm)

            acciones = _normalizar_acciones(raw.get('acciones') if raw.get('acciones') is not None else [])
            plan.tipo_cruce = cruce
            plan.factores_relacionados = str(raw.get('factores_relacionados') or '').strip()[:80]
            plan.estrategia = str(raw.get('estrategia') or '').strip()
            plan.recursos = recursos
            plan.responsables = str(raw.get('responsables') or '').strip()[:300]
            plan.acciones = acciones
            plan.avance_promedio = _calcular_avance_acciones(acciones)
            if usuario is not None:
                plan.actualizado_por = usuario
            plan.save(update_fields=[
                'tipo_cruce', 'factores_relacionados', 'estrategia',
                'recursos', 'responsables', 'acciones', 'avance_promedio',
                'actualizado_por', 'actualizado',
            ])
        if usuario is not None:
            analisis.actualizado_por = usuario
            analisis.save(update_fields=['actualizado_por', 'actualizado'])
        invalidar_archivos(analisis)
    return analisis


def guardar_metadatos(analisis, payload, usuario=None):
    """Actualiza códigos institucionales, versión, edición y notas de contexto."""
    from ..models import AnalisisContextoAnual

    if not isinstance(payload, dict):
        raise ValueError('Payload inválido.')

    with transaction.atomic():
        analisis = AnalisisContextoAnual.objects.select_for_update().get(pk=analisis.pk)
        if usuario is not None:
            _verificar_bloqueo_edicion(analisis, usuario)

        for campo in ('codigo_contexto', 'codigo_riesgos', 'codigo_ptr', 'codigo_pao'):
            if campo in payload:
                setattr(analisis, campo, str(payload.get(campo) or '').strip()[:40])
        if 'notas_contexto' in payload:
            analisis.notas_contexto = str(payload.get('notas_contexto') or '').strip()
        for num_campo, nombre_campo in (('version', 'Versión'), ('edicion', 'Edición')):
            if payload.get(num_campo) not in (None, ''):
                setattr(
                    analisis, num_campo,
                    _parse_int_rango(payload[num_campo], 1, 32767, nombre=nombre_campo),
                )
        if 'fecha_vigencia' in payload:
            fv = str(payload.get('fecha_vigencia') or '').strip()
            if not fv:
                analisis.fecha_vigencia = None
            else:
                try:
                    analisis.fecha_vigencia = date.fromisoformat(fv)
                except ValueError:
                    raise ValueError('Fecha de vigencia inválida (YYYY-MM-DD).') from None
        if usuario is not None:
            analisis.actualizado_por = usuario
        analisis.save()
        invalidar_archivos(analisis)
    return analisis


def cambiar_estado(analisis, accion, usuario, observaciones=''):
    """Gestiona transiciones borrador -> en_revision -> aprobado / borrador."""
    from ..models import AnalisisContextoAnual

    es_admin = bool(getattr(getattr(usuario, 'perfil', None), 'es_administrador', False))
    accion = str(accion or '').strip().lower()

    with transaction.atomic():
        analisis = AnalisisContextoAnual.objects.select_for_update().get(pk=analisis.pk)

        if accion == 'enviar':
            if not analisis.factores.exclude(clasificacion='').exists():
                raise ValueError(
                    'Clasifica al menos un factor en FODA (F/D/O/A) antes de enviar a revisión.',
                )
            if analisis.estado != 'borrador':
                raise ValueError('Solo se puede enviar a revisión desde estado Borrador.')
            analisis.estado = 'en_revision'
            analisis.actualizado_por = usuario
            analisis.save(update_fields=['estado', 'actualizado_por', 'actualizado'])
            invalidar_archivos(analisis)
            return analisis

        if accion == 'aprobar':
            if not es_admin:
                raise PermissionError('Solo un administrador puede aprobar el análisis anual.')
            if analisis.estado == 'aprobado':
                raise ValueError('Este análisis ya se encuentra aprobado.')
            if not analisis.factores.exclude(clasificacion='').exists():
                raise ValueError('No se puede aprobar un análisis sin factores FODA clasificados.')
            analisis.estado = 'aprobado'
            analisis.aprobado_por = usuario
            analisis.aprobado_en = timezone.now()
            if not analisis.fecha_vigencia:
                analisis.fecha_vigencia = timezone.localdate()
            if observaciones and str(observaciones).strip():
                analisis.observaciones_revision = str(observaciones).strip()
            analisis.actualizado_por = usuario
            analisis.save(update_fields=[
                'estado', 'aprobado_por', 'aprobado_en', 'fecha_vigencia',
                'observaciones_revision', 'actualizado_por', 'actualizado',
            ])
            invalidar_archivos(analisis)
            return analisis

        if accion == 'devolver':
            if not es_admin:
                raise PermissionError('Solo un administrador puede devolver el análisis a borrador.')
            if analisis.estado not in ('en_revision', 'aprobado'):
                raise ValueError('El análisis ya está en borrador.')
            analisis.estado = 'borrador'
            analisis.aprobado_por = None
            analisis.aprobado_en = None
            analisis.observaciones_revision = str(observaciones or '').strip()
            analisis.actualizado_por = usuario
            analisis.save(update_fields=[
                'estado', 'aprobado_por', 'aprobado_en',
                'observaciones_revision', 'actualizado_por', 'actualizado',
            ])
            invalidar_archivos(analisis)
            return analisis

        raise ValueError(f'Acción de flujo inválida: {accion}')


def serializar_catalogos():
    return {
        'dimensiones_porter': DIMENSIONES_PORTER,
        'dimensiones_pestel': DIMENSIONES_PESTEL,
        'tipos_riesgo': TIPOS_RIESGO,
        'escala_probabilidad': ESCALA_PROBABILIDAD,
        'escala_impacto': ESCALA_IMPACTO,
        'matriz_severidad': MATRIZ_SEVERIDAD,
        'opciones_tratamiento': OPCIONES_TRATAMIENTO,
        'recursos_plan': RECURSOS_PLAN,
        'frecuencias_seguimiento': FRECUENCIAS_SEGUIMIENTO,
        'cruces_ptr': CRUCES_PTR,
        'cruce_pao': CRUCE_PAO,
    }


def _nombre_usuario(usuario):
    if not usuario:
        return ''
    return (usuario.get_full_name() or '').strip() or usuario.username


def _fecha_traza(dt):
    if not dt:
        return ''
    return timezone.localtime(dt).strftime('%d/%m/%Y %H:%M')


def obtener_o_crear_consolidado_gg(anio, usuario=None):
    """Obtiene o crea el Contexto Consolidado exclusivo de Gerencia General."""
    from ..models import AnalisisContextoAnual, Departamento

    anio_int = _validar_anio(anio)
    depto_gg = Departamento.objects.filter(codigo='GG', activo=True).first()
    if depto_gg is None:
        raise ValueError('No existe un departamento Gerencia General (GG) activo.')

    with transaction.atomic():
        Departamento.objects.select_for_update().get(pk=depto_gg.pk)
        existente = AnalisisContextoAnual.objects.filter(
            departamento=depto_gg,
            anio=anio_int,
            ambito='gerencia_consolidado',
        ).first()
        if existente is not None:
            return existente, False

        analisis = AnalisisContextoAnual.objects.create(
            departamento=depto_gg,
            anio=anio_int,
            ambito='gerencia_consolidado',
            codigo_contexto='GG-CONS-FOR-022',
            codigo_riesgos='GG-CONS-FOR-023',
            codigo_ptr='GG-CONS-FOR-024',
            codigo_pao='GG-CONS-FOR-025',
            notas_contexto='Consolidado estratégico exclusivo de Gerencia General.',
            creado_por=usuario,
            actualizado_por=usuario,
        )
        return analisis, True


def listar_aportes_departamentales(anio):
    """Lista los factores FODA de todos los departamentos para curación de Gerencia General."""
    from django.urls import reverse

    from ..models import FactorContexto

    anio_int = _validar_anio(anio)
    factores = list(
        FactorContexto.objects.filter(
            analisis__anio=anio_int,
            analisis__ambito='departamental',
        )
        .select_related(
            'analisis',
            'analisis__departamento',
            'creado_por',
            'actualizado_por',
            'decidido_por',
            'origen_dpr',
            'origen_departamento',
        )
        .order_by(
            'analisis__departamento__codigo',
            'clasificacion',
            'herramienta',
            'dimension',
            'orden',
            'id',
        )
    )
    en_consolidado_ids = set(
        FactorContexto.objects.filter(
            analisis__anio=anio_int,
            analisis__ambito='gerencia_consolidado',
            origen_factor_id__isnull=False,
        ).values_list('origen_factor_id', flat=True)
    )
    salida = []
    for f in factores:
        depto = f.origen_departamento or f.analisis.departamento
        dpr_url = ''
        if f.origen_dpr_id and f.origen_dpr:
            dpr_url = reverse(
                'documentos:detalle',
                kwargs={'tipo': f.origen_dpr.tipo_id, 'documento_id': f.origen_dpr.uuid},
            )
        salida.append({
            'id': f.id,
            'analisis_uuid': str(f.analisis.uuid),
            'departamento_id': depto.id,
            'departamento_codigo': depto.codigo,
            'departamento_nombre': depto.nombre,
            'herramienta': f.herramienta,
            'herramienta_label': f.get_herramienta_display(),
            'dimension': f.dimension,
            'dimension_nombre': _NOMBRE_DIMENSION.get(f.dimension, f.dimension),
            'clasificacion': f.clasificacion,
            'codigo_foda': f.codigo_foda,
            'descripcion': f.descripcion,
            'creado_por_nombre': _nombre_usuario(f.creado_por),
            'actualizado_por_nombre': _nombre_usuario(f.actualizado_por or f.creado_por),
            'actualizado_display': _fecha_traza(f.actualizado or f.creado),
            'origen_dpr_codigo': f.origen_dpr.codigo if f.origen_dpr_id else '',
            'origen_dpr_url': dpr_url,
            'decision_gerencia': f.decision_gerencia or 'pendiente',
            'decidido_por_nombre': _nombre_usuario(f.decidido_por),
            'decidido_en_display': _fecha_traza(f.decidido_en),
            'nota_decision': f.nota_decision or '',
            'en_consolidado': f.id in en_consolidado_ids,
        })
    return salida


def decidir_aporte_gerencia(analisis_consolidado, factor_origen_id, decision, nota='', usuario=None):
    """Registra la decisión de GG sobre un factor departamental y actualiza el consolidado."""
    from ..models import AnalisisContextoAnual, FactorContexto

    decision_norm = str(decision or '').strip().lower()
    if decision_norm not in ('aceptado', 'descartado', 'pendiente'):
        raise ValueError('Decisión inválida. Valores permitidos: aceptado, descartado, pendiente.')

    nota_limpia = str(nota or '').strip()[:1000]
    fid = _parse_int_rango(factor_origen_id, 1, 10**9, nombre='ID del factor origen')

    with transaction.atomic():
        consolidado = AnalisisContextoAnual.objects.select_for_update().get(pk=analisis_consolidado.pk)
        if consolidado.ambito != 'gerencia_consolidado':
            raise ValueError('Solo un análisis consolidado de Gerencia General admite curación de aportes.')
        if usuario is not None:
            _verificar_bloqueo_edicion(consolidado, usuario)

        origen = (
            FactorContexto.objects
            .select_related('analisis', 'analisis__departamento', 'origen_dpr', 'origen_departamento', 'creado_por', 'actualizado_por')
            .filter(
                pk=fid,
                analisis__anio=consolidado.anio,
                analisis__ambito='departamental',
            )
            .first()
        )
        if origen is None:
            raise ValueError('El factor departamental indicado no existe en este año.')
        if (
            decision_norm == 'aceptado'
            and origen.origen_dpr_id
            and origen.origen_dpr
            and origen.origen_dpr.estado != 'activo'
        ):
            raise ValueError(
                'El DPR de origen aún no está aprobado; debe aprobarse antes de incluir '
                'este factor en el Consolidado de Gerencia General.',
            )

        ahora = timezone.now()
        origen.decision_gerencia = decision_norm
        origen.decidido_por = usuario
        origen.decidido_en = ahora if decision_norm != 'pendiente' else None
        origen.nota_decision = nota_limpia
        origen.save(update_fields=[
            'decision_gerencia', 'decidido_por', 'decidido_en', 'nota_decision', 'actualizado',
        ])

        if decision_norm == 'aceptado':
            depto_orig = origen.origen_departamento or origen.analisis.departamento
            espejo = FactorContexto.objects.filter(
                analisis=consolidado, origen_factor=origen,
            ).first()
            desc_espejo = origen.descripcion
            if not desc_espejo.startswith(f'[{depto_orig.codigo}]') and not desc_espejo.startswith(f'[{getattr(origen.origen_dpr, "codigo", "")}]'):
                desc_espejo = f'[{depto_orig.codigo}] {desc_espejo}'
            if espejo is not None:
                espejo.herramienta = origen.herramienta
                espejo.dimension = origen.dimension
                espejo.clasificacion = origen.clasificacion
                espejo.descripcion = desc_espejo
                espejo.orden = origen.orden
                espejo.origen_departamento = depto_orig
                espejo.origen_dpr = origen.origen_dpr
                espejo.origen_dpr_item_id = origen.origen_dpr_item_id
                espejo.creado_por = origen.creado_por
                espejo.actualizado_por = usuario or origen.actualizado_por
                espejo.decision_gerencia = 'aceptado'
                espejo.decidido_por = usuario
                espejo.decidido_en = ahora
                espejo.nota_decision = nota_limpia
                espejo.save()
            else:
                FactorContexto.objects.create(
                    analisis=consolidado,
                    herramienta=origen.herramienta,
                    dimension=origen.dimension,
                    clasificacion=origen.clasificacion,
                    descripcion=desc_espejo,
                    orden=origen.orden,
                    creado_por=origen.creado_por,
                    actualizado_por=usuario or origen.actualizado_por,
                    origen_dpr=origen.origen_dpr,
                    origen_dpr_item_id=origen.origen_dpr_item_id,
                    origen_departamento=depto_orig,
                    origen_factor=origen,
                    decision_gerencia='aceptado',
                    decidido_por=usuario,
                    decidido_en=ahora,
                    nota_decision=nota_limpia,
                )
        else:
            FactorContexto.objects.filter(
                analisis=consolidado, origen_factor=origen,
            ).delete()

        sincronizar_riesgos_y_planes(consolidado)
        if usuario is not None:
            consolidado.actualizado_por = usuario
            consolidado.save(update_fields=['actualizado_por', 'actualizado'])
        invalidar_archivos(consolidado)
        return consolidado


def listar_dpr_preliminares(analisis):
    """Lista Riesgos/Oportunidades de DPRs en borrador o en_revision (no oficiales aún)."""
    from django.urls import reverse

    from ..models import Documento

    if not analisis or not getattr(analisis, 'pk', None):
        return []

    qs = (
        Documento.objects.filter(
            tipo_id='descripcion_procesos',
            estado__in=('borrador', 'en_revision'),
        )
        .exclude(datos_dpr__isnull=True)
        .select_related('departamento', 'propietario')
        .order_by('departamento__codigo', 'codigo', 'id')
    )
    if getattr(analisis, 'ambito', 'departamental') == 'departamental':
        qs = qs.filter(departamento_id=analisis.departamento_id)

    salida = []
    for doc in qs:
        datos = doc.datos_dpr if isinstance(doc.datos_dpr, dict) else {}
        if not datos:
            continue
        url_doc = reverse(
            'documentos:detalle',
            kwargs={'tipo': doc.tipo_id, 'documento_id': doc.uuid},
        )
        depto_cod = doc.departamento.codigo if doc.departamento_id else ''
        depto_nom = doc.departamento.nombre if doc.departamento_id else ''
        autor = _nombre_usuario(doc.propietario)
        estado_disp = doc.get_estado_display()
        for tipo, key, def_clasif in (
            ('riesgo', 'riesgos', 'D'),
            ('oportunidad', 'oportunidades', 'O'),
        ):
            for item in (datos.get(key) or []):
                if not isinstance(item, dict):
                    continue
                desc = str(item.get('descripcion') or '').strip()
                if not desc:
                    continue
                clasif = str(item.get('clasificacion') or def_clasif).strip().upper()
                if clasif not in ('D', 'A', 'O'):
                    clasif = def_clasif
                nivel = ''
                nivel_disp = ''
                if tipo == 'riesgo':
                    from .dpr import NIVEL_RIESGO_LABELS, _normalizar_nivel_riesgo_dpr
                    nivel = _normalizar_nivel_riesgo_dpr(item.get('nivel') or item.get('severidad'))
                    nivel_disp = NIVEL_RIESGO_LABELS.get(nivel, 'Mediano')
                salida.append({
                    'documento_uuid': str(doc.uuid),
                    'documento_codigo': doc.codigo,
                    'documento_nombre': doc.nombre,
                    'documento_url': url_doc,
                    'estado': doc.estado,
                    'estado_display': estado_disp,
                    'departamento_codigo': depto_cod,
                    'departamento_nombre': depto_nom,
                    'autor_nombre': autor,
                    'tipo': tipo,
                    'clasificacion': clasif,
                    'nivel': nivel,
                    'nivel_display': nivel_disp,
                    'descripcion': desc,
                })
    return salida


def serializar_analisis(analisis):
    """Serializa el análisis completo (factores, FODA, riesgos activos y PTR/PAO activos)."""
    from django.urls import reverse

    factores_qs = sorted(
        analisis.factores.select_related(
            'creado_por',
            'actualizado_por',
            'decidido_por',
            'origen_dpr',
            'origen_departamento',
            'origen_factor__analisis__departamento',
        ).all(),
        key=_clave_orden_factor,
    )
    factores = []
    for f in factores_qs:
        depto_orig = f.origen_departamento or (
            f.origen_factor.analisis.departamento
            if f.origen_factor_id and f.origen_factor and f.origen_factor.analisis_id
            else analisis.departamento
        )
        dpr_url = ''
        if f.origen_dpr_id and f.origen_dpr:
            dpr_url = reverse(
                'documentos:detalle',
                kwargs={'tipo': f.origen_dpr.tipo_id, 'documento_id': f.origen_dpr.uuid},
            )
        factores.append({
            'id': f.id,
            'herramienta': f.herramienta,
            'herramienta_label': f.get_herramienta_display(),
            'dimension': f.dimension,
            'dimension_nombre': _NOMBRE_DIMENSION.get(f.dimension, f.dimension),
            'clasificacion': f.clasificacion,
            'codigo_foda': f.codigo_foda,
            'descripcion': f.descripcion,
            'orden': f.orden,
            'creado_por_nombre': _nombre_usuario(f.creado_por),
            'actualizado_por_nombre': _nombre_usuario(f.actualizado_por or f.creado_por),
            'actualizado_display': _fecha_traza(f.actualizado or f.creado),
            'origen_dpr_codigo': f.origen_dpr.codigo if f.origen_dpr_id else '',
            'origen_dpr_url': dpr_url,
            'origen_departamento_codigo': depto_orig.codigo if depto_orig else '',
            'origen_departamento_nombre': depto_orig.nombre if depto_orig else '',
            'decision_gerencia': f.decision_gerencia or 'pendiente',
            'decidido_por_nombre': _nombre_usuario(f.decidido_por),
            'nota_decision': f.nota_decision or '',
            'origen_factor_id': f.origen_factor_id,
        })

    foda = {'F': [], 'D': [], 'O': [], 'A': []}
    for f in factores:
        if f['clasificacion'] in foda:
            foda[f['clasificacion']].append(f)

    riesgos_qs = sorted(
        analisis.riesgos.filter(activo=True).select_related(
            'factor',
            'actualizado_por',
            'factor__creado_por',
            'factor__origen_dpr',
            'factor__origen_departamento',
        ),
        key=lambda r: _clave_orden_factor(r.factor),
    )
    riesgos = []
    for r in riesgos_qs:
        prob_info = _PROB_POR_VALOR.get(r.probabilidad)
        imp_info = _IMP_POR_VALOR.get(r.impacto)
        depto_orig = r.factor.origen_departamento or analisis.departamento
        dpr_url = ''
        if r.factor.origen_dpr_id and r.factor.origen_dpr:
            dpr_url = reverse(
                'documentos:detalle',
                kwargs={'tipo': r.factor.origen_dpr.tipo_id, 'documento_id': r.factor.origen_dpr.uuid},
            )
        riesgos.append({
            'id': r.id,
            'factor_id': r.factor_id,
            'codigo_foda': r.factor.codigo_foda,
            'descripcion': r.factor.descripcion,
            'dimension_nombre': _NOMBRE_DIMENSION.get(r.factor.dimension, r.factor.dimension),
            'origen': r.origen,
            'origen_label': 'Riesgo Interno' if r.origen == 'interno' else 'Riesgo Externo',
            'tipo_riesgo': r.tipo_riesgo,
            'tipo_riesgo_label': _NOMBRE_TIPO_RIESGO.get(r.tipo_riesgo, ''),
            'probabilidad': r.probabilidad,
            'probabilidad_label': prob_info['nombre'] if prob_info else '',
            'impacto': r.impacto,
            'impacto_label': imp_info['nombre'] if imp_info else '',
            'severidad': r.severidad,
            'nivel_severidad': r.nivel_severidad,
            'requiere_ptr': r.requiere_ptr,
            'opcion_tratamiento': r.opcion_tratamiento,
            'accion_abordar': r.accion_abordar,
            'creado_por_nombre': _nombre_usuario(r.factor.creado_por),
            'actualizado_por_nombre': _nombre_usuario(r.actualizado_por),
            'actualizado_display': _fecha_traza(r.actualizado),
            'origen_departamento_codigo': depto_orig.codigo if depto_orig else '',
            'origen_dpr_codigo': r.factor.origen_dpr.codigo if r.factor.origen_dpr_id else '',
            'origen_dpr_url': dpr_url,
        })

    planes_qs = list(
        analisis.planes.filter(activo=True)
        .select_related(
            'factor',
            'actualizado_por',
            'factor__creado_por',
            'factor__origen_dpr',
            'factor__origen_departamento',
        )
        .order_by('tipo', 'numero', 'id')
    )
    ptr = []
    pao = []
    for p in planes_qs:
        depto_orig = p.factor.origen_departamento or analisis.departamento
        dpr_url = ''
        if p.factor.origen_dpr_id and p.factor.origen_dpr:
            dpr_url = reverse(
                'documentos:detalle',
                kwargs={'tipo': p.factor.origen_dpr.tipo_id, 'documento_id': p.factor.origen_dpr.uuid},
            )
        item = {
            'id': p.id,
            'tipo': p.tipo,
            'numero': p.numero,
            'codigo_plan': p.codigo_plan,
            'factor_id': p.factor_id,
            'codigo_foda': p.factor.codigo_foda,
            'factor_descripcion': p.factor.descripcion,
            'tipo_cruce': p.tipo_cruce,
            'factores_relacionados': p.factores_relacionados,
            'estrategia': p.estrategia,
            'recursos': list(p.recursos or []),
            'responsables': p.responsables,
            'acciones': list(p.acciones or []),
            'avance_promedio': p.avance_promedio,
            'creado_por_nombre': _nombre_usuario(p.factor.creado_por),
            'actualizado_por_nombre': _nombre_usuario(p.actualizado_por),
            'actualizado_display': _fecha_traza(p.actualizado),
            'origen_departamento_codigo': depto_orig.codigo if depto_orig else '',
            'origen_dpr_codigo': p.factor.origen_dpr.codigo if p.factor.origen_dpr_id else '',
            'origen_dpr_url': dpr_url,
        }
        if p.tipo == 'PTR':
            ptr.append(item)
        else:
            pao.append(item)

    return {
        'uuid': str(analisis.uuid),
        'ambito': analisis.ambito,
        'es_consolidado': analisis.ambito == 'gerencia_consolidado',
        'departamento': {
            'id': analisis.departamento_id,
            'codigo': analisis.departamento.codigo,
            'nombre': analisis.departamento.nombre,
        },
        'anio': analisis.anio,
        'estado': analisis.estado,
        'estado_display': analisis.get_estado_display(),
        'codigo_contexto': analisis.codigo_contexto,
        'codigo_riesgos': analisis.codigo_riesgos,
        'codigo_ptr': analisis.codigo_ptr,
        'codigo_pao': analisis.codigo_pao,
        'version': analisis.version,
        'edicion': analisis.edicion,
        'fecha_vigencia': (
            analisis.fecha_vigencia.isoformat() if analisis.fecha_vigencia else ''
        ),
        'notas_contexto': analisis.notas_contexto,
        'observaciones_revision': analisis.observaciones_revision,
        'factores': factores,
        'foda': foda,
        'riesgos': riesgos,
        'ptr': ptr,
        'pao': pao,
        'aportes_departamentales': (
            listar_aportes_departamentales(analisis.anio)
            if analisis.ambito == 'gerencia_consolidado'
            else []
        ),
        'dpr_preliminares': listar_dpr_preliminares(analisis),
    }


def resumen_cumplimiento_anual(anio, departamentos):
    """Resume estado, conteos FODA, riesgos Alto/Extremo y avance para un año."""
    from django.db.models import Avg, Count, Q

    from ..models import (
        AnalisisContextoAnual, EvaluacionRiesgo, FactorContexto,
        PlanTratamientoContexto,
    )

    anio_int = _validar_anio(anio)
    deptos = list(departamentos)
    depto_ids = [d.id for d in deptos]
    analisis_qs = AnalisisContextoAnual.objects.filter(
        anio=anio_int,
        departamento_id__in=depto_ids,
        ambito='departamental',
    ).select_related('departamento')
    analisis_map = {a.departamento_id: a for a in analisis_qs}
    analisis_ids = [a.id for a in analisis_map.values()]

    foda_stats = {}
    for row in FactorContexto.objects.filter(analisis_id__in=analisis_ids).values(
        'analisis_id', 'clasificacion',
    ).annotate(total=Count('id')):
        d = foda_stats.setdefault(row['analisis_id'], {'F': 0, 'D': 0, 'O': 0, 'A': 0})
        if row['clasificacion'] in d:
            d[row['clasificacion']] = row['total']

    riesgos_criticos_map = dict(
        EvaluacionRiesgo.objects.filter(
            analisis_id__in=analisis_ids, activo=True,
            severidad__in=('ALTO', 'EXTREMO'),
        ).values_list('analisis_id').annotate(c=Count('id'))
    )

    planes_stats = {
        row['analisis_id']: (row['total'], round(row['avg_avance'] or 0))
        for row in PlanTratamientoContexto.objects.filter(
            analisis_id__in=analisis_ids, activo=True,
        ).values('analisis_id').annotate(
            total=Count('id'),
            avg_avance=Avg('avance_promedio'),
        )
    }

    filas = []
    totales = {
        'total_deptos': len(deptos),
        'iniciados': 0,
        'pendientes': 0,
        'borrador': 0,
        'en_revision': 0,
        'aprobado': 0,
    }
    for depto in deptos:
        a = analisis_map.get(depto.id)
        if a is None:
            totales['pendientes'] += 1
            filas.append({
                'departamento': depto,
                'analisis': None,
                'estado': 'pendiente',
                'estado_display': 'Sin iniciar',
                'conteos': {'F': 0, 'D': 0, 'O': 0, 'A': 0},
                'riesgos_criticos': 0,
                'planes_total': 0,
                'avance_global': 0,
            })
            continue
        totales['iniciados'] += 1
        totales[a.estado] += 1
        conteos = foda_stats.get(a.id, {'F': 0, 'D': 0, 'O': 0, 'A': 0})
        planes_total, avance_global = planes_stats.get(a.id, (0, 0))
        filas.append({
            'departamento': depto,
            'analisis': a,
            'estado': a.estado,
            'estado_display': a.get_estado_display(),
            'conteos': conteos,
            'riesgos_criticos': riesgos_criticos_map.get(a.id, 0),
            'planes_total': planes_total,
            'avance_global': avance_global,
        })
    return filas, totales


def resumen_comparativo_anterior(analisis):
    """Devuelve métricas agregadas del análisis previo más reciente del mismo depto, o ``None``."""
    from django.db.models import Avg, Count, Q

    from ..models import (
        AnalisisContextoAnual, EvaluacionRiesgo, FactorContexto,
        PlanTratamientoContexto,
    )

    if analisis is None or not getattr(analisis, 'departamento_id', None):
        return None

    previo = (
        AnalisisContextoAnual.objects.filter(
            departamento_id=analisis.departamento_id,
            anio__lt=analisis.anio,
            ambito=analisis.ambito,
        )
        .order_by('-anio')
        .first()
    )
    if previo is None:
        return None

    foda = {'F': 0, 'D': 0, 'O': 0, 'A': 0}
    factores_total = 0
    for row in FactorContexto.objects.filter(analisis_id=previo.id).values(
        'clasificacion',
    ).annotate(total=Count('id')):
        subtotal = row['total'] or 0
        factores_total += subtotal
        clasif = (row['clasificacion'] or '').upper()
        if clasif in foda:
            foda[clasif] = subtotal

    riesgos_agg = EvaluacionRiesgo.objects.filter(
        analisis_id=previo.id, activo=True,
    ).aggregate(
        total=Count('id'),
        criticos=Count('id', filter=Q(severidad__in=('ALTO', 'EXTREMO'))),
    )

    planes_agg = PlanTratamientoContexto.objects.filter(
        analisis_id=previo.id, activo=True,
    ).aggregate(
        total=Count('id'),
        ptr=Count('id', filter=Q(tipo='PTR')),
        pao=Count('id', filter=Q(tipo='PAO')),
        avg_avance=Avg('avance_promedio'),
    )

    return {
        'anio': previo.anio,
        'estado': previo.estado,
        'estado_display': previo.get_estado_display(),
        'factores_total': factores_total,
        'foda': foda,
        'riesgos_total': riesgos_agg['total'] or 0,
        'riesgos_criticos': riesgos_agg['criticos'] or 0,
        'planes_total': planes_agg['total'] or 0,
        'ptr_total': planes_agg['ptr'] or 0,
        'pao_total': planes_agg['pao'] or 0,
        'avance_global': round(planes_agg['avg_avance'] or 0),
    }
