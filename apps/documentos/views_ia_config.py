"""Vistas y formulario del panel de administración de Inteligencia Artificial."""
from __future__ import annotations

import json
import logging
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from auditoria.middleware import get_client_ip, resolver_ip_cliente

from . import ai
from .services.configuracion_ia import (
    ROLES_IA_OPCIONES,
    catalogo_modelos_disponibles,
    obtener_configuracion_ia,
    obtener_metricas_uso_ia,
    refrescar_catalogo_modelos,
    guardar_configuracion_ia,
    validar_modelo_id,
)

logger = logging.getLogger(__name__)

VALOR_MODELO_CUSTOM = '__custom__'


class ConfiguracionIAForm(forms.Form):
    """Formulario validado para administrar modelos, módulos, cuotas y privacidad IA."""

    ia_habilitada = forms.BooleanField(required=False)
    resumen_habilitado = forms.BooleanField(required=False)
    asesor_dpr_habilitado = forms.BooleanField(required=False)
    asesor_contexto_habilitado = forms.BooleanField(required=False)
    briefing_direccion_habilitado = forms.BooleanField(required=False)
    chat_asesor_habilitado = forms.BooleanField(required=False)

    modelo_principal = forms.ChoiceField(choices=(), required=True)
    modelo_principal_custom = forms.CharField(max_length=100, required=False)

    modelo_fallback = forms.ChoiceField(choices=(), required=False)
    modelo_fallback_custom = forms.CharField(max_length=100, required=False)

    modelo_avanzado = forms.ChoiceField(choices=(), required=False)
    modelo_avanzado_custom = forms.CharField(max_length=100, required=False)

    temperatura = forms.DecimalField(
        min_value=Decimal('0.00'),
        max_value=Decimal('0.50'),
        max_digits=3,
        decimal_places=2,
    )
    max_tokens = forms.IntegerField(min_value=512, max_value=16384)
    reintentos = forms.IntegerField(min_value=1, max_value=6)
    max_mb_archivo = forms.IntegerField(min_value=1, max_value=50)

    cuota_trabajador = forms.IntegerField(min_value=0, max_value=10000)
    cuota_coordinador = forms.IntegerField(min_value=0, max_value=10000)
    cuota_jefe = forms.IntegerField(min_value=0, max_value=10000)
    cuota_estrategico = forms.IntegerField(min_value=0, max_value=10000)
    cuota_administrador = forms.IntegerField(min_value=0, max_value=10000)
    tope_global_diario = forms.IntegerField(min_value=0, max_value=100000)

    roles_chat_permitidos = forms.MultipleChoiceField(
        choices=ROLES_IA_OPCIONES,
        required=False,
    )
    permitir_confidencial = forms.BooleanField(required=False)
    contexto_institucional = forms.CharField(
        required=False,
        max_length=1500,
        widget=forms.Textarea(attrs={'rows': 4}),
    )

    def __init__(self, *args, modelos_catalogo=None, **kwargs):
        super().__init__(*args, **kwargs)
        catalogo = modelos_catalogo or catalogo_modelos_disponibles()
        opciones_base = [(m['id'], m['etiqueta']) for m in catalogo]
        opcion_custom = [(VALOR_MODELO_CUSTOM, 'Otro (escribir ID manualmente)')]

        self.fields['modelo_principal'].choices = opciones_base + opcion_custom
        self.fields['modelo_fallback'].choices = (
            [('', 'Sin modelo de respaldo')] + opciones_base + opcion_custom
        )
        self.fields['modelo_avanzado'].choices = (
            [('', 'Usar el mismo modelo principal')] + opciones_base + opcion_custom
        )

    def _resolver_modelo(self, campo: str, *, permitir_vacio: bool) -> str:
        seleccionado = (self.cleaned_data.get(campo) or '').strip()
        custom = (self.cleaned_data.get(f'{campo}_custom') or '').strip()
        if seleccionado == VALOR_MODELO_CUSTOM:
            objetivo = custom
        else:
            objetivo = seleccionado

        valido, msg_error = validar_modelo_id(objetivo, permitir_vacio=permitir_vacio)
        if not valido:
            destino = f'{campo}_custom' if seleccionado == VALOR_MODELO_CUSTOM else campo
            self.add_error(destino, msg_error)
            return ''
        return objetivo

    def clean(self):
        cleaned = super().clean()
        if cleaned is None:
            return {}

        cleaned['modelo_principal_final'] = self._resolver_modelo(
            'modelo_principal', permitir_vacio=False,
        )
        cleaned['modelo_fallback_final'] = self._resolver_modelo(
            'modelo_fallback', permitir_vacio=True,
        )
        cleaned['modelo_avanzado_final'] = self._resolver_modelo(
            'modelo_avanzado', permitir_vacio=True,
        )

        if (
            cleaned.get('modelo_principal_final')
            and cleaned.get('modelo_fallback_final')
            and cleaned['modelo_principal_final'] == cleaned['modelo_fallback_final']
        ):
            self.add_error(
                'modelo_fallback',
                'El modelo fallback debe ser distinto al modelo principal (o dejarse vacío).',
            )
        return cleaned

    def to_service_dict(self) -> dict:
        data = self.cleaned_data
        return {
            'ia_habilitada': bool(data.get('ia_habilitada')),
            'resumen_habilitado': bool(data.get('resumen_habilitado')),
            'asesor_dpr_habilitado': bool(data.get('asesor_dpr_habilitado')),
            'asesor_contexto_habilitado': bool(data.get('asesor_contexto_habilitado')),
            'briefing_direccion_habilitado': bool(data.get('briefing_direccion_habilitado')),
            'chat_asesor_habilitado': bool(data.get('chat_asesor_habilitado')),
            'modelo_principal': data['modelo_principal_final'],
            'modelo_fallback': data['modelo_fallback_final'],
            'modelo_avanzado': data['modelo_avanzado_final'],
            'temperatura': data['temperatura'],
            'max_tokens': data['max_tokens'],
            'reintentos': data['reintentos'],
            'max_mb_archivo': data['max_mb_archivo'],
            'cuota_trabajador': data['cuota_trabajador'],
            'cuota_coordinador': data['cuota_coordinador'],
            'cuota_jefe': data['cuota_jefe'],
            'cuota_estrategico': data['cuota_estrategico'],
            'cuota_administrador': data['cuota_administrador'],
            'tope_global_diario': data['tope_global_diario'],
            'roles_chat_permitidos': list(data.get('roles_chat_permitidos') or []),
            'permitir_confidencial': bool(data.get('permitir_confidencial')),
            'contexto_institucional': (data.get('contexto_institucional') or '').strip(),
        }


def _es_admin(usuario) -> bool:
    perfil = getattr(usuario, 'perfil', None)
    return bool(perfil and perfil.es_administrador)


def _auditar_evento_ia(request, *, accion: str, mensaje: str, detalles=None, exitoso=True):
    try:
        from auditoria.services import registrar_log_iso

        registrar_log_iso(
            usuario=request.user,
            accion_tipo=accion,
            accion_categoria='inteligencia_artificial',
            recurso_tipo='configuracion_ia',
            recurso_id='1',
            recurso_codigo='IA-CFG',
            recurso_nombre='Configuración de Inteligencia Artificial',
            detalles=detalles or {},
            resultado_exitoso=exitoso,
            resultado_mensaje=mensaje,
            ip_address=get_client_ip() or resolver_ip_cliente(request),
            user_agent=request.META.get('HTTP_USER_AGENT', ''),
        )
    except Exception as exc:  # noqa: BLE001 - auditoría nunca rompe petición
        logger.error('Auditoría %s: %s', accion, exc)


def _initial_desde_cfg(cfg) -> dict:
    return {
        'ia_habilitada': cfg.ia_habilitada,
        'resumen_habilitado': cfg.resumen_habilitado,
        'asesor_dpr_habilitado': cfg.asesor_dpr_habilitado,
        'asesor_contexto_habilitado': cfg.asesor_contexto_habilitado,
        'briefing_direccion_habilitado': cfg.briefing_direccion_habilitado,
        'chat_asesor_habilitado': cfg.chat_asesor_habilitado,
        'modelo_principal': cfg.modelo_principal,
        'modelo_fallback': cfg.modelo_fallback,
        'modelo_avanzado': cfg.modelo_avanzado,
        'temperatura': cfg.temperatura,
        'max_tokens': cfg.max_tokens,
        'reintentos': cfg.reintentos,
        'max_mb_archivo': cfg.max_mb_archivo,
        'cuota_trabajador': cfg.cuota_trabajador,
        'cuota_coordinador': cfg.cuota_coordinador,
        'cuota_jefe': cfg.cuota_jefe,
        'cuota_estrategico': cfg.cuota_estrategico,
        'cuota_administrador': cfg.cuota_administrador,
        'tope_global_diario': cfg.tope_global_diario,
        'roles_chat_permitidos': list(cfg.roles_chat_permitidos),
        'permitir_confidencial': cfg.permitir_confidencial,
        'contexto_institucional': cfg.contexto_institucional,
    }


@login_required(login_url='/login/')
def configuracion_ia(request):
    """Panel administrativo de configuración, modelos y cuotas de IA."""
    if not _es_admin(request.user):
        messages.error(request, 'Solo los administradores pueden configurar la IA del sistema.')
        return redirect('documentos:configuracion')

    cfg = obtener_configuracion_ia()
    catalogo = catalogo_modelos_disponibles(cfg)

    if request.method == 'POST':
        form = ConfiguracionIAForm(request.POST, modelos_catalogo=catalogo)
        if form.is_valid():
            _, diff = guardar_configuracion_ia(form.to_service_dict(), request.user)
            _auditar_evento_ia(
                request,
                accion='configurar_ia',
                mensaje='Configuración de IA actualizada desde el panel de administración',
                detalles={'cambios': diff},
            )
            messages.success(request, 'Configuración de Inteligencia Artificial guardada correctamente.')
            return redirect('documentos:configuracion_ia')
        messages.error(request, 'Revisa los campos marcados antes de guardar la configuración de IA.')
    else:
        form = ConfiguracionIAForm(initial=_initial_desde_cfg(cfg), modelos_catalogo=catalogo)

    estado = ai.estado_configuracion()
    metricas = obtener_metricas_uso_ia(cfg)
    return render(request, 'documentos/configuracion/ia_config.html', {
        'cfg': cfg,
        'estado': estado,
        'catalogo_modelos': catalogo,
        'metricas': metricas,
        'roles_opciones': ROLES_IA_OPCIONES,
        'form': form,
        'valor_custom': VALOR_MODELO_CUSTOM,
    })


@login_required(login_url='/login/')
@require_POST
def api_ia_probar_conexion(request):
    """Prueba la conexión con Gemini usando el modelo indicado (solo administradores)."""
    if not _es_admin(request.user):
        return JsonResponse({'ok': False, 'error': 'Solo administradores pueden probar la IA.'}, status=403)

    modelo = None
    if 'application/json' in (request.content_type or '').lower() and request.body:
        try:
            body = json.loads(request.body.decode('utf-8'))
            if isinstance(body, dict):
                modelo = body.get('modelo')
        except (ValueError, UnicodeDecodeError):
            modelo = None
    else:
        modelo = request.POST.get('modelo')

    resultado = ai.probar_conexion(modelo=modelo)
    _auditar_evento_ia(
        request,
        accion='probar_conexion_ia',
        mensaje=f"Prueba de conexión IA ({resultado.get('modelo') or 'default'})",
        detalles={'modelo': resultado.get('modelo', ''), 'ms': resultado.get('ms', 0)},
        exitoso=bool(resultado.get('ok')),
    )
    status_code = 200 if resultado.get('ok') else 400
    return JsonResponse(resultado, status=status_code)


@login_required(login_url='/login/')
@require_POST
def api_ia_actualizar_modelos(request):
    """Consulta Gemini para actualizar y cachear modelos de texto compatibles."""
    if not _es_admin(request.user):
        return JsonResponse(
            {'ok': False, 'error': 'Solo administradores pueden actualizar el catálogo.'},
            status=403,
        )

    resultado = refrescar_catalogo_modelos(request.user)
    _auditar_evento_ia(
        request,
        accion='actualizar_modelos_ia',
        mensaje='Actualización de catálogo de modelos Gemini desde API',
        detalles={'total_compatibles': len(resultado.get('modelos') or [])},
        exitoso=bool(resultado.get('ok')),
    )
    status_code = 200 if resultado.get('ok') else 400
    return JsonResponse(resultado, status=status_code)
