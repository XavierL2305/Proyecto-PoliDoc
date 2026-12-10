"""Servicio de concesiones nominales de acceso por apartado funcional.

Permite al administrador otorgar acceso (``Solo ver`` o ``Editar``) global o por
``Departamento`` a usuarios específicos de forma aditiva a las reglas del cargo.
"""
from django.db.models import Q

from ..models import AccesoApartado

APARTADO_CONTEXTO_ANUAL = AccesoApartado.APARTADO_CONTEXTO_ANUAL
NIVEL_VER = 'ver'
NIVEL_EDITAR = 'editar'
NIVELES = (NIVEL_VER, NIVEL_EDITAR)


def _autenticado(usuario):
    return bool(usuario is not None and getattr(usuario, 'is_authenticated', False))


def _qs_activos(usuario, apartado, *, solo_edicion=False):
    qs = (
        AccesoApartado.objects
        .filter(apartado=apartado, usuario=usuario, activo=True)
        .filter(Q(departamento__isnull=True) | Q(departamento__activo=True))
    )
    if solo_edicion:
        qs = qs.filter(nivel=NIVEL_EDITAR)
    return qs


def departamentos_concedidos(usuario, apartado, *, solo_edicion=False):
    """Retorna ``None`` si existe concesión global, o ``set`` de IDs de departamento."""
    if not _autenticado(usuario) or not apartado:
        return set()
    dept_ids = list(
        _qs_activos(usuario, apartado, solo_edicion=solo_edicion)
        .values_list('departamento_id', flat=True),
    )
    if not dept_ids:
        return set()
    if None in dept_ids:
        return None
    return {did for did in dept_ids if did is not None}


def tiene_acceso(usuario, apartado):
    """Comprobación rápida para navegación lateral y guardas de entrada."""
    if not _autenticado(usuario) or not apartado:
        return False
    return _qs_activos(usuario, apartado, solo_edicion=False).exists()


def concesiones(apartado, *, solo_activas=True):
    """Lista las concesiones registradas para ``apartado``."""
    if not apartado:
        return AccesoApartado.objects.none()
    qs = (
        AccesoApartado.objects
        .filter(apartado=apartado)
        .select_related(
            'usuario',
            'usuario__perfil',
            'usuario__perfil__departamento',
            'departamento',
            'creado_por',
        )
    )
    if solo_activas:
        qs = qs.filter(activo=True)
    return qs


def _normalizar_nivel(nivel):
    return nivel if nivel in NIVELES else NIVEL_VER


def otorgar(usuario, apartado, *, nivel=NIVEL_VER, departamento=None, otorgado_por=None):
    """Otorga, reactiva o actualiza una concesión nominal para ``apartado``."""
    if usuario is None or not apartado:
        return None
    nivel = _normalizar_nivel(nivel)
    acceso, creado = AccesoApartado.objects.get_or_create(
        apartado=apartado,
        usuario=usuario,
        departamento=departamento,
        defaults={
            'nivel': nivel,
            'activo': True,
            'creado_por': otorgado_por,
        },
    )
    if not creado:
        campos = []
        if not acceso.activo:
            acceso.activo = True
            campos.append('activo')
        if acceso.nivel != nivel:
            acceso.nivel = nivel
            campos.append('nivel')
        if otorgado_por is not None and acceso.creado_por_id != otorgado_por.id:
            acceso.creado_por = otorgado_por
            campos.append('creado_por')
        if campos:
            acceso.save(update_fields=campos)
    return acceso


def revocar_por_id(acceso_id, apartado):
    """Revoca una concesión activa conservando la fila en BD; devuelve la instancia o ``None``."""
    if not apartado or not acceso_id:
        return None
    acceso = (
        AccesoApartado.objects
        .select_related('usuario', 'departamento')
        .filter(pk=acceso_id, apartado=apartado, activo=True)
        .first()
    )
    if acceso is None:
        return None
    acceso.activo = False
    acceso.save(update_fields=['activo'])
    return acceso
