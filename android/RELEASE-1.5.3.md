# Мои финансы 1.5.3

Версия 1.5.3 подключается к `finance.hazbit.ru`. Подписанный APK с кодом версии 9 устанавливается поверх 1.5.2 на Android 8.0 и новее. После установки войдите под прежним логином и паролем. [Скачать APK](https://finance.hazbit.ru/moi-finansy.apk)

## Публикация на сайте

Передайте подписанный `moi-finansy-1.5.3.apk` на сервер в `/home/hazdeen/`. На сервере выполните команды из каталога приложения. Они публикуют APK, ссылку и QR-код в образе приложения.

```sh
git pull --ff-only &&
  (cd /home/hazdeen && sha256sum -c /opt/financial-tracker-tma/android/SHA256SUMS-1.5.3.txt) &&
  install -m 644 /home/hazdeen/moi-finansy-1.5.3.apk frontend/public/moi-finansy.apk &&
  docker compose build app &&
  docker compose up -d --wait app
```
