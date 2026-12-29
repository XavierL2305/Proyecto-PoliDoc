from django.db import models
from django.contrib.auth.models import User


class PerfilUsuario(models.Model):
    """
    Perfil extendido del usuario sincronizado desde Active Directory.
    Se enlaza al User de Django mediante OneToOneField.

    Grupo AD: Seguridad PoliDoc
    Roles AD → Django:
      - doc_administrador → administrador
      - doc_jefes → jefe_departamento
      - doc_coordinador → coordinador
      - doc_trabajador → trabajador
    """
    ROL_CHOICES = [
        ('administrador', 'Administrador'),
        ('jefe_departamento', 'Jefe de Departamento'),
        ('coordinador', 'Coordinador'),
        ('trabajador', 'Trabajador'),
    ]

    GRUPOS_LDAP = [
        ('doc_administrador', 'doc_administrador'),
        ('doc_jefes', 'doc_jefes'),
        ('doc_coordinador', 'doc_coordinador'),
        ('doc_trabajador', 'doc_trabajador'),
        ('sin_grupo', 'Sin Grupo Asignado'),
    ]

    SIDEBAR_ESTILO_CHOICES = [
        ('clasico', 'Clásico (actual)'),
        ('prioridad', 'Por prioridad diaria'),
        ('iso', 'Por tipo de módulo (ISO)'),
        ('compacto', 'Ultra-compacto'),
        ('hibrido', 'Híbrido (Prioridad + Compacto)'),
    ]

    SIDEBAR_ACORDEON_CHOICES = [
        ('independiente', 'Independiente (varios grupos abiertos)'),
        ('exclusivo', 'Exclusivo (solo un grupo abierto a la vez)'),
    ]

    PERFIL_ESTILO_CHOICES = [
        ('hero_tabs', 'Cabecera + Pestañas'),
        ('settings', 'Configuración lateral'),
        ('bento', 'Bento balanceado'),
        ('minimal', 'Minimalista (3 pestañas)'),
    ]

    CONTEXTO_ESTILO_CHOICES = [
        ('interactivo', 'Interactivo (Espacio dinámico)'),
        ('ejecutivo', 'Clásico / Ejecutivo (Tablas de reunión)'),
    ]

    DASHBOARD_ESTILO_CHOICES = [
        ('operaciones', 'Centro de Operaciones SGC'),
        ('ejecutivo', 'Ejecutivo Analítico ISO 9001'),
        ('bento', 'Bento Moderno'),
    ]

    usuario = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='perfil'
    )
    grupo_ldap = models.CharField(
        max_length=50,
        choices=GRUPOS_LDAP,
        default='sin_grupo',
        verbose_name='Grupo de Active Directory'
    )
    rol = models.CharField(
        max_length=30,
        choices=ROL_CHOICES,
        default='trabajador',
        verbose_name='Rol en el Sistema'
    )
    departamento_texto = models.CharField(
        max_length=150,
        blank=True,
        default='',
        verbose_name='Departamento (Legacy)'
    )
    departamento = models.ForeignKey(
        'documentos.Departamento',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='miembros',
        verbose_name='Departamento'
    )
    cedula_identidad = models.CharField(
        max_length=20,
        blank=True,
        default='',
        verbose_name='Cédula de Identidad'
    )
    numero_empleado = models.CharField(
        max_length=30,
        blank=True,
        default='',
        verbose_name='Número de Empleado'
    )
    cargo = models.CharField(
        max_length=150,
        blank=True,
        default='',
        verbose_name='Cargo'
    )
    departamento_rrhh = models.CharField(
        max_length=150,
        blank=True,
        default='',
        verbose_name='Departamento RRHH'
    )
    cedula_verificada_rrhh = models.BooleanField(
        default=False,
        verbose_name='Cédula verificada en RRHH'
    )
    ultimo_sync_rrhh = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='Última sincronización RRHH'
    )
    ultimo_sync = models.DateTimeField(
        auto_now=True,
        verbose_name='Última sincronización'
    )
    telefono = models.CharField(
        max_length=20,
        blank=True,
        default='',
        verbose_name='Teléfono'
    )
    biografia = models.TextField(
        blank=True,
        default='',
        verbose_name='Biografía'
    )
    foto_perfil = models.ImageField(
        upload_to='perfiles/',
        blank=True,
        null=True,
        verbose_name='Foto de Perfil'
    )
    acepto_terminos = models.BooleanField(
        default=False,
        verbose_name='Aceptó Términos y Condiciones'
    )
    fecha_acepto_terminos = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='Fecha de Aceptación de Términos'
    )
    terminos_version = models.CharField(
        max_length=20,
        blank=True,
        default='',
        verbose_name='Versión de los Términos Aceptados'
    )
    sidebar_estilo = models.CharField(
        max_length=20,
        choices=SIDEBAR_ESTILO_CHOICES,
        default='clasico',
        verbose_name='Estilo de menú lateral',
    )
    sidebar_acordeon = models.CharField(
        max_length=15,
        choices=SIDEBAR_ACORDEON_CHOICES,
        default='independiente',
        verbose_name='Comportamiento de grupos del menú',
    )
    perfil_estilo = models.CharField(
        max_length=20,
        choices=PERFIL_ESTILO_CHOICES,
        default='hero_tabs',
        verbose_name='Diseño de la vista de perfil',
    )
    contexto_estilo = models.CharField(
        max_length=20,
        choices=CONTEXTO_ESTILO_CHOICES,
        default='interactivo',
        verbose_name='Estilo de Contexto Anual',
    )
    dashboard_estilo = models.CharField(
        max_length=20,
        choices=DASHBOARD_ESTILO_CHOICES,
        default='operaciones',
        verbose_name='Diseño del panel principal',
    )

    class Meta:
        verbose_name = 'Perfil de Usuario'
        verbose_name_plural = 'Perfiles de Usuarios'

    def __str__(self):
        return f"{self.usuario.username} - {self.get_rol_display()}"

    @property
    def tiene_acceso(self):
        """Verifica si el usuario tiene un grupo válido (no es 'sin_grupo')."""
        return self.grupo_ldap != 'sin_grupo'

    @property
    def es_administrador(self):
        return self.rol == 'administrador'

    @property
    def es_jefe(self):
        return self.rol == 'jefe_departamento'

    @property
    def es_coordinador(self):
        return self.rol == 'coordinador'

    @property
    def es_trabajador(self):
        return self.rol == 'trabajador'

    @property
    def puede_aprobar(self):
        return self.rol in ('administrador', 'jefe_departamento')

    @property
    def ejerce_jefatura(self):
        """True si es jefe natural **o** tiene una delegación de jefatura vigente.

        Es la bandera que usan las plantillas y las vistas para abrir los
        controles departamentales al delegado (vacaciones). El resultado se
        memoriza en la instancia para no repetir la query por página.
        """
        if self.es_jefe:
            return True
        if not hasattr(self, '_ejerce_jefatura'):
            from documentos.jefatura import es_delegado_vigente

            self._ejerce_jefatura = es_delegado_vigente(self.usuario)
        return self._ejerce_jefatura

    @property
    def delegacion_vigente(self):
        """Delegación que está ejerciendo hoy, o None (memorizada)."""
        if not hasattr(self, '_delegacion_vigente'):
            from documentos.jefatura import delegacion_activa

            self._delegacion_vigente = (
                None if self.es_jefe else delegacion_activa(self.usuario)
            )
        return self._delegacion_vigente

    @property
    def cargo_rrhh(self) -> str:
        """Cargo sincronizado desde RRHH sin espacios residuales."""
        return (self.cargo or '').strip()

    @property
    def cargo_efectivo(self) -> str:
        """Cargo efectivo del usuario: el de RRHH si existe; si no, 'Rol — Departamento'."""
        if self.cargo_rrhh:
            return self.cargo_rrhh
        rol = self.get_rol_display() or self.rol
        depto = str(self.departamento) if self.departamento else ''
        return f"{rol} — {depto}" if depto else rol


class Notificacion(models.Model):
    TIPO_CHOICES = [
        ('solicitud_descarga', 'Solicitud de Descarga'),
        ('aprobacion_descarga', 'Descarga Aprobada'),
        ('rechazo_descarga', 'Descarga Rechazada'),
        ('documento_asignado', 'Documento Asignado'),
        ('solicitud_aprobacion', 'Documento Pendiente de Aprobación'),
        ('aprobacion_documento', 'Documento Aprobado'),
        ('rechazo_documento', 'Documento Rechazado'),
        ('planilla_pendiente', 'Planilla de Cambios Pendiente'),
        ('nueva_version', 'Nueva Versión Disponible'),
        ('propiedad_transferida', 'Propiedad Transferida'),
        ('documento_distribuido', 'Documento Distribuido'),
        ('registro_distribuido', 'Registro Distribuido'),
        ('distribucion_revocada', 'Distribución Revocada'),
        ('cambio_vigencia', 'Vigencia Establecida'),
        ('aprobacion_escalada', 'Aprobación Escalada'),
        ('edicion_formato', 'Nueva Edición de Formato'),
        ('desincorporacion_pendiente', 'Desincorporación Pendiente'),
        ('desincorporacion_aplicada', 'Desincorporación Aplicada'),
        ('documento_personal_aviso', 'Aviso de Documentos Personales'),
        ('indicador_recordatorio', 'Recordatorio de Indicador'),
        ('indicador_vencimiento', 'Carga de Indicador Hoy'),
        ('indicador_escalado_gg', 'Indicador Atrasado (GG)'),
        ('sistema', 'Sistema'),
    ]

    usuario = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='notificaciones'
    )
    titulo = models.CharField(max_length=200)
    mensaje = models.TextField()
    tipo = models.CharField(max_length=30, choices=TIPO_CHOICES, default='sistema')
    leida = models.BooleanField(default=False)
    url_accion = models.CharField(max_length=500, blank=True, default='')
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    departamento = models.ForeignKey(
        'documentos.Departamento',
        on_delete=models.SET_NULL,
        null=True, blank=True,
        verbose_name='Departamento origen'
    )
    documento = models.ForeignKey(
        'documentos.Documento',
        on_delete=models.SET_NULL,
        null=True, blank=True,
        verbose_name='Documento relacionado'
    )

    class Meta:
        verbose_name = 'Notificación'
        verbose_name_plural = 'Notificaciones'
        ordering = ['-fecha_creacion']
        indexes = [
            models.Index(fields=['usuario', 'leida'], name='notif_user_leida_idx'),
        ]

    def __str__(self):
        return f"{self.titulo} - {self.usuario.username}"

    def marcar_como_leida(self):
        self.leida = True
        self.save(update_fields=['leida'])
