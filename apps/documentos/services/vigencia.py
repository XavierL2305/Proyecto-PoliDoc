"""Conteos de estado de vigencia por conjunto de departamentos.

El panel de vigencia se usa en dos vistas: la página de Documentos por
Departamento (filtros) y el dashboard del jefe (acceso directo). El cálculo
vive aquí para que ambas vistas compartan la misma fuente de verdad sin
importarse entre sí (evita imports circulares entre `autenticacion.views` y
`documentos.views`).
"""
from datetime import date, timedelta

from django.db.models import Count, Q

from ..models import Documento


def aplicar_filtros_departamento(qs, *, clasificacion='', registro='', tipo='', q=''):
    """Aplica filtros comunes de la vista Departamento sobre ``Documento``."""
    if clasificacion:
        qs = qs.filter(clasificacion=clasificacion)
    if registro == 'documentos':
        qs = qs.filter(es_plantilla=False)
    elif registro == 'plantillas':
        qs = qs.filter(es_plantilla=True)
    if tipo:
        qs = qs.filter(tipo_id=tipo)
    if q:
        qs = qs.filter(
            Q(codigo__icontains=q)
            | Q(nombre__icontains=q)
            | Q(propietario__first_name__icontains=q)
            | Q(propietario__last_name__icontains=q)
            | Q(propietario__username__icontains=q)
        )
    return qs


def calcular_conteos_vigencia(departamentos, clasificacion, usuario,
                              solo_departamento=False, registro='',
                              tipo='', q='', incluir_generales=None):
    """Conteos de documentos por estado de vigencia para `departamentos`.

    - `departamentos`: iterable de `Departamento` que delimitan el alcance
      (el jefe pasa el suyo; el administrador, todos).
    - `clasificacion`: valor de `Documento.clasificacion` para restringir, o
      cadena vacía para todas.
    - `usuario`: visibilidad (respeta `q_documentos_visibles`).
    - `solo_departamento`: con `True`, cuenta solo documentos propiedad de
      `departamentos` (mismo alcance estricto de la vista "Departamento"
      para jefes/delegados), sin generales ni afectados ajenos.
    - `registro`: 'documentos' | 'plantillas' para restringir el tipo de
      registro; cadena vacía para todos.
    - `tipo`: key de `TipoDocumento` opcional.
    - `q`: texto de búsqueda por código, título o propietario.
    - `incluir_generales`: cuando ``solo_departamento`` es ``False``, controla
      si entran documentos con ``afecta_todos=True``.

    Devuelve un dict con las claves `vencidos`, `vence_pronto`, `vigentes` y
    `sin_vigencia`.
    """
    from ..permissions import q_documentos_visibles

    hoy = date.today()
    dep_ids = [d.id for d in departamentos]
    base = Documento.objects.filter(tipo__activo=True).exclude(tipo__isnull=True)
    base = base.filter(q_documentos_visibles(usuario))
    base = aplicar_filtros_departamento(
        base, clasificacion=clasificacion, registro=registro, tipo=tipo, q=q,
    )
    if solo_departamento:
        base = base.filter(departamento_id__in=dep_ids)
    else:
        mostrar_generales = True if incluir_generales is None else bool(incluir_generales)
        if mostrar_generales:
            base = base.filter(
                Q(afecta_todos=True)
                | Q(departamento_id__in=dep_ids)
                | Q(departamentos_afectados__id__in=dep_ids)
            )
        else:
            base = base.filter(afecta_todos=False).filter(
                Q(departamento_id__in=dep_ids)
                | Q(departamentos_afectados__id__in=dep_ids)
            )
    # Un único aggregate con filtros condicionales en vez de 4 consultas.
    # `distinct=True` compensa el JOIN con departamentos_afectados.
    return base.aggregate(
        vencidos=Count(
            'id',
            filter=Q(fecha_vencimiento__isnull=False, fecha_vencimiento__lte=hoy),
            distinct=True,
        ),
        vence_pronto=Count(
            'id',
            filter=Q(fecha_vencimiento__gt=hoy, fecha_vencimiento__lte=hoy + timedelta(days=7)),
            distinct=True,
        ),
        vigentes=Count(
            'id',
            filter=Q(fecha_vencimiento__gt=hoy + timedelta(days=7)),
            distinct=True,
        ),
        sin_vigencia=Count(
            'id',
            filter=Q(fecha_vencimiento__isnull=True),
            distinct=True,
        ),
    )
