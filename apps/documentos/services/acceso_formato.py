"""Acceso por persona a las vistas exclusivas de un formato (registro vivo).

Un ``AccesoFormato`` activo concede **ver**; si además su ``nivel`` es
``editar``, permite modificar la vista (agregar/quitar filas, marcas,
sincronizar, regenerar). El administrador siempre tiene acceso total.

Las consultas por código (``puede_ver_codigo``) resuelven en **una sola
consulta** (join a ``Formato``) para no penalizar el context processor.
"""
from ..models import AccesoFormato

NIVEL_VER = 'ver'
NIVEL_EDITAR = 'editar'
NIVELES = (NIVEL_VER, NIVEL_EDITAR)


def es_administrador(usuario):
    perfil = getattr(usuario, 'perfil', None)
    return bool(perfil and perfil.es_administrador)


def _autenticado(usuario):
    return usuario is not None and getattr(usuario, 'is_authenticated', False)


def concesion(usuario, formato):
    """Concesión activa de ``usuario`` para ``formato`` (o ``None``)."""
    if not _autenticado(usuario) or formato is None:
        return None
    return AccesoFormato.objects.filter(
        formato=formato, usuario=usuario, activo=True,
    ).first()


def puede_ver(usuario, formato):
    if not _autenticado(usuario):
        return False
    if es_administrador(usuario):
        return True
    return concesion(usuario, formato) is not None


def puede_editar(usuario, formato):
    if not _autenticado(usuario):
        return False
    if es_administrador(usuario):
        return True
    concesion_actual = concesion(usuario, formato)
    return bool(concesion_actual and concesion_actual.nivel == NIVEL_EDITAR)


def puede_ver_codigo(usuario, codigo):
    """Ver por código de formato en una sola consulta."""
    if not _autenticado(usuario):
        return False
    if es_administrador(usuario):
        return True
    return AccesoFormato.objects.filter(
        formato__codigo=codigo,
        formato__activo=True,
        usuario=usuario,
        activo=True,
    ).exists()


def puede_editar_codigo(usuario, codigo):
    """Editar por código de formato en una sola consulta."""
    if not _autenticado(usuario):
        return False
    if es_administrador(usuario):
        return True
    return AccesoFormato.objects.filter(
        formato__codigo=codigo,
        formato__activo=True,
        usuario=usuario,
        activo=True,
        nivel=NIVEL_EDITAR,
    ).exists()


def codigos_visibles(usuario, codigos):
    """Códigos de formato visibles para ``usuario`` en una sola consulta."""
    codigos_norm = tuple(c for c in codigos if c)
    if not _autenticado(usuario) or not codigos_norm:
        return set()
    if es_administrador(usuario):
        return set(codigos_norm)
    return set(
        AccesoFormato.objects.filter(
            formato__codigo__in=codigos_norm,
            formato__activo=True,
            usuario=usuario,
            activo=True,
        ).values_list('formato__codigo', flat=True),
    )


def concesiones(formato, solo_activas=True):
    if formato is None:
        return AccesoFormato.objects.none()
    qs = AccesoFormato.objects.filter(formato=formato).select_related(
        'usuario', 'creado_por',
    )
    if solo_activas:
        qs = qs.filter(activo=True)
    return qs


def usuarios_con_acceso(formato):
    from django.contrib.auth.models import User

    ids = concesiones(formato).values_list('usuario_id', flat=True)
    return User.objects.filter(id__in=list(ids), is_active=True)


def _normalizar_nivel(nivel):
    return nivel if nivel in NIVELES else NIVEL_EDITAR


def otorgar(usuario, formato, nivel=NIVEL_EDITAR, otorgado_por=None):
    """Otorga (o reactiva/actualiza) el acceso de ``usuario`` al formato."""
    if formato is None or usuario is None:
        return None
    nivel = _normalizar_nivel(nivel)
    concesion_actual, creada = AccesoFormato.objects.get_or_create(
        formato=formato, usuario=usuario,
        defaults={
            'activo': True, 'nivel': nivel, 'creado_por': otorgado_por,
        },
    )
    if not creada:
        campos = []
        if not concesion_actual.activo:
            concesion_actual.activo = True
            campos.append('activo')
        if concesion_actual.nivel != nivel:
            concesion_actual.nivel = nivel
            campos.append('nivel')
        if campos:
            concesion_actual.save(update_fields=campos)
    return concesion_actual


def revocar(usuario, formato):
    """Revoca el acceso (deja la fila inactiva para conservar la traza)."""
    if formato is None or usuario is None:
        return 0
    actualizados = AccesoFormato.objects.filter(
        formato=formato, usuario=usuario, activo=True,
    ).update(activo=False)
    if actualizados:
        from ..cache_utils import invalidar_menu_usuario

        invalidar_menu_usuario(usuario.id)
    return actualizados


# ---------------------------------------------------------------------------
# Extensión homóloga para TipoDocumento (Organigrama y Mapa de Procesos)
# ---------------------------------------------------------------------------

def _tipo_key(tipo_o_key):
    if tipo_o_key is None:
        return ''
    if isinstance(tipo_o_key, str):
        return tipo_o_key.strip()
    return getattr(tipo_o_key, 'key', '') or ''


def _resolver_tipo(tipo_o_key):
    from ..models import TipoDocumento

    if isinstance(tipo_o_key, TipoDocumento):
        return tipo_o_key
    key = _tipo_key(tipo_o_key)
    if not key:
        return None
    return TipoDocumento.objects.filter(key=key).first()


def concesion_tipo(usuario, tipo_o_key):
    """Concesión activa de ``usuario`` para ``tipo_o_key`` (o ``None``)."""
    key = _tipo_key(tipo_o_key)
    if not _autenticado(usuario) or not key:
        return None
    return AccesoFormato.objects.filter(
        tipo_documento__key=key, usuario=usuario, activo=True,
    ).first()


def puede_editar_tipo(usuario, tipo_o_key):
    """True si ``usuario`` es administrador o tiene concesión activa de edición."""
    key = _tipo_key(tipo_o_key)
    if not _autenticado(usuario) or not key:
        return False
    if es_administrador(usuario):
        return True
    return AccesoFormato.objects.filter(
        tipo_documento__key=key,
        tipo_documento__activo=True,
        usuario=usuario,
        activo=True,
        nivel=NIVEL_EDITAR,
    ).exists()


def tipos_editables(usuario, keys):
    """Claves de ``TipoDocumento`` con edición concedida en una sola consulta."""
    keys_norm = tuple(_tipo_key(k) for k in keys if _tipo_key(k))
    if not _autenticado(usuario) or not keys_norm:
        return set()
    if es_administrador(usuario):
        return set(keys_norm)
    return set(
        AccesoFormato.objects.filter(
            tipo_documento__key__in=keys_norm,
            tipo_documento__activo=True,
            usuario=usuario,
            activo=True,
            nivel=NIVEL_EDITAR,
        ).values_list('tipo_documento__key', flat=True),
    )


def concesiones_tipo(tipo_o_key, solo_activas=True):
    """Concesiones asociadas a un ``TipoDocumento`` (ORG / MAP)."""
    key = _tipo_key(tipo_o_key)
    if not key:
        return AccesoFormato.objects.none()
    qs = AccesoFormato.objects.filter(tipo_documento__key=key).select_related(
        'usuario', 'usuario__perfil', 'usuario__perfil__departamento',
        'creado_por', 'tipo_documento',
    )
    if solo_activas:
        qs = qs.filter(activo=True)
    return qs


def otorgar_tipo(usuario, tipo_o_key, nivel=NIVEL_EDITAR, otorgado_por=None):
    """Otorga (o reactiva/actualiza) el acceso de ``usuario`` a un ``TipoDocumento``."""
    tipo_obj = _resolver_tipo(tipo_o_key)
    if tipo_obj is None or usuario is None:
        return None
    nivel = _normalizar_nivel(nivel)
    concesion_actual, creada = AccesoFormato.objects.get_or_create(
        tipo_documento=tipo_obj, usuario=usuario,
        defaults={
            'activo': True, 'nivel': nivel, 'creado_por': otorgado_por,
        },
    )
    if not creada:
        campos = []
        if not concesion_actual.activo:
            concesion_actual.activo = True
            campos.append('activo')
        if concesion_actual.nivel != nivel:
            concesion_actual.nivel = nivel
            campos.append('nivel')
        if otorgado_por is not None and concesion_actual.creado_por_id != otorgado_por.id:
            concesion_actual.creado_por = otorgado_por
            campos.append('creado_por')
        if campos:
            concesion_actual.save(update_fields=campos)
    return concesion_actual


def revocar_tipo(usuario, tipo_o_key):
    """Revoca el acceso sobre un ``TipoDocumento`` conservando la traza."""
    key = _tipo_key(tipo_o_key)
    if not key or usuario is None:
        return 0
    actualizados = AccesoFormato.objects.filter(
        tipo_documento__key=key, usuario=usuario, activo=True,
    ).update(activo=False)
    if actualizados:
        from ..cache_utils import invalidar_menu_usuario

        invalidar_menu_usuario(usuario.id)
    return actualizados


# ---------------------------------------------------------------------------
# Formularios operativos por departamento (Hub de Formularios y Registros)
# ---------------------------------------------------------------------------

#: Formatos con vista exclusiva propia (no se llenan desde el Hub genérico).
CODIGOS_VISTA_EXCLUSIVA = frozenset({
    'SGC-FOR-006', 'SGC-FOR-007', 'SGC-FOR-009',
})


def _deptos_del_formato(formato):
    ids = set()
    if formato.departamento_id:
        ids.add(formato.departamento_id)
    for depto in formato.departamentos_compartidos.all():
        ids.add(depto.id)
    return ids


def mapa_concesiones_usuario(usuario):
    """Precarga ``{formato_id: nivel}`` de concesiones activas en una query."""
    if not _autenticado(usuario):
        return {}
    return dict(
        AccesoFormato.objects.filter(
            usuario=usuario, activo=True, formato_id__isnull=False,
        ).values_list('formato_id', 'nivel')
    )


def _concesion_suficiente(usuario, formato, para_crear, concesiones_map=None):
    if concesiones_map is not None:
        nivel = concesiones_map.get(formato.id)
        if not nivel:
            return False
        return nivel == NIVEL_EDITAR if para_crear else True
    actual = concesion(usuario, formato)
    if actual is None:
        return False
    return actual.nivel == NIVEL_EDITAR if para_crear else True


def puede_usar_formato(usuario, formato, *, para_crear=True,
                       concesiones_map=None, jefados=None):
    """Quién ve el formato en el Hub (``para_crear=False``) o crea registros.

    Reglas por ``visibilidad``: ``todos`` (cualquier autenticado),
    ``departamento`` (dueño/compartidos o su jefatura), ``jefaturas`` (jefes
    efectivos, incl. delegados) y ``restringido`` (solo ``AccesoFormato``).
    Una concesión activa de ``AccesoFormato`` siempre habilita (``editar``
    para crear). El administrador siempre puede.
    """
    from ..jefatura import departamentos_jefados

    if not _autenticado(usuario) or formato is None or not formato.activo:
        return False
    if para_crear and (
        not formato.permite_registros
        or formato.codigo in CODIGOS_VISTA_EXCLUSIVA
    ):
        return False
    if es_administrador(usuario):
        return True
    visibilidad = formato.visibilidad
    if visibilidad == 'todos':
        return True
    if _concesion_suficiente(
        usuario, formato, para_crear, concesiones_map=concesiones_map,
    ):
        return True
    deptos = _deptos_del_formato(formato)
    jefados_set = (
        jefados if jefados is not None else departamentos_jefados(usuario)
    )
    perfil = getattr(usuario, 'perfil', None)
    if visibilidad == 'departamento':
        if perfil is not None and perfil.departamento_id in deptos:
            return True
        return bool(jefados_set & deptos)
    if visibilidad == 'jefaturas':
        if not jefados_set:
            return False
        if not deptos or bool(jefados_set & deptos):
            return True
        depto_dueno = getattr(formato, 'departamento', None)
        return bool(depto_dueno and depto_dueno.codigo == 'SGC')
    return False


def formatos_accesibles(usuario, *, solo_registrables=False,
                        excluir_exclusivos=True):
    """Lista de formatos activos que ``usuario`` puede ver/usar en el Hub."""
    from ..jefatura import departamentos_jefados
    from ..models import Formato

    qs = Formato.objects.filter(activo=True).select_related(
        'departamento', 'documento_procedimiento',
    ).prefetch_related('departamentos_compartidos').order_by('codigo')
    if solo_registrables:
        qs = qs.filter(permite_registros=True)

    es_admin = es_administrador(usuario)
    concesiones_map = None if es_admin else mapa_concesiones_usuario(usuario)
    jefados = None if es_admin else departamentos_jefados(usuario)

    resultado = []
    for formato in qs:
        if excluir_exclusivos and formato.codigo in CODIGOS_VISTA_EXCLUSIVA:
            continue
        if puede_usar_formato(
            usuario,
            formato,
            para_crear=solo_registrables,
            concesiones_map=concesiones_map,
            jefados=jefados,
        ):
            resultado.append(formato)
    return resultado


def sugerir_siguiente_codigo_formato(departamento):
    """Siguiente ``{DEPTO}-FOR-NNN`` consultando ``Formato`` y ``Documento``."""
    import re

    from ..models import Documento, Formato

    prefijo = (getattr(departamento, 'codigo', '') or '').strip()
    if not prefijo:
        return ''
    patron = re.compile(
        rf'^{re.escape(prefijo)}-FOR-(\d+)$', re.IGNORECASE,
    )
    maximo = 0
    codigos = list(
        Formato.objects.filter(codigo__istartswith=f'{prefijo}-FOR-')
        .values_list('codigo', flat=True)
    ) + list(
        Documento.objects.filter(codigo__istartswith=f'{prefijo}-FOR-')
        .values_list('codigo', flat=True)
    )
    for codigo in codigos:
        encontrado = patron.match(codigo or '')
        if encontrado:
            maximo = max(maximo, int(encontrado.group(1)))
    return f'{prefijo}-FOR-{maximo + 1:03d}'
