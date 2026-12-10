"""Registros de formato (instancias llenas) — servicios de negocio.

Un ``RegistroFormato`` es la evidencia de haber llenado un ``Formato`` para un
contexto (primer caso: un documento/DPR). El código del formato se repite; la
identidad es el ``uuid``. Ver ``CONTEXT.txt`` §32-§33.
"""
from django.db import connection
from django.db.models import CharField, Exists, OuterRef, Q, Value
from django.db.models.functions import Cast, Lower, Replace


def documento_de_contexto(registro):
    """``Documento`` del contexto, o ``None`` si el contexto no es documento."""
    if registro is None or registro.contexto_tipo != 'documento':
        return None
    from ..models import Documento

    return Documento.objects.filter(uuid=registro.contexto_id).first()


def _es_admin(usuario):
    return bool(
        getattr(getattr(usuario, 'perfil', None), 'es_administrador', False)
    )


#: Contextos de "registro vivo" con vista exclusiva propia (FOR-006/FOR-007).
#: No deben aparecer ni editarse desde el editor genérico de registros.
CONTEXTOS_VISTA_EXCLUSIVA = ('sistema', 'programa_revision', 'minuta')


def registros_visibles(usuario):
    """QuerySet de registros que el usuario puede ver."""
    from ..models import Documento, RegistroFormato
    from ..permissions import q_documentos_visibles

    qs = RegistroFormato.objects.exclude(
        contexto_tipo__in=CONTEXTOS_VISTA_EXCLUSIVA,
    )
    if _es_admin(usuario):
        return qs
    from ..jefatura import aprobadores_que_repr, departamentos_jefados

    if connection.vendor == 'sqlite':
        doc_visible_subq = Documento.objects.filter(
            q_documentos_visibles(usuario),
            uuid=Lower(Replace(OuterRef('contexto_id'), Value('-'), Value(''))),
        )
    else:
        doc_visible_subq = (
            Documento.objects
            .filter(q_documentos_visibles(usuario))
            .annotate(_uuid_txt=Cast('uuid', CharField()))
            .filter(_uuid_txt=Lower(OuterRef('contexto_id')))
        )

    condicion = (
        Q(responsable=usuario)
        | Q(aprobador_id__in=aprobadores_que_repr(usuario))
        | (Q(contexto_tipo='documento') & Exists(doc_visible_subq))
        | Q(distribuciones__usuario=usuario, distribuciones__revocado=False)
        | Q(
            formato__accesos_formato__usuario=usuario,
            formato__accesos_formato__activo=True,
        )
    )
    jefados = departamentos_jefados(usuario)
    if jefados:
        condicion |= (
            Q(formato__departamento_id__in=jefados)
            | Q(responsable__perfil__departamento_id__in=jefados)
        )
    return qs.filter(condicion).distinct()


def puede_ver_registro(usuario, registro):
    if registro.contexto_tipo in CONTEXTOS_VISTA_EXCLUSIVA:
        return False
    return _es_admin(usuario) or registros_visibles(usuario).filter(
        pk=registro.pk,
    ).exists()


def puede_editar_registro(usuario, registro):
    if registro.contexto_tipo in CONTEXTOS_VISTA_EXCLUSIVA:
        return False
    if registro.estado not in ('borrador', 'rechazado'):
        return False
    return registro.responsable_id == usuario.id or _es_admin(usuario)


def puede_aprobar_registro(usuario, registro):
    from ..jefatura import aprobadores_que_repr

    if registro.contexto_tipo in CONTEXTOS_VISTA_EXCLUSIVA:
        return False
    if registro.estado != 'en_revision':
        return False
    if _es_admin(usuario):
        return True
    # Sin aprobador asignado solo administran los admins (evita que
    # cualquier usuario firme un registro huérfano).
    return (
        bool(registro.aprobador_id)
        and registro.aprobador_id in aprobadores_que_repr(usuario)
    )


def _auditar(registro, usuario, accion, mensaje):
    try:
        from auditoria.services import registrar_log_iso

        documento = documento_de_contexto(registro)
        registrar_log_iso(
            usuario=usuario,
            accion_tipo=accion,
            accion_categoria='documento',
            recurso_tipo=(documento.tipo_id if documento else 'formato'),
            recurso_id=str(registro.uuid),
            recurso_codigo=registro.formato_codigo,
            recurso_nombre=registro.titulo,
            detalles={
                'registro_id': registro.id,
                'formato': registro.formato_codigo,
                'contexto': f'{registro.contexto_tipo}:{registro.contexto_id}',
            },
            resultado_exitoso=True,
            resultado_mensaje=mensaje,
        )
    except Exception:  # noqa: BLE001 - la auditoría nunca rompe el flujo
        pass


def _jefe_de(departamento):
    """Jefe natural de ``departamento`` (o ``None``)."""
    return getattr(departamento, 'jefe', None) if departamento else None


def resolver_aprobador_registro(registro):
    """Aprobador del registro: contexto → depto del formato → depto del
    responsable → jefe de Gerencia General (``GG``)."""
    from ..models import Departamento

    documento = documento_de_contexto(registro)
    candidatos = []
    if documento is not None:
        candidatos.append(_jefe_de(documento.departamento))
    candidatos.append(_jefe_de(registro.formato.departamento))
    perfil = getattr(registro.responsable, 'perfil', None)
    if perfil is not None:
        candidatos.append(_jefe_de(perfil.departamento))
    for candidato in candidatos:
        if candidato is not None and candidato.id != registro.responsable_id:
            return candidato
    gg = Departamento.objects.filter(codigo='GG').select_related('jefe').first()
    return _jefe_de(gg)


def _notificar_aprobador(registro, aprobador):
    try:
        from autenticacion.models import Notificacion
        from django.urls import reverse

        Notificacion.objects.create(
            usuario=aprobador,
            titulo='Registro pendiente de aprobación',
            mensaje=(
                f'El registro "{registro.titulo}" '
                f'({registro.formato_codigo}) espera tu revisión y firma.'
            ),
            url_accion=reverse(
                'documentos:registro_detalle',
                kwargs={'registro_uuid': registro.uuid},
            ),
        )
    except Exception:  # noqa: BLE001 - la notificación nunca rompe el flujo
        pass


def enviar_a_revision(registro, usuario):
    """Pasa el registro a revisión (o lo cierra directo si el formato no
    requiere aprobación) y asigna aprobador si faltaba.

    Sin firma: la firma SES ocurre al aprobar (PIN)."""
    from django.utils import timezone

    if registro.estado not in ('borrador', 'rechazado'):
        raise ValueError('Solo se pueden enviar registros en borrador o rechazados.')
    if not (registro.responsable_id == usuario.id or _es_admin(usuario)):
        raise PermissionError('No tienes permisos para enviar este registro.')
    if not registro.formato.requiere_aprobacion:
        registro.estado = 'aprobado'
        registro.aprobador = usuario
        registro.fecha_aprobacion = timezone.now()
        registro.save(update_fields=[
            'estado', 'aprobador', 'fecha_aprobacion', 'actualizado',
        ])
        _auditar(
            registro, usuario, 'registro_cerrado_directo',
            'Registro cerrado sin aprobación (formato operativo)',
        )
        return registro
    if not registro.aprobador_id:
        aprobador = resolver_aprobador_registro(registro)
        if aprobador is None and not _es_admin(usuario):
            raise ValueError(
                'No hay un jefe/aprobador configurado para este departamento.',
            )
        registro.aprobador = aprobador
    registro.estado = 'en_revision'
    registro.save(update_fields=['estado', 'aprobador', 'actualizado'])
    if registro.aprobador_id and registro.aprobador_id != usuario.id:
        _notificar_aprobador(registro, registro.aprobador)
    _auditar(registro, usuario, 'registro_enviado', 'Registro enviado a revisión')
    return registro


def rechazar_registro(registro, usuario, observaciones=''):
    """Rechaza el registro SIN firma: vuelve a corrección (estado rechazado)."""
    if not puede_aprobar_registro(usuario, registro):
        raise PermissionError('No puedes rechazar este registro.')
    registro.estado = 'rechazado'
    registro.observaciones = observaciones or ''
    registro.save(update_fields=['estado', 'observaciones', 'actualizado'])
    _auditar(
        registro, usuario, 'registro_rechazado',
        f'Registro rechazado: {observaciones}',
    )
    return registro


def puede_exportar_xlsx_registro(registro):
    """True si el registro tiene un `.xlsx` adjunto o respuestas exportables."""
    archivo = registro.archivo
    if archivo and str(archivo.name).lower().endswith('.xlsx'):
        return True
    if not registro.formato_id or not registro.formato.plantilla_xlsx:
        return False
    modo = registro.formato.modo_registro
    if modo == 'digital':
        return True
    if modo == 'hibrido':
        return bool(registro.respuestas) or not bool(archivo and archivo.name)
    return False


def puede_ver_pdf_registro(registro):
    """True si el registro tiene un PDF subido, generado o fuente exportable."""
    archivo = registro.archivo
    if archivo and str(archivo.name).lower().endswith('.pdf'):
        return True
    if registro.archivo_pdf:
        return True
    return puede_exportar_xlsx_registro(registro)


def exportar_registro_xlsx(registro, para_pdf=False):
    """Bytes XLSX del registro (archivo subido o generado desde el formato)."""
    archivo = registro.archivo
    if archivo and str(archivo.name).lower().endswith('.xlsx'):
        try:
            with archivo.open('rb') as fh:
                return fh.read()
        except (OSError, ValueError):
            pass
    if registro.formato_id:
        modo = registro.formato.modo_registro
        if modo == 'archivo' or (
            modo == 'hibrido' and not registro.respuestas and bool(archivo and archivo.name)
        ):
            raise ValueError(
                'Este registro requiere respuestas web o un archivo .xlsx adjunto para exportar.',
            )
    if not registro.formato_id or not registro.formato.plantilla_xlsx:
        raise ValueError('El registro no tiene archivo ni plantilla XLSX')
    from .exportacion import exportar_xlsx_formato

    return exportar_xlsx_formato(
        registro.formato, registro.respuestas or {}, para_pdf=para_pdf,
    )


def exportar_registro_pdf(registro):
    """Ruta del PDF del registro (lo genera y lo persiste si hace falta)."""
    archivo = registro.archivo
    if archivo and str(archivo.name).lower().endswith('.pdf'):
        try:
            return archivo.path
        except (NotImplementedError, ValueError):
            return None
    if registro.archivo_pdf:
        return registro.archivo_pdf.path
    from django.core.files.base import ContentFile

    from .xlsx_comun import xlsx_bytes_a_pdf

    try:
        contenido = exportar_registro_xlsx(registro, para_pdf=True)
    except ValueError:
        return None
    pdf_bytes = xlsx_bytes_a_pdf(contenido)
    if not pdf_bytes:
        return None
    registro.archivo_pdf.save(
        f'{registro.uuid.hex}.pdf', ContentFile(pdf_bytes), save=True,
    )
    return registro.archivo_pdf.path
