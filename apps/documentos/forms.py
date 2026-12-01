from datetime import datetime
import logging
import math

from django import forms
from django.contrib.auth.models import User
from django.db.models import Q
from .apartados import VISIBILIDAD_POR_DEFECTO
from .models import (
    Documento, SolicitudDescarga, SolicitudAccesoDocumento,
    PlanillaCambios, AsignacionDocumento, Departamento, TipoDocumento, Periodo,
    Formato, SeccionFormato, CampoFormato, SolicitudCambio, RegistroFormato,
    DocumentoSinCodigo,
)
from .icons import ICONOS_DISPONIBLES, ICONO_POR_DEFECTO

logger = logging.getLogger(__name__)

class PlantillaForm(forms.ModelForm):
    """Formulario para subir una Plantilla (documento en blanco)."""

    class Meta:
        model = Documento
        fields = ['nombre', 'descripcion', 'archivo', 'clasificacion']
        widgets = {
            'nombre': forms.TextInput(attrs={
                'class': 'form-input',
                'placeholder': 'Ej. Formato de Control de Documentos',
            }),
            'descripcion': forms.Textarea(attrs={
                'class': 'form-input', 'rows': 3, 'placeholder': ' ',
            }),
            'clasificacion': forms.Select(attrs={'class': 'form-input'}),
            'archivo': forms.FileInput(attrs={'class': 'form-input'}),
        }

    def __init__(self, *args, **kwargs):
        tipo_documento = kwargs.pop('tipo_documento', None)
        super().__init__(*args, **kwargs)
        self.fields['nombre'].label = 'Nombre de la plantilla'
        self.fields['nombre'].help_text = (
            'Nombre con el que se identificará en el catálogo de plantillas.'
        )
        self.fields['archivo'].label = 'Archivo de la plantilla'
        self.fields['archivo'].help_text = (
            'Documento en blanco (PDF, Word o Excel, máx. 10 MB) que otros '
            'usuarios descargarán y llenarán.'
        )
        self.fields['clasificacion'].help_text = (
            '"Público" es visible para todo el personal de la Policlínica '
            'Táchira (no para el público general); los demás niveles '
            'restringen la consulta y la distribución.'
        )
        self.fields['descripcion'].required = False
        # El archivo en blanco es la razón de ser de la plantilla: sin él el
        # catálogo mostraría un "Descargar" que apunta a un FileField vacío.
        self.fields['archivo'].required = True

        tipo_obj = None
        if tipo_documento:
            if isinstance(tipo_documento, str):
                tipo_obj = TipoDocumento.objects.filter(key=tipo_documento).first()
            else:
                tipo_obj = tipo_documento
        if tipo_obj and tipo_obj.usa_prefijo_empresa:
            self.fields['empresa'] = forms.ChoiceField(
                choices=Documento.EMPRESA_CHOICES,
                required=True,
                initial='PTCA',
                label='Empresa',
                help_text='Empresa del grupo cuyo prefijo llevará esta plantilla.',
                widget=forms.Select(attrs={'class': 'form-input'}),
            )


class DocumentoForm(forms.ModelForm):
    """Formulario genérico para crear/editar cualquier tipo de documento."""
    documentos_relacionados = forms.ModelMultipleChoiceField(
        queryset=Documento.objects.none(),
        widget=forms.SelectMultiple,
        required=False,
        label='Documentos Relacionados'
    )
    departamentos_afectados = forms.ModelMultipleChoiceField(
        queryset=Departamento.objects.filter(activo=True),
        widget=forms.SelectMultiple,
        required=False,
        label='Departamentos Afectados'
    )
    responsables = forms.ModelMultipleChoiceField(
        queryset=Departamento.objects.filter(activo=True),
        widget=forms.SelectMultiple,
        required=False,
        label='Responsables (áreas)'
    )

    class Meta:
        model = Documento
        fields = ['nombre', 'descripcion', 'archivo', 'clasificacion',
                  'periodo_vigencia', 'periodo_retencion', 'participantes', 'afecta_todos']
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-input', 'placeholder': ' '}),
            'descripcion': forms.Textarea(attrs={'class': 'form-input', 'rows': 4, 'placeholder': ' '}),
            'clasificacion': forms.Select(attrs={'class': 'form-input'}),
            'periodo_vigencia': forms.Select(attrs={'class': 'form-input'}),
            'periodo_retencion': forms.Select(attrs={'class': 'form-input'}),
            'archivo': forms.FileInput(attrs={'class': 'form-input'}),
            'participantes': forms.HiddenInput(),
            'afecta_todos': forms.CheckboxInput(attrs={
                'class': 'form-checkbox', 'onchange': 'toggleAfectaTodos(this)',
            }),
        }

    def __init__(self, *args, **kwargs):
        con_plantilla = kwargs.pop('con_plantilla', False)
        usuario = kwargs.pop('usuario', None)
        plantillas_queryset = kwargs.pop('plantillas_queryset', None)
        departamento_id = kwargs.pop('departamento_id', None)
        tipo_documento = kwargs.pop('tipo_documento', None)
        super().__init__(*args, **kwargs)
        ayudas = {
            'nombre': 'Nombre con el que se identificará en el catálogo. Sé claro y específico (ej. Procedimiento de Control de Documentos).',
            'descripcion': 'Resume el objetivo y el alcance: para qué sirve y a quién aplica.',
            'archivo': 'Archivo principal del documento (PDF, Word o Excel, máx. 10 MB). Es la versión que se controla y distribuye.',
            'clasificacion': '"Público" es visible para todo el personal de la Policlínica Táchira (no para el público general); los demás niveles restringen la consulta y la distribución.',
            'periodo_vigencia': 'Tiempo que el documento permanece vigente antes de requerir revisión/renovación. Puede quedar sin vigencia si el tipo lo permite.',
            'periodo_retencion': 'Tiempo que debe conservarse antes de su disposición final (ISO 15489).',
            'departamentos_afectados': 'Áreas a las que impacta este documento.',
            'responsables': 'Áreas responsables de mantener y aplicar el documento.',
            'participantes': 'Personas, áreas o entidades que participan o están interesadas (etiquetas libres).',
            'documentos_relacionados': 'Documentos que se referencian o complementan.',
        }
        for nombre, texto in ayudas.items():
            if nombre in self.fields:
                self.fields[nombre].help_text = texto
        self.fields['periodo_retencion'].queryset = Periodo.objects.filter(activo=True)
        self.fields['periodo_retencion'].empty_label = 'Sin período'
        self.fields['periodo_vigencia'].queryset = Periodo.objects.filter(activo=True)
        self.fields['periodo_vigencia'].empty_label = '— Sin vigencia —'

        tipo_obj = None
        if tipo_documento:
            if isinstance(tipo_documento, str):
                tipo_obj = TipoDocumento.objects.filter(key=tipo_documento).first()
            else:
                tipo_obj = tipo_documento
        self._tipo_obj = tipo_obj

        if tipo_documento:
            qs = Documento.objects.filter(
                tipo=tipo_documento,
                estado='activo',
            )
            if departamento_id:
                qs = qs.filter(departamento_id=departamento_id)
            self.fields['documentos_relacionados'].queryset = qs
            if tipo_obj and tipo_obj.periodo_retencion and not self.instance.pk:
                self.fields['periodo_retencion'].initial = tipo_obj.periodo_retencion
            if tipo_obj and tipo_obj.periodo_vigencia and not self.instance.pk:
                self.fields['periodo_vigencia'].initial = tipo_obj.periodo_vigencia
            if tipo_obj and tipo_obj.requiere_vigencia:
                self.fields['periodo_vigencia'].required = True
        else:
            self.fields['documentos_relacionados'].queryset = Documento.objects.none()

        # Secciones opcionales configurables por tipo de documento
        if tipo_obj:
            if not tipo_obj.usa_departamentos_afectados:
                self.fields.pop('departamentos_afectados', None)
                self.fields.pop('afecta_todos', None)
            if not tipo_obj.usa_responsables:
                self.fields.pop('responsables', None)
            if not tipo_obj.usa_participantes:
                self.fields.pop('participantes', None)
            if not tipo_obj.usa_documentos_relacionados:
                self.fields.pop('documentos_relacionados', None)

        # Plantilla de origen (solo al CREAR un Documento nuevo). Exigida por
        # política: todo documento nuevo debe provenir de una plantilla activa
        # del mismo tipo. Los documentos existentes quedan exentos.
        if con_plantilla and not self.instance.pk:
            if plantillas_queryset is not None:
                # La vista calcula el queryset una sola vez (evita duplicar la
                # regla de visibilidad y posibles divergencias).
                plantillas = plantillas_queryset
            else:
                from .permissions import q_documentos_visibles

                plantillas = Documento.objects.filter(
                    es_plantilla=True, estado='activo',
                ).select_related('departamento')
                if tipo_obj:
                    plantillas = plantillas.filter(tipo=tipo_obj)
                else:
                    plantillas = plantillas.none()
                if usuario is not None:
                    plantillas = plantillas.filter(q_documentos_visibles(usuario))
            self.fields['plantilla_origen'] = forms.ModelChoiceField(
                queryset=plantillas,
                required=False,
                label='Plantilla de origen (opcional)',
                empty_label='Sin plantilla (opcional)',
                to_field_name='uuid',
                help_text=(
                    'Opcional. Si eliges una plantilla, debe estar activa y '
                    'ser del mismo tipo.'
                ),
                widget=forms.Select(attrs={'class': 'form-input'}),
            )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('afecta_todos'):
            # "Todos" reemplaza la selección específica.
            cleaned['departamentos_afectados'] = Departamento.objects.none()
        tipo_obj = getattr(self, '_tipo_obj', None)
        if (tipo_obj and tipo_obj.requiere_vigencia
                and not cleaned.get('periodo_vigencia')):
            self.add_error(
                'periodo_vigencia',
                'Este tipo de documento exige un período de vigencia.',
            )
        return cleaned

    def clean_participantes(self):
        return self.cleaned_data.get('participantes') or []

class SolicitudDescargaForm(forms.ModelForm):
    class Meta:
        model = SolicitudDescarga
        fields = ['motivo']
        widgets = {
            'motivo': forms.Textarea(attrs={
                'rows': 3,
                'placeholder': 'Describa el motivo de la descarga...',
                'class': 'form-input form-textarea'
            }),
        }


class PlanillaCambiosForm(forms.ModelForm):
    departamentos_afectados = forms.ModelMultipleChoiceField(
        queryset=Departamento.objects.filter(activo=True),
        widget=forms.SelectMultiple,
        required=True,
        label='Departamentos Afectados'
    )
    responsables_propuestos = forms.ModelMultipleChoiceField(
        queryset=Departamento.objects.filter(activo=True),
        widget=forms.SelectMultiple,
        required=False,
        label='Responsables Propuestos'
    )
    documentos_asociados_json = forms.CharField(
        required=False, widget=forms.HiddenInput(),
        label='Documentos Asociados (JSON)'
    )
    clasificacion_propuesta = forms.ChoiceField(
        choices=[('', '— Sin cambios —')] + list(Documento.CLASIFICACION_CHOICES),
        required=False,
        label='Clasificación Propuesta',
        widget=forms.Select(attrs={'class': 'form-input form-select'}),
    )

    class Meta:
        model = PlanillaCambios
        fields = [
            'nombre_propuesto', 'descripcion_propuesta', 'archivo_propuesto',
            'clasificacion_propuesta', 'departamentos_afectados',
            'participantes_propuestos', 'afecta_todos',
        ]
        widgets = {
            'nombre_propuesto': forms.TextInput(attrs={'class': 'form-input'}),
            'descripcion_propuesta': forms.Textarea(attrs={'rows': 3, 'class': 'form-input'}),
            'archivo_propuesto': forms.FileInput(attrs={'class': 'form-input'}),
            'participantes_propuestos': forms.HiddenInput(),
            'afecta_todos': forms.CheckboxInput(attrs={
                'class': 'form-checkbox', 'onchange': 'toggleAfectaTodos(this)',
            }),
        }

    def __init__(self, *args, **kwargs):
        tipo_documento = kwargs.pop('tipo_documento', None)
        documento = kwargs.pop('documento', None)
        super().__init__(*args, **kwargs)

        tipo_obj = None
        if tipo_documento:
            if isinstance(tipo_documento, str):
                tipo_obj = TipoDocumento.objects.filter(key=tipo_documento).first()
            else:
                tipo_obj = tipo_documento
        tipo_key = tipo_obj.key if tipo_obj else (
            tipo_documento if isinstance(tipo_documento, str) else None
        )

        tiene_deptos = bool(
            documento and documento.pk and documento.departamentos_afectados.exists()
        )
        tiene_responsables = bool(
            documento and documento.pk and documento.responsables.exists()
        )
        tiene_participantes = bool(documento and documento.pk and documento.participantes)
        tiene_documentos = bool(
            documento and documento.pk and documento.documentos_relacionados.exists()
        )

        mostrar_deptos = (tipo_obj.usa_departamentos_afectados if tipo_obj else True) or tiene_deptos
        mostrar_responsables = (tipo_obj.usa_responsables if tipo_obj else True) or tiene_responsables
        mostrar_participantes = (tipo_obj.usa_participantes if tipo_obj else True) or tiene_participantes
        mostrar_documentos = (tipo_obj.usa_documentos_relacionados if tipo_obj else True) or tiene_documentos

        if not mostrar_deptos:
            self.fields.pop('departamentos_afectados', None)
            self.fields.pop('afecta_todos', None)
        elif tipo_key in ('formulario', 'normas'):
            self.fields['departamentos_afectados'].required = False

        if not mostrar_responsables:
            self.fields.pop('responsables_propuestos', None)
        if not mostrar_participantes:
            self.fields.pop('participantes_propuestos', None)
        if not mostrar_documentos:
            self.fields.pop('documentos_asociados_json', None)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('afecta_todos'):
            cleaned['departamentos_afectados'] = Departamento.objects.none()
        return cleaned

    def clean_participantes_propuestos(self):
        return self.cleaned_data.get('participantes_propuestos') or []



class EditarDocumentoViaPlanillaForm(forms.Form):
    nombre = forms.CharField(max_length=200, label='Nombre del Documento')
    descripcion = forms.CharField(
        widget=forms.Textarea(attrs={'rows': 3}), label='Descripción', required=False
    )
    departamento_origen = forms.ModelChoiceField(
        queryset=Departamento.objects.filter(activo=True), label='Departamento Origen'
    )
    tipo_cambio = forms.ChoiceField(
        choices=[('modificacion', 'Modificación'), ('creacion', 'Creación'), ('eliminacion', 'Eliminación')],
        label='Tipo de Cambio'
    )
    justificacion = forms.CharField(
        widget=forms.Textarea(attrs={'rows': 4}), label='Justificación del Cambio *'
    )
    archivo = forms.FileField(required=False, label='Nuevo Archivo (opcional)')
    version_destino = forms.CharField(max_length=20, disabled=True, required=False, label='Próxima Versión')


class AsignacionDocumentoForm(forms.ModelForm):
    class Meta:
        model = AsignacionDocumento
        fields = ['coordinador', 'puede_leer', 'puede_editar', 'puede_eliminar']
        widgets = {
            'coordinador': forms.Select(attrs={'class': 'form-input'}),
            'puede_leer': forms.CheckboxInput(attrs={'class': 'form-checkbox'}),
            'puede_editar': forms.CheckboxInput(attrs={'class': 'form-checkbox'}),
            'puede_eliminar': forms.CheckboxInput(attrs={'class': 'form-checkbox'}),
        }

    def __init__(self, *args, **kwargs):
        departamento = kwargs.pop('departamento', None)
        super().__init__(*args, **kwargs)
        qs = User.objects.filter(
            is_active=True,
            perfil__rol__in=['coordinador', 'trabajador'],
        )
        if departamento is not None:
            qs = qs.filter(perfil__departamento=departamento)
        else:
            qs = User.objects.none()
        self.fields['coordinador'].queryset = qs


class FiltroDocumentoForm(forms.Form):
    busqueda = forms.CharField(required=False, widget=forms.TextInput(attrs={'placeholder': 'Buscar documento...'}))
    tipo = forms.ChoiceField(
        choices=[('', 'Todos')],
        required=False
    )
    estado = forms.ChoiceField(
        choices=[('', 'Todos')] + [
            ('borrador', 'Borrador'), ('en_revision', 'En Revisión'),
            ('activo', 'Activo'), ('obsoleto', 'Obsoleto'),
        ],
        required=False
    )
    departamento = forms.ModelChoiceField(
        queryset=Departamento.objects.filter(activo=True),
        required=False, empty_label='Todos los departamentos'
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['tipo'].choices = [('', 'Todos')] + [
            (t.key, t.nombre)
            for t in TipoDocumento.objects.filter(activo=True).exclude(key='').order_by('codigo')
        ]


class TipoDocumentoForm(forms.ModelForm):
    color = forms.ChoiceField(
        choices=[
            ('primary', 'Primary'), ('success', 'Success'),
            ('warning', 'Warning'), ('danger', 'Danger'), ('info', 'Info'),
        ],
        required=False,
        widget=forms.Select(attrs={'class': 'form-input'}),
    )

    class Meta:
        model = TipoDocumento
        fields = [
            'codigo', 'nombre', 'descripcion', 'activo',
            'usa_departamentos_afectados', 'usa_responsables',
            'usa_participantes', 'usa_documentos_relacionados',
            'icono', 'color', 'solo_jefes', 'sin_prefijo_depto',
            'usa_prefijo_empresa', 'unico_por_empresa',
            'periodo_vigencia', 'periodo_retencion', 'requiere_vigencia',
        ]
        widgets = {
            'codigo': forms.TextInput(attrs={'class': 'form-input', 'placeholder': ' '}),
            'nombre': forms.TextInput(attrs={'class': 'form-input', 'placeholder': ' '}),
            'descripcion': forms.Textarea(attrs={'class': 'form-input', 'rows': 3, 'placeholder': ' '}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-checkbox'}),
            'usa_departamentos_afectados': forms.CheckboxInput(attrs={'class': 'form-checkbox'}),
            'usa_responsables': forms.CheckboxInput(attrs={'class': 'form-checkbox'}),
            'usa_participantes': forms.CheckboxInput(attrs={'class': 'form-checkbox'}),
            'usa_documentos_relacionados': forms.CheckboxInput(attrs={'class': 'form-checkbox'}),
            'icono': forms.TextInput(attrs={
                'class': 'form-input',
                'placeholder': 'file',
                'autocomplete': 'off',
            }),
            'solo_jefes': forms.CheckboxInput(attrs={'class': 'form-checkbox'}),
            'sin_prefijo_depto': forms.CheckboxInput(attrs={'class': 'form-checkbox'}),
            'usa_prefijo_empresa': forms.CheckboxInput(attrs={'class': 'form-checkbox'}),
            'unico_por_empresa': forms.CheckboxInput(attrs={'class': 'form-checkbox'}),
            'periodo_vigencia': forms.Select(attrs={'class': 'form-input form-select'}),
            'periodo_retencion': forms.Select(attrs={'class': 'form-input form-select'}),
            'requiere_vigencia': forms.CheckboxInput(attrs={'class': 'form-checkbox'}),
        }

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('usa_prefijo_empresa') and cleaned.get('sin_prefijo_depto'):
            self.add_error(
                'usa_prefijo_empresa',
                'No puedes activar simultáneamente "Usa prefijo de empresa" '
                'y "Sin prefijo de departamento".',
            )
        if cleaned.get('unico_por_empresa') and not cleaned.get('usa_prefijo_empresa'):
            self.add_error(
                'unico_por_empresa',
                'Para activar "Único documento vigente por empresa" debes activar '
                'también "Usa prefijo de empresa".',
            )
        return cleaned

    def clean_icono(self):
        icono = (self.cleaned_data.get('icono') or '').strip()
        if not icono:
            return ICONO_POR_DEFECTO
        if icono not in ICONOS_DISPONIBLES:
            raise forms.ValidationError(
                'Ícono no válido. Elige uno de la lista de sugerencias.'
            )
        return icono

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['icono'].required = False
        periodos = Periodo.objects.filter(activo=True)
        self.fields['periodo_vigencia'].queryset = periodos
        self.fields['periodo_vigencia'].empty_label = '— Sin vigencia —'
        self.fields['periodo_retencion'].queryset = periodos
        self.fields['periodo_retencion'].empty_label = '— Sin retención —'
        self.fields['periodo_vigencia'].required = False
        self.fields['periodo_retencion'].required = False





class CommaSeparatedUserField(forms.ModelMultipleChoiceField):
    """Acepta IDs separados por comas desde el frontend JS."""
    def clean(self, value):
        if isinstance(value, str):
            value = [v.strip() for v in value.split(',') if v.strip()]
        return super().clean(value)


class DistribucionDocumentoForm(forms.Form):
    usuarios = CommaSeparatedUserField(
        queryset=User.objects.filter(is_active=True).order_by('first_name', 'last_name', 'username'),
        widget=forms.HiddenInput(), label='Destinatarios', required=False
    )
    #: JSON ``[{nombre, email, cargo, organizacion}]`` de destinatarios sin
    #: cuenta en POLIDOC (SGC-FOR-002). Se llena con el editor de la vista.
    externos = forms.CharField(
        widget=forms.HiddenInput(), label='Destinatarios externos',
        required=False, initial='[]'
    )
    metodo = forms.ChoiceField(
        choices=[('sistema', 'Sistema'), ('email', 'Email'), ('impreso', 'Impreso')],
        widget=forms.RadioSelect(attrs={'class': 'form-radio'}),
        label='Método de distribución', initial='sistema'
    )
    #: Adjuntar el archivo al correo (apagado por defecto; la política de
    #: clasificación puede vetarlo y queda registrado).
    adjuntar_pdf = forms.BooleanField(
        required=False, initial=False,
        label='Adjuntar archivo al correo',
        widget=forms.CheckboxInput(attrs={'class': 'form-checkbox'}),
    )
    observaciones = forms.CharField(
        widget=forms.Textarea(attrs={'class': 'form-input', 'rows': 3, 'placeholder': ' '}),
        label='Observaciones', required=False
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.usuarios_list = User.objects.filter(is_active=True).order_by('first_name', 'last_name', 'username')

    def clean_externos(self):
        """Parsea y valida el JSON de destinatarios externos.

        Cada externo requiere nombre y correo válido (el correo es la única
        vía para enviarle la invitación de firma SGC-FOR-002).
        """
        import json

        crudo = (self.data.get('externos') or '').strip()
        if not crudo:
            self.externos_parsed = []
            return []
        try:
            datos = json.loads(crudo)
        except (ValueError, TypeError):
            raise forms.ValidationError('Los destinatarios externos no son JSON válido.')
        if not isinstance(datos, list):
            raise forms.ValidationError('Los destinatarios externos deben ser una lista.')

        from .services.distribucion import DestinatarioExterno
        validados = []
        errores = []
        for i, item in enumerate(datos, start=1):
            if not isinstance(item, dict):
                errores.append(f'Externo {i}: formato inválido.')
                continue
            nombre = str(item.get('nombre') or '').strip()
            email = str(item.get('email') or '').strip()
            cargo = str(item.get('cargo') or '').strip()
            organizacion = str(item.get('organizacion') or '').strip()
            if not nombre:
                errores.append(f'Externo {i}: el nombre es obligatorio.')
                continue
            if not email:
                errores.append(f'Externo {i} ({nombre}): el correo es obligatorio.')
                continue
            from django.core.validators import validate_email
            from django.core.exceptions import ValidationError as DjangoValidationError
            try:
                validate_email(email)
            except DjangoValidationError:
                errores.append(f'Externo {i} ({nombre}): el correo "{email}" no es válido.')
                continue
            validados.append(DestinatarioExterno(
                nombre=nombre, email=email, cargo=cargo,
                organizacion=organizacion,
            ))
        if errores:
            raise forms.ValidationError(errores)
        self.externos_parsed = validados
        return validados


class DepartamentoForm(forms.ModelForm):
    class Meta:
        model = Departamento
        fields = ['nombre', 'codigo', 'activo']
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-input'}),
            'codigo': forms.TextInput(attrs={'class': 'form-input', 'maxlength': 4}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-checkbox'}),
        }


class PeriodoForm(forms.ModelForm):
    class Meta:
        model = Periodo
        fields = ['nombre', 'meses', 'activo', 'orden']
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-input', 'placeholder': ' '}),
            'meses': forms.NumberInput(attrs={'class': 'form-input', 'min': 1}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-checkbox'}),
            'orden': forms.NumberInput(attrs={'class': 'form-input', 'min': 0}),
        }

    def clean_meses(self):
        meses = self.cleaned_data.get('meses')
        if meses is not None and meses < 1:
            raise forms.ValidationError('La duración debe ser de al menos 1 mes.')
        return meses


class FormatoForm(forms.ModelForm):
    class Meta:
        model = Formato
        fields = [
            'codigo', 'nombre', 'version', 'edicion', 'fecha_vigencia',
            'procedimiento', 'instructivo_html', 'plantilla_xlsx',
            'aplica_creacion', 'aplica_modificacion', 'aplica_eliminacion',
            'permite_registros', 'activo', 'departamento', 'visibilidad',
            'requiere_contexto_documento', 'departamentos_compartidos',
            'frecuencia', 'modo_registro', 'documento_procedimiento',
            'requiere_aprobacion',
        ]
        widgets = {
            'codigo': forms.TextInput(attrs={'class': 'form-input'}),
            'nombre': forms.TextInput(attrs={'class': 'form-input'}),
            'version': forms.TextInput(attrs={'class': 'form-input'}),
            'edicion': forms.TextInput(attrs={'class': 'form-input'}),
            'fecha_vigencia': forms.DateInput(attrs={'type': 'date', 'class': 'form-input'}),
            'procedimiento': forms.TextInput(attrs={'class': 'form-input'}),
            'instructivo_html': forms.Textarea(attrs={'class': 'form-input', 'rows': 10}),
            'plantilla_xlsx': forms.FileInput(attrs={'class': 'form-input'}),
            'departamento': forms.Select(attrs={'class': 'form-input form-select'}),
            'visibilidad': forms.Select(attrs={'class': 'form-input form-select'}),
            'frecuencia': forms.Select(attrs={'class': 'form-input form-select'}),
            'modo_registro': forms.Select(attrs={'class': 'form-input form-select'}),
            'documento_procedimiento': forms.Select(attrs={'class': 'form-input form-select'}),
            'departamentos_compartidos': forms.SelectMultiple(attrs={
                'class': 'form-input', 'size': 5,
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Solo departamentos activos; si el actual quedó inactivo se conserva
        # en el queryset para no perderlo en silencio al editar.
        departamentos = Departamento.objects.filter(activo=True)
        actual = getattr(self.instance, 'departamento_id', None)
        if actual:
            departamentos = Departamento.objects.filter(
                Q(activo=True) | Q(pk=actual),
            )
        self.fields['departamento'].queryset = departamentos.order_by('codigo')
        self.fields['departamento'].empty_label = '— Sin departamento —'
        self.fields['departamentos_compartidos'].queryset = (
            Departamento.objects.filter(activo=True).order_by('codigo')
        )
        self.fields['departamentos_compartidos'].required = False
        procedimientos = Documento.objects.filter(
            estado='activo', es_plantilla=False,
        )
        procedimiento_actual = getattr(
            self.instance, 'documento_procedimiento_id', None,
        )
        if procedimiento_actual:
            procedimientos = Documento.objects.filter(
                Q(estado='activo', es_plantilla=False)
                | Q(pk=procedimiento_actual),
            )
        self.fields['documento_procedimiento'].queryset = (
            procedimientos.select_related('tipo', 'departamento')
            .order_by('codigo')
        )
        self.fields['documento_procedimiento'].required = False
        self.fields['documento_procedimiento'].empty_label = '— Sin asociar —'
        # `visibilidad` tiene default en el modelo: un POST que no lo traiga
        # (p. ej. integraciones viejas del Constructor) no debe invalidar el
        # formulario; `clean_visibilidad` aplica el default.
        self.fields['visibilidad'].required = False
        for nombre in ('frecuencia', 'modo_registro'):
            self.fields[nombre].required = False

    def clean_visibilidad(self):
        return (
            self.cleaned_data.get('visibilidad') or VISIBILIDAD_POR_DEFECTO
        )

    def clean_frecuencia(self):
        return (
            self.cleaned_data.get('frecuencia')
            or self.instance.frecuencia or 'evento'
        )

    def clean_modo_registro(self):
        return (
            self.cleaned_data.get('modo_registro')
            or self.instance.modo_registro or 'digital'
        )

    def clean_requiere_aprobacion(self):
        # Un checkbox desmarcado no se envía: solo se respeta el valor si el
        # formulario trae el marcador ``requiere_aprobacion_presente``.
        if 'requiere_aprobacion_presente' not in self.data:
            return self.instance.requiere_aprobacion
        return bool(self.cleaned_data.get('requiere_aprobacion'))

    def clean(self):
        cleaned = super().clean()
        dueno = cleaned.get('departamento')
        compartidos = cleaned.get('departamentos_compartidos')
        if dueno and compartidos:
            cleaned['departamentos_compartidos'] = compartidos.exclude(
                pk=dueno.pk,
            )
        return cleaned

    def clean_instructivo_html(self):
        from .sanitizers import sanitizar_html
        return sanitizar_html(self.cleaned_data.get('instructivo_html', ''))

    def save(self, commit=True):
        """Al reemplazar la plantilla se invalida (y borra) el PDF de preview.

        ``convertir_formato_a_pdf_sync`` es idempotente: no regenera el PDF si
        ya existe ``plantilla_pdf``. Sin este reset la vista previa seguiría
        mostrando el XLSX anterior y el constructor mostraría textos viejos.
        """
        pdf_anterior = ''
        storage = None
        if 'plantilla_xlsx' in self.changed_data and self.instance.plantilla_pdf:
            pdf_anterior = self.instance.plantilla_pdf.name or ''
            storage = self.instance.plantilla_pdf.storage
            self.instance.plantilla_pdf = ''

        instancia = super().save(commit=commit)

        if pdf_anterior and storage:
            try:
                storage.delete(pdf_anterior)
            except Exception:  # noqa: BLE001
                logger.warning(
                    'No se pudo borrar el preview PDF anterior (%s) del formato %s',
                    pdf_anterior, instancia.codigo, exc_info=True,
                )
            # Si no hay worker de Celery, la regeneración encolada no llega:
            # se convierte en modo síncrono para que el Constructor muestre la
            # plantilla nueva sin pasar por "Regenerar PDF".
            if commit and instancia.plantilla_xlsx and not instancia.plantilla_pdf:
                from .tasks import convertir_formato_a_pdf_sync
                try:
                    convertir_formato_a_pdf_sync(instancia)
                except Exception:  # noqa: BLE001
                    logger.warning(
                        'No se pudo generar el preview PDF de %s',
                        instancia.codigo, exc_info=True,
                    )
        return instancia


class RegistroFormatoForm(forms.ModelForm):
    """Datos propios de un registro; los campos del formato van aparte."""

    class Meta:
        model = RegistroFormato
        fields = ['titulo', 'descripcion', 'fecha', 'archivo']
        widgets = {
            'titulo': forms.TextInput(attrs={
                'class': 'form-input',
                'placeholder': 'Ej. Plan de acción DPR-005',
            }),
            'descripcion': forms.Textarea(attrs={
                'class': 'form-input', 'rows': 3, 'placeholder': ' ',
            }),
            'fecha': forms.DateInput(attrs={'class': 'form-input', 'type': 'date'}),
            'archivo': forms.FileInput(attrs={'class': 'form-input'}),
        }


class MinutaForm(forms.ModelForm):
    """Fecha de la reunión de una minuta FOR-009 (el resto es dinámico)."""

    class Meta:
        model = RegistroFormato
        fields = ['fecha']
        widgets = {
            'fecha': forms.DateInput(
                attrs={'class': 'form-input', 'type': 'date'},
            ),
        }


class SeccionFormatoForm(forms.ModelForm):
    class Meta:
        model = SeccionFormato
        fields = ['titulo', 'descripcion', 'orden']
        widgets = {
            'titulo': forms.TextInput(attrs={'class': 'form-input'}),
            'descripcion': forms.Textarea(attrs={'class': 'form-input', 'rows': 2}),
            'orden': forms.NumberInput(attrs={'class': 'form-input', 'min': 0}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['titulo'].help_text = "Nombre de la sección tal como aparecerá en el formulario (ej. 'Datos del Cambio')."
        self.fields['orden'].help_text = "Posición de la sección: las de menor número aparecen más arriba (1, 2, 3…)."
        self.fields['descripcion'].help_text = "Texto opcional que se muestra bajo el título para explicar el contenido de la sección."


class CampoFormatoForm(forms.ModelForm):
    class Meta:
        model = CampoFormato
        fields = [
            'clave', 'etiqueta', 'tipo', 'origen', 'ayuda', 'opciones',
            'requerido', 'incluir_etiqueta', 'ancho', 'orden', 'celda_excel',
            'config_tabla',
        ]
        widgets = {
            'clave': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'nombre_interno'}),
            'etiqueta': forms.TextInput(attrs={'class': 'form-input'}),
            'tipo': forms.Select(attrs={'class': 'form-input'}),
            'ayuda': forms.Textarea(attrs={'class': 'form-input', 'rows': 2}),
            'opciones': forms.HiddenInput(),
            'origen': forms.Select(attrs={'class': 'form-input'}),
            'ancho': forms.Select(attrs={'class': 'form-input'}),
            'orden': forms.NumberInput(attrs={'class': 'form-input', 'min': 0}),
            'celda_excel': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'Ej. B8'}),
            'config_tabla': forms.HiddenInput(),
        }


class SolicitudCambioForm(forms.ModelForm):
    class Meta:
        model = SolicitudCambio
        fields = ['formato', 'operacion', 'documento', 'archivo_adjunto', 'observaciones']
        widgets = {
            'formato': forms.Select(attrs={'class': 'form-input'}),
            'operacion': forms.Select(attrs={'class': 'form-input'}),
            'documento': forms.HiddenInput(),
            'archivo_adjunto': forms.ClearableFileInput(attrs={'class': 'form-input'}),
            'observaciones': forms.Textarea(attrs={'class': 'form-input', 'rows': 3}),
        }


_SI_VALORES = frozenset({'si', 'sí', 's', '1', 'true', 'x'})
_NO_VALORES = frozenset({'no', 'n', '0', 'false'})


def _valores_opciones_columna(col):
    """Lista ordenada de valores válidos declarados en ``opciones`` o ``celdas_marca``."""
    validos = []
    vistos = set()
    for opt in (col.get('opciones') or []):
        val = opt.get('valor', opt.get('etiqueta', '')) if isinstance(opt, dict) else opt
        txt = str(val).strip()
        if txt and txt not in vistos:
            vistos.add(txt)
            validos.append(txt)
    for k in (col.get('celdas_marca') or {}):
        txt = str(k).strip()
        if txt and txt not in vistos:
            vistos.add(txt)
            validos.append(txt)
    return validos


def _normalizar_si_no(bruto):
    """Normaliza un valor sí/no a ``'si'`` o ``'no'`` (o ``None`` si inválido)."""
    low = str(bruto).strip().lower()
    if low in _SI_VALORES:
        return 'si'
    if low in _NO_VALORES:
        return 'no'
    return None


def _normalizar_fecha_str(bruto):
    """Valida YYYY-MM-DD (o DD/MM/YYYY) y normaliza a ``YYYY-MM-DD``."""
    txt = str(bruto).strip()
    for fmt in ('%Y-%m-%d', '%d/%m/%Y'):
        try:
            return datetime.strptime(txt, fmt).strftime('%Y-%m-%d')
        except ValueError:
            continue
    return None


def _normalizar_hora_str(bruto):
    """Valida HH:MM (o HH:MM:SS) 24h y normaliza a ``HH:MM``."""
    txt = str(bruto).strip()
    for fmt in ('%H:%M', '%H:%M:%S'):
        try:
            return datetime.strptime(txt, fmt).strftime('%H:%M')
        except ValueError:
            continue
    return None


def _convertir_numerico(tipo, bruto, permitir_negativos=False):
    """Convierte y valida ``bruto`` como ``entero`` o ``numero`` finito.

    Returns:
        (valor_normalizado, etiqueta_esperada_o_None)
    """
    if isinstance(bruto, bool):
        numerico = None
    elif isinstance(bruto, (int, float)):
        numerico = float(bruto)
    else:
        try:
            numerico = float(str(bruto).strip().replace(',', '.'))
        except (TypeError, ValueError):
            numerico = None
    if (
        numerico is None
        or not math.isfinite(numerico)
        or (not permitir_negativos and numerico < 0)
        or (tipo == 'entero' and not numerico.is_integer())
    ):
        if permitir_negativos:
            esperado = 'un número entero' if tipo == 'entero' else 'un número válido'
        else:
            esperado = (
                'un número entero mayor o igual a 0'
                if tipo == 'entero'
                else 'un número mayor o igual a 0'
            )
        return bruto, esperado
    if tipo == 'entero' or numerico.is_integer():
        return int(numerico), None
    return numerico, None


def _validar_escalar_numerico(tipo, bruto, etiqueta, permitir_negativos=False):
    """Valida y normaliza un entero/número escalar."""
    val, esperado = _convertir_numerico(tipo, bruto, permitir_negativos=permitir_negativos)
    if esperado:
        return bruto, f'El campo "{etiqueta}" debe ser {esperado}.'
    return val, None


def _validar_valor_columna(col, bruto, etiqueta, numero):
    """Valida y normaliza una celda no vacía según ``col['tipo']``."""
    tipo = str(col.get('tipo') or '').strip().lower()
    if not tipo or tipo in ('texto', 'textarea', 'combo'):
        return bruto, None

    if tipo in ('entero', 'numero'):
        permitir_neg = bool(col.get('permitir_negativos'))
        val, esperado = _convertir_numerico(tipo, bruto, permitir_negativos=permitir_neg)
        if esperado:
            return bruto, f'"{etiqueta}" (fila {numero}) debe ser {esperado}.'
        return val, None

    if tipo == 'si_no':
        norm = _normalizar_si_no(bruto)
        if norm is None:
            return bruto, f'"{etiqueta}" (fila {numero}) debe ser Sí o No.'
        return norm, None

    if tipo in ('select', 'marca_opciones'):
        validos = _valores_opciones_columna(col)
        if validos:
            por_lower = {v.lower(): v for v in validos}
            if bruto in validos:
                return bruto, None
            match = por_lower.get(bruto.lower())
            if match is not None:
                return match, None
            return bruto, (
                f'"{etiqueta}" (fila {numero}): el valor "{bruto}" no es válido. '
                f'Opciones: {", ".join(validos)}.'
            )
        return bruto, None

    if tipo == 'fecha':
        norm = _normalizar_fecha_str(bruto)
        if norm is None:
            return bruto, f'"{etiqueta}" (fila {numero}) debe ser una fecha válida.'
        return norm, None

    if tipo == 'hora':
        norm = _normalizar_hora_str(bruto)
        if norm is None:
            return bruto, f'"{etiqueta}" (fila {numero}) debe ser una hora válida (HH:MM).'
        return norm, None

    return bruto, None


def _validar_tabla(campo, valor):
    """Valida y normaliza las filas de un campo ``tabla``.

    Aplica la configuración declarada en ``config_tabla``:

    * ``max_filas``: rechaza más filas de las que caben en la plantilla.
    * Tipos soportados por columna: ``entero``, ``numero``, ``si_no``,
      ``select``, ``marca_opciones``, ``fecha``, ``hora`` (``combo`` es libre).

    Returns:
        (filas_normalizadas, errores)
    """
    errores = []
    if valor in (None, ''):
        return [], errores
    if not isinstance(valor, list):
        return [], [
            f'El campo "{campo.etiqueta}" tiene un formato de tabla inválido.',
        ]

    config = campo.config_tabla or {}
    filas_fijas = config.get('filas_fijas') or []
    max_filas = config.get('max_filas') or (len(filas_fijas) if filas_fijas else None)
    if filas_fijas and valor and len(valor) != len(filas_fijas):
        errores.append(
            f'"{campo.etiqueta}" debe contener exactamente {len(filas_fijas)} fila(s) fijas.'
        )
    elif max_filas and len(valor) > max_filas:
        errores.append(
            f'"{campo.etiqueta}" admite como máximo {max_filas} fila(s); '
            f'se recibieron {len(valor)}.'
        )

    matriz_cfg = config.get('matriz_puntos') or {}
    try:
        dias_max = max(1, int(matriz_cfg.get('dias_max', 31))) if matriz_cfg else 31
    except (TypeError, ValueError):
        dias_max = 31
    col_fija = str(config.get('columna_fija') or '').strip()
    columnas = {
        col.get('clave'): col
        for col in (config.get('columnas') or [])
        if isinstance(col, dict) and col.get('clave')
    }
    dias_matriz_vistos = set()
    normalizadas = []
    for numero, fila in enumerate(valor, start=1):
        if not isinstance(fila, dict):
            errores.append(
                f'"{campo.etiqueta}" fila {numero}: formato inválido.'
            )
            continue
        limpia = {
            clave: (
                'si' if dato is True else ('no' if dato is False else (str(dato).strip() if dato is not None else ''))
            )
            for clave, dato in fila.items()
        }
        if filas_fijas and col_fija and numero <= len(filas_fijas):
            limpia[col_fija] = str(filas_fijas[numero - 1])

        if matriz_cfg:
            c_dia = matriz_cfg.get('clave_dia', 'dia')
            c_banda = matriz_cfg.get('clave_banda', 'banda')
            val_dia = limpia.get(c_dia, '')
            val_banda = limpia.get(c_banda, '')
            if (val_dia != '') != (val_banda != ''):
                errores.append(
                    f'"{campo.etiqueta}" (fila {numero}): debe seleccionar día y valor.'
                )
            if val_dia != '':
                try:
                    d_flt = float(str(val_dia).replace(',', '.'))
                except (TypeError, ValueError):
                    d_flt = None
                if (
                    d_flt is None
                    or not math.isfinite(d_flt)
                    or not d_flt.is_integer()
                    or not (1 <= int(d_flt) <= dias_max)
                ):
                    errores.append(
                        f'"{campo.etiqueta}" (fila {numero}): el día debe estar entre 1 y {dias_max}.'
                    )
                else:
                    dia_int = int(d_flt)
                    if dia_int in dias_matriz_vistos:
                        errores.append(
                            f'"{campo.etiqueta}" (fila {numero}): el día {dia_int} está repetido.'
                        )
                    else:
                        dias_matriz_vistos.add(dia_int)
            if val_banda != '' and (matriz_cfg.get('mapa_filas') or {}):
                bandas_validas = {
                    str(k).strip().lower()
                    for k in (matriz_cfg.get('mapa_filas') or {})
                }
                if str(val_banda).strip().lower() not in bandas_validas:
                    errores.append(
                        f'"{campo.etiqueta}" (fila {numero}): el valor "{val_banda}" no corresponde a la cuadrícula.'
                    )

        for clave, col in columnas.items():
            etiqueta = col.get('etiqueta') or clave
            bruto = limpia.get(clave, '')
            if bruto == '':
                continue
            normalizado, error = _validar_valor_columna(col, bruto, etiqueta, numero)
            if error:
                errores.append(error)
                continue
            limpia[clave] = normalizado
        normalizadas.append(limpia)
    return normalizadas, errores


def _tabla_fijas_sin_datos(campo, valor):
    """True si la tabla con ``filas_fijas`` tiene todas sus columnas editables vacías."""
    config = campo.config_tabla or {}
    if not config.get('filas_fijas') or not isinstance(valor, list):
        return False
    editables = [
        col.get('clave')
        for col in (config.get('columnas') or [])
        if isinstance(col, dict)
        and col.get('clave')
        and not col.get('solo_lectura')
        and not col.get('preservar')
    ]
    if not editables:
        return False
    for fila in valor:
        if isinstance(fila, dict) and any(not _es_valor_vacio(fila.get(k)) for k in editables):
            return False
    return True


def _select_valores_validos(campo):
    """Lista de cadenas válidas de ``campo.opciones`` (preservando ``'0'``)."""
    opt_vals = []
    for o in (campo.opciones or []):
        if isinstance(o, dict):
            if 'valor' in o and o['valor'] is not None:
                raw_o = o['valor']
            else:
                raw_o = o.get('etiqueta', o.get('label', ''))
        else:
            raw_o = o
        opt_vals.append(str(raw_o).strip())
    return opt_vals


def _es_valor_vacio(valor):
    """True para None, '', [] o string en blanco; False para 0 o False."""
    if valor is None or valor == '' or valor == []:
        return True
    if isinstance(valor, str) and not valor.strip():
        return True
    return False


_FS_FOR_006_CATS_5 = {
    'fruver',
    'carnicos',
    'lacteos y embutidos',
    'panaderia y pasteleria',
    'viveres',
    'desechable',
    'confiteria y bebidas',
}
_FS_FOR_006_CATS_4 = {
    'papeleria',
    'provision de ambiente para las operaciones',
    'servicio de compras de pth',
}
_FS_FOR_006_CAT_2 = 'provision de infraestructura'


def _validar_reglas_cruzadas_formato(formato, respuestas, *, parcial=False):
    """Reglas de consistencia cruzada por formato que un campo aislado no ve."""
    if getattr(formato, 'codigo', '') != 'FS-FOR-006':
        return []
    cat = str(respuestas.get('categoria') or '').strip().lower()
    if cat == _FS_FOR_006_CAT_2:
        requeridos = ('criterio_1', 'criterio_2')
        no_aplica = ('criterio_3', 'criterio_4', 'criterio_5')
        desc_cat = 'Provisión de Infraestructura (2 criterios)'
    elif cat in _FS_FOR_006_CATS_4:
        requeridos = ('criterio_1', 'criterio_2', 'criterio_3', 'criterio_4')
        no_aplica = ('criterio_5',)
        desc_cat = 'esa categoría (4 criterios)'
    elif cat in _FS_FOR_006_CATS_5:
        requeridos = (
            'criterio_1', 'criterio_2', 'criterio_3', 'criterio_4', 'criterio_5',
        )
        no_aplica = ()
        desc_cat = 'esa categoría (5 criterios)'
    else:
        return []

    errores = []
    for clave_na in no_aplica:
        val = str(respuestas.get(clave_na) or '').strip()
        if val and val != '-':
            num = clave_na.split('_')[-1]
            errores.append(
                f'El Criterio {num} no aplica para {desc_cat}: '
                f"déjalo vacío o selecciona '-'."
            )
    if not parcial:
        for clave_req in requeridos:
            val = str(respuestas.get(clave_req) or '').strip()
            num = clave_req.split('_')[-1]
            if not val or val == '-':
                errores.append(
                    f'El Criterio {num} es obligatorio y requiere puntaje numérico '
                    f'(2, 1 o 0) para {desc_cat}.'
                )
    return errores


def validar_respuestas(formato, data, parcial=False):
    """Valida las respuestas del formulario dinámico contra el formato.

    Args:
        formato: Objeto Formato con campos.
        data: QueryDict con los datos POST.
        parcial: Si True, no exige campos requeridos (modo borrador).

    Returns:
        (respuestas_dict, errores_list)
    """
    respuestas = {}
    errores = []
    campos = formato.get_todos_los_campos()

    for campo in campos:
        raw_val = data.get(f'campo_{campo.clave}', '')
        valor = raw_val.strip() if isinstance(raw_val, str) else raw_val

        if campo.tipo == 'checkbox_grupo':
            valores = data.getlist(f'campo_{campo.clave}')
            valor = [v for v in valores if v]

        if campo.tipo == 'tabla':
            import json
            raw = data.get(f'campo_{campo.clave}', '[]')
            if isinstance(raw, str) and raw.strip():
                try:
                    valor = json.loads(raw)
                except (json.JSONDecodeError, TypeError):
                    valor = []
                    errores.append(f'El campo "{campo.etiqueta}" tiene datos de tabla inválidos.')
                    continue
            else:
                valor = raw if isinstance(raw, list) else []
            valor, errores_tabla = _validar_tabla(campo, valor)
            errores.extend(errores_tabla)

        es_auto = campo.origen != 'usuario'
        es_vacio = _es_valor_vacio(valor)
        if campo.tipo == 'tabla' and not es_vacio and _tabla_fijas_sin_datos(campo, valor):
            es_vacio = True

        if campo.requerido and es_vacio and not parcial and not es_auto:
            errores.append(f'El campo "{campo.etiqueta}" es obligatorio.')
            continue

        if not es_vacio and campo.tipo == 'fecha':
            fecha_norm = _normalizar_fecha_str(valor)
            if fecha_norm is None:
                errores.append(f'El campo "{campo.etiqueta}" debe tener una fecha válida.')
                continue
            valor = fecha_norm

        if not es_vacio and campo.tipo in ('entero', 'numero'):
            permitir_neg = bool((campo.config_tabla or {}).get('permitir_negativos'))
            valor, err_num = _validar_escalar_numerico(
                campo.tipo, valor, campo.etiqueta, permitir_negativos=permitir_neg,
            )
            if err_num:
                errores.append(err_num)
                continue

        if not es_vacio and campo.tipo == 'select' and campo.opciones:
            opt_vals = _select_valores_validos(campo)
            if str(valor).strip() not in opt_vals:
                errores.append(
                    f'El valor "{valor}" no es válido para "{campo.etiqueta}". Opciones: {", ".join(opt_vals)}'
                )

        if not _es_valor_vacio(valor):
            respuestas[campo.clave] = valor

    errores.extend(_validar_reglas_cruzadas_formato(formato, respuestas, parcial=parcial))
    return respuestas, errores


def validar_respuestas_guardadas(formato, respuestas):
    """Valida respuestas guardadas (dict) contra el formato. Solo requiere campos de usuario.

    Returns:
        errores_list
    """
    errores = []
    campos = formato.get_todos_los_campos()

    for campo in campos:
        if campo.origen != 'usuario':
            continue
        valor = respuestas.get(campo.clave, '')
        if isinstance(valor, list):
            valor = [v for v in valor if v not in (None, '')]
        if not isinstance(valor, list) and campo.tipo == 'checkbox_grupo':
            valor = []

        es_vacio = _es_valor_vacio(valor)
        if campo.tipo == 'tabla' and not es_vacio and _tabla_fijas_sin_datos(campo, valor):
            es_vacio = True
        if campo.requerido and es_vacio:
            errores.append(f'El campo "{campo.etiqueta}" es obligatorio.')
            continue

        if not es_vacio and campo.tipo == 'fecha':
            if _normalizar_fecha_str(valor) is None:
                errores.append(f'El campo "{campo.etiqueta}" debe tener una fecha válida.')

        if not es_vacio and campo.tipo in ('entero', 'numero'):
            permitir_neg = bool((campo.config_tabla or {}).get('permitir_negativos'))
            _, err_num = _validar_escalar_numerico(
                campo.tipo, valor, campo.etiqueta, permitir_negativos=permitir_neg,
            )
            if err_num:
                errores.append(err_num)

        if not es_vacio and campo.tipo == 'select' and campo.opciones:
            opt_vals = _select_valores_validos(campo)
            if str(valor).strip() not in opt_vals:
                errores.append(f'El valor "{valor}" no es válido para "{campo.etiqueta}".')

        if campo.tipo == 'tabla':
            _, errores_tabla = _validar_tabla(campo, valor)
            errores.extend(errores_tabla)

    errores.extend(_validar_reglas_cruzadas_formato(formato, respuestas, parcial=False))
    return errores


class DocumentoSinCodigoForm(forms.ModelForm):
    """Alta/edición de un documento sin código (personal o soporte SGC).

    El campo ``ambito`` no se edita aquí: lo fija la vista. Para ``personal``
    se ocultan los campos institucionales (empresa, departamento, referencia,
    retención, ubicación…), que forman parte del soporte SGC / Lista Maestra.
    """

    class Meta:
        model = DocumentoSinCodigo
        fields = [
            'titulo', 'descripcion', 'archivo', 'referencia', 'clasificacion',
            'empresa', 'responsable_texto', 'fecha',
            'periodo_retencion', 'ubicacion',
        ]
        widgets = {
            'titulo': forms.TextInput(attrs={
                'class': 'form-input', 'placeholder': 'Ej. Factura proveedor 0012',
            }),
            'descripcion': forms.Textarea(attrs={
                'class': 'form-input', 'rows': 3, 'placeholder': ' ',
            }),
            'archivo': forms.FileInput(attrs={'class': 'form-input'}),
            'referencia': forms.TextInput(attrs={
                'class': 'form-input', 'placeholder': 'Nº de factura, ticket, orden…',
            }),
            'clasificacion': forms.Select(attrs={'class': 'form-input'}),
            'empresa': forms.TextInput(attrs={'class': 'form-input'}),
            'responsable_texto': forms.TextInput(attrs={
                'class': 'form-input', 'placeholder': 'Ej. Junta Directiva',
            }),
            'fecha': forms.DateInput(attrs={'class': 'form-input', 'type': 'date'}),
            'periodo_retencion': forms.Select(attrs={'class': 'form-input'}),
            'ubicacion': forms.TextInput(attrs={
                'class': 'form-input',
                'placeholder': 'Ej. Digital/ Carpeta SGC',
            }),
        }

    #: Campos exclusivos del soporte institucional (SGC).
    CAMPOS_SGC = (
        'referencia', 'clasificacion', 'empresa',
        'responsable_texto', 'periodo_retencion', 'ubicacion',
    )

    def __init__(self, *args, ambito='personal', **kwargs):
        super().__init__(*args, **kwargs)
        self.ambito = ambito
        # Al crear, el archivo es obligatorio (es un documento a resguardar).
        if not self.instance.pk:
            self.fields['archivo'].required = True
        if ambito == 'personal':
            for nombre in self.CAMPOS_SGC:
                self.fields.pop(nombre, None)
        else:
            self.fields['periodo_retencion'].queryset = Periodo.objects.filter(
                activo=True,
            )
