"""Helpers compartidos de resolución y validación de referencias por código.

Garantiza búsqueda case-insensitive entre códigos de ``Documento`` (p. ej.
``SNd-PRE-001`` frente a entradas en mayúsculas ``SND-PRE-001``) y coherencia
de accesibilidad considerando ``clasificacion``, ``afecta_todos``, departamento
dueño y ``departamentos_afectados``.
"""
from django.db.models.functions import Upper


def _limpiar_codigos(codigos):
    """Normaliza una lista de códigos preservando la primera grafía y sin vacíos."""
    vistos = set()
    limpios = []
    for raw in codigos or ():
        texto = str(raw or '').strip()
        if not texto:
            continue
        clave = texto.upper()
        if clave in vistos:
            continue
        vistos.add(clave)
        limpios.append(texto)
    return limpios


def buscar_documentos_por_codigos(codigos, *, solo_activos=False, select_related=()):
    """Devuelve ``{CODIGO_UPPER: Documento}`` buscando sin distinguir mayúsculas."""
    from ..models import Documento

    limpios = _limpiar_codigos(codigos)
    if not limpios:
        return {}
    claves_upper = [c.upper() for c in limpios]
    qs = Documento.objects.annotate(codigo_upper=Upper('codigo')).filter(
        codigo_upper__in=claves_upper,
    )
    if solo_activos:
        qs = qs.filter(estado='activo')
    if select_related:
        qs = qs.select_related(*select_related)
    return {doc.codigo.upper(): doc for doc in qs}


def buscar_documento_por_codigo(codigo, *, solo_activos=False):
    """Obtiene un ``Documento`` por código sin distinguir mayúsculas."""
    from ..models import Documento

    texto = str(codigo or '').strip()
    if not texto:
        return None
    qs = Documento.objects.filter(codigo__iexact=texto)
    if solo_activos:
        qs = qs.filter(estado='activo')
    return qs.first()


def existe_codigo_documento(codigo):
    """True si ya existe un ``Documento`` con ese código (case-insensitive)."""
    from ..models import Documento

    texto = str(codigo or '').strip()
    if not texto:
        return False
    return Documento.objects.filter(codigo__iexact=texto).exists()


def documento_es_accesible_para_referencia(destino, departamento_id):
    """Determina si ``destino`` puede enlazarse como relacionado desde ``departamento_id``."""
    if destino is None:
        return False
    if destino.clasificacion == 'publico' or destino.afecta_todos:
        return True
    if not departamento_id:
        return False
    if destino.departamento_id == departamento_id:
        return True
    return destino.departamentos_afectados.filter(pk=departamento_id).exists()


def asegurar_referencia_pendiente(documento, codigo_destino, creado_por=None):
    """Crea una ``ReferenciaDocumento`` pendiente evitando duplicados por case."""
    from ..models import ReferenciaDocumento

    texto = str(codigo_destino or '').strip()[:255]
    if not texto:
        return None, False
    existente = ReferenciaDocumento.objects.filter(
        documento=documento,
        codigo_destino__iexact=texto,
    ).first()
    if existente is not None:
        return existente, False
    ref = ReferenciaDocumento.objects.create(
        documento=documento,
        codigo_destino=texto,
        creado_por=creado_por,
    )
    return ref, True
