from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from autenticacion.models import PerfilUsuario
from documentos.models import Departamento


class Command(BaseCommand):
    help = (
        'Crea usuarios de prueba (uno por rol) para probar POLIDOC en local. '
        'Los usuarios usan el ModelBackend, por lo que pueden loguearse con '
        'usuario y contraseña sin depender de Active Directory.'
    )

    DEPARTAMENTO_BASE = 'TI'
    DEPARTAMENTO_GG = 'GG'

    # Cada entrada describe un usuario de prueba. `base=True` marca los usuarios
    # cuyo departamento puede reemplazarse con --departamento.
    USUARIOS = [
        {
            'username': 'Administrador',
            'first_name': 'Administrador',
            'last_name': '',
            'rol': 'administrador',
            'grupo_ldap': 'doc_administrador',
            'depto_codigo': None,
            'cedula': '00000000',
            'empleado': 'PRB-ADM',
            'es_admin_django': True,
            'usa_password_admin': True,
            'base': False,
        },
        {
            'username': 'lramirez',
            'first_name': 'Luis',
            'last_name': 'Ramírez',
            'rol': 'jefe_departamento',
            'grupo_ldap': 'doc_jefes',
            'depto_codigo': DEPARTAMENTO_BASE,
            'cedula': '25854753',
            'empleado': 'PRB-TI-JEF',
            'es_admin_django': False,
            'usa_password_admin': False,
            'base': True,
        },
        {
            'username': 'mrodriguez',
            'first_name': 'María',
            'last_name': 'Rodríguez',
            'rol': 'coordinador',
            'grupo_ldap': 'doc_coordinador',
            'depto_codigo': DEPARTAMENTO_BASE,
            'cedula': '8134856',
            'empleado': 'PRB-TI-COO',
            'es_admin_django': False,
            'usa_password_admin': False,
            'base': True,
        },
        {
            'username': 'jhernandez',
            'first_name': 'José',
            'last_name': 'Hernández',
            'rol': 'trabajador',
            'grupo_ldap': 'doc_trabajador',
            'depto_codigo': DEPARTAMENTO_BASE,
            'cedula': '14504437',
            'empleado': 'PRB-TI-TRA',
            'es_admin_django': False,
            'usa_password_admin': False,
            'base': True,
        },
        {
            'username': 'cdelgado',
            'first_name': 'Carmen',
            'last_name': 'Delgado',
            'rol': 'jefe_departamento',
            'grupo_ldap': 'doc_jefes',
            'depto_codigo': DEPARTAMENTO_GG,
            'cedula': '31865754',
            'empleado': 'PRB-GG-JEF',
            'es_admin_django': False,
            'usa_password_admin': False,
            'base': False,
        },
    ]

    # Cuentas estrictamente sintéticas para FS y SNd (no existen en AD).
    USUARIOS_FS_SND = [
        {
            'username': 'test_jefe_fs',
            'first_name': 'Jefe Prueba',
            'last_name': 'Fuente de Soda',
            'rol': 'jefe_departamento',
            'grupo_ldap': 'doc_jefes',
            'depto_codigo': 'FS',
            'cedula': '90000101',
            'empleado': 'PRB-FS-JEF',
            'es_admin_django': False,
            'usa_password_admin': False,
            'base': False,
        },
        {
            'username': 'test_trab_fs',
            'first_name': 'Trabajador Prueba',
            'last_name': 'Fuente de Soda',
            'rol': 'trabajador',
            'grupo_ldap': 'doc_trabajador',
            'depto_codigo': 'FS',
            'cedula': '90000102',
            'empleado': 'PRB-FS-TRA',
            'es_admin_django': False,
            'usa_password_admin': False,
            'base': False,
        },
        {
            'username': 'test_jefe_snd',
            'first_name': 'Jefe Prueba',
            'last_name': 'Nutrición y Dietética',
            'rol': 'jefe_departamento',
            'grupo_ldap': 'doc_jefes',
            'depto_codigo': 'SNd',
            'cedula': '90000201',
            'empleado': 'PRB-SND-JEF',
            'es_admin_django': False,
            'usa_password_admin': False,
            'base': False,
        },
        {
            'username': 'test_trab_snd',
            'first_name': 'Trabajador Prueba',
            'last_name': 'Nutrición y Dietética',
            'rol': 'trabajador',
            'grupo_ldap': 'doc_trabajador',
            'depto_codigo': 'SNd',
            'cedula': '90000202',
            'empleado': 'PRB-SND-TRA',
            'es_admin_django': False,
            'usa_password_admin': False,
            'base': False,
        },
    ]

    def add_arguments(self, parser):
        parser.add_argument(
            '--password',
            default='12345678',
            help='Contraseña de los usuarios de prueba no-admin (default: 12345678)',
        )
        parser.add_argument(
            '--admin-password',
            default='@rMag3d0n',
            help='Contraseña del usuario Administrador (default: @rMag3d0n)',
        )
        parser.add_argument(
            '--departamento',
            default=self.DEPARTAMENTO_BASE,
            help=(
                'Código del departamento para jefe/coordinador/trabajador '
                f'(default: {self.DEPARTAMENTO_BASE})'
            ),
        )
        parser.add_argument(
            '--incluir-fs-snd',
            action='store_true',
            help='Incluye las cuentas sintéticas locales test_jefe/trab para FS y SNd',
        )
        parser.add_argument(
            '--solo-fs-snd',
            action='store_true',
            help='Crea/actualiza únicamente las cuentas sintéticas locales FS y SNd',
        )
        parser.add_argument(
            '--forzar-jefe',
            action='store_true',
            help='Permite reemplazar un jefe ya asignado en el departamento destino',
        )
        parser.add_argument(
            '--borrar',
            action='store_true',
            help='Elimina los usuarios de prueba en vez de crearlos',
        )

    def _seleccionar_usuarios(self, options):
        """Devuelve la lista de definiciones según --solo-fs-snd / --incluir-fs-snd."""
        if options.get('solo_fs_snd') and options.get('incluir_fs_snd'):
            raise CommandError('No combine --solo-fs-snd e --incluir-fs-snd.')
        if options.get('solo_fs_snd'):
            return list(self.USUARIOS_FS_SND)
        if options.get('incluir_fs_snd'):
            return list(self.USUARIOS) + list(self.USUARIOS_FS_SND)
        return list(self.USUARIOS)

    def handle(self, *args, **options):
        usuarios_def = self._seleccionar_usuarios(options)
        usernames = [u['username'] for u in usuarios_def]

        if options['borrar']:
            self._borrar(usernames)
            return

        deptos_cache = {}
        creados = 0
        actualizados = 0
        resumen = []

        with transaction.atomic():
            for datos in usuarios_def:
                depto_codigo = options['departamento'] if datos['base'] else datos['depto_codigo']
                if depto_codigo and depto_codigo not in deptos_cache:
                    deptos_cache[depto_codigo] = self._obtener_departamento(depto_codigo)
                depto = deptos_cache.get(depto_codigo)

                if (
                    depto is not None
                    and datos['rol'] == 'jefe_departamento'
                    and depto.jefe_id is not None
                    and depto.jefe.username != datos['username']
                    and not options.get('forzar_jefe')
                ):
                    raise CommandError(
                        f'El departamento "{depto.codigo}" ya tiene como jefe a '
                        f'"{depto.jefe.username}". Use --forzar-jefe para reemplazarlo.'
                    )

            for datos in usuarios_def:
                username = datos['username']
                existia = User.objects.filter(username=username).exists()

                depto_codigo = options['departamento'] if datos['base'] else datos['depto_codigo']
                depto = deptos_cache.get(depto_codigo)

                password = (
                    options['admin_password']
                    if datos['usa_password_admin']
                    else options['password']
                )

                user, _ = User.objects.update_or_create(
                    username=username,
                    defaults={
                        'first_name': datos['first_name'],
                        'last_name': datos['last_name'],
                        'is_active': True,
                        'is_staff': datos['es_admin_django'],
                        'is_superuser': datos['es_admin_django'],
                        'password': make_password(password),
                    },
                )

                PerfilUsuario.objects.update_or_create(
                    usuario=user,
                    defaults={
                        'grupo_ldap': datos['grupo_ldap'],
                        'rol': datos['rol'],
                        'departamento': depto,
                        'departamento_texto': depto.nombre if depto else '',
                        'cedula_identidad': datos['cedula'],
                        'numero_empleado': datos['empleado'],
                    },
                )

                if existia:
                    actualizados += 1
                else:
                    creados += 1

                resumen.append((
                    username,
                    f"{datos['first_name']} {datos['last_name']}".strip() or '—',
                    datos['rol'],
                    depto.codigo if depto else '—',
                    password,
                ))

        self._imprimir_resumen(resumen)
        self.stdout.write('')
        self.stdout.write(
            self.style.SUCCESS(
                f'Usuarios de prueba listos: {creados} creados, '
                f'{actualizados} actualizados (total: {len(resumen)}).'
            )
        )

    def _obtener_departamento(self, codigo):
        depto = Departamento.objects.filter(codigo=codigo).first()
        if depto is None:
            raise CommandError(
                f'No existe el departamento con código "{codigo}". '
                'Ejecuta "python manage.py poblar_departamentos" primero.'
            )
        return depto

    def _borrar(self, usernames):
        eliminados = 0
        with transaction.atomic():
            # Libera primero la jefatura para que pasos pendientes pasen a espera en vez de perderse por CASCADE.
            for perfil in PerfilUsuario.objects.filter(
                usuario__username__in=usernames,
                rol='jefe_departamento',
            ).select_related('usuario', 'departamento'):
                perfil.rol = 'trabajador'
                perfil.save(update_fields=['rol'])

            for username in usernames:
                borrados, _ = User.objects.filter(username=username).delete()
                if borrados:
                    eliminados += 1
                    self.stdout.write(f'  Eliminado: {username}')
        self.stdout.write(
            self.style.SUCCESS(
                f'Usuarios de prueba eliminados: {eliminados}'
            )
        )

    def _imprimir_resumen(self, filas):
        self.stdout.write('')
        self.stdout.write(
            self.style.MIGRATE_HEADING(
                '  Usuario          Nombre                 Rol                  Depto  Contraseña'
            )
        )
        for username, nombre, rol, depto, password in filas:
            self.stdout.write(
                f'  {username:<16} {nombre:<22} {rol:<20} {depto:<6} {password}'
            )
