"""Importa un paquete .zip portable de producción de forma idempotente y sin contraseñas."""
from __future__ import annotations

from django.core.management.base import BaseCommand

from documentos.services.migracion_paquete import importar_paquete_zip


class Command(BaseCommand):
    help = (
        'Importa un paquete .zip generado por exportar_paquete_produccion en la BD destino '
        '(sin contraseñas locales; enlaza por username al autenticarse con Active Directory).'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            'archivo_zip',
            help='Ruta al archivo .zip exportado.',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Inspecciona el contenido del paquete sin modificar la BD ni MEDIA_ROOT.',
        )
        parser.add_argument(
            '--sin-piloto',
            action='store_true',
            help='No activa automáticamente el preset Piloto Jefaturas tras importar.',
        )

    def handle(self, *args, **options):
        dry_run = bool(options.get('dry_run'))
        activar_piloto = not bool(options.get('sin_piloto'))
        resumen = importar_paquete_zip(
            options['archivo_zip'],
            dry_run=dry_run,
            activar_piloto=activar_piloto,
        )
        if dry_run:
            conteos = resumen['conteos']
            self.stdout.write(
                self.style.NOTICE(
                    '=== DRY-RUN PAQUETE DE PRODUCCIÓN (sin cambios en BD) ===\n'
                    f"  Versión={resumen['meta'].get('version')} | Exportado={resumen['meta'].get('exportado_en')}\n"
                    f"  Documentos={conteos.get('documentos')} | Versiones={conteos.get('versiones')} | "
                    f"Indicadores={conteos.get('indicadores')} | Formatos={conteos.get('formatos')}\n"
                    f"  Archivos media en ZIP={resumen['archivos_media_zip']} | "
                    f"Usuarios stub AD={conteos.get('usuarios_stub')} | Piloto al importar={activar_piloto}"
                ),
            )
            return

        self.stdout.write(
            self.style.SUCCESS(
                'Paquete importado correctamente:\n'
                f"  Empresas={resumen['empresas']} | Deptos={resumen['departamentos']} | "
                f"Formatos={resumen['formatos']}\n"
                f"  Documentos={resumen['documentos']} | Versiones={resumen['versiones']} | "
                f"Referencias={resumen['referencias']}\n"
                f"  Indicadores={resumen['indicadores']} | IndicadorDPR={resumen['indicadores_dpr']} | "
                f"Secuencias={resumen['secuencias_actualizadas']}\n"
                f"  Usuarios stub AD={resumen['usuarios_stub']} | Archivos media={resumen['archivos_media']} | "
                f"Piloto Jefaturas activado={resumen['activar_piloto']}"
            ),
        )
