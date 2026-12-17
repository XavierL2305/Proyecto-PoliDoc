"""Endpoints JSON para el Asesor Contextual y Chat IA ISO 9001."""
from __future__ import annotations

import json
import logging
from typing import Any
from uuid import UUID

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET, require_POST

from auditoria.middleware import get_client_ip, resolver_ip_cliente

from .models import (
    AnalisisContextoAnual,
    ConversacionAsesorIA,
    Documento,
    MensajeAsesorIA,
)
from .services.asesor_iso import (
    AsesorISOError,
    CuotaAsesorISOError,
    ModuloIADeshabilitadoError,
    PermisoAsesorISOError,
    analizar_contexto_anual_iso,
    analizar_dpr_iso,
    consultar_asesor_iso,
    consumo_usuario_hoy,
    generar_briefing_direccion_iso,
)
from .services.configuracion_ia import (
    limite_diario_para_usuario,
    obtener_configuracion_ia,
    rol_permitido_asesor_ia,
)

logger = logging.getLogger(__name__)


def _ip_cliente(request) -> str | None:
    try:
        return get_client_ip() or resolver_ip_cliente(request)
    except Exception:  # noqa: BLE001
        return request.META.get('REMOTE_ADDR')


def _respuesta_error_asesor(exc: Exception) -> JsonResponse:
    if isinstance(exc, PermisoAsesorISOError):
        status = 403
    elif isinstance(exc, CuotaAsesorISOError):
        status = 429
    elif isinstance(exc, (ModuloIADeshabilitadoError, ValueError)):
        status = 400
    else:
        status = 500
    return JsonResponse({'ok': False, 'error': str(exc)}, status=status)


def _extraer_payload_request(request) -> dict[str, Any]:
    """Lee parámetros desde JSON o POST sin provocar RawPostDataException."""
    if 'application/json' in (request.content_type or '').lower():
        if not request.body:
            return {}
        try:
            body = json.loads(request.body.decode('utf-8'))
            return body if isinstance(body, dict) else {}
        except (ValueError, UnicodeDecodeError):
            return {}
    return request.POST


def _validar_uuid_opcional(raw: Any) -> str:
    limpio = str(raw or '').strip()
    if not limpio:
        return ''
    try:
        return str(UUID(limpio))
    except (ValueError, TypeError) as exc:
        raise ValueError('El identificador de conversación no es válido.') from exc


def _leer_param_anio(payload: dict[str, Any]) -> int | None:
    raw = payload.get('anio')
    if raw in (None, ''):
        return None
    try:
        anio = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError('El año indicado para el Briefing 9.3 no es válido.') from exc
    if not (2020 <= anio <= 2100):
        raise ValueError('El año indicado debe estar entre 2020 y 2100.')
    return anio


def _cuota_usuario_dict(usuario) -> dict[str, int]:
    cfg = obtener_configuracion_ia()
    return {
        'usados_hoy': consumo_usuario_hoy(usuario),
        'limite': limite_diario_para_usuario(usuario, cfg),
    }


def _obtener_conversacion_usuario(usuario, conv_uuid: str) -> ConversacionAsesorIA | None:
    if not conv_uuid:
        return None
    return get_object_or_404(
        ConversacionAsesorIA,
        uuid=conv_uuid,
        usuario=usuario,
        activa=True,
    )


def _crear_conversacion_usuario(
    usuario,
    *,
    titulo: str = '',
    contexto_tipo: str = '',
    contexto_codigo: str = '',
) -> ConversacionAsesorIA:
    titulo_limpio = ' '.join((titulo or 'Nueva conversación').split())[:160]
    return ConversacionAsesorIA.objects.create(
        usuario=usuario,
        titulo=titulo_limpio or 'Nueva conversación',
        contexto_tipo=str(contexto_tipo or '')[:32],
        contexto_codigo=str(contexto_codigo or '')[:60],
    )


def _registrar_par_mensajes(
    conversacion: ConversacionAsesorIA,
    *,
    texto_usuario: str,
    tipo_respuesta: str,
    resultado: dict[str, Any],
) -> tuple[MensajeAsesorIA, MensajeAsesorIA]:
    datos = resultado.get('datos') or {}
    texto_ia = (
        datos.get('respuesta')
        or datos.get('resumen_ejecutivo')
        or ''
    )
    msg_usuario = MensajeAsesorIA.objects.create(
        conversacion=conversacion,
        rol='usuario',
        tipo_respuesta='texto',
        texto=texto_usuario,
    )
    msg_asesor = MensajeAsesorIA.objects.create(
        conversacion=conversacion,
        rol='asesor',
        tipo_respuesta=tipo_respuesta,
        texto=texto_ia,
        datos_estructurados={
            'datos': datos,
            'referencias_disponibles': resultado.get('referencias_disponibles') or [],
            'alcance': resultado.get('alcance', ''),
        },
        modelo=resultado.get('modelo', '')[:100],
        latencia_ms=max(0, int(resultado.get('latencia_ms') or 0)),
    )
    if conversacion.titulo == 'Nueva conversación' and texto_usuario:
        conversacion.titulo = ' '.join(texto_usuario.split())[:160]
        conversacion.save(update_fields=['titulo', 'actualizada_en'])
    else:
        conversacion.save(update_fields=['actualizada_en'])
    return msg_usuario, msg_asesor


def _serializar_mensaje(msg: MensajeAsesorIA) -> dict[str, Any]:
    extra = msg.datos_estructurados if isinstance(msg.datos_estructurados, dict) else {}
    return {
        'id': msg.id,
        'rol': msg.rol,
        'tipo_respuesta': msg.tipo_respuesta,
        'texto': msg.texto,
        'datos': extra.get('datos') or {},
        'referencias_disponibles': extra.get('referencias_disponibles') or [],
        'alcance': extra.get('alcance', ''),
        'modelo': msg.modelo,
        'latencia_ms': msg.latencia_ms,
        'creado_en': msg.creado_en.strftime('%d/%m/%Y %H:%M'),
    }


@login_required(login_url='/login/')
@require_POST
def api_asesor_dpr(request, documento_id):
    """Pre-auditoría ISO 9001:2015 de un DPR digital."""
    documento = get_object_or_404(
        Documento.objects.select_related('departamento', 'tipo'),
        uuid=documento_id,
        tipo_id='descripcion_procesos',
    )
    payload = _extraer_payload_request(request)
    try:
        conv_uuid = _validar_uuid_opcional(payload.get('conversacion_uuid'))
        conv = _obtener_conversacion_usuario(request.user, conv_uuid)
        res = analizar_dpr_iso(
            request.user, documento, ip_address=_ip_cliente(request),
        )
    except (AsesorISOError, ValueError) as exc:
        return _respuesta_error_asesor(exc)

    if res.get('ok'):
        if conv is None:
            conv = _crear_conversacion_usuario(
                request.user,
                titulo=f'Revisión ISO · {documento.codigo}',
                contexto_tipo='dpr',
                contexto_codigo=documento.codigo,
            )
        _, msg_asesor = _registrar_par_mensajes(
            conv,
            texto_usuario=f'Revisar coherencia ISO del DPR {documento.codigo}',
            tipo_respuesta='dpr',
            resultado=res,
        )
        res['conversacion_uuid'] = str(conv.uuid)
        res['titulo'] = conv.titulo
        res['mensaje_id'] = msg_asesor.id
        res['cuota'] = _cuota_usuario_dict(request.user)
    return JsonResponse(res, status=200 if res.get('ok') else 502)


@login_required(login_url='/login/')
@require_POST
def api_asesor_contexto(request, analisis_uuid):
    """Análisis FODA, riesgos críticos sin PTR y borradores PTR/PAO."""
    analisis = get_object_or_404(
        AnalisisContextoAnual.objects.select_related('departamento'),
        uuid=analisis_uuid,
    )
    payload = _extraer_payload_request(request)
    try:
        conv_uuid = _validar_uuid_opcional(payload.get('conversacion_uuid'))
        conv = _obtener_conversacion_usuario(request.user, conv_uuid)
        res = analizar_contexto_anual_iso(
            request.user, analisis, ip_address=_ip_cliente(request),
        )
    except (AsesorISOError, ValueError) as exc:
        return _respuesta_error_asesor(exc)

    if res.get('ok'):
        depto_cod = analisis.departamento.codigo if analisis.departamento_id else 'SGC'
        if conv is None:
            conv = _crear_conversacion_usuario(
                request.user,
                titulo=f'Contexto {depto_cod} {analisis.anio}',
                contexto_tipo='contexto',
                contexto_codigo=f'{depto_cod} {analisis.anio}',
            )
        _, msg_asesor = _registrar_par_mensajes(
            conv,
            texto_usuario=f'Analizar FODA y sugerir PTR/PAO ({depto_cod} {analisis.anio})',
            tipo_respuesta='contexto',
            resultado=res,
        )
        res['conversacion_uuid'] = str(conv.uuid)
        res['titulo'] = conv.titulo
        res['mensaje_id'] = msg_asesor.id
        res['cuota'] = _cuota_usuario_dict(request.user)
    return JsonResponse(res, status=200 if res.get('ok') else 502)


@login_required(login_url='/login/')
@require_POST
def api_asesor_briefing_9_3(request):
    """Briefing ejecutivo multi-departamento para Revisión por la Dirección (ISO 9.3)."""
    payload = _extraer_payload_request(request)
    try:
        anio = _leer_param_anio(payload)
        conv_uuid = _validar_uuid_opcional(payload.get('conversacion_uuid'))
        conv = _obtener_conversacion_usuario(request.user, conv_uuid)
        res = generar_briefing_direccion_iso(
            request.user, anio=anio, ip_address=_ip_cliente(request),
        )
    except (AsesorISOError, ValueError) as exc:
        return _respuesta_error_asesor(exc)

    if res.get('ok'):
        anio_label = anio or 'actual'
        if conv is None:
            conv = _crear_conversacion_usuario(
                request.user,
                titulo=f'Briefing Dirección 9.3 ({anio_label})',
                contexto_tipo='briefing_9_3',
                contexto_codigo=str(anio_label),
            )
        _, msg_asesor = _registrar_par_mensajes(
            conv,
            texto_usuario=f'Generar Briefing Revisión por la Dirección 9.3 ({anio_label})',
            tipo_respuesta='briefing_9_3',
            resultado=res,
        )
        res['conversacion_uuid'] = str(conv.uuid)
        res['titulo'] = conv.titulo
        res['mensaje_id'] = msg_asesor.id
        res['cuota'] = _cuota_usuario_dict(request.user)
    return JsonResponse(res, status=200 if res.get('ok') else 502)


@login_required(login_url='/login/')
@require_POST
def api_asesor_chat(request):
    """Envía una pregunta al Chat Asesor ISO 9001 y la persiste en el historial local."""
    payload = _extraer_payload_request(request)
    mensaje = ' '.join(str(payload.get('mensaje') or '').split())
    if not mensaje:
        return JsonResponse({'ok': False, 'error': 'Escribe una consulta para el Asesor ISO.'}, status=400)
    if len(mensaje) > 2000:
        return JsonResponse(
            {'ok': False, 'error': 'La consulta supera el máximo permitido de 2000 caracteres.'},
            status=400,
        )

    try:
        conv_uuid = _validar_uuid_opcional(payload.get('conversacion_uuid'))
        conv = _obtener_conversacion_usuario(request.user, conv_uuid)
        historial = []
        if conv is not None:
            ultimos = list(conv.mensajes.order_by('-creado_en', '-id')[:8])
            ultimos.reverse()
            historial = [{'rol': m.rol, 'texto': m.texto} for m in ultimos]

        res = consultar_asesor_iso(
            request.user,
            mensaje,
            historial=historial,
            ip_address=_ip_cliente(request),
        )
    except (AsesorISOError, ValueError) as exc:
        return _respuesta_error_asesor(exc)

    if res.get('ok'):
        if conv is None:
            conv = _crear_conversacion_usuario(
                request.user,
                titulo=mensaje[:160],
                contexto_tipo=payload.get('contexto_tipo', ''),
                contexto_codigo=payload.get('contexto_codigo', ''),
            )
        _, msg_asesor = _registrar_par_mensajes(
            conv,
            texto_usuario=mensaje,
            tipo_respuesta='chat_iso',
            resultado=res,
        )
        res['conversacion_uuid'] = str(conv.uuid)
        res['titulo'] = conv.titulo
        res['mensaje_id'] = msg_asesor.id
        res['cuota'] = _cuota_usuario_dict(request.user)
    return JsonResponse(res, status=200 if res.get('ok') else 502)


@login_required(login_url='/login/')
@require_GET
def api_asesor_historial(request):
    """Devuelve las conversaciones recientes del usuario y los mensajes del hilo activo."""
    if not rol_permitido_asesor_ia(request.user):
        return JsonResponse(
            {
                'ok': False,
                'error': 'Tu rol no tiene habilitado el acceso al Asesor IA ISO en la configuración actual.',
            },
            status=403,
        )
    conv_raw = request.GET.get('conversacion', '').strip()
    try:
        conv_uuid = _validar_uuid_opcional(conv_raw)
    except ValueError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)

    conversaciones = list(
        ConversacionAsesorIA.objects
        .filter(usuario=request.user, activa=True)
        .order_by('-actualizada_en')[:10]
    )

    conv_actual = None
    if conv_uuid:
        conv_actual = get_object_or_404(
            ConversacionAsesorIA,
            uuid=conv_uuid,
            usuario=request.user,
            activa=True,
        )
    elif conversaciones:
        conv_actual = conversaciones[0]

    mensajes_data: list[dict[str, Any]] = []
    if conv_actual is not None:
        mensajes = list(conv_actual.mensajes.order_by('creado_en', 'id')[:40])
        mensajes_data = [_serializar_mensaje(m) for m in mensajes]

    return JsonResponse({
        'ok': True,
        'conversaciones': [
            {
                'uuid': str(c.uuid),
                'titulo': c.titulo,
                'contexto_tipo': c.contexto_tipo,
                'contexto_codigo': c.contexto_codigo,
                'actualizada_en': c.actualizada_en.strftime('%d/%m/%Y %H:%M'),
            }
            for c in conversaciones
        ],
        'conversacion_actual': (
            {
                'uuid': str(conv_actual.uuid),
                'titulo': conv_actual.titulo,
                'contexto_tipo': conv_actual.contexto_tipo,
                'contexto_codigo': conv_actual.contexto_codigo,
                'mensajes': mensajes_data,
            }
            if conv_actual is not None
            else None
        ),
        'cuota': _cuota_usuario_dict(request.user),
    })


@login_required(login_url='/login/')
@require_POST
def api_asesor_nueva_conversacion(request):
    """Inicia un hilo nuevo o archiva una conversación del propio usuario."""
    if not rol_permitido_asesor_ia(request.user):
        return JsonResponse(
            {
                'ok': False,
                'error': 'Tu rol no tiene habilitado el acceso al Asesor IA ISO en la configuración actual.',
            },
            status=403,
        )
    payload = _extraer_payload_request(request)
    try:
        eliminar_uuid = _validar_uuid_opcional(payload.get('eliminar_uuid'))
    except ValueError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)

    if eliminar_uuid:
        conv = get_object_or_404(
            ConversacionAsesorIA,
            uuid=eliminar_uuid,
            usuario=request.user,
            activa=True,
        )
        conv.activa = False
        conv.save(update_fields=['activa', 'actualizada_en'])

    return JsonResponse({
        'ok': True,
        'cuota': _cuota_usuario_dict(request.user),
    })
