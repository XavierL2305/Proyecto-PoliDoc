from django import forms
from django.core.exceptions import ValidationError
from .models import PerfilUsuario


class CedulaForm(forms.Form):
    """Paso 1 de la verificación de cédula contra RRHH.

    Se mantiene separado de ``EditarPerfilForm`` para que buscar/confirmar la
    cédula no descarte los demás datos que el usuario estaba editando.
    """

    cedula_identidad = forms.CharField(
        label='Cédula de identidad',
        max_length=20,
        widget=forms.TextInput(attrs={
            'class': 'form-input',
            'inputmode': 'numeric',
            'autocomplete': 'off',
            'placeholder': 'Ej: 12345678',
        }),
    )

    def __init__(self, *args, instance=None, **kwargs):
        self.instance = instance
        super().__init__(*args, **kwargs)
        if instance is None or not instance.pk:
            return
        if instance.cedula_identidad:
            self.fields['cedula_identidad'].initial = instance.cedula_identidad
        usuario = instance.usuario
        es_admin = getattr(instance, 'es_administrador', False) or (
            usuario is not None and usuario.is_superuser
        )
        if instance.cedula_verificada_rrhh and not es_admin:
            self.fields['cedula_identidad'].disabled = True
            self.fields['cedula_identidad'].help_text = (
                'Verificada en RRHH: solo un administrador puede modificarla.'
            )

    def clean_cedula_identidad(self):
        from .services.rrhh_sync import validar_y_limpiar_cedula

        try:
            digitos = validar_y_limpiar_cedula(
                self.cleaned_data.get('cedula_identidad'),
            )
        except ValueError as exc:
            raise ValidationError(str(exc))

        existente = PerfilUsuario.objects.filter(cedula_identidad=digitos)
        if self.instance is not None and self.instance.pk:
            existente = existente.exclude(pk=self.instance.pk)
        if existente.exists():
            raise ValidationError(
                'Esa cédula ya está registrada por otro usuario.',
            )
        return digitos


def _validar_imagen_perfil(foto):
    """Valida, orienta por EXIF y optimiza la foto de perfil (máx. 256x256 px)."""
    from io import BytesIO
    import os

    from django.core.files.uploadedfile import InMemoryUploadedFile
    from django.db.models.fields.files import FieldFile

    if not foto or isinstance(foto, FieldFile):
        return foto

    if foto.size > 5 * 1024 * 1024:
        raise ValidationError('La imagen excede 5MB. Use una imagen más pequeña.')

    allowed_extensions = ['.jpg', '.jpeg', '.png', '.gif', '.webp']
    ext = os.path.splitext(foto.name)[1].lower()
    if ext not in allowed_extensions:
        raise ValidationError('Formato no permitido. Use JPG, JPEG, PNG, GIF o WEBP.')

    try:
        from PIL import Image, ImageOps, UnidentifiedImageError

        if hasattr(foto, 'seek'):
            foto.seek(0)
        with Image.open(foto) as img_raw:
            img = ImageOps.exif_transpose(img_raw)
            resampling = (
                Image.Resampling.LANCZOS
                if hasattr(Image, 'Resampling')
                else Image.LANCZOS
            )
            img.thumbnail((256, 256), resampling)

            base_nombre = os.path.splitext(os.path.basename(foto.name or 'avatar'))[0] or 'avatar'
            buf = BytesIO()
            tiene_alfa = img.mode in ('RGBA', 'LA') or (
                img.mode == 'P' and 'transparency' in img.info
            )
            try:
                img_webp = img.convert('RGBA' if tiene_alfa else 'RGB')
                img_webp.save(buf, format='WEBP', quality=82, method=4)
                ext_salida = '.webp'
                content_type = 'image/webp'
            except Exception:
                buf = BytesIO()
                if tiene_alfa:
                    img_rgba = img.convert('RGBA')
                    fondo = Image.new('RGB', img_rgba.size, (255, 255, 255))
                    fondo.paste(img_rgba, mask=img_rgba.split()[3])
                    img_jpg = fondo
                else:
                    img_jpg = img.convert('RGB')
                img_jpg.save(buf, format='JPEG', quality=84, optimize=True)
                ext_salida = '.jpg'
                content_type = 'image/jpeg'
    except (UnidentifiedImageError, OSError, ValueError):
        raise ValidationError('El archivo no es una imagen válida.')

    buf.seek(0)
    tamano = buf.getbuffer().nbytes
    return InMemoryUploadedFile(
        file=buf,
        field_name=getattr(foto, 'field_name', 'foto_perfil'),
        name=f'{base_nombre}{ext_salida}',
        content_type=content_type,
        size=tamano,
        charset=None,
    )


class FotoPerfilForm(forms.ModelForm):
    """Formulario dedicado para actualizar solo la foto de perfil desde el avatar."""

    class Meta:
        model = PerfilUsuario
        fields = ['foto_perfil']
        error_messages = {
            'foto_perfil': {
                'invalid_image': 'El archivo no es una imagen válida.',
            },
        }
        widgets = {
            'foto_perfil': forms.FileInput(attrs={
                'accept': 'image/jpeg,image/jpg,image/png,image/gif,image/webp',
            }),
        }

    def clean_foto_perfil(self):
        return _validar_imagen_perfil(self.cleaned_data.get('foto_perfil'))


class EditarPerfilForm(forms.ModelForm):
    email = forms.EmailField(
        required=False,
        label='Correo electrónico',
        widget=forms.EmailInput(attrs={
            'class': 'form-input',
            'placeholder': 'correo@dominio.com'
        }),
    )

    class Meta:
        model = PerfilUsuario
        fields = ['telefono', 'biografia', 'foto_perfil']
        error_messages = {
            'foto_perfil': {
                'invalid_image': 'El archivo no es una imagen válida.',
            },
        }
        widgets = {
            'telefono': forms.TextInput(attrs={
                'class': 'form-input',
                'placeholder': '+58 412 1234567'
            }),
            'biografia': forms.Textarea(attrs={
                'class': 'form-input form-textarea',
                'rows': 4,
                'placeholder': 'Cuéntanos sobre ti...'
            }),
            'foto_perfil': forms.FileInput(attrs={
                'accept': 'image/jpeg,image/jpg,image/png,image/gif,image/webp'
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields['email'].initial = self.instance.usuario.email

    def clean_foto_perfil(self):
        return _validar_imagen_perfil(self.cleaned_data.get('foto_perfil'))


class PreferenciasSidebarForm(forms.ModelForm):
    """Preferencias visuales de organización del menú lateral y diseño de perfil."""

    perfil_estilo = forms.ChoiceField(
        choices=PerfilUsuario.PERFIL_ESTILO_CHOICES,
        required=False,
        widget=forms.RadioSelect(),
    )
    contexto_estilo = forms.ChoiceField(
        choices=PerfilUsuario.CONTEXTO_ESTILO_CHOICES,
        required=False,
        widget=forms.RadioSelect(),
    )
    dashboard_estilo = forms.ChoiceField(
        choices=PerfilUsuario.DASHBOARD_ESTILO_CHOICES,
        required=False,
        widget=forms.RadioSelect(),
    )

    class Meta:
        model = PerfilUsuario
        fields = [
            'sidebar_estilo',
            'sidebar_acordeon',
            'perfil_estilo',
            'contexto_estilo',
            'dashboard_estilo',
        ]
        widgets = {
            'sidebar_estilo': forms.RadioSelect(),
            'sidebar_acordeon': forms.RadioSelect(),
        }

    def clean_perfil_estilo(self):
        valor = self.cleaned_data.get('perfil_estilo')
        if valor:
            return valor
        if self.instance and self.instance.pk:
            return self.instance.perfil_estilo
        return 'hero_tabs'

    def clean_contexto_estilo(self):
        valor = self.cleaned_data.get('contexto_estilo')
        if valor:
            return valor
        if self.instance and self.instance.pk:
            return self.instance.contexto_estilo
        return 'interactivo'

    def clean_dashboard_estilo(self):
        valor = self.cleaned_data.get('dashboard_estilo')
        if valor:
            return valor
        if self.instance and self.instance.pk:
            return self.instance.dashboard_estilo
        return 'operaciones'
