@echo off
python -c "import secrets; keys=[('SECRET_KEY',48),('AUDIT_HMAC_KEY',48),('DB_PASSWORD',32),('RABBITMQ_PASS',32),('REDIS_PASSWORD',32),('MONGO_PASSWORD',32)]; print('\n'.join(f'{k}={secrets.token_urlsafe(n)}' for k,n in keys))"
pause
