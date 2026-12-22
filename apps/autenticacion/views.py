import logging
import json
from django.shortcuts import get_object_or_404, render, redirect
from django.core.exceptions import PermissionDenied
from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.contrib.auth.models import User
from django.core.cache import cache
from django.http import JsonResponse
from django.utils import timezone
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q, Count
from .models import PerfilUsuario, Notificacion
from .services.jefaturas import activar_jefatura_departamento
from documentos.models import (
    Documento, SolicitudDescarga,
    VersionDocumento, AsignacionDocumento, Departamento, TipoDocumento
)
from documentos.services.vigencia import calcular_conteos_vigencia
from auditoria.services import obtener_logs
from auditoria.middleware import resolver_ip_cliente

logger = logging.getLogger('django_auth_ldap')

# Rate-limiting de intentos de login fallidos (mitiga fuerza bruta).
# Los valores viven en settings (por entorno); ver nota ahí sobre lockout de AD.
LOGIN_MAX_INTENTOS = getattr(settings, 'LOGIN_MAX_INTENTOS', 3)
LOGIN_BLOQUEO_SEGUNDOS = getattr(settings, 'LOGIN_BLOQUEO_SEGUNDOS', 300)
MENSAJE_CREDENCIALES = 'Usuario o contraseña incorrectos.'


def _ctx_login(extra=None):
    """
    Contexto base del login.

    Siempre expone la versión vigente de los Términos (settings.TERMINOS_VERSION)
    para que la plantilla pueda mostrarla en el modal.
    """
    ctx = {'terminos_version': settings.TERMINOS_VERSION}
    if extra:
        ctx.update(extra)
    return ctx



def _login_throttle_key(ip, username):
    # La IP la resuelve resolver_ip_cliente (X-Forwarded-For tras proxy de
    # confianza), NO REMOTE_ADDR crudo: detrás de un hosting/CDN/balanceador
    # REMOTE_ADDR es el proxy para todos y el throttle colapsaría a "por usuario",
    # permitiendo account-lockout DoS y una atribución por IP incorrecta.
    return f'login_fail::{ip or "sin-ip"}::{(username or "").lower()}'


# El throttle vive en la caché (Redis). Si Redis se cae o hay un pico de red,
# estas operaciones lanzarían ConnectionError y romperían el login con un 500,
# dejando la puerta de entrada inaccesible. Se degradan con gracia (fail-open):
# se registra un warning y el rate-limiting se omite, pero NUNCA se tumba el
# acceso. Perder el throttle en una caída puntual es un mal menor frente a
# dejar fuera a todos los usuarios (escenario multi-local con hosting).
def _cache_get_seguro(clave, por_defecto):
    try:
        return cache.get(clave, por_defecto)
    except Exception as exc:
        logger.warning(
            "Cache de throttle no disponible al leer (%s); se omite el "
            "rate-limiting de login (fail-open).", exc
        )
        return por_defecto


def _cache_set_seguro(clave, valor, timeout):
    try:
        cache.set(clave, valor, timeout)
    except Exception as exc:
        logger.warning(
            "Cache de throttle no disponible al escribir (%s); el intento "
            "fallido no queda contabilizado.", exc
        )


def _cache_delete_seguro(clave):
    try:
        cache.delete(clave)
    except Exception as exc:
        logger.warning(
            "Cache de throttle no disponible al limpiar (%s); se ignora.", exc
        )


def portada_view(request):
    """Portada institucional en `/` para visitantes no autenticados.

    Si el usuario ya tiene sesión iniciada, redirige directamente a `/inicio/`.
    No expone datos privados de documentos ni de usuarios.
    """
    if request.user.is_authenticated:
        return redirect('autenticacion:dashboard')

    from documentos.services.configuracion_acceso import (
        MODULOS_SISTEMA,
        obtener_configuracion_acceso,
    )
    from documentos.services.configuracion_ia import obtener_configuracion_ia

    cfg_acceso = obtener_configuracion_acceso()
    cfg_ia = obtener_configuracion_ia()
    ia_habilitada = bool(cfg_ia.ia_habilitada)

    fases_sgc = []
    if cfg_acceso.modulo_dpr:
        fases_sgc.append({
            'id': 'dpr',
            'titulo': 'Descripciones de Procesos (SGC-FOR-017)',
            'descripcion': (
                'Documenta entradas, actividades, flujograma de secuencia, cargos '
                'participantes y riesgos del proceso con generación directa a PDF.'
            ),
            'es_fase_ia': False,
        })
    if cfg_acceso.modulo_indicadores:
        fases_sgc.append({
            'id': 'indicadores',
            'titulo': 'Indicadores de Gestión',
            'descripcion': (
                'Define fórmulas normalizadas, metas cuantitativas y frecuencia de '
                'medición vinculadas de forma trazable con cada proceso del departamento.'
            ),
            'es_fase_ia': False,
        })
    if cfg_acceso.modulo_contexto:
        fases_sgc.append({
            'id': 'contexto',
            'titulo': 'Contexto Estratégico Anual',
            'descripcion': (
                'Consolida factores FODA, riesgos, oportunidades y planes de acción '
                'desde los procesos vigentes hacia el análisis de Gerencia General.'
            ),
            'es_fase_ia': False,
        })
    if ia_habilitada:
        fases_sgc.append({
            'id': 'asesor_ia',
            'titulo': 'Asesor IA ISO 9001',
            'descripcion': (
                'Revisa brechas normativas, coherencia entre objetivos e indicadores '
                'y prepara insumos para la Revisión por la Dirección (cláusula 9.3).'
            ),
            'es_fase_ia': True,
        })

    modulos_disponibles = []
    for mod in MODULOS_SISTEMA:
        if getattr(cfg_acceso, mod['campo'], False):
            modulos_disponibles.append({
                'clave': mod['clave'],
                'titulo': mod['titulo'],
                'descripcion': mod['descripcion'],
            })
    if ia_habilitada:
        modulos_disponibles.append({
            'clave': 'asesor_ia',
            'titulo': 'Asesor IA ISO 9001',
            'descripcion': (
                'Asistencia contextual por rol sobre DPR, Contexto Anual y '
                'Briefing de Revisión por la Dirección (cláusula 9.3).'
            ),
        })

    return render(
        request,
        'autenticacion/portada.html',
        {
            'fases_sgc': fases_sgc,
            'modulos_disponibles': modulos_disponibles,
            'es_piloto': cfg_acceso.es_piloto_restringido,
            'mensaje_etapa': cfg_acceso.mensaje_acceso_restringido,
            'ia_habilitada': ia_habilitada,
            'anio_actual': timezone.localdate().year,
        },
    )


def login_view(request):
    """
    Vista de login con autenticación LDAP.

    - GET: Muestra el formulario de login
    - POST: Intenta autenticar contra Active Directory
        - Si es exitoso: crea sesión y redirige al dashboard
        - Si falla: retorna error a la plantilla
    """
    if request.user.is_authenticated:
        return redirect('autenticacion:dashboard')

    error = None
    terminos_aceptados = False

    if request.method == 'POST':
        username = request.POST.get('usuario', '').strip()
        password = request.POST.get('password', '')
        remember = request.POST.get('remember') == 'on'
        terms = request.POST.get('terms')

        if not username or not password:
            error = 'Debes ingresar usuario y contraseña.'
        else:
            ip_cliente = resolver_ip_cliente(request) or 'sin-ip'
            throttle_key = _login_throttle_key(ip_cliente, username)
            intentos = _cache_get_seguro(throttle_key, 0)
            if intentos >= LOGIN_MAX_INTENTOS:
                logger.warning(
                    f"Login bloqueado por exceso de intentos: {username} "
                    f"desde {ip_cliente}"
                )
                error = (
                    'Demasiados intentos fallidos. '
                    'Espera unos minutos antes de volver a intentar.'
                )
                return render(
                    request,
                    'registration/login.html',
                    _ctx_login({'error': error}),
                )

            user = authenticate(request, username=username, password=password)

            if user is not None:
                _cache_delete_seguro(throttle_key)
                backend = getattr(user, 'backend', '')
                if backend.endswith('ModelBackend'):
                    # Autenticación local SIN LDAP: cuenta "break-glass".
                    # Se registra con prominencia para auditoría.
                    logger.warning(
                        f"LOGIN BREAK-GLASS vía ModelBackend (sin LDAP): "
                        f"{username} desde {ip_cliente}"
                    )
                # Verificar perfil
                version_terminos_pendiente = False
                try:
                    perfil = user.perfil
                    # Los términos sólo cuentan como aceptados si la versión
                    # aceptada coincide con la vigente (TERMINOS_VERSION):
                    # si cambió el texto, hay que volver a aceptarlos.
                    terminos_aceptados = (
                        perfil.acepto_terminos
                        and perfil.terminos_version == settings.TERMINOS_VERSION
                    )
                    version_terminos_pendiente = (
                        perfil.acepto_terminos
                        and perfil.terminos_version != settings.TERMINOS_VERSION
                    )
                    logger.info(f"Perfil encontrado para {username}: grupo={perfil.grupo_ldap}, tiene_acceso={perfil.tiene_acceso}")
                    if not perfil.tiene_acceso:
                        error = 'Tu usuario no tiene permisos para acceder a este sistema.'
                        logger.warning(
                            f"Usuario {username} autenticado pero sin grupo válido: {perfil.grupo_ldap}"
                        )
                        return render(
                            request,
                            'registration/login.html',
                            _ctx_login({'error': error}),
                        )
                except PerfilUsuario.DoesNotExist:
                    logger.info(f"Usuario {username} sin perfil LDAP, permitiendo acceso")

                from documentos.services.configuracion_acceso import (
                    obtener_configuracion_acceso,
                    usuario_tiene_acceso_sistema,
                )

                if not usuario_tiene_acceso_sistema(user):
                    cfg_acc = obtener_configuracion_acceso()
                    logger.warning(
                        "Acceso denegado por Control de Acceso (%s) para %s desde %s",
                        cfg_acc.roles_acceso_permitidos,
                        username,
                        ip_cliente,
                    )
                    return render(
                        request,
                        'registration/login.html',
                        _ctx_login({'error': cfg_acc.mensaje_acceso_restringido}),
                    )

                # Validar aceptación de términos (server-side)
                if terms != 'on':
                    if version_terminos_pendiente:
                        error = (
                            'Se actualizaron los Términos y Condiciones '
                            f'(versión {settings.TERMINOS_VERSION}). '
                            'Debes aceptarlos para continuar.'
                        )
                    else:
                        error = 'Debes aceptar los Términos y Condiciones para continuar.'
                    return render(
                        request,
                        'registration/login.html',
                        _ctx_login({
                            'error': error,
                            'terminos_aceptados': terminos_aceptados,
                        }),
                    )

                # Login exitoso
                login(request, user)

                # Guardar aceptación de términos en el perfil, registrando la
                # versión aceptada (auditoría de consentimiento).
                try:
                    perfil = user.perfil
                    if (not perfil.acepto_terminos
                            or perfil.terminos_version != settings.TERMINOS_VERSION):
                        perfil.acepto_terminos = True
                        perfil.fecha_acepto_terminos = timezone.now()
                        perfil.terminos_version = settings.TERMINOS_VERSION
                        perfil.save(update_fields=[
                            'acepto_terminos',
                            'fecha_acepto_terminos',
                            'terminos_version',
                        ])
                except PerfilUsuario.DoesNotExist:
                    pass

                if not remember:
                    request.session.set_expiry(0)

                logger.info(f"Login exitoso: {username}")
                return redirect('autenticacion:dashboard')
            else:
                error = MENSAJE_CREDENCIALES
                _cache_set_seguro(throttle_key, intentos + 1, LOGIN_BLOQUEO_SEGUNDOS)
                logger.warning(f"Login fallido: {username} (intento {intentos + 1})")

    return render(request, 'registration/login.html', _ctx_login({'error': error}))


@require_POST
def logout_view(request):
    """
    Cierra la sesión del usuario y redirige al login.

    Solo acepta POST: un logout por GET permitiría logout-CSRF (cerrar la
    sesión de un usuario con solo cargar una imagen/enlace).
    """
    from .services.presencia import limpiar_presencia

    username = request.user.username if request.user.is_authenticated else 'desconocido'
    if request.user.is_authenticated:
        limpiar_presencia(request.user.id)
    logout(request)
    logger.info(f"Logout: {username}")
    return redirect('autenticacion:login')


def _requiere_aviso_cedula(user, perfil) -> bool:
    """True si debe mostrarse el recordatorio de cédula faltante al usuario.

    Exime solo a cuentas técnicas sin perfil o superusuarios de Django.
    Los administradores de POLIDOC no son bloqueados por el middleware,
    pero sí ven el recordatorio no bloqueante hasta registrar su cédula.
    """
    if perfil is None or user.is_superuser:
        return False
    return not (perfil.cedula_identidad or '').strip()


@login_required(login_url='/login/')
def dashboard_view(request):
    """Vista para el panel principal con 3 diseños configurables desde Mi Perfil."""
    from .services.dashboard import construir_contexto_dashboard

    perfil = getattr(request.user, 'perfil', None)
    context = construir_contexto_dashboard(
        request.user,
        perfil,
        sin_cedula=_requiere_aviso_cedula(request.user, perfil),
    )
    return render(request, 'dashboard.html', context)


@login_required(login_url='/login/')
def documento_lista_view(request):
    """Vista para la lista de documentos (requiere autenticación)."""
    return render(request, 'documentos/lista.html')



def _nombres_distintos(user, datos):
    """True si RRHH trae un nombre/apellido distinto al de la cuenta."""
    def _norm(valor):
        return (valor or '').strip().lower()

    nombre = _norm(datos.get('nombre'))
    apellido = _norm(datos.get('apellido'))
    return bool(
        (_norm(user.first_name) and _norm(user.first_name) != nombre)
        or (_norm(user.last_name) and _norm(user.last_name) != apellido)
    )


def _auditar_cedula(request, perfil, anterior, nuevo, origen, mensaje=''):
    """Audita el cambio de cédula sin guardar PII completa (ISO 15489)."""
    try:
        from auditoria.services import registrar_log_iso

        from .services.rrhh_sync import enmascarar_cedula

        registrar_log_iso(
            usuario=request.user,
            accion_tipo='edicion',
            accion_categoria='usuario',
            recurso_tipo='usuario',
            recurso_id=perfil.pk,
            recurso_nombre=perfil.usuario.username,
            estado_anterior=enmascarar_cedula(anterior),
            estado_posterior=enmascarar_cedula(nuevo),
            detalles={
                'campo': 'cedula_identidad',
                'origen': origen,
                'cargo': perfil.cargo,
                'departamento_rrhh': perfil.departamento_rrhh,
                'cedula_verificada': perfil.cedula_verificada_rrhh,
            },
            resultado_mensaje=mensaje or 'Cédula actualizada',
        )
    except Exception:  # noqa: BLE001 - la auditoría no rompe el flujo
        logger.warning('No se pudo auditar el cambio de cédula', exc_info=True)


def _auditar_consulta_cedula(request, cedula, encontrado):
    """Registra el acceso a datos de RRHH por cédula (trazabilidad de PII)."""
    try:
        from auditoria.services import registrar_log_iso

        from .services.rrhh_sync import enmascarar_cedula

        registrar_log_iso(
            usuario=request.user,
            accion_tipo='consulta',
            accion_categoria='usuario',
            recurso_tipo='usuario',
            recurso_nombre=request.user.username,
            detalles={
                'consulta': 'cedula_rrhh',
                'cedula_ultimos4': enmascarar_cedula(cedula)[-4:],
                'encontrado': encontrado,
            },
            resultado_mensaje=(
                'Consulta de cédula en RRHH: encontrada' if encontrado
                else 'Consulta de cédula en RRHH: no encontrada'
            ),
        )
    except Exception:  # noqa: BLE001
        logger.warning('No se pudo auditar la consulta de cédula', exc_info=True)


def _guardar_cedula(request, perfil, cedula, datos, verificado):
    """Guarda la cédula y, si hay datos, cargo/departamento/nombres."""
    anterior = perfil.cedula_identidad
    perfil.cedula_identidad = cedula
    perfil.cedula_verificada_rrhh = bool(verificado)
    if datos:
        perfil.cargo = datos.get('cargo', '')
        perfil.departamento_rrhh = datos.get('departamento', '')
        perfil.ultimo_sync_rrhh = timezone.now()
        cambios = []
        if datos.get('nombre'):
            request.user.first_name = datos['nombre']
            cambios.append('first_name')
        if datos.get('apellido'):
            request.user.last_name = datos['apellido']
            cambios.append('last_name')
        if cambios:
            request.user.save(update_fields=cambios)
    perfil.save(update_fields=[
        'cedula_identidad', 'cedula_verificada_rrhh', 'cargo',
        'departamento_rrhh', 'ultimo_sync_rrhh',
    ])
    _auditar_cedula(request, perfil, anterior, cedula, 'autoservicio')


def _confirmar_cedula(request, perfil):
    """Paso 2: confirma la cédula pendiente guardada en sesión."""
    from django.contrib import messages

    from .services.rrhh_sync import validar_y_limpiar_cedula

    request.session['perfil_tab_activo'] = 'cedula'
    pendiente = request.session.pop('cedula_pendiente_rrhh', None)
    if not pendiente:
        messages.error(
            request,
            'La verificación expiró. Vuelve a ingresar tu cédula.',
        )
        return redirect('autenticacion:perfil')

    try:
        cedula = validar_y_limpiar_cedula(pendiente.get('cedula', ''))
    except ValueError:
        messages.error(request, 'La cédula de la verificación no es válida.')
        return redirect('autenticacion:perfil')

    if (
        PerfilUsuario.objects
        .filter(cedula_identidad=cedula)
        .exclude(pk=perfil.pk)
        .exists()
    ):
        messages.error(
            request, 'Esa cédula ya está registrada por otro usuario.',
        )
        return redirect('autenticacion:perfil')

    _guardar_cedula(
        request, perfil, cedula,
        {
            'nombre': pendiente.get('nombre', ''),
            'apellido': pendiente.get('apellido', ''),
            'cargo': pendiente.get('cargo', ''),
            'departamento': pendiente.get('departamento', ''),
        },
        verificado=True,
    )
    messages.success(
        request, 'Cédula verificada y guardada correctamente.',
    )
    return redirect('autenticacion:perfil')


@login_required(login_url='/login/')
def perfil_usuario(request):
    """Ver y editar perfil del usuario, incluida la cédula verificada en RRHH."""
    from django.contrib import messages

    from .forms import (
        CedulaForm,
        EditarPerfilForm,
        FotoPerfilForm,
        PreferenciasSidebarForm,
    )
    from .services.rrhh_sync import (
        RRHHConexionError, consultar_empleado_por_cedula, rrhh_habilitado,
    )
    from .services.sidebar_nav import (
        ESTILOS_CONTEXTO,
        ESTILOS_DASHBOARD,
        ESTILOS_PERFIL,
        ESTILOS_SIDEBAR,
        OPCIONES_ACORDEON,
        PERFIL_ESTILOS_VALIDOS,
    )

    perfil, _ = PerfilUsuario.objects.get_or_create(
        usuario=request.user,
        defaults={
            'rol': 'administrador' if request.user.is_superuser else 'trabajador',
        },
    )
    form = EditarPerfilForm(instance=perfil)
    cedula_form = CedulaForm(instance=perfil)
    sidebar_form = PreferenciasSidebarForm(instance=perfil)
    cedula_pendiente = request.session.get('cedula_pendiente_rrhh')
    tab_forzado = ''

    if request.method == 'POST':
        accion = request.POST.get('accion', '')

        if accion == 'cancelar_cedula':
            request.session.pop('cedula_pendiente_rrhh', None)
            request.session['perfil_tab_activo'] = 'cedula'
            messages.info(request, 'Verificación de cédula cancelada.')
            return redirect('autenticacion:perfil')

        if accion == 'confirmar_cedula':
            return _confirmar_cedula(request, perfil)

        if accion == 'guardar_foto':
            anterior_storage = perfil.foto_perfil.storage if perfil.foto_perfil else None
            anterior_nombre = perfil.foto_perfil.name if perfil.foto_perfil else ''
            foto_form = FotoPerfilForm(request.POST, request.FILES, instance=perfil)
            if 'foto_perfil' not in request.FILES:
                messages.warning(request, 'Selecciona una imagen para actualizar tu foto.')
            elif foto_form.is_valid():
                foto_form.save()
                actual_nombre = perfil.foto_perfil.name if perfil.foto_perfil else ''
                if (
                    anterior_nombre
                    and anterior_nombre != actual_nombre
                    and anterior_storage
                    and anterior_storage.exists(anterior_nombre)
                ):
                    anterior_storage.delete(anterior_nombre)
                messages.success(request, 'Foto de perfil actualizada correctamente.')
            else:
                error_msg = next(
                    iter(foto_form.errors.get('foto_perfil', [])),
                    'No se pudo actualizar la foto de perfil.',
                )
                messages.error(request, error_msg)
            return redirect('autenticacion:perfil')

        if accion == 'guardar_sidebar':
            sidebar_form = PreferenciasSidebarForm(request.POST, instance=perfil)
            if sidebar_form.is_valid():
                sidebar_form.save()
                request.session['perfil_tab_activo'] = 'preferencias'
                messages.success(
                    request, 'Preferencias de interfaz y menú lateral guardadas.',
                )
                return redirect('autenticacion:perfil')
            tab_forzado = 'preferencias'
        elif accion == 'buscar_cedula':
            tab_forzado = 'cedula'
            cedula_form = CedulaForm(request.POST, instance=perfil)
            if cedula_form.fields['cedula_identidad'].disabled:
                request.session['perfil_tab_activo'] = 'cedula'
                messages.info(
                    request,
                    'Tu cédula ya está verificada; solo un administrador '
                    'puede modificarla.',
                )
                return redirect('autenticacion:perfil')
            request.session.pop('cedula_pendiente_rrhh', None)
            cedula_pendiente = None
            if cedula_form.is_valid():
                cedula = cedula_form.cleaned_data['cedula_identidad']
                if not rrhh_habilitado():
                    _guardar_cedula(
                        request, perfil, cedula, {}, verificado=False,
                    )
                    request.session['perfil_tab_activo'] = 'cedula'
                    messages.success(
                        request,
                        'Cédula registrada (RRHH no configurado).',
                    )
                    return redirect('autenticacion:perfil')
                try:
                    datos = consultar_empleado_por_cedula(cedula)
                except RRHHConexionError:
                    _guardar_cedula(
                        request, perfil, cedula, {}, verificado=False,
                    )
                    request.session['perfil_tab_activo'] = 'cedula'
                    messages.warning(
                        request,
                        'Cédula guardada. No se pudo validar contra RRHH en '
                        'este momento; se verificará automáticamente luego.',
                    )
                    return redirect('autenticacion:perfil')

                if datos is None:
                    _auditar_consulta_cedula(
                        request, cedula, encontrado=False,
                    )
                    cedula_form.add_error(
                        'cedula_identidad',
                        'No encontramos esa cédula en RRHH. '
                        'Verifica los dígitos.',
                    )
                else:
                    _auditar_consulta_cedula(
                        request, cedula, encontrado=True,
                    )
                    cedula_pendiente = {
                        'cedula': cedula,
                        'nombre': datos['nombre'],
                        'apellido': datos['apellido'],
                        'cargo': datos['cargo'],
                        'departamento': datos['departamento'],
                        'alerta': _nombres_distintos(request.user, datos),
                    }
                    request.session['cedula_pendiente_rrhh'] = (
                        cedula_pendiente
                    )
        else:
            anterior_storage = perfil.foto_perfil.storage if perfil.foto_perfil else None
            anterior_nombre = perfil.foto_perfil.name if perfil.foto_perfil else ''
            form = EditarPerfilForm(
                request.POST, request.FILES, instance=perfil,
            )
            if form.is_valid():
                form.save()
                actual_nombre = perfil.foto_perfil.name if perfil.foto_perfil else ''
                if (
                    'foto_perfil' in request.FILES
                    and anterior_nombre
                    and anterior_nombre != actual_nombre
                    and anterior_storage
                    and anterior_storage.exists(anterior_nombre)
                ):
                    anterior_storage.delete(anterior_nombre)

                request.user.email = form.cleaned_data.get('email') or ''
                request.user.save(update_fields=['email'])
                request.session['perfil_tab_activo'] = 'cuenta'
                messages.success(
                    request, 'Perfil actualizado correctamente.',
                )
                return redirect('autenticacion:perfil')
            tab_forzado = 'cuenta'

    total_docs = Documento.objects.filter(propietario=request.user).count()

    solicitudes_qs = (
        SolicitudDescarga.objects
        .filter(solicitado_por=request.user)
        .select_related('documento', 'documento__departamento')
        .prefetch_related('aprobaciones__aprobador')
    )
    solicitudes_descarga = solicitudes_qs.count()
    # Resumen "Mis solicitudes de descarga": el listado completo vive en
    # documentos:mis_solicitudes, aquí solo se adelantan las 3 más recientes.
    mis_solicitudes_descarga = list(solicitudes_qs[:3])

    asignaciones = AsignacionDocumento.objects.filter(
        coordinador=request.user,
        activa=True
    ).count()

    perfil_estilo = (
        perfil.perfil_estilo
        if perfil.perfil_estilo in PERFIL_ESTILOS_VALIDOS
        else 'hero_tabs'
    )
    tab_activo = (
        tab_forzado
        or ('cedula' if cedula_pendiente else '')
        or request.session.pop('perfil_tab_activo', '')
        or 'cuenta'
    )
    if tab_activo == 'cedula' and perfil_estilo in ('hero_tabs', 'minimal'):
        tab_activo = 'cuenta'
    elif tab_activo == 'actividad' and perfil_estilo == 'minimal':
        tab_activo = 'cuenta'

    from documentos.services.firmas import obtener_credencial

    return render(request, 'autenticacion/perfil.html', {
        'form': form,
        'cedula_form': cedula_form,
        'sidebar_form': sidebar_form,
        'sidebar_estilos_meta': ESTILOS_SIDEBAR,
        'sidebar_acordeon_meta': OPCIONES_ACORDEON,
        'perfil_estilo': perfil_estilo,
        'perfil_estilos_meta': ESTILOS_PERFIL,
        'dashboard_estilos_meta': ESTILOS_DASHBOARD,
        'contexto_estilos_meta': ESTILOS_CONTEXTO,
        'tab_activo': tab_activo,
        'cedula_pendiente': cedula_pendiente,
        'cedula_bloqueada': cedula_form.fields['cedula_identidad'].disabled,
        'perfil': perfil,
        'cargo_mostrado': perfil.cargo_efectivo,
        'cargo_es_rrhh': bool(perfil.cargo_rrhh),
        'sin_cedula': _requiere_aviso_cedula(request.user, perfil),
        'credencial': obtener_credencial(request.user),
        'total_documentos': total_docs,
        'solicitudes_descarga': solicitudes_descarga,
        'mis_solicitudes_descarga': mis_solicitudes_descarga,
        'mas_solicitudes_descarga': solicitudes_descarga > len(mis_solicitudes_descarga),
        'asignaciones': asignaciones,
    })


@login_required(login_url='/login/')
def firmar_pin_perfil(request):
    """Crea o cambia el PIN local de firma electrónica (SES)."""
    from django.contrib import messages

    from documentos.services import firmas

    if request.method != 'POST':
        return redirect('autenticacion:perfil')
    request.session['perfil_tab_activo'] = 'firma'
    try:
        firmas.establecer_pin(
            request.user,
            request.POST.get('pin', ''),
            request.POST.get('pin2', ''),
        )
        messages.success(request, 'PIN de firma guardado correctamente.')
    except firmas.ErrorFirma as exc:
        messages.error(request, str(exc))
    return redirect('autenticacion:perfil')


@login_required(login_url='/login/')
def eliminar_foto_perfil(request):
    """Eliminar foto de perfil del usuario"""
    from django.http import JsonResponse

    if request.method != 'POST':
        return JsonResponse({'ok': False}, status=405)

    perfil = request.user.perfil
    if perfil.foto_perfil:
        # Eliminar archivo del disco
        if perfil.foto_perfil.storage.exists(perfil.foto_perfil.name):
            perfil.foto_perfil.delete(save=False)
        perfil.foto_perfil = None
        perfil.save(update_fields=['foto_perfil'])

    return JsonResponse({'ok': True})


def _es_admin_usuarios(user) -> bool:
    """True si el usuario puede administrar usuarios (admin POLIDOC o superuser)."""
    if user.is_superuser:
        return True
    perfil = getattr(user, 'perfil', None)
    return bool(perfil and perfil.es_administrador)


@login_required(login_url='/login/')
def gestionar_usuarios(request):
    """Gestión de usuarios — solo Administradores"""
    if not _es_admin_usuarios(request.user):
        from django.contrib import messages
        messages.error(request, 'No tienes permisos para acceder a esta sección.')
        return redirect('autenticacion:dashboard')

    buscar = request.GET.get('buscar', '').strip()
    filtro_estado = request.GET.get('estado', '')
    filtro_depto = request.GET.get('departamento', '')

    from .services.presencia import (
        obtener_aviso_mantenimiento,
        obtener_presencia_lote,
        resumen_presencia,
    )

    ids_activos = list(
        User.objects.filter(is_active=True).values_list('id', flat=True)
    )
    presencia_resumen = resumen_presencia(ids_activos)

    usuarios = (
        User.objects
        .select_related('perfil', 'perfil__departamento')
        .order_by('username')
    )

    if buscar:
        usuarios = usuarios.filter(
            Q(username__icontains=buscar) |
            Q(first_name__icontains=buscar) |
            Q(last_name__icontains=buscar) |
            Q(email__icontains=buscar) |
            Q(perfil__cedula_identidad__icontains=buscar) |
            Q(perfil__cargo__icontains=buscar)
        )

    if filtro_estado == 'sin_dept':
        usuarios = usuarios.filter(perfil__departamento__isnull=True)
    elif filtro_estado == 'con_dept':
        usuarios = usuarios.filter(perfil__departamento__isnull=False)
    elif filtro_estado == 'sin_cedula':
        usuarios = usuarios.filter(perfil__cedula_identidad='')
    elif filtro_estado == 'verificada_rrhh':
        usuarios = usuarios.filter(perfil__cedula_verificada_rrhh=True)
    elif filtro_estado == 'conectado':
        usuarios = usuarios.filter(id__in=presencia_resumen['por_estado']['conectado'])
    elif filtro_estado == 'ausente':
        usuarios = usuarios.filter(id__in=presencia_resumen['por_estado']['ausente'])

    if filtro_depto:
        usuarios = usuarios.filter(perfil__departamento__id=filtro_depto)

    paginator = Paginator(usuarios, 20)
    page = request.GET.get('page', 1)
    usuarios_page = paginator.get_page(page)

    presencia_pagina = obtener_presencia_lote([u.id for u in usuarios_page])
    estado_vacio = {
        'estado': 'desconectado',
        'etiqueta': 'Desconectado',
        'seccion': '',
        'hace_minutos': None,
        'en_edicion': False,
    }
    for u in usuarios_page:
        u.presencia = presencia_pagina.get(u.id, estado_vacio)

    from documentos.cache_utils import departamentos_activos

    departamentos = sorted(
        departamentos_activos(),
        key=lambda d: (d.nombre or '').lower(),
    )

    if not buscar and not filtro_estado and not filtro_depto:
        total_usuarios = paginator.count
    else:
        total_usuarios = User.objects.count()
    resumen_perfiles = PerfilUsuario.objects.aggregate(
        sin_departamento=Count('id', filter=Q(departamento__isnull=True)),
        sin_cedula=Count('id', filter=Q(cedula_identidad='')),
    )
    sin_departamento = resumen_perfiles['sin_departamento'] or 0
    sin_cedula_count = resumen_perfiles['sin_cedula'] or 0

    return render(request, 'autenticacion/gestionar_usuarios.html', {
        'usuarios': usuarios_page,
        'departamentos': departamentos,
        'buscar': buscar,
        'filtro_estado': filtro_estado,
        'filtro_depto': filtro_depto,
        'total_usuarios': total_usuarios,
        'sin_departamento': sin_departamento,
        'sin_cedula_count': sin_cedula_count,
        'presencia_resumen': presencia_resumen,
        'aviso_mantenimiento': obtener_aviso_mantenimiento(),
    })


@login_required(login_url='/login/')
@require_POST
def api_mantenimiento_aviso(request):
    """Activa o desactiva el banner global de mantenimiento (solo Admin)."""
    if not _es_admin_usuarios(request.user):
        return JsonResponse({'ok': False, 'error': 'Sin permisos'}, status=403)

    try:
        data = json.loads(request.body or b'{}')
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'JSON inválido'}, status=400)
    if not isinstance(data, dict):
        return JsonResponse({'ok': False, 'error': 'JSON inválido'}, status=400)

    from .services.presencia import (
        activar_aviso_mantenimiento,
        desactivar_aviso_mantenimiento,
    )

    accion_raw = data.get('accion')
    if not isinstance(accion_raw, str):
        return JsonResponse({'ok': False, 'error': 'Acción inválida'}, status=400)
    accion = accion_raw.strip().lower()
    if accion == 'desactivar':
        if not desactivar_aviso_mantenimiento():
            return JsonResponse(
                {'ok': False, 'error': 'No se pudo desactivar el aviso en caché.'},
                status=503,
            )
        return JsonResponse({'ok': True, 'mantenimiento': None})
    if accion == 'activar':
        raw_mensaje = data.get('mensaje')
        if raw_mensaje is not None and not isinstance(raw_mensaje, str):
            return JsonResponse({'ok': False, 'error': 'Mensaje inválido'}, status=400)
        if isinstance(raw_mensaje, str):
            try:
                raw_mensaje.encode('utf-8')
            except UnicodeEncodeError:
                return JsonResponse({'ok': False, 'error': 'Mensaje inválido'}, status=400)
        raw_nivel = data.get('nivel')
        if raw_nivel is not None and not isinstance(raw_nivel, str):
            return JsonResponse({'ok': False, 'error': 'Nivel inválido'}, status=400)
        activado_por = request.user.get_full_name() or request.user.username
        aviso = activar_aviso_mantenimiento(
            raw_mensaje or '',
            minutos_duracion=data.get('minutos', 30),
            nivel=raw_nivel or 'warning',
            activado_por=activado_por,
        )
        if aviso is None:
            return JsonResponse(
                {'ok': False, 'error': 'No se pudo guardar el aviso en caché.'},
                status=503,
            )
        return JsonResponse({'ok': True, 'mantenimiento': aviso})

    return JsonResponse({'ok': False, 'error': 'Acción inválida'}, status=400)


@login_required(login_url='/login/')
def api_presencia_usuarios(request):
    """Devuelve en JSON el estado de presencia en vivo para /usuarios/ (solo Admin)."""
    if request.method != 'GET':
        return JsonResponse({'ok': False, 'error': 'Método no permitido'}, status=405)
    if not _es_admin_usuarios(request.user):
        return JsonResponse({'ok': False, 'error': 'Sin permisos'}, status=403)

    from .services.presencia import obtener_presencia_lote

    ids_activos = list(
        User.objects.filter(is_active=True).values_list('id', flat=True)
    )
    raw_ids = (request.GET.get('ids') or '').strip()
    ids_solicitados = []
    if raw_ids:
        for parte in raw_ids.split(','):
            if len(ids_solicitados) >= 50:
                break
            try:
                uid = int(parte.strip())
            except (TypeError, ValueError):
                continue
            if uid > 0:
                ids_solicitados.append(uid)

    lote = obtener_presencia_lote(set(ids_activos) | set(ids_solicitados))
    conectados = 0
    ausentes = 0
    desconectados = 0
    editando = 0
    for uid in ids_activos:
        info = lote.get(uid)
        if not info or info['estado'] == 'desconectado':
            desconectados += 1
        elif info['estado'] == 'conectado':
            conectados += 1
            if info['en_edicion']:
                editando += 1
        else:
            ausentes += 1
            if info['en_edicion']:
                editando += 1

    usuarios = {str(uid): lote[uid] for uid in ids_solicitados if uid in lote}
    return JsonResponse({
        'ok': True,
        'resumen': {
            'conectados': conectados,
            'ausentes': ausentes,
            'desconectados': desconectados,
            'editando': editando,
        },
        'usuarios': usuarios,
    })


def _parse_json_usuario_admin(request, *, require_perfil: bool = True):
    """Valida POST, permisos de administración, JSON y resuelve usuario/perfil."""
    if request.method != 'POST':
        return None, JsonResponse({'error': 'Método no permitido'}, status=405)

    if not _es_admin_usuarios(request.user):
        return None, JsonResponse({'error': 'Sin permisos'}, status=403)

    try:
        data = json.loads(request.body or b'{}')
    except json.JSONDecodeError:
        return None, JsonResponse({'error': 'JSON inválido'}, status=400)

    if not isinstance(data, dict):
        return None, JsonResponse({'error': 'JSON inválido'}, status=400)

    raw_id = data.get('usuario_id')
    if isinstance(raw_id, bool) or raw_id in (None, ''):
        return None, JsonResponse({'error': 'Faltan campos requeridos'}, status=400)
    try:
        usuario_id = int(raw_id)
    except (TypeError, ValueError):
        return None, JsonResponse({'error': 'usuario_id inválido'}, status=400)

    usuario = User.objects.select_related('perfil').filter(id=usuario_id).first()
    perfil_obj = getattr(usuario, 'perfil', None) if usuario else None
    if usuario is None or (require_perfil and perfil_obj is None):
        return None, JsonResponse({'error': 'Usuario no encontrado'}, status=404)

    return (data, usuario, perfil_obj), None


def _parse_departamento_id(data):
    """Valida ``departamento_id``: ``None``/``''`` para remover o entero 32-bit positivo."""
    raw = data.get('departamento_id')
    if raw is None or raw == '':
        return None, None
    if isinstance(raw, bool):
        return None, JsonResponse({'error': 'departamento_id inválido'}, status=400)
    try:
        dept_id = int(raw)
    except (TypeError, ValueError, OverflowError):
        return None, JsonResponse({'error': 'departamento_id inválido'}, status=400)
    if dept_id <= 0 or dept_id > 2_147_483_647:
        return None, JsonResponse({'error': 'departamento_id inválido'}, status=400)
    return dept_id, None


@login_required(login_url='/login/')
def asignar_departamento_usuario(request):
    """API: Asignar o remover departamento a un usuario (solo Admin)."""
    parsed, error_resp = _parse_json_usuario_admin(request)
    if error_resp is not None:
        return error_resp
    data, usuario, perfil_snap = parsed

    dept_id, err_dept = _parse_departamento_id(data)
    if err_dept is not None:
        return err_dept

    try:
        with transaction.atomic():
            perfil_usuario = (
                PerfilUsuario.objects.select_for_update()
                .select_related('usuario')
                .get(pk=perfil_snap.pk)
            )
            depto_anterior = perfil_usuario.departamento
            ids_a_bloquear = {
                pk for pk in (
                    depto_anterior.pk if depto_anterior else None,
                    dept_id,
                )
                if pk is not None
            }
            deptos_locked = {
                d.pk: d
                for d in (
                    Departamento.objects.select_for_update()
                    .filter(Q(pk__in=ids_a_bloquear) | Q(jefe=usuario))
                    .order_by('pk')
                )
            }

            if dept_id is not None:
                dept = deptos_locked.get(dept_id)
                if dept is None:
                    return JsonResponse({'error': 'Departamento no encontrado'}, status=404)

                if (
                    perfil_usuario.rol == 'jefe_departamento'
                    and dept.jefe_id is not None
                    and dept.jefe_id != usuario.id
                ):
                    jefe_actual = dept.jefe.get_full_name() or dept.jefe.username
                    return JsonResponse(
                        {'error': f'El departamento "{dept.nombre}" ya tiene jefe asignado ({jefe_actual}).'},
                        status=409,
                    )

                if depto_anterior and depto_anterior.pk == dept.pk:
                    if perfil_usuario.rol == 'jefe_departamento' and dept.jefe_id is None:
                        activar_jefatura_departamento(dept, usuario, actor=request.user)
                    if perfil_usuario.departamento_texto != dept.nombre:
                        perfil_usuario.departamento_texto = dept.nombre
                        perfil_usuario.save(update_fields=['departamento_texto'])
                    return JsonResponse({
                        'success': True,
                        'mensaje': f'Departamento "{dept.nombre}" asignado a {usuario.get_full_name() or usuario.username}',
                    })

                # Limpia cualquier jefatura residual distinta del depto_anterior antes de guardar
                # (depto_anterior se limpia tras procesar salida de aprobaciones en el signal).
                excluir_ids = {dept.pk}
                if depto_anterior is not None:
                    excluir_ids.add(depto_anterior.pk)
                Departamento.objects.filter(jefe=usuario).exclude(pk__in=excluir_ids).update(jefe=None)

                perfil_usuario.departamento = dept
                perfil_usuario.departamento_texto = dept.nombre
                perfil_usuario._propagar_error_jefatura = True
                perfil_usuario.save(update_fields=['departamento', 'departamento_texto'])
                return JsonResponse({
                    'success': True,
                    'mensaje': f'Departamento "{dept.nombre}" asignado a {usuario.get_full_name() or usuario.username}',
                })

            if depto_anterior is None and perfil_usuario.departamento_texto == '':
                Departamento.objects.filter(jefe=usuario).update(jefe=None)
                return JsonResponse({
                    'success': True,
                    'mensaje': f'Departamento removido a {usuario.get_full_name() or usuario.username}',
                })

            perfil_usuario.departamento = None
            perfil_usuario.departamento_texto = ''
            perfil_usuario._propagar_error_jefatura = True
            perfil_usuario.save(update_fields=['departamento', 'departamento_texto'])
            return JsonResponse({
                'success': True,
                'mensaje': f'Departamento removido a {usuario.get_full_name() or usuario.username}',
            })
    except IntegrityError:
        return JsonResponse(
            {'error': 'Conflicto de concurrencia al actualizar la jefatura del departamento.'},
            status=409,
        )


@login_required(login_url='/login/')
def desvincular_rrhh_usuario(request):
    """API: Limpia cédula, cargo y verificación RRHH de un usuario (solo Admin)."""
    parsed, error_resp = _parse_json_usuario_admin(request)
    if error_resp is not None:
        return error_resp
    data, usuario, perfil_obj = parsed
    limpiar_nombres = bool(data.get('limpiar_nombres', False))

    from .services.rrhh_sync import desvincular_datos_rrhh

    res = desvincular_datos_rrhh(
        perfil_obj,
        actor=request.user,
        origen='gestion_usuarios',
        limpiar_nombres=limpiar_nombres,
    )
    if usuario.pk == request.user.pk:
        request.session.pop('cedula_pendiente_rrhh', None)

    if not res['modificado']:
        return JsonResponse({
            'success': True,
            'sin_cambios': True,
            'mensaje': 'El usuario no tenía datos de RRHH vinculados.',
        })

    return JsonResponse({
        'success': True,
        'sin_cambios': False,
        'mensaje': f'Datos de RRHH desvinculados para {usuario.username}.',
    })


@login_required(login_url='/login/')
def vincular_rrhh_usuario(request):
    """API: Valida y vincula cédula/datos RRHH de un usuario desde detalle (solo Admin)."""
    parsed, error_resp = _parse_json_usuario_admin(request)
    if error_resp is not None:
        return error_resp
    data, usuario, perfil_obj = parsed

    from .services.rrhh_sync import (
        RRHHConexionError,
        consultar_empleado_por_cedula,
        rrhh_habilitado,
        validar_y_limpiar_cedula,
        vincular_datos_rrhh,
    )

    try:
        cedula = validar_y_limpiar_cedula(data.get('cedula', ''))
    except ValueError as exc:
        return JsonResponse({'error': str(exc)}, status=400)

    if (
        PerfilUsuario.objects
        .filter(cedula_identidad=cedula)
        .exclude(pk=perfil_obj.pk)
        .exists()
    ):
        return JsonResponse(
            {'error': 'Esa cédula ya está registrada por otro usuario.'},
            status=400,
        )

    confirmar = bool(data.get('confirmar', False))
    if not rrhh_habilitado():
        vincular_datos_rrhh(
            perfil_obj,
            cedula=cedula,
            datos=None,
            verificado=False,
            actor=request.user,
            origen='detalle_usuario',
        )
        return JsonResponse({
            'success': True,
            'guardado': True,
            'mensaje': 'Cédula registrada (RRHH no configurado).',
        })

    try:
        datos = consultar_empleado_por_cedula(cedula)
    except RRHHConexionError:
        return JsonResponse(
            {'error': 'No se pudo conectar con RRHH en este momento. Intenta más tarde.'},
            status=503,
        )

    if datos is None:
        _auditar_consulta_cedula(request, cedula, encontrado=False)
        return JsonResponse(
            {'error': 'No encontramos esa cédula activa en RRHH.'},
            status=404,
        )

    if not confirmar:
        _auditar_consulta_cedula(request, cedula, encontrado=True)
        return JsonResponse({
            'success': True,
            'guardado': False,
            'preview': {
                'cedula': cedula,
                'nombre': datos['nombre'],
                'apellido': datos['apellido'],
                'cargo': datos['cargo'],
                'departamento': datos['departamento'],
            },
        })

    vincular_datos_rrhh(
        perfil_obj,
        cedula=cedula,
        datos=datos,
        verificado=True,
        actor=request.user,
        origen='detalle_usuario',
    )
    return JsonResponse({
        'success': True,
        'guardado': True,
        'mensaje': f'Cédula y datos de RRHH vinculados para {usuario.username}.',
    })


@login_required(login_url='/login/')
def toggle_activo_usuario(request):
    """API: Activa o desactiva la cuenta de un usuario (solo Admin)."""
    parsed, error_resp = _parse_json_usuario_admin(request, require_perfil=False)
    if error_resp is not None:
        return error_resp
    _, usuario, _ = parsed

    if usuario.pk == request.user.pk:
        return JsonResponse(
            {'error': 'No puedes cambiar el estado de tu propia cuenta.'},
            status=400,
        )
    if usuario.is_superuser:
        return JsonResponse(
            {'error': 'No se puede cambiar el estado de un superusuario desde este panel.'},
            status=403,
        )

    estado_anterior = bool(usuario.is_active)
    nuevo_estado = not estado_anterior
    User.objects.filter(pk=usuario.pk).update(is_active=nuevo_estado)

    try:
        from auditoria.services import registrar_log_iso

        registrar_log_iso(
            usuario=request.user,
            accion_tipo='edicion',
            accion_categoria='usuario',
            recurso_tipo='usuario',
            recurso_id=usuario.pk,
            recurso_nombre=usuario.username,
            estado_anterior='activo' if estado_anterior else 'inactivo',
            estado_posterior='activo' if nuevo_estado else 'inactivo',
            detalles={'campo': 'is_active', 'origen': 'detalle_usuario'},
            resultado_mensaje=(
                'Cuenta activada por administrador' if nuevo_estado
                else 'Cuenta desactivada por administrador'
            ),
        )
    except Exception:  # noqa: BLE001 - la auditoría no rompe la gestión admin
        logger.warning(
            'No se pudo auditar el cambio de estado de %s',
            usuario.username,
            exc_info=True,
        )

    return JsonResponse({
        'success': True,
        'is_active': nuevo_estado,
        'mensaje': (
            f'Cuenta de {usuario.username} activada.' if nuevo_estado
            else f'Cuenta de {usuario.username} desactivada.'
        ),
    })


@login_required(login_url='/login/')
def ver_usuario(request, usuario_id):
    """Vista de detalle de un usuario para administración (solo Admin)"""
    if not _es_admin_usuarios(request.user):
        return render(request, '403.html', status=403)

    from .services.rrhh_sync import rrhh_habilitado, tiene_datos_rrhh

    usuario = get_object_or_404(
        User.objects.select_related('perfil', 'perfil__departamento'),
        id=usuario_id,
    )
    perfil_usuario = getattr(usuario, 'perfil', None)

    total_documentos = Documento.objects.filter(propietario=usuario).count()
    solicitudes_descarga = SolicitudDescarga.objects.filter(solicitado_por=usuario).count()
    asignaciones_activas = AsignacionDocumento.objects.filter(
        coordinador=usuario, activa=True, documento__isnull=False,
    ).count()
    departamentos = Departamento.objects.filter(activo=True).order_by('nombre')

    return render(request, 'autenticacion/ver_usuario.html', {
        'usuario': usuario,
        'perfil': perfil_usuario,
        'tiene_datos_rrhh': tiene_datos_rrhh(perfil_usuario),
        'cargo_mostrado': perfil_usuario.cargo_efectivo if perfil_usuario else '',
        'cargo_es_rrhh': bool(perfil_usuario.cargo_rrhh) if perfil_usuario else False,
        'departamentos': departamentos,
        'puede_toggle_activo': usuario.pk != request.user.pk and not usuario.is_superuser,
        'puede_transferir': total_documentos > 0 or asignaciones_activas > 0,
        'rrhh_configurado': rrhh_habilitado(),
        'total_documentos': total_documentos,
        'solicitudes_descarga': solicitudes_descarga,
        'asignaciones_activas': asignaciones_activas,
    })


@login_required(login_url='/login/')
def ver_documentos_usuario(request, usuario_id):
    """Lista los documentos propios y asignados de un usuario para revisión del administrador."""
    if not _es_admin_usuarios(request.user):
        raise PermissionDenied

    usuario = get_object_or_404(
        User.objects.select_related('perfil', 'perfil__departamento'),
        id=usuario_id,
    )
    perfil_usuario = getattr(usuario, 'perfil', None)

    alcance = (request.GET.get('alcance') or 'propios').strip()
    if alcance not in ('propios', 'asignados'):
        alcance = 'propios'

    buscar = (request.GET.get('buscar') or '').strip()[:120]
    estados_validos = {k for k, _ in Documento.ESTADO_CHOICES}
    filtro_estado = (request.GET.get('estado') or '').strip()
    if filtro_estado not in estados_validos:
        filtro_estado = ''

    filtro_tipo = (request.GET.get('tipo') or '').strip()[:60]
    clasifs_validas = {k for k, _ in Documento.CLASIFICACION_CHOICES}
    filtro_clasificacion = (request.GET.get('clasificacion') or '').strip()
    if filtro_clasificacion not in clasifs_validas:
        filtro_clasificacion = ''

    total_propios = Documento.objects.filter(propietario=usuario).count()
    total_asignados = AsignacionDocumento.objects.filter(
        coordinador=usuario, activa=True, documento__isnull=False,
    ).count()

    if alcance == 'asignados':
        qs = (
            AsignacionDocumento.objects
            .filter(coordinador=usuario, activa=True, documento__isnull=False)
            .select_related(
                'documento',
                'documento__tipo',
                'documento__departamento',
                'documento__propietario',
                'jefe_asignador',
            )
        )
        if buscar:
            qs = qs.filter(
                Q(documento__codigo__icontains=buscar)
                | Q(documento__nombre__icontains=buscar)
            )
        if filtro_estado:
            qs = qs.filter(documento__estado=filtro_estado)
        if filtro_tipo:
            qs = qs.filter(documento__tipo_id=filtro_tipo)
        if filtro_clasificacion:
            qs = qs.filter(documento__clasificacion=filtro_clasificacion)
        qs = qs.order_by('-fecha_asignacion', '-id')
    else:
        qs = (
            Documento.objects
            .filter(propietario=usuario)
            .select_related('tipo', 'departamento')
        )
        if buscar:
            qs = qs.filter(Q(codigo__icontains=buscar) | Q(nombre__icontains=buscar))
        if filtro_estado:
            qs = qs.filter(estado=filtro_estado)
        if filtro_tipo:
            qs = qs.filter(tipo_id=filtro_tipo)
        if filtro_clasificacion:
            qs = qs.filter(clasificacion=filtro_clasificacion)
        qs = qs.order_by('-fecha_modificacion', '-id')

    page_obj = Paginator(qs, 25).get_page(request.GET.get('page'))
    tipos_documento = TipoDocumento.objects.order_by('nombre')

    return render(request, 'autenticacion/ver_documentos_usuario.html', {
        'usuario': usuario,
        'perfil': perfil_usuario,
        'alcance': alcance,
        'page_obj': page_obj,
        'total_propios': total_propios,
        'total_asignados': total_asignados,
        'buscar': buscar,
        'filtro_estado': filtro_estado,
        'filtro_tipo': filtro_tipo,
        'filtro_clasificacion': filtro_clasificacion,
        'estado_choices': Documento.ESTADO_CHOICES,
        'clasificacion_choices': Documento.CLASIFICACION_CHOICES,
        'tipos_documento': tipos_documento,
        'puede_transferir': total_propios > 0 or total_asignados > 0,
        'hay_filtros': bool(buscar or filtro_estado or filtro_tipo or filtro_clasificacion),
    })
