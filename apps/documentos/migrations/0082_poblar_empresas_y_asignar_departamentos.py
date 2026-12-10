from django.db import migrations

from documentos.services.empresas import EMPRESAS_OFICIALES, MAPA_EMPRESA_POR_DEPTO


def poblar_empresas_y_asignar_departamentos(apps, schema_editor):
    Empresa = apps.get_model('documentos', 'Empresa')
    Departamento = apps.get_model('documentos', 'Departamento')

    empresas_por_codigo = {}
    for item in EMPRESAS_OFICIALES:
        emp, _ = Empresa.objects.get_or_create(
            codigo=item['codigo'],
            defaults={
                'nombre': item['nombre'],
                'color': item['color'],
                'es_corporativo': item['es_corporativo'],
                'orden': item['orden'],
                'activo': True,
            },
        )
        empresas_por_codigo[emp.codigo] = emp

    for depto in Departamento.objects.filter(empresa__isnull=True):
        codigo_emp = MAPA_EMPRESA_POR_DEPTO.get(depto.codigo)
        emp = empresas_por_codigo.get(codigo_emp)
        if emp is not None:
            depto.empresa_id = emp.id
            depto.save(update_fields=['empresa'])


class Migration(migrations.Migration):

    dependencies = [
        ('documentos', '0081_empresa_y_departamento_empresa'),
    ]

    operations = [
        migrations.RunPython(
            poblar_empresas_y_asignar_departamentos,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
