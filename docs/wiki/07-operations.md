# Эксплуатация и разбор ошибок

Диагностику начинай с определения слоя. Браузерный симптом не всегда означает, что неисправен сам PHP или Kubernetes.

## Проверка работающего k3s

Эта проверка выполняется отдельно на машине, у которой есть `kubectl` и доступ к кластеру. На VPS используется `sudo k3s kubectl`; команды ниже предполагают уже настроенный kubectl. VM не считается production-кластером:

~~~bash
bash scripts/health.sh
~~~

Скрипт проверяет готовность нод и подов, Nginx/PHP/PostgreSQL/Redis и включённый Telegram bot, страницы сайта и TechSupport, анонимную сессию PHP, защиту скачивания бэкапа, Prometheus, Grafana, Alertmanager, Nginx/Blackbox exporter и правила приложения; также проверяется подключение PHP PDO pgsql и доступ к прикладным таблицам.

Webhook Telegram bot проверяется GET-запросом без отправки сообщения; ожидаемый ответ — HTTP 405. Скрипт ничего не применяет и не перезапускает, в БД не пишет. Он не проверяет вход пользователя, браузерный интерфейс, доставку сообщения в Telegram или доступность Telegram API.

`health.sh` — smoke-проверка работающего кластера. Тесты самого health-скрипта находятся в `scripts/test_health.py` и входят в обычный `scripts/check.sh`.

## Интеграционная проверка NetworkPolicy

`python3 -B scripts/security.py` проверяет фактические сетевые правила в доступном k3s-кластере. В отличие от обычных CI-проверок, этот сценарий создаёт временные namespace и поды-слушатели, а затем проверяет разрешённые и запрещённые подключения. Запускать его следует только на согласованном изолированном стенде.

Приложение, БД, рабочие тома и секреты в тестовые namespace не копируются. Проверки удаляют свои ресурсы после завершения; при принудительном завершении процесса очистка может не успеть выполниться. Перед ручным удалением сначала убедись, что namespace имеют метку тестового набора:

~~~bash
kubectl get namespaces -l security.distro-space/test-suite=networkpolicy
~~~

Нужны Python 3 с PyYAML, `kubectl` с правами создавать и удалять временные namespace/поды/NetworkPolicy и заранее загруженный образ `distro-nginx:1.9`. Скрипт не скачивает образ.

> [!IMPORTANT]
> Fixtures используют PostgreSQL 5432, Nginx 8080 и текущую сеть приложения. PASS автономных unit-тестов не подтверждает реальную фильтрацию трафика. Дополнительно сравни фактические спецификации восьми NetworkPolicy с Git (нужен kubeconfig нужного кластера и PyYAML):

~~~bash
python3 scripts/audit-live-policies.py --kubeconfig /absolute/path/to/test-kubeconfig
~~~

Аудит только читает политики `distro-space`, обнаруживает отсутствующие, лишние и изменённые правила. Он не подтверждает enforcement; для этого нужен отдельный сетевой тест. Не удаляй неизвестную политику без выяснения её назначения.

Сценарий проверяет разрешённые и запрещённые связи Traefik, Nginx, PHP, PostgreSQL, Redis, мониторинга и Telegram bot. Он не проверяет внешний HTTPS/API Telegram, IPv6 и firewall хоста. Автономные тесты логики этого сценария находятся в `scripts/test_security.py` и запускаются в Checks.

## Быстрая схема диагностики инфраструктуры

~~~mermaid
flowchart TD
    Symptom{"Какой симптом?"}
    Symptom -->|Bad Gateway| Gateway["Ingress и маршрут"]
    Gateway --> GatewaySvc["Service и готовые endpoints"]
    GatewaySvc --> GatewayPod["Готовность Nginx или PHP Pod"]
    GatewayPod --> GatewayPolicy["Разрешает ли NetworkPolicy нужный поток?"]

    Symptom -->|Grafana Forbidden| Source["Cloudflare: допустим ли источник?"]
    Source --> Forward["Traefik: прошёл ли PHP ForwardAuth?"]
    Forward --> Session["Есть ли действующая admin-сессия?"]
    Session --> GrafanaLogin["Отдельная авторизация Grafana"]

    Symptom -->|Prometheus TargetDown| Target["Состояние target в Prometheus"]
    Target --> ExporterSvc["Service, selector и endpoints экспортёра"]
    ExporterSvc --> ExporterPod["Готовность Pod и процесс"]
    ExporterPod --> TargetPolicy["Разрешает ли NetworkPolicy путь сбора?"]

    Symptom -->|Повторный старт бота| Rollout["Изменился ли образ или Pod template?"]
    Rollout --> Credentials["Изменились ли credentials fingerprint?"]
    Rollout --> Events["Проверить Pod events и логи"]
~~~

## CSS или изображение возвращает 404

Проверь:

1. URL ассета в HTML и регистр имени файла;
2. существует ли этот файл в репозитории и входит ли он в публичную директорию;
3. не устарел ли путь в Nginx-образе или кэш браузера;
4. обслуживает ли запрос нужный Nginx Ingress и Service.

Статические файлы находятся в Nginx-образе. Пересборка PHP не добавит отсутствующий CSS в Nginx.

## Сайт возвращает Bad Gateway

Последовательно проверь:

1. выбрал ли Traefik правильный Ingress;
2. есть ли у Nginx Service готовые endpoints;
3. готовы ли Nginx Pod и его readiness-проверки;
4. если запрос PHP-страницы — доступен ли PHP Service и готов ли PHP-FPM;
5. разрешает ли NetworkPolicy нужное направление.

Ошибка на границе Cloudflare может скрывать исходный ответ от Traefik, поэтому полезно сопоставить внешний симптом с access log и состоянием ресурсов внутри кластера.

## Grafana отвечает Forbidden или недоступна

- Forbidden обычно указывает на ограничение источника или отказ PHP ForwardAuth. Проверь, что авторизация сайта действует и роль соответствует требованиям.
- Ошибка входа после прохождения ForwardAuth относится к учётной записи Grafana.
- Gateway-ошибка требует проверить Ingress, middleware, Service и готовность Grafana Pod.

Не отключай защитный middleware для диагностики на публичном окружении. Сначала установи, какой слой отказал.

## Prometheus сообщает TargetDown

Проверь состояние конкретной цели в Prometheus, затем:

- существует ли Service экспортёра;
- совпадают ли его селектор и labels готового Pod;
- готов ли Pod и слушает ли ожидаемый процесс;
- допускает ли NetworkPolicy путь от Prometheus до цели;
- если цель Blackbox — отвечает ли сам проверяемый сервис.

TargetDown описывает неработающую цель сбора метрик; он не всегда означает, что пользователи не могут открыть сайт.

После удаления MySQL посмотри активные targets и запросы `probe_success{job="distro-http"}`, `probe_http_status_code{job="distro-http"}`, `up{job=~"mysql|mysql-tcp"}`. Две HTTP-цели должны возвращать 1 (код 200); MySQL-целей в активном списке быть не должно. Старые значения label/job или логи Blackbox не доказывают, что цель ещё активна.

~~~bash
kubectl -n monitoring get deployment,svc,servicemonitor,probe
kubectl -n monitoring get probe distro-http -o yaml
kubectl -n monitoring logs deployment/blackbox-exporter --tail=80
~~~

В текущем коде health-check проверяет весь вектор `probe_success`; при ошибке конкретизируй, какой job и instance возвращают ноль, прежде чем менять правила.

## В Telegram повторяется «Бот запущен!»

Это сообщение отправляется при запуске Go-процесса. Новый образ бота или изменение его credentials закономерно запускают Pod заново. Перезапуск также возможен после сбоя процесса или по решению kubelet.

В Deploy-логе проверь, какие образы выбраны по fingerprint. Если бот не менялся, проверь результат применения Deployment и события Pod: причины могут быть вне сборки образа. Повторное сообщение само по себе не означает, что бот получил алерт от Prometheus.

## Изменение схемы PostgreSQL

Обычный Deploy не является миграцией базы. Перед изменением таблиц нужно определить:

- совместимы ли старая и новая версии приложения во время rollout;
- как сохранить и проверить резервную копию;
- как применить миграцию и что делать при частичном отказе;
- как подтвердить данные после обновления.

Единственный файл начальной схемы — `k3s/postgres/schema.sql`. Он применяется при создании пустой БД; изменение этого файла не меняет уже существующие таблицы.

## Резервное копирование PostgreSQL

Автоматический бэкап выполняет systemd timer `distro-postgres-backup.timer`. Скрипт вызывает `pg_dump --format=custom --no-owner --no-privileges` внутри `postgres-0`, исключает `public.sym_*`, проверяет непустой архив и его список через `pg_restore --list`. Готовые файлы сохраняются в `/root/backups/distro-space/postgres/` с правами 0600. По умолчанию расписание — 03:00 в часовом поясе VPS, срок хранения — 14 дней по параметру очистки.

~~~bash
sudo systemctl list-timers distro-postgres-backup.timer --all
sudo journalctl -u distro-postgres-backup.service -n 40 --no-pager
sudo ls -lh /root/backups/distro-space/postgres/
~~~

Параметры Ansible: `distro_postgres_backup_enabled` (по умолчанию true), `distro_postgres_backup_root` (`/root/backups/distro-space`), `distro_postgres_backup_retention_days` (14, допустимо 7–365), `distro_postgres_backup_schedule` (`*-*-* 03:00:00`). Старые `distro_mysql_backup_*` принимаются как fallback для совместимости; задавай новые имена в inventory. `site.yml` и `deploy.yml` поддерживают только PostgreSQL timer. Старый MySQL timer на ранее настроенном VPS может остаться: после подтверждения работоспособности PostgreSQL backup оператор может отключить его отдельно, если он существует. Исторические дампы и PVC не удаляй.

Ручной свежий бэкап:

~~~bash
sudo systemctl start distro-postgres-backup.service
sudo journalctl -u distro-postgres-backup.service -n 40 --no-pager
sudo ls -lh /root/backups/distro-space/postgres/
~~~

Ожидается `POSTGRES_BACKUP=OK`. Скрипт использует `flock`, временный файл, проверку непустого архива и `pg_restore --list` до публикации файла. Таймер Persistent=true восполняет пропущенный запуск после включения. Бэкап локальный: при потере диска он может исчезнуть вместе с базой. Храни независимую зашифрованную копию вне VPS.

Наличие архива и успешный `pg_restore --list` не равны успешному восстановлению. Проверяй восстановление в изолированную БД; роли и grants подготавливаются отдельно. Бэкап из админ-панели создаётся другим обработчиком через прикладную роль, выдаёт plain SQL и требует действующую сессию администратора и CSRF.

## Проверка подключения PostgreSQL

~~~bash
kubectl -n distro-space get sts postgres
kubectl -n distro-space get pvc postgres-data-postgres-0
kubectl -n distro-space exec deployment/php -c php -- php -r 'echo getenv("DB_DRIVER"), PHP_EOL; print_r(PDO::getAvailableDrivers());'
kubectl -n distro-space exec postgres-0 -- sh -ec 'export PGPASSWORD="$POSTGRES_PASSWORD"; exec psql -X -w -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT version FROM public.schema_version;"'
~~~

Команды читают состояние и не выводят пароли. Полный `health.sh` выполняет отдельную проверку подключения прикладной роли из PHP. Не используй подготовительный PostgreSQL overlay для перезапуска рабочей БД.

## Безопасные первые команды

Перед командами убедись, что kubectl подключён к нужному кластеру. Следующие команды только читают состояние:

~~~bash
kubectl get pods -A
kubectl get deployments,statefulsets,services,ingress -n distro-space
kubectl get events -n distro-space --sort-by=.lastTimestamp
kubectl logs deployment/nginx -n distro-space
~~~

Не удаляй Pod, PVC, Secret или namespace как первый диагностический шаг. Перезапуск может скрыть симптом, а удаление постоянного тома способно привести к потере данных.

## Приёмка после обновления и восстановление

До merge проверь свежий дамп и независимую копию, сохрани UID PVC/PV и идентификатор StatefulSet. После Deploy сравни те же значения и проверь сайт, вход, заявки и чат. Команды на VPS:

~~~bash
sudo k3s kubectl -n distro-space get sts postgres -o jsonpath='{.metadata.uid}{"\n"}'
sudo k3s kubectl -n distro-space get pvc postgres-data-postgres-0 -o jsonpath='{.metadata.uid}{"\t"}{.spec.volumeName}{"\n"}'
sudo k3s kubectl get pv
sudo k3s kubectl -n distro-space get networkpolicy
sudo systemctl list-timers distro-postgres-backup.timer --all
~~~

На изолированном PostgreSQL 17 стенде создай **отдельную пустую БД** и восстанови custom dump через `pg_restore --exit-on-error --no-owner --no-privileges -d <test_database> <backup.dump>` (подставь локальные имена и используй защищённую аутентификацию). Не накатывай дамп поверх рабочей базы и не используй `--clean` для production. Для восстановления сервиса на новом VPS отдельно подготовь PostgreSQL credentials, роли и grants из Ansible; начальная схема и полный dump не должны применяться поверх друг друга без продуманного сценария. Проверь таблицы, строки, ограничения, последовательности, доступ прикладной роли и функциональные сценарии. Сохранение UID проверяет идентичность хранилища, но не заменяет проверку данных.

Подробнее: [рефакторинг и критерии приёмки](../refactoring.md).
