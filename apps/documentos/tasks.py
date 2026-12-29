from celery import shared_task
import os
import logging
from django.conf import settings

logger = logging.getLogger(__name__)

# Formatos soportados para conversión a PDF
FORMATOS_CONVERTIBLES = ('doc', 'docx', 'xls', 'xlsx', 'vsdx')


@shared_task(bind=True, max_retries=3)
def convertir_documento_a_pdf(self, documento_id):
    """
    Convierte documentos office a PDF usando LibreOffice headless.
    Soporta: DOC, DOCX, XLS, XLSX, VSDX
    Se ejecuta asíncronamente en Celery Worker (la vista lo hace en línea).
    """
    from .models import Documento
    from .services.documentos_pdf import (
        convertir_documento_sync, liberar_candado_conversion,
    )

    try:
        doc = Documento.objects.get(uuid=documento_id)

        if not doc.archivo or doc.tipo_archivo not in FORMATOS_CONVERTIBLES:
            return {'success': False, 'error': 'Formato no soportado para conversión'}

        if convertir_documento_sync(doc):
            # La conversión terminó: la próxima apertura no debe quedar
            # bloqueada por el candado puesto al encolar.
            liberar_candado_conversion(doc)
            return {'success': True, 'pdf_path': doc.archivo_pdf.name}

        return {'success': False, 'error': 'LibreOffice no generó el PDF'}

    except Exception as exc:
        logger.error(f"Error en conversión: {exc}")
        self.retry(exc=exc, countdown=60)


@shared_task(bind=True, max_retries=3)
def convertir_planilla_a_pdf(self, planilla_id):
    """
    Convierte el archivo propuesto de una planilla a PDF para vista previa.
    Se ejecuta asíncronamente cuando se crea una planilla con archivo DOCX/XLSX.

    Usa el mismo conversor que los documentos (``convertir_a_pdf_sync``), de
    modo que la previsualización de planillas sale con el papel y los márgenes
    de ``settings`` y con la copia saneada.
    """
    try:
        from .models import PlanillaCambios
        planilla = PlanillaCambios.objects.get(id=planilla_id)

        if not planilla.archivo_propuesto:
            return {'success': False, 'error': 'No hay archivo propuesto'}

        archivo_path = planilla.archivo_propuesto.path
        ext = os.path.splitext(archivo_path)[1].lower().lstrip('.')

        if ext not in FORMATOS_CONVERTIBLES:
            return {'success': False, 'error': f'Formato {ext} no soportado para conversión'}

        pdf_path = convertir_a_pdf_sync(archivo_path)
        if not pdf_path:
            return {'success': False, 'error': 'LibreOffice no generó el PDF'}

        planilla.archivo_propuesto_pdf = pdf_path
        planilla.save(update_fields=['archivo_propuesto_pdf'])
        logger.info(f"PDF generado para planilla: {planilla.codigo}")
        return {'success': True, 'pdf_path': pdf_path}

    except Exception as exc:
        logger.error(f"Error en conversión planilla: {exc}")
        self.retry(exc=exc, countdown=60)


def convertir_formato_a_pdf_sync(formato):
    """Genera y persiste el PDF de preview de un ``Formato`` (síncrono).

    Idempotente: si ya hay ``plantilla_pdf`` o no hay plantilla XLSX, no hace
    nada. Devuelve la ruta persistida o None. Nunca lanza.
    """
    import os
    from django.conf import settings
    from .models import Formato

    if not formato.plantilla_xlsx or formato.plantilla_pdf or formato.modo_registro == 'archivo':
        return None
    try:
        pdf_path = convertir_a_pdf_sync(formato.plantilla_xlsx.path)
    except Exception as exc:  # noqa: BLE001
        logger.error("Error generando PDF de formato %s: %s", formato.codigo, exc)
        return None
    if not pdf_path:
        return None
    media_root = os.path.abspath(str(settings.MEDIA_ROOT))
    abs_pdf = os.path.abspath(pdf_path)
    if abs_pdf.startswith(media_root + os.sep):
        rel = os.path.relpath(abs_pdf, media_root).replace('\\', '/')
    else:
        rel = pdf_path.replace('\\', '/')
    Formato.objects.filter(pk=formato.pk).update(plantilla_pdf=rel)
    return rel


@shared_task(bind=True, max_retries=3)
def convertir_formato_a_pdf(self, formato_id):
    """Genera el PDF de preview de un Formato (encolado desde ``Formato.save``)."""
    from .models import Formato

    try:
        formato = Formato.objects.get(pk=formato_id)
    except Formato.DoesNotExist:
        return {'success': False, 'error': 'Formato no encontrado'}

    rel = convertir_formato_a_pdf_sync(formato)
    if not rel:
        return {'success': False, 'error': 'No se generó el PDF'}
    logger.info("PDF de formato generado: %s", formato.codigo)
    return {'success': True, 'pdf_path': rel}


@shared_task(bind=True, max_retries=3)
def generar_planilla_solicitud_task(self, solicitud_uuid):
    """
    Genera y guarda la planilla (XLSX + PDF) de una SolicitudCambio aprobada.
    Se ejecuta en el Celery Worker al aprobar una creación/eliminación
    (formato SGC-FOR-001). Ver documentos.services.planillas.
    """
    from .models import SolicitudCambio
    from .services.planillas import generar_planilla_solicitud

    try:
        solicitud = SolicitudCambio.objects.get(uuid=solicitud_uuid)
    except SolicitudCambio.DoesNotExist:
        return {'success': False, 'error': 'Solicitud no encontrada'}

    if solicitud.estado != 'aprobado':
        return {
            'success': False,
            'error': f"Solicitud {solicitud.codigo} en estado '{solicitud.estado}'",
        }

    try:
        resultado = generar_planilla_solicitud(solicitud)
        if not resultado.get('success'):
            logger.error("Planilla %s no generada: %s", solicitud.codigo, resultado.get('error'))
        return resultado
    except Exception as exc:
        logger.error("Error generando planilla de %s: %s", solicitud.codigo, exc)
        self.retry(exc=exc, countdown=60)


def convertir_a_pdf_sync(archivo_path, reparar_sincrono=False):
    """
    Convierte un archivo office a PDF (síncrono) usando el mismo conversor que
    los documentos: papel de ``settings.PAPEL_PDF_CONVERSION``, márgenes
    ``settings.MARGEN_{SUPERIOR,INFERIOR}_PDF_CONVERSION`` y saneo de la copia
    temporal (salto de página del encabezado repetido). Después corre el QA del
    PDF; si detecta maquetación rota, repara la maquetación (ver
    services/pdf_adaptativo.py).

    Con ``reparar_sincrono=True`` la reparación ocurre **antes de volver a
    llamar**, sin depender de Celery: es lo que usa la exportación al vuelo,
    cuyo XLSX temporal se borra en cuanto se sirve la respuesta. Con el valor
    por defecto la reparación se encola (los archivos viven en Media y
    persisten; no hay prisa).

    Retorna la ruta del PDF generado relativa a ``MEDIA_ROOT`` (o la absoluta
    si el origen vive fuera de Media) o None si falla. Nunca lanza excepciones.
    """
    from .services.conversion_pdf import convertir_office_a_pdf

    try:
        ext = os.path.splitext(archivo_path)[1].lower().lstrip('.')
        if ext not in FORMATOS_CONVERTIBLES:
            return None

        output_dir = os.path.dirname(archivo_path) or '.'
        pdf_path = convertir_office_a_pdf(archivo_path, outdir=output_dir)
        if not pdf_path:
            return None

        try:
            if reparar_sincrono:
                from .services.pdf_adaptativo import reparar_en_linea
                reparar_en_linea(archivo_path, pdf_path)
            else:
                from .services.pdf_adaptativo import verificar
                verificar(archivo_path, pdf_path)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"QA del PDF falló para {pdf_path}: {exc}")

        pdf_path = os.path.normpath(pdf_path)
        media_root = str(settings.MEDIA_ROOT)
        if pdf_path.startswith(media_root):
            pdf_path = pdf_path[len(media_root):].lstrip(os.sep)
        logger.info(f"PDF generado (sync): {pdf_path}")
        return pdf_path

    except Exception as exc:
        logger.error(f"Error en conversión sync: {exc}")
        return None


@shared_task(bind=True, max_retries=1)
def reparar_pdf_adaptativo(self, archivo, pdf):
    """Reconvierte ``archivo`` buscando una disposición sin defectos de maquetación.

    Se encola desde ``pdf_adaptativo.verificar`` cuando el QA del PDF detecta un
    logo recortado o un título huérfano. Sobrescribe ``pdf`` en su sitio; nunca
    lanza.
    """
    from .services.pdf_adaptativo import reparar

    try:
        diagnostico = reparar(archivo, pdf)
        logger.info("Reparación de %s: %s", pdf, diagnostico.resumen())
        return {'success': True, 'resumen': diagnostico.resumen()}
    except Exception as exc:  # noqa: BLE001
        logger.error("Reparación adaptativa falló para %s: %s", pdf, exc)
        return {'success': False, 'error': str(exc)}


@shared_task(bind=True, max_retries=1)
def verificar_vencimientos(self):
    """
    Tarea periódica: marca documentos vencidos como obsoletos,
    envía avisos de vencimiento próximo (7 días).
    """
    from datetime import date, timedelta
    from .models import Documento, _sumar_meses
    from autenticacion.models import Notificacion

    hoy = date.today()
    vencidos = 0
    avisos = 0
    notifs = []

    # 1. Documentos activos con vencimiento vencido → obsoleto
    docs_vencidos = list(
        Documento.objects.filter(
            fecha_vencimiento__lte=hoy,
            estado='activo',
            fecha_vencimiento__isnull=False,
        ).select_related('propietario', 'departamento', 'departamento__jefe', 'periodo_retencion')
    )
    for doc in docs_vencidos:
        # update() no dispara los post_save: evita la auditoría Mongo por
        # documento (que se registra abajo de forma explícita) y el resto de
        # señales. Con muchos vencidos esto quita cientos de consultas/red.
        campos = {'estado': 'obsoleto'}
        if doc.periodo_retencion:
            campos['fecha_retencion'] = hoy
            # _sumar_meses ajusta el día al último válido del mes (ej. 31-ene +
            # 1 mes = 28/29-feb), evitando la aritmética manual de meses/años
            # que fallaba en esos bordes.
            campos['fecha_destruccion'] = _sumar_meses(hoy, doc.periodo_retencion.meses)
        Documento.objects.filter(pk=doc.pk).update(**campos)
        vencidos += 1
        # SGC-FOR-004: el update() de arriba no dispara señales, así que el
        # aviso de desincorporación para los padres se dispara aquí a mano.
        try:
            from .services.for_004 import avisar_desincorporacion

            avisar_desincorporacion(doc)
        except Exception as e:
            logger.error(f"Aviso desincorporación vencimiento {doc.codigo}: {e}")
        # Notificar propietario
        notifs.append(Notificacion(
            usuario=doc.propietario,
            titulo='Documento vencido',
            mensaje=f'El documento "{doc.nombre}" ({doc.codigo}) ha vencido y fue marcado como obsoleto.',
            tipo='documento_vencido',
            url_accion=f'/documentos/{doc.tipo_id}/{doc.uuid}/',
        ))
        # Notificar jefe del depto
        if doc.departamento and doc.departamento.jefe_id:
            notifs.append(Notificacion(
                usuario=doc.departamento.jefe,
                titulo='Documento del departamento vencido',
                mensaje=f'El documento "{doc.nombre}" ({doc.codigo}) de {doc.departamento.nombre} ha vencido.',
                tipo='documento_vencido',
                url_accion=f'/documentos/{doc.tipo_id}/{doc.uuid}/',
            ))
        # Auditoría
        try:
            from auditoria.services import registrar_log_iso
            registrar_log_iso(
                usuario=None,
                accion_tipo='vencimiento',
                accion_categoria='automatizacion',
                recurso_tipo=doc.tipo_id or '',
                recurso_id=str(doc.uuid),
                recurso_codigo=doc.codigo,
                recurso_nombre=doc.nombre,
                estado_anterior='activo',
                estado_posterior='obsoleto',
                detalles={'origen': 'Celery Beat', 'actor': 'sistema'},
                resultado_exitoso=True,
                resultado_mensaje=f'Documento vencido automáticamente: {doc.codigo}',
                ip_address='127.0.0.1',
                user_agent='Celery Beat',
            )
        except Exception as e:
            logger.error(f"Auditoría vencimiento: {e}")

    # 2. Documentos con vencimiento en ≤7 días → notificar aviso
    fecha_limite = hoy + timedelta(days=7)
    docs_por_vencer = list(
        Documento.objects.filter(
            fecha_vencimiento__gt=hoy,
            fecha_vencimiento__lte=fecha_limite,
            estado='activo',
            aviso_vencimiento_enviado=False,
            fecha_vencimiento__isnull=False,
        ).select_related('propietario', 'departamento', 'departamento__jefe')
    )
    ids_por_vencer = []
    for doc in docs_por_vencer:
        notifs.append(Notificacion(
            usuario=doc.propietario,
            titulo='Documento próximo a vencer',
            mensaje=f'El documento "{doc.nombre}" ({doc.codigo}) vence el {doc.fecha_vencimiento}.',
            tipo='aviso_vencimiento',
            url_accion=f'/documentos/{doc.tipo_id}/{doc.uuid}/',
        ))
        if doc.departamento and doc.departamento.jefe_id:
            notifs.append(Notificacion(
                usuario=doc.departamento.jefe,
                titulo='Documento del departamento próximo a vencer',
                mensaje=f'El documento "{doc.nombre}" ({doc.codigo}) de {doc.departamento.nombre} vence el {doc.fecha_vencimiento}.',
                tipo='aviso_vencimiento',
                url_accion=f'/documentos/{doc.tipo_id}/{doc.uuid}/',
            ))
        ids_por_vencer.append(doc.pk)
        avisos += 1

    if notifs:
        Notificacion.objects.bulk_create(notifs)
    if ids_por_vencer:
        Documento.objects.filter(pk__in=ids_por_vencer).update(aviso_vencimiento_enviado=True)

    logger.info(f"Verificación vencimientos: {vencidos} obsoletos, {avisos} avisos enviados")
    return {'vencidos': vencidos, 'avisos': avisos}


@shared_task(bind=True, max_retries=1)
def generar_resumen_ia(self, documento_id):
    """Genera el resumen IA de un documento y lo persiste."""
    from django.utils import timezone
    from .models import Documento
    from . import ai

    try:
        doc = Documento.objects.get(uuid=documento_id)
    except Documento.DoesNotExist:
        return {'success': False, 'error': 'Documento no encontrado'}

    doc.resumen_ia_estado = 'procesando'
    doc.resumen_ia_error = ''
    doc.save(update_fields=['resumen_ia_estado', 'resumen_ia_error'])

    try:
        resultado = ai.generar_resumen(doc)
    except Exception as exc:  # noqa: BLE001 - no dejar el estado colgado en 'procesando'
        doc.resumen_ia_estado = 'error'
        doc.resumen_ia_error = str(exc)[:2000]
        doc.save(update_fields=['resumen_ia_estado', 'resumen_ia_error'])
        logger.error("Resumen IA excepción para %s: %s", documento_id, exc)
        return {'success': False, 'error': str(exc)}
    if not resultado.get('ok'):
        doc.resumen_ia_estado = 'error'
        doc.resumen_ia_error = str(resultado.get('error', 'Error desconocido'))[:2000]
        doc.save(update_fields=['resumen_ia_estado', 'resumen_ia_error'])
        logger.error("Resumen IA falló para %s: %s", documento_id, doc.resumen_ia_error)
        return {'success': False, 'error': doc.resumen_ia_error}

    doc.resumen_ia = resultado.get('resumen')
    doc.resumen_ia_texto = resultado.get('texto', '')
    doc.resumen_ia_modelo = resultado.get('modelo', '')
    doc.resumen_ia_version = doc.version_actual
    doc.resumen_ia_fecha = timezone.now()
    doc.resumen_ia_estado = 'listo'
    doc.resumen_ia_error = ''
    doc.save(update_fields=[
        'resumen_ia', 'resumen_ia_texto', 'resumen_ia_modelo',
        'resumen_ia_version', 'resumen_ia_fecha', 'resumen_ia_estado',
        'resumen_ia_error',
    ])
    logger.info("Resumen IA generado para %s (%s)", doc.codigo, documento_id)
    return {'success': True}


@shared_task(bind=True, max_retries=1)
def escalar_aprobaciones_vencidas(self):
    """Notifica a los administradores las aprobaciones estancadas.

    Se consideran estancadas las solicitudes de documento y los pasos de
    aprobación de planillas de cambios en estado pendiente/esperando cuya
    activación supera `APROBACION_ESCALADO_HORAS` (default 48h) y que no
    hayan sido escaladas antes. Los pasos de planilla también avisan al
    aprobador pendiente, no solo a administradores.
    """
    from datetime import timedelta
    from django.utils import timezone
    from .models import AprobacionPlanilla, AprobacionDescarga, SolicitudAprobacionDocumento
    from autenticacion.models import PerfilUsuario, Notificacion

    horas = int(getattr(settings, 'APROBACION_ESCALADO_HORAS', 48))
    ahora = timezone.now()
    limite = ahora - timedelta(hours=horas)

    pendientes = SolicitudAprobacionDocumento.objects.filter(
        estado__in=['pendiente', 'esperando'],
        fecha_solicitud__lte=limite,
        fecha_escalado__isnull=True,
    ).select_related('documento', 'aprobador', 'departamento_origen')

    admins = [
        perfil.usuario for perfil in PerfilUsuario.objects.filter(
            rol='administrador', usuario__is_active=True,
        ).select_related('usuario')
    ]
    escaladas = 0

    for solicitud in pendientes:
        doc = solicitud.documento
        if doc and admins:
            aprobador = solicitud.aprobador
            aprobador_txt = (
                (aprobador.get_full_name() or aprobador.username)
                if aprobador else 'sin asignar'
            )
            for admin in admins:
                Notificacion.objects.create(
                    usuario=admin,
                    titulo='Aprobación estancada (+%sh)' % horas,
                    mensaje=(
                        f'La solicitud de {solicitud.get_accion_solicitud_display()} del '
                        f'documento "{doc.nombre}" ({doc.codigo}) lleva más de {horas}h '
                        f'sin respuesta. Aprobador: {aprobador_txt}.'
                    ),
                    tipo='aprobacion_escalada',
                    url_accion='/documentos/bandeja-aprobaciones/',
                    departamento=solicitud.departamento_origen,
                    documento=doc,
                )
        solicitud.fecha_escalado = ahora
        solicitud.save(update_fields=['fecha_escalado'])
        escaladas += 1

    planillas_escaladas = 0
    pasos_planilla = AprobacionPlanilla.objects.filter(
        estado='pendiente',
        fecha_activacion__lte=limite,
        fecha_escalado__isnull=True,
    ).select_related('planilla', 'planilla__documento', 'aprobador')

    for paso in pasos_planilla:
        planilla = paso.planilla
        doc = planilla.documento
        aprobador = paso.aprobador
        aprobador_txt = (
            (aprobador.get_full_name() or aprobador.username)
            if aprobador else 'sin asignar'
        )
        url = f'/documentos/planilla-cambios/{planilla.uuid}/'
        mensaje = (
            f'El paso de {paso.get_rol_aprobador_display()} de la planilla '
            f'{planilla.codigo} lleva más de {horas}h sin respuesta. '
            f'Aprobador: {aprobador_txt}.'
        )
        if aprobador and aprobador not in admins:
            Notificacion.objects.create(
                usuario=aprobador,
                titulo='Planilla de Cambios pendiente (+%sh)' % horas,
                mensaje=mensaje,
                tipo='planilla_pendiente',
                url_accion=url,
                departamento=getattr(doc, 'departamento', None),
                documento=doc,
            )
        for admin in admins:
            Notificacion.objects.create(
                usuario=admin,
                titulo='Aprobación de planilla estancada (+%sh)' % horas,
                mensaje=mensaje,
                tipo='aprobacion_escalada',
                url_accion=url,
                departamento=getattr(doc, 'departamento', None),
                documento=doc,
            )
        paso.fecha_escalado = ahora
        paso.save(update_fields=['fecha_escalado'])
        planillas_escaladas += 1

    descargas_escaladas = 0
    pasos_descarga = (AprobacionDescarga.objects
                      .filter(estado__in=('pendiente', 'esperando'),
                              solicitud__estado='pendiente',
                              solicitud__fecha_solicitud__lte=limite,
                              fecha_escalado__isnull=True)
                      .select_related('solicitud', 'solicitud__documento', 'aprobador'))

    for paso in pasos_descarga:
        sol = paso.solicitud
        doc = sol.documento
        aprobador = paso.aprobador
        aprobador_txt = (
            (aprobador.get_full_name() or aprobador.username)
            if aprobador else 'sin asignar'
        )
        url = f'/documentos/solicitud/{sol.id}/aprobar/'
        mensaje = (
            f'La solicitud de descarga del documento "{doc.nombre}" ({doc.codigo}) '
            f'lleva más de {horas}h sin resolverse '
            f'(paso: {paso.get_rol_aprobador_display()}). Aprobador: {aprobador_txt}.'
        )
        for admin in admins:
            Notificacion.objects.create(
                usuario=admin,
                titulo='Solicitud de descarga estancada (+%sh)' % horas,
                mensaje=mensaje,
                tipo='aprobacion_escalada',
                url_accion=url,
                departamento=getattr(doc, 'departamento', None),
                documento=doc,
            )
        paso.fecha_escalado = ahora
        paso.save(update_fields=['fecha_escalado'])
        descargas_escaladas += 1

    logger.info(
        "Escalado de aprobaciones: %s solicitudes, %s planillas, %s descargas, "
        "%s administradores",
        escaladas, planillas_escaladas, descargas_escaladas, len(admins),
    )
    return {
        'escaladas': escaladas + planillas_escaladas + descargas_escaladas,
        'solicitudes_escaladas': escaladas,
        'planillas_escaladas': planillas_escaladas,
        'descargas_escaladas': descargas_escaladas,
        'admins': len(admins),
    }


@shared_task(bind=True, max_retries=1)
def generar_planillas_pendientes(self):
    """Tarea periódica: genera las planillas SGC-FOR-001 que falten.

    Red de seguridad del flujo asíncrono (ver services/planillas.py): si la
    tarea disparada al aprobar no llegó a ejecutarse (worker caído, broker sin
    consumidor, fallo transitorio), aquí se detectan las solicitudes aprobadas
    de creación/eliminación sin `planilla_xlsx` y se generan. Idempotente: lo
    que ya existe no se vuelve a generar.

    Devuelve {'revisadas': n, 'generadas': k, 'errores': e}.
    """
    from django.db.models import Q
    from .models import SolicitudCambio
    from .services.planillas import OPERACIONES_CON_PLANILLA, generar_planilla_solicitud

    lote = int(getattr(settings, 'PLANILLAS_BARRIDO_LOTE', 100))
    pendientes = (
        SolicitudCambio.objects.filter(
            estado='aprobado',
            operacion__in=OPERACIONES_CON_PLANILLA,
            formato__plantilla_xlsx__isnull=False,
        )
        .exclude(Q(formato__plantilla_xlsx='') | Q(formato__plantilla_xlsx__isnull=True))
        .filter(Q(planilla_xlsx__isnull=True) | Q(planilla_xlsx=''))
        .select_related('formato')
        .order_by('fecha_creacion', 'id')[:lote]
    )

    revisadas = generadas = errores = 0
    for solicitud in pendientes:
        revisadas += 1
        try:
            resultado = generar_planilla_solicitud(solicitud)
        except Exception as exc:
            errores += 1
            logger.error(
                "Barrido de planillas: error generando %s: %s", solicitud.codigo, exc,
            )
            continue
        if resultado.get('success'):
            generadas += 1
        else:
            errores += 1
            logger.error(
                "Barrido de planillas: %s no generada: %s",
                solicitud.codigo, resultado.get('error'),
            )

    if revisadas:
        logger.info(
            "Barrido de planillas: %s revisadas, %s generadas, %s errores",
            revisadas, generadas, errores,
        )
    return {'revisadas': revisadas, 'generadas': generadas, 'errores': errores}


@shared_task(bind=True, max_retries=1)
def generar_for_003_planilla(self, planilla_id):
    """Genera el XLSX/PDF de la Tabla de cambios (SGC-FOR-003) de una planilla.

    Se dispara al autorizar una modificación. Nunca lanza: si falla, la
    descarga del FOR-003 genera al vuelo (fallback del servicio).
    """
    from django.core.exceptions import ObjectDoesNotExist

    try:
        from .models import PlanillaCambios
        from .services.for_003 import generar_y_guardar

        planilla = PlanillaCambios.objects.get(pk=planilla_id)
        resultado = generar_y_guardar(planilla, forzar=True)
        if resultado.get('success'):
            logger.info(
                'FOR-003 generado para planilla %s', planilla.codigo,
            )
        else:
            logger.warning(
                'FOR-003 no generado para planilla %s: %s',
                planilla.codigo, resultado.get('error'),
            )
        return resultado
    except ObjectDoesNotExist:
        return {'success': False, 'error': 'Planilla inexistente'}
    except Exception as exc:  # noqa: BLE001
        logger.error('Error generando FOR-003: %s', exc)
        return {'success': False, 'error': str(exc)}


@shared_task(bind=True, max_retries=1)
def generar_for_004_acta(self, acta_id, forzar=True):
    """Genera el XLSX/PDF del acta de desincorporación (SGC-FOR-004).

    Se dispara al crear el acta y tras cada firma. Nunca lanza: la descarga
    regenera al vuelo si la tarea no corrió (fallback del servicio).
    """
    from django.core.exceptions import ObjectDoesNotExist

    try:
        from .models import ActaDesincorporacion
        from .services.for_004 import generar_y_guardar

        acta = ActaDesincorporacion.objects.get(pk=acta_id)
        resultado = generar_y_guardar(acta, forzar=forzar)
        if resultado.get('success'):
            logger.info('FOR-004 generado para acta %s', acta.codigo)
        else:
            logger.warning(
                'FOR-004 no generado para acta %s: %s',
                acta.codigo, resultado.get('error'),
            )
        return resultado
    except ObjectDoesNotExist:
        return {'success': False, 'error': 'Acta inexistente'}
    except Exception as exc:  # noqa: BLE001
        logger.error('Error generando FOR-004: %s', exc)
        return {'success': False, 'error': str(exc)}


@shared_task(bind=True, max_retries=1)
def purgar_documentos_personales(self, dry_run=False):
    """Avisa (60/80 días) y purga (90) documents personales por inactividad.

    Solo ``ambito='personal'``. Nunca toca soportes SGC ni documentos ISO.
    Nunca lanza: devuelve un resumen o ``{'error': ...}``.
    """
    from .services.documentos_sin_codigo import procesar_purga_personal

    try:
        resumen = procesar_purga_personal(dry_run=dry_run)
        logger.info('Purga de documentos personales: %s', resumen)
        return resumen
    except Exception as exc:  # noqa: BLE001
        logger.error('Error en la purga de documentos personales: %s', exc)
        return {'error': str(exc)}


@shared_task(bind=True, max_retries=1)
def generar_for_006_lista(self, registro_id=None, forzar=True):
    """Genera el XLSX/PDF de la Lista Maestra (SGC-FOR-006).

    Solo se ejecuta cuando el usuario pulsa el botón; nunca por cambios de la
    app. Nunca lanza: devuelve el resultado del servicio.
    """
    from .models import RegistroFormato
    from .services import for_006 as svc

    try:
        if registro_id:
            registro = RegistroFormato.objects.filter(pk=registro_id).first()
        else:
            registro = svc.registro_lista_maestra()
        if registro is None:
            return {
                'success': False, 'error': 'Registro de Lista Maestra inexistente',
            }
        resultado = svc.generar_y_guardar(registro, forzar=forzar)
        if resultado.get('success'):
            logger.info('FOR-006 generado para registro %s', registro.pk)
        else:
            logger.warning(
                'FOR-006 no generado (registro %s): %s',
                registro.pk, resultado.get('error'),
            )
        return resultado
    except Exception as exc:  # noqa: BLE001
        logger.error('Error generando FOR-006: %s', exc)
        return {'success': False, 'error': str(exc)}


@shared_task(bind=True, max_retries=1)
def notificar_recordatorios_indicadores(self):
    """Tarea diaria: envía recordatorios consolidados de carga de indicadores y escalado a GG."""
    from .services.indicadores_resultados import procesar_recordatorios_carga_indicadores

    try:
        resumen = procesar_recordatorios_carga_indicadores()
        logger.info('Recordatorios de indicadores: %s', resumen)
        return resumen
    except Exception as exc:  # noqa: BLE001
        logger.error('Error en recordatorios de indicadores: %s', exc)
        return {'error': str(exc)}
