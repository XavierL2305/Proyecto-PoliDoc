# Checklist de Salida a Producción Piloto — POLIDOC (Jefaturas)

## 1. Alcance del piloto
- **Usuarios autorizados:** Jefes de Departamento, Delegados de Jefatura, Dirección (GG), SGC, Auditoría Interna y Administradores (configurable en vivo en **Configuración → Control de Acceso y Lanzamiento** `/documentos/configuracion/acceso/`).
- **Módulos habilitados:**
  1. Descripciones de Procesos (DPR · `SGC-FOR-017`)
  2. Indicadores de Gestión
  3. Contexto Anual (Porter, PESTEL, FODA, PTR/PAO)
  4. Asesor IA ISO 9001 (habilitado para `Administrador`, `Jefe de Departamento`, GG, SGC y Auditoría con cuotas diarias)

---

## 2. Preparación de entorno y secretos (`.env`)
1. Copiar `.env.prod.example` a `.env` y reemplazar todos los valores `REEMPLAZAR-*`:
   - `SECRET_KEY` (64+ caracteres aleatorios).
   - `AUDIT_HMAC_KEY` (clave HMAC independiente de `SECRET_KEY`, respaldar en gestor de secretos).
   - Credenciales únicas para `DB_PASSWORD`, `RABBITMQ_PASS`, `REDIS_PASSWORD` y `MONGO_PASSWORD`.
   - `GEMINI_API_KEY` vigente.
   - Parámetros reales de Active Directory (`AUTH_LDAP_*`) y correo SMTP / Gmail API.
   - Si una clave contiene `$`, encerrar el valor entre comillas simples `'...'` en `.env`.
2. Verificar `DEBUG=False`, `AUDIT_FAIL_CLOSED=True` y `CORS_ALLOW_ALL_ORIGINS=False`.
3. Verificar certificados TLS y `server_name` en `deploy/nginx/polidoc.conf`.

---

## 3. Levantamiento con Docker Producción Hardened
```bash
# Validar configuración del compose
docker compose -f docker-compose.prod.yml config

# Construir imágenes sin dependencias de desarrollo y levantar servicios
docker compose -f docker-compose.prod.yml up -d --build

# Verificar salud de la app
curl -fsS http://127.0.0.1:8001/health/
```
Notas de seguridad incluidas en `docker-compose.prod.yml`:
- `postgres`, `rabbitmq`, `redis` y `mongodb` no exponen puertos al exterior (solo red interna Docker).
- `web` escucha únicamente en `127.0.0.1:8001` detrás de Nginx (`HTTPS`).
- `mongo_express` queda eliminado.
- `web` ejecuta Gunicorn con usuario no-root (`polidoc`), `migrate`, `collectstatic` y `compress --force`.

---

## 4. Migración selectiva desde la BD de desarrollo (paquete `.zip` portable)
En lugar de volcar toda la base con datos de prueba, usa el paquete selectivo que exporta únicamente catálogos base, los 47 formatos, documentos de `FS`, borradores de `acastellano`, `SGC-ORG-001`, `FS-MAP-001`, `SGC-PRG-001`, `FAC-PRE-004`, indicadores, referencias y sus archivos reales en `media/` (**sin contraseñas ni usuarios sintéticos**; los usuarios reales se enlazan automáticamente por `username` al autenticarse con Active Directory):

```bash
# 1) En desarrollo (origen), generar el paquete portable:
docker exec polidoc_web python manage.py exportar_paquete_produccion --output /app/data/paquete_produccion_polidoc.zip

# 2) Copiar `data/paquete_produccion_polidoc.zip` al servidor de producción y verificar en seco:
docker exec polidoc_web python manage.py importar_paquete_produccion /app/data/paquete_produccion_polidoc.zip --dry-run

# 3) En producción (PostgreSQL limpio tras `migrate`), importar y activar Piloto Jefaturas:
docker exec polidoc_web python manage.py importar_paquete_produccion /app/data/paquete_produccion_polidoc.zip
```
*(Si deseas importar sin activar el preset Piloto Jefaturas todavía, agrega `--sin-piloto`.)*

---

## 5. Activación del Piloto Jefaturas y limpieza de cuentas de prueba
```bash
# 1) Previsualizar cambios (no modifica BD):
docker exec polidoc_web python manage.py preparar_piloto_produccion --dry-run

# 2) Aplicar configuración del piloto y desactivar usuarios sintéticos loadtest_*:
docker exec polidoc_web python manage.py preparar_piloto_produccion --aplicar --desactivar-cuentas-prueba
```
También puedes ajustar roles, mensaje institucional o habilitar progresivamente nuevos módulos (Lista Maestra, Organigrama, Minutas, Formatos, etc.) desde `/documentos/configuracion/acceso/` sin reiniciar contenedores.

---

## 6. Respaldos recomendados (cron diario en el servidor)
- **PostgreSQL:** `docker exec polidoc_postgres pg_dump -U polidoc polidoc | gzip > /backups/polidoc_pg_$(date +%F).sql.gz`
- **MongoDB (Auditoría):** `docker exec polidoc_mongodb mongodump --username "$MONGO_USER" --password "$MONGO_PASSWORD" --authenticationDatabase admin --archive=/backups/polidoc_mongo_$(date +%F).archive --gzip`
- **Media:** `rsync -a /var/lib/docker/volumes/<proj>_polidoc_media/_data/ /backups/media/`
