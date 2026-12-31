# Рефакторинг Distro-space: PostgreSQL-only и воспроизводимое развёртывание

**Период:** конец декабря 2026 года.  
**Статус:** изменения реализованы в ветке рефакторинга; Checks и Security пройдены по результатам автора. Полноценная установка на чистый сервер и состояние production после обновления подтверждаются отдельно.

## 1. Контекст и цель

Миграция MySQL → PostgreSQL уже перевела production-приложение на новую СУБД. После этого в репозитории сохранялись несколько способов развёртывания, копии Dockerfile и схем, задачи миграции и обратная совместимость PHP. Рефакторинг не переносит пользовательские данные повторно и не меняет архитектуру сайта с нуля: его цель — привести исходники, сборку, Ansible и документацию в соответствие с единственной рабочей архитектурой.

Цели: отказаться от MySQL и Docker Compose в активном коде; централизовать исходники сборки и SQL; автоматизировать первоначальную установку PostgreSQL; оставить обычное обновление безопасным для существующего хранилища; сохранить модель безопасности, мониторинг, бэкапы и CI/CD.

История самой миграции: [отчёт о переносе данных](wiki/migration.md). Хронология проекта: [история развития](wiki/10-project-history.md).

## 2. Что изменилось

| Область | До | После |
| --- | --- | --- |
| СУБД | PostgreSQL в production, старые MySQL-ветки в коде и сборке | Только PDO pgsql; PostgreSQL 17 |
| Запуск | k3s и остатки Docker Compose | k3s с Kustomize, Ansible |
| Dockerfile | Дублирование корневых и production-файлов | `Docker/`: PHP, Nginx, Redis, Telegram bot |
| Runtime-конфигурация | Часть лежала в файлах роли Ansible | `config/php/`, `config/nginx/` |
| SQL | Две идентичные PostgreSQL-схемы и исторические MySQL-схемы | `k3s/postgres/schema.sql` |
| PostgreSQL | Подготовка отдельно от обычного `site.yml` | Включена в первичный provisioning; update-only сохраняет БД |
| Синхронизация | Временный контур SymmetricDS | Не разворачивается; устаревшие сетевые разрешения удаляются после проверок |
| Бэкапы | PostgreSQL timer и старые задачи/названия MySQL | PostgreSQL timer с новыми настройками и совместимыми алиасами |
| Проверки | Сценарии, охватывавшие исторический стек | PostgreSQL-only fixtures, тесты provisioning, storage и политики |
| CI/CD | Checks + Security → Deploy из `main` | Механизм не изменён |

Прикладная SQL-схема перенесена без изменения содержимого. Не было задачи изменить таблицы, ключи, ограничения или версию схемы. Существующие данные не включаются в Git и не переносятся между томами обычным Deploy.

## 3. Итоговая структура

```text
Distro-space/
├── .github/workflows/       # Checks, Security, Deploy, uptime
├── Alerts/                  # Go Telegram bot
├── public/                  # HTML, CSS, JS, ассеты
├── src/                     # PHP, API, импорт/экспорт, maintenance
├── Docker/
│   ├── Dockerfile.php
│   ├── Dockerfile.nginx
│   ├── Dockerfile.redis
│   └── Dockerfile.telegrambot
├── config/
│   ├── nginx/               # nginx-main.conf, nginx-site.conf
│   ├── php/                 # runtime-config.php, php-runtime.ini
│   ├── alertmanager.yml
│   └── loki.yml             # не активный компонент стека
├── k3s/
│   ├── base/                # приложение и NetworkPolicy
│   ├── postgres/
│   │   ├── kustomization.yaml
│   │   ├── postgres.yaml
│   │   └── schema.sql
│   └── monitoring/
├── ansible/
│   ├── site.yml             # первичная установка
│   ├── deploy.yml           # обновление существующего VPS
│   ├── validate.yml         # локальные fixtures
│   ├── harden.yml           # отдельная настройка Fail2ban
│   ├── postgres.yml         # явно разрешённое обслуживание
│   ├── postgres-start.yml
│   ├── inventory.example.yml
│   ├── vault.example.yml
│   └── roles/distro/        # defaults, tasks, templates, files
├── scripts/                 # build context, проверки, health, аудит сети
├── security/                # конфигурации и политики безопасности
├── docs/                    # wiki и отчёты
└── README.md
```

`ansible/roles/distro/files/` содержит служебные файлы автоматизации, а не дубликаты рецептов приложения. `scripts/prepare-build-context.py` выбирает входные файлы по allowlist, копирует Dockerfile и runtime-конфигурации, вычисляет отдельные fingerprints. Не заменять этот процесс на неограниченный `COPY . .`: исходники конфигураций, credentials и резервные копии должны иметь разные жизненные циклы.

## 4. Два сценария развёртывания

```mermaid
flowchart TD
    Site["site.yml"] --> Bootstrap["Preflight, firewall, SSH, k3s, Helm"]
    Bootstrap --> Prep["Образы, namespaces, credentials"]
    Prep --> Classify{"Состояние PostgreSQL"}
    Classify -->|чистая установка| New["Default-deny, StorageClass, PVC, подготовка и старт"]
    Classify -->|существующая БД| Verify["Проверка хранилища, readiness, ролей"]
    Classify -->|неоднозначное состояние| Stop["Остановить, обследовать вручную"]
    New --> AppSecret["Проверить / создать app Secret"]
    Verify --> AppSecret
    Deploy["deploy.yml"] --> Existing["Preflight, SSH, существующие Secrets, PVC/PV и пароль"]
    Existing --> Build["Buildah/GHCR, runtime credentials"]
    Build --> Retire["Проверка остановки legacy, очистка известных политик"]
    AppSecret --> Retire
    Retire --> App["Redis, PHP, Nginx, Telegram (если включён)"]
    App --> Finish["Мониторинг, SSH alerts, backup, health"]
```

### 4.1. Первичная установка

`site.yml` вызывает `postgres-provision.yml` после подготовки окружения и credentials. Новая БД допустима только если отсутствуют StatefulSet `postgres`, PVC `postgres-data-postgres-0` и `postgres-secret`. Дополнительно проверяются отсутствие orphan `postgres-app-secret`, старого DB StatefulSet/PVC и PV с классом `local-path-postgres`.

На чистой системе сначала применяется default-deny, затем создаются подготовительные ресурсы PostgreSQL с `replicas: 0`. Контролируемый старт проверяет хранилище, доступные ресурсы, Secret и схему; инициализирует одну реплику и ограниченную прикладную роль. Если БД уже существует, путь проверяет её, а не переинициализирует. При частичном или неоднозначном состоянии автоматизация останавливается; автоматического восстановления повреждённых томов нет.

Для нового VPS нужны Ubuntu amd64, проверенный SSH-ключ, inventory, внешний Vault, интернет для зависимостей, образы/registry и подходящий домен. Полный порядок и ограничения: [сборка и развёртывание](wiki/06-build-and-deploy.md).

### 4.2. Штатное обновление

`deploy.yml` использует `update.yml` и не вызывает `postgres-provision.yml`. До сборки образов проверяются существующие Secrets, PostgreSQL StatefulSet/PVC/PV и пароль `distro_app`. Пароль приложения не меняется автоматически. Образы PHP, Nginx, Redis и опционального Telegram bot обновляются только по выбранным fingerprints.

`retire-migration-network.yml` проверяет, что старые `db` и `symmetricds` не имеют активных реплик и подов. Если старый контур активен, Deploy останавливается. Удаляются только известные миграционные политики; штатные политики сохраняются. После rollout проверяется соединение PDO, мониторинг и эксплуатационные службы. Старые остановленные ресурсы MySQL очищаются с сохранением PVC.

При ошибке после начала обновления часть компонентов может уже измениться. Деплой не является атомарной транзакцией и не имеет автоматического полного rollback.

## 5. Хранилище и сохранность данных

| Параметр | Значение |
| --- | --- |
| Namespace | `distro-space` |
| StatefulSet / Service | `postgres` / `postgres` |
| PVC | `postgres-data-postgres-0`, 5 GiB |
| StorageClass | `local-path-postgres` |
| ReclaimPolicy | `Retain` |
| Database | `chatbot_support` |
| Роли | `distro_pg_admin`, `distro_app` |
| Secrets | `postgres-secret`, `postgres-app-secret` |
| Начальная схема | `k3s/postgres/schema.sql`, версия 1 |

`postgres-live-storage.yml` проверяет существующую реплику, Bound PVC, StorageClass, Retain, привязку PV к UID PVC и отсутствие удаления. Приложение не накатывает SQL-схему повторно. `schema.sql` инициализирует только пустой каталог данных и не является механизмом миграции существующих таблиц. Изменения схемы требуют отдельного версионированного сценария.

Старые PVC и исторические дампы не удаляются вместе с файлами репозитория. Redis остаётся на отдельном PVC с AOF; это не гарантия сохранения каждой сессии при аварии. Мониторинг по умолчанию использует временное хранилище, если `distro_monitoring_persistence` не включён.

Retain защищает от некоторых сценариев удаления Kubernetes-объектов, но не от потери диска, ошибок оператора и повреждения данных. Перед production-обновлением нужен независимый проверенный бэкап.

## 6. Безопасность и default-deny

Основные NetworkPolicy сохранены. PostgreSQL дополнительно имеет `postgres-isolate`; политики Kubernetes аддитивны, поэтому изоляция не отменяет других подходящих разрешений. Рефакторинг удаляет именно четыре legacy-политики: `symmetricds-isolate`, `allow-symmetricds-to-mysql`, `allow-symmetricds-to-postgres`, `allow-mysql`.

Ожидаемый набор в `distro-space`:

```text
default-deny
allow-nginx
allow-php
allow-postgres-from-php
allow-redis
allow-telegrambot
allow-cluster-dns
postgres-isolate
```

| Источник → назначение | Результат |
| --- | --- |
| Traefik → Nginx 8080 | Разрешено |
| Nginx → PHP 9000 | Разрешено |
| PHP → PostgreSQL 5432, Redis 6379, Telegram bot 8080 | Разрешено |
| Nginx → PostgreSQL/Redis | Запрещено |
| Неизвестный pod или SymmetricDS → PostgreSQL | Запрещено |
| Pods → CoreDNS 53 TCP/UDP | Разрешено |
| Telegram bot → публичный IPv4 HTTPS | Разрешено с исключениями частных/служебных диапазонов |

Разрешения мониторинга и Alertmanager также сохраняются. Default-deny ограничен namespace приложения; он не является firewall всего узла. Проверка манифестов не доказывает runtime-фильтрацию. На изолированном стенде используются `scripts/security.py` (26 направлений соединений) и `scripts/audit-live-policies.py --kubeconfig <path>` (read-only сверка восьми policy specs).

Сохраняются non-root и ограничения securityContext, SCRAM-SHA-256, разделение ролей PostgreSQL, Redis credentials, CSRF, SSH key-only, UFW/Fail2ban, Cloudflare и ForwardAuth. Подробности и границы security-gate: [безопасность](wiki/08-security-scanning.md).

## 7. Резервное копирование и обслуживание

| Задание | Механизм | По умолчанию |
| --- | --- | --- |
| PostgreSQL backup | `distro-postgres-backup.timer` | 03:00 в часовом поясе VPS, 14 дней |
| Очистка истории чата | root cron | 00:00 UTC+6, действующая retention policy |
| SSH-уведомления | systemd timer и очередь | При включённом боте по настройке |

`pg_dump` запускается внутри `postgres-0` через Kubernetes exec, без открытия порта БД. Архив custom format не включает owner/grants и исключает `public.sym_*`. Перед сохранением проверяется непустой файл и `pg_restore --list`. Дампы находятся в `/root/backups/distro-space/postgres/`; директория 0700, файлы 0600. `flock` предотвращает параллельный запуск, временный файл удаляется при отказе.

Параметры `distro_postgres_backup_*` — основной интерфейс настроек. Старые `distro_mysql_backup_*` допустимы только как fallback для совместимости inventory. Бэкап локальный: при потере всего VPS нужна копия вне него. Восстановление проверяется в отдельной БД с заново подготовленными ролями и grants. Инструкции: [эксплуатация](wiki/07-operations.md#резервное-копирование-postgresql).

## 8. CI/CD и рабочая среда

```mermaid
flowchart LR
    VM["Windows / VirtualBox Ubuntu: Git и файлы"] --> Branch["Ветка рефакторинга"]
    Branch --> CI["GitHub Actions: Checks + Security"]
    CI --> PR["PR / merge в main"]
    PR --> Gate["Повторные Checks + Security"]
    Gate --> VPS["Ansible Deploy на VPS"]
    VPS --> Registry["Buildah / GHCR"]
    VPS --> K3s["k3s: rollout и health"]
```

Локальная VM не обязана собирать образы. При ограниченном интернете доступны Git, статические проверки и тесты уже установленных инструментов. Полные проверки и сборка тестовых образов идут в GitHub Actions. Production Deploy остаётся привязан к актуальному коммиту `main` и успешным Checks и Security; изменения только `README.md` и `docs/` пропускают Deploy при корректном определении diff. Защита ветки GitHub — отдельная настройка.

Security-gate охватывает исходники, IaC, отрендеренные fixtures и четыре прикладных образа; отдельный официальный PostgreSQL image и все системные/мониторинговые образы не входят в полное CVE-сканирование этим job. Проверка PostgreSQL в Checks выполняется на изолированных тестовых данных.

## 9. Воспроизводимость и приёмка

Воспроизводимость структуры и процесса установки обеспечивается единым набором исходников, манифестов и Ansible. Восстановление рабочего сайта с данными дополнительно требует дампа, Vault, registry и доступных зависимостей. Побайтово идентичная сборка всех образов не гарантирована: остаются внешние пакеты и версионные теги.

Проверки перед production-релизом:

- [x] Отделить active PostgreSQL-only код и конфигурации от исторической документации.
- [x] Централизовать Dockerfile и начальную схему.
- [x] Разделить provisioning и update-only в Ansible.
- [x] Пройти Checks и Security на ветке рефакторинга (по результатам автора).
- [ ] Развернуть чистую отдельную Ubuntu через `site.yml` и проверить повторный запуск с сохранением тестовых данных.
- [ ] Проверить сеть, SSH, авторизацию, заявки, чат, мониторинг и backup/restore на стенде.
- [ ] До merge сохранить свежий production-дамп вне VPS, проверить его восстановление и записать UID StatefulSet/PVC/PV.
- [ ] Проверить остановку старого DB/SymmetricDS и состояние PostgreSQL.
- [ ] После успешного Deploy сверить UID хранилищ, данные, health, NetworkPolicy и backup timer.

Чек-лист является критериями приёмки, а не утверждением, что эти операции уже выполнены в production. При ошибке не удалять PVC, не отключать default-deny и не запускать повторную инициализацию без диагностики.

## 10. Итог

Рефакторинг завершает переход от временной миграционной архитектуры к единственному production-стеку. Git хранит код и декларативные конфигурации, Ansible управляет жизненным циклом сервера, k3s запускает приложение, PostgreSQL и Redis хранят данные и сессии. Обычный Deploy обновляет приложение отдельно от жизненного цикла БД. Резервное копирование, контролируемое восстановление и проверка сети остаются обязательными эксплуатационными процедурами.

[К обзору wiki](wiki/README.md) · [К README проекта](../README.md)
