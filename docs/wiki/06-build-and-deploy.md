# Проверки, сборка и Deploy

## GitHub Actions

Workflow Checks выполняет проверки проекта на push и pull request. Отдельный job security запускает Semgrep, Trivy, Gitleaks, ansible-lint, kubeconform, Kyverno CLI и валидацию Falco. Checkov не входит в текущий набор. Секреты и локальные конфигурации не включаются в отрендеренные fixtures. Версии закреплены в `scripts/requirements-security.txt` и `security/tools.lock.json`.

Находки HIGH/CRITICAL и нарушения обязательных правил блокируют deploy. Ошибка установки или запуска сканера также блокирует security job и deploy.

Telegram-бот получает restart, если изменился односторонний fingerprint токена и ID чата. Fingerprint хранится в metadata Kubernetes Secret; значения Telegram credentials Ansible не выводит. При первом деплое после добавления fingerprint он записывается как baseline без дополнительного restart.

После успешной проверки push в основную ветку workflow может перейти к job Deploy. Для commit только с корневым README и docs/ шаги развёртывания пропускаются. README в других каталогах (например, `k3s/migration-postgres/README.md`) текущий фильтр не относит к docs-only, поэтому его изменение может запустить обычный Deploy. Если GitHub API не может определить изменённые файлы, workflow безопасно продолжает Deploy, чтобы не потерять реальное изменение. Запуски продакшен-деплоя выполняются последовательно.

Проверки можно запускать локально через scripts/check.sh. На VM без Docker или PostgreSQL-образа группа postgres сообщает SKIP. GitHub Actions заранее загружает `postgres:17.12-bookworm` и требует выполнение интеграционного теста: аутентификация, UTF-8, ограничения, сохранение данных после restart, dump/restore и identity. Отсутствие образа в CI — ошибка. Проверка не использует производственные данные. Проверка работающего кластера описана отдельно в scripts/health.py; интеграционная проверка NetworkPolicy находится в scripts/security.py.

## Ansible: первичная установка и обновление

В репозитории есть несколько сценариев:

- `ansible/site.yml` — базовая автоматизация отдельного нового сервера Ubuntu amd64: firewall, Fail2ban, k3s, Helm, приложение и мониторинг. После миграции требует дополнения для непрерывного запуска с нуля (см. предупреждение ниже).
- `ansible/deploy.yml` — обновление уже подготовленного VPS. GitHub Actions запускает именно этот playbook; он не переинициализирует и не очищает БД.
- `ansible/validate.yml` — локальная проверка шаблонов без подключения к серверу или кластеру.
- `ansible/harden.yml` — отдельная настройка Fail2ban.
- `ansible/postgres.yml` и `ansible/postgres-start.yml` — подготовка и контролируемый запуск PostgreSQL, вынесенные из обычного Deploy.
- `ansible/symmetricds.yml` — отдельный сценарий инфраструктуры переноса; для production после миграции не требуется.

Используется `ansible-core 2.20.1`, k3s `v1.31.5+k3s1`, Helm `v3.22.1` и chart `kube-prometheus-stack 92.14.1`. Дополнительные Ansible Galaxy-коллекции не нужны.

Первичная установка рассчитана на выделенный сервер. Playbook отказывается работать с защищённой исходной VM и проверяет требования к ОС, архитектуре, памяти и swap. Он устанавливает входящие правила UFW для SSH/HTTP/HTTPS и Fail2ban для SSH: пять неудачных попыток за десять минут приводят к блокировке на пять часов.

Первичная установка и последующие Deploy также поддерживают SSH-доступ только по ключам и уведомления об открытии SSH-сессий через существующего Telegram-бота. До отключения пароля Ansible проверяет отдельное подключение по ключу без SSH multiplexing. Алерты устанавливаются одним `install-ssh-alerts.sh` после готовности приложения и мониторинга; очередь и таймер сохраняются на VPS после перезагрузки. Подробности и параметры — [SSH на VPS](06-build-and-deploy.md#ssh-на-vps).

Секреты первичной установки передаются через отдельный Ansible Vault-файл вне репозитория. Образец структуры переменных находится в [ansible/vault.example.yml](../../ansible/vault.example.yml), пример inventory — в [ansible/inventory.example.yml](../../ansible/inventory.example.yml). Перед запуском скопируй и настрой inventory:

~~~bash
cd ansible
cp inventory.example.yml inventory.yml
~~~

Затем укажи новый сервер, домен, ссылки на образы и внешний Vault-файл с секретами. По умолчанию первичная установка загружает образы из registry; сборку на сервере включает параметр distro_build_images. Inventory и Vault игнорируются Git. Не помещай реальные значения секретов в README, команды или шаблоны примеров.

> [!IMPORTANT]
> После миграции `application.yml` требует готовый StatefulSet `postgres`, прикладную роль и доступ к таблице users до применения веб-приложения. Ни `site.yml`, ни обычный `deploy.yml` сейчас не импортируют подготовку и старт PostgreSQL в основной путь. Поэтому первичная установка на совсем пустой VPS не является завершённым однокомандным сценарием. Сначала необходимо подготовить namespace, хранилище, PostgreSQL и роли отдельными согласованными шагами. Старое восстановление MySQL через `distro_db_snapshot` явно запрещено; саморазвёртывание единым Bash-скриптом остаётся планом.

PostgreSQL хранится на постоянном томе 5 GiB, с отдельным StorageClass `local-path-postgres` и Retain. Хранилище Grafana, Prometheus и Alertmanager в новой установке временное по умолчанию; его можно включить параметром `distro_monitoring_persistence`. Публикация Grafana для нового окружения не открывается автоматически.

Проверить Ansible без подключения к серверу:

~~~bash
cd project-directory
bash scripts/check.sh --only ansible
~~~

Пример входа в сценарий первичной установки приведён для обслуживаемого нового сервера после подготовки prerequisites PostgreSQL, inventory и внешнего Vault-файла; это не полностью автоматизированный runbook с нуля:

~~~bash
cd ansible
ansible-playbook -i inventory.yml site.yml \
  -e @/absolute/path/deploy.vault.yml \
  --ask-vault-pass --ask-become-pass
~~~

На сервере при первой установке нужен интернет для APT, GitHub Releases, Helm chart repository и registry. Версии k3s и Helm проверяются по опубликованным SHA-256.

Terraform-конфигурации в репозитории пока нет. Текущий автодеплой использует GitHub Actions и Ansible.

## Образы

Buildah собирает PHP, Nginx, MySQL, Redis и Telegram bot из очищенного build context и публикует образы в GHCR. Скрипт scripts/prepare-build-context.py строит этот контекст по allowlist и считает отдельный fingerprint для каждого образа.

Redis и оставшийся legacy-образ MySQL собираются на закреплённых официальных образах с обновлением пакетов ОС. MySQL-образ ещё входит в список сборки, но не применяется к production StatefulSet. PostgreSQL использует отдельный официальный образ `postgres:17.12-bookworm`, закреплённый digest в манифесте. PHP-образ включает PDO pgsql, PDO MySQL, mysqli, PhpRedis и клиент PostgreSQL 17.

Входы образов различаются:

- PHP: PHP-контроллеры и классы, runtime-конфигурационный шаблон и Dockerfile PHP;
- Nginx: публичные страницы, CSS, JavaScript, изображения и конфигурация Nginx;
- Telegram bot: Go-исходник, Go-модульные файлы и Dockerfile бота.

Если fingerprint совпадает с текущим образом, этот образ переиспользуется. Если меняется fingerprint, Kubernetes меняет ссылку образа в Deployment и делает rollout соответствующего компонента. Например, изменение только CSS меняет Nginx-образ; изменение обработчика успешного входа администратора меняет PHP и Telegram bot, потому что обе стороны этого обмена меняются.

Скрипт сборки перечисляет Git-файлы только из src/ и public/, затем копирует оттуда разрешённые типы файлов и необходимые Docker-конфигурации. docs/wiki/ и остальные каталоги не попадают в build context. Помимо build context Ansible отдельно передаёт перечисленные манифесты и управляемый установщик SSH-алертов. Ansible копирует манифесты только из списка resources базового Kustomization после исключения MySQL. PostgreSQL имеет отдельный lifecycle. Локальные секреты, env-файлы, дампы базы и README также исключены. Runtime credentials передаются отдельно средствами GitHub Actions, Ansible и Kubernetes Secret.

Для Redis задайте `distro_redis_password` в вашем внешнем зашифрованном Ansible Vault-файле: случайная URL-safe строка длиной не менее 32 символов. Не добавляйте пароль в репозиторий. Deploy применяет отдельный Kubernetes Secret до StatefulSet и PHP Deployment; Redis остаётся в `protected-mode`, а пароль не попадает в аргументы процесса Redis.

При автоматическом deploy пароль передаётся из GitHub Actions Secret `REDIS_PASSWORD`. Для ручного запуска Ansible значение хранится только во внешнем зашифрованном Vault-файле.

## Из чего состоит обычный deploy

~~~mermaid
flowchart TD
    Push["Push или pull request"] --> Checks["GitHub Actions: Checks"]
    Checks -->|ошибка| Stop["Deploy не запускается"]
    Checks -->|успешный push в основную ветку| DocsOnly{"Изменились только README и docs?"}
    DocsOnly -->|Да| Skip["Deploy пропускается"]
    DocsOnly -->|Нет| Ansible["Ansible Deploy"]
    Ansible --> Context["Allowlist build context"]
    Context --> Fingerprint{"Изменился fingerprint образа?"}
    Fingerprint -->|Да| Build["Buildah собирает нужный образ"]
    Build --> Registry["GHCR"]
    Fingerprint -->|Нет| Reuse["Текущий образ переиспользуется"]
    Registry --> Apply["Ansible обновляет Kubernetes-ресурсы"]
    Reuse --> Apply
    Ansible --> PG["Проверка существующего PostgreSQL и доступа"]
    PG --> Apply
    Apply --> Ready["Ожидание Redis и web, PDO pgsql, мониторинг"]
    Ready --> Verify["Backup timers и health-check"]
~~~

1. GitHub Actions проверяет commit.
2. Ansible проверяет, что целевой сервер уже управляется проектом.
3. Изменившиеся образы собираются и публикуются в GHCR.
4. Ansible требует существующий PostgreSQL, применяет Secret приложения и проверяет аутентификацию.
5. Обновляются PHP, Nginx, Redis и опциональный Telegram bot; MySQL не входит в overlay. После rollout проверяется драйвер и соединение PDO.
6. При наличии legacy StatefulSet MySQL после успешной проверки PHP сохраняется PVC, удаляются StatefulSet и Service. Мониторинг удаляет старый exporter и probe, применяет текущие правила.
7. Настраиваются retention, SSH-уведомления и резервное копирование; итоговый health-check проверяет PostgreSQL через PHP, страницы, сессии и мониторинг.

Обычный Deploy не очищает данные PostgreSQL, не заменяет постоянный том и не применяет изменения схемы автоматически. Изменение БД требует отдельной миграции с планом совместимости и резервным копированием.

Docker Compose и ранние Compose-файлы не являются текущим способом запуска приложения. Dockerfiles остаются рецептами образов; на VPS сборкой управляет Ansible через Buildah. Terraform в текущем репозитории не используется.

Пакеты и права прикладных образов, внутреннее подключение nginx и smoke-проверки описаны в [разделе безопасности](08-security-scanning.md#обновление-прикладных-образов-после-первого-сканирования). Прикладные образы должны проходить функциональные проверки и строгий security-gate до деплоя.

Redis получает imagePullSecrets при приватном реестре. Старый MySQL-образ пока участвует в build pipeline; PostgreSQL не собирается Buildah в обычном Deploy. Имена и размеры существующих PVC не меняются. Пересборка не копирует README или wiki на целевой сервер.

## Настройки GitHub Actions

Workflow `Checks` проверяет каждый push и pull request. В том же workflow job `Deploy` запускается после успешных проверок только для актуального commit в `main`; если commit меняет только корневой README или `docs/`, деплой пропускается.

На время запуска GitHub Actions хранит SSH-данные и Telegram/GHCR credentials во временных файлах с ограниченными правами и удаляет их после выполнения. Build context для образов собирается по allowlist: локальные `config.php`, `.env`, Vault и дампы БД в него не попадают.

Deploy на VPS собирает приватные образы из очищенного build context, присваивает им теги вида `src-<content fingerprint>` и отправляет их в GHCR. Затем Ansible обновляет приложение и мониторинг. Повторный запуск того же commit не очищает данные PostgreSQL; плейбук проверяет новый вход по ключу, поддерживает SSH-доступ только по ключам и не выполняет миграцию БД.

Для Deploy нужны переменные репозитория:

| GitHub variable | Для чего |
| --- | --- |
| `VPS_HOST` | Публичный IP-адрес VPS |
| `VPS_USER` | SSH-пользователь; по умолчанию `root` |
| `SITE_HOST` | Домен сайта; если не задан, используется адрес VPS |
| `CLOUDFLARE_ZONE_ID` | Zone ID зоны Cloudflare, используемой для правил доступа Grafana |

И секреты:

| GitHub secret | Для чего |
| --- | --- |
| `DEPLOY_SSH_KEY` | Отдельный приватный SSH-ключ автодеплоя |
| `DEPLOY_KNOWN_HOSTS` | Доверенный host key VPS |
| `REDIS_PASSWORD` | Случайный пароль Redis: 32–128 символов `A–Z`, `a–z`, `0–9`, `_`, `-` |
| `POSTGRES_APP_PASSWORD` | 64 шестнадцатеричных символа; должен совпадать с уже созданной ролью distro_app |
| `GHCR_TOKEN` | Доступ к приватным пакетам и публикация образов |
| `TELEGRAM_BOT_TOKEN` | Токен Telegram alert bot |
| `TELEGRAM_CHAT_ID` | Чат, куда отправляются уведомления |
| `CLOUDFLARE_API_TOKEN` | Доступ GitHub Actions к API Cloudflare для правил доступа Grafana |

Значения секретов хранятся в настройках GitHub и сюда не копируются.

Ручной запуск `Checks` с параметром `vps_host` выполняет только проверку сетевой доступности VPS: SSH-баннер и HTTPS-доступ к GitHub/GHCR. Вход по SSH и Deploy в этом режиме не выполняются. Без этого параметра доступны обычные проверки.

## Исторический этап: MySQL без root

> [!NOTE]
> Следующие абзацы описывают этап до миграции. MySQL StatefulSet больше не участвует в рабочем Deploy; прежние preflight-проверки удаления/замены образа не считаются текущим механизмом PostgreSQL.

Раньше официальный entrypoint начинал работу от root, исправлял владельца каталога БД и затем запускал сервер от mysql. Тогда контейнер стал запускаться под UID/GID 999:999; автоматического chown при старте нет. Идентификатор пользователя самого сервера остаётся прежним.

До миграции перед применением StatefulSet Ansible проверял владельца существующих файлов БД и доступность корня тома для UID/GID 999 по метаданным внутри текущего pod. При владельце, отличном от UID 999, недоступном pod или ошибке проверки деплой останавливается до замены pod. Скрипт не выводит содержимое и имена файлов БД и не меняет права. Исправление владельца требует отдельной проверки и согласования; PVC не пересоздаётся.

Startup probe допускает до 10 минут запуска, прежде чем вступит в действие обычная liveness-проверка. Startup и readiness выполняют авторизованный SELECT 1; пароль передаётся через окружение клиента, а не аргумент командной строки. Ansible ожидал rollout MySQL до 12 минут. Эти проверки подтверждают доступность SQL, но не проверяют совместимость схемы приложения.

Постоянные файлы БД остаются на прежнем PVC, временные файлы и сокет используют отдельные временные тома. Для local-path необходимо учитывать фактический тип PV: fsGroup работает не со всеми вариантами хранения. Успешная проверка владельца не доказывает исправность диска, свободное место или совместимость версии БД на целевом сервере. Перед обновлением требуется актуальная резервная копия; запуск и сохранение тестовой записи проверяются отдельно на временных данных.

Перед заменой образа Ansible также сверял версию текущего бинарного файла сервера: допускается только ветка 8.0, не новее закреплённой версии 8.0.46. Неявный downgrade и переход между major-ветками блокируются. Репозитории MySQL исключены из обновления пакетов ОС. Сборка дополнительно проверяет, что закреплённая версия mysqld сохранена.


## PostgreSQL после переключения

Для существующего VPS обычный Deploy использует `postgres-app-secret` и проверяет совпадение пароля с ролью `distro_app`; применение Secret не меняет пароль самой роли. `postgres.yml` и `postgres-start.yml` — подготовительные playbook миграции с явными флагами разрешения, проверками PVC и режима start/resume. Не запускай подготовку поверх работающего PostgreSQL и не применяй исходный StatefulSet с `replicas: 0` в production.

> [!WARNING]
> Остатки прежнего стека в коммите `3c92f58`: update-only проверяет наличие `mysql-secret` и `mysql-init`, сборка ещё включает MySQL, а оба backup timer управляются прежним флагом `distro_mysql_backup_enabled`. Первичная установка также ещё требует MySQL credentials в preflight и создаёт старые Secrets. Это технический долг, а не зависимость PHP от MySQL. Нельзя удалять старые Secrets до согласованного изменения preflight; отключение общего флага отключает и PostgreSQL backup.

Подробности: [миграция](migration.md), [PostgreSQL lifecycle](../../k3s/migration-postgres/README.md), [резервные копии](07-operations.md#резервное-копирование-postgresql).

## SSH на VPS

Первичная установка `ansible/site.yml` и обновление `ansible/deploy.yml` включают две задачи:

| Задачи | Когда выполняются | Назначение |
| --- | --- | --- |
| `roles/distro/tasks/ssh-access.yml` | После preflight, до сборки образов | Проверить вход по ключу и применить SSH-политику |
| `roles/distro/tasks/ssh-alerts.yml` | После приложения и мониторинга, перед итоговыми health-проверками | Установить или обновить постоянные SSH-уведомления |

Отдельный `ansible/harden.yml` сохраняет прежнее назначение: настройка Fail2ban. Настройка ключевого SSH-доступа и алертов входит в обычные пути первичной установки и Deploy.

### Вход только по ключу

По умолчанию `distro_ssh_key_only: true`. Перед первым запуском публичный ключ администратора/деплоя уже должен быть добавлен на новый VPS, а Ansible должен иметь соответствующий приватный ключ или доступ к ssh-agent. В inventory явно указываются `ansible_user` и SSH-подключение. Если новый VPS доступен только по паролю, сначала настрой и проверь ключ: плейбук не отключит пароль до успешного отдельного входа по ключу.

Проверка использует новое SSH-подключение с `ControlMaster=no`, `ControlPath=none`, `BatchMode=yes`, `PreferredAuthentications=publickey`, `PasswordAuthentication=no` и `KbdInteractiveAuthentication=no`. Уже открытый multiplexed-сеанс не считается подтверждением нового входа.

Ansible поддерживает `/etc/ssh/sshd_config.d/00-distro-key-only.conf`:

~~~text
PubkeyAuthentication yes
PasswordAuthentication no
KbdInteractiveAuthentication no
AuthenticationMethods publickey
PermitRootLogin prohibit-password
~~~

Вход root по ключу сохраняется. Порт SSH, authorized_keys, пароли локальных аккаунтов и UsePAM этими задачами не меняются. Плейбук не создаёт пользователей и не распространяет приватные ключи.

Существующий конфиг проверяется до правок. После записи выполняются `sshd -t` и проверка глобальных значений `sshd -T`; если более ранние директивы перекрывают drop-in, reload не выполняется. Пользовательские Match-правила автоматически не переписываются; их исключения для других пользователей и адресов нужно проверять отдельно.

При изменении drop-in Ansible выполняет reload сервиса `ssh` и повторяет новое подключение по ключу. Ошибка проверки после reload запускает восстановление предыдущего drop-in или удаление только вновь созданного файла, затем проверку и reload восстановленной конфигурации. Ansible не сбрасывает исходное соединение, чтобы сохранить возможность отката. Этот механизм не заменяет доступ к консоли провайдера при сетевом сбое или потере самого исходного соединения.

`distro_ssh_key_only: false` пропускает управление этой политикой. Значение false само по себе не включает парольный вход обратно и не удаляет уже установленный drop-in.

### Постоянные SSH-уведомления

`distro_ssh_alerts_enabled` по умолчанию следует за `distro_telegram_enabled`. Для установки с нуля с уведомлениями включи существующего бота в своём inventory:

~~~yaml
distro_telegram_enabled: true
# distro_ssh_alerts_enabled автоматически получает то же значение.
~~~

Credentials бота передаются прежним способом через внешний Vault или GitHub Secrets. Токен Telegram на хост не копируется. Явное включение SSH-алертов при отключённом боте отклоняется preflight.

Единственный исходный установщик находится в `ansible/roles/distro/files/install-ssh-alerts.sh`. Ansible копирует его в `/opt/distro-space/scripts/install-ssh-alerts.sh` и запускает после готовности бота. Внутри `.sh` находятся worker на Python и определения systemd: их не нужно вручную создавать на VPS.

Установщик управляет:

| Путь на VPS | Назначение |
| --- | --- |
| `/usr/local/sbin/distro-ssh-alert.py` | Сохранение SSH-событий и отправка очереди |
| `/var/spool/distro-ssh-alert/` | Закрытая очередь root, до 1000 событий |
| `/etc/systemd/system/distro-ssh-alert.service` | Отправка событий через существующий `/webhook` бота |
| `/etc/systemd/system/distro-ssh-alert.timer` | Запуск отправки после загрузки и примерно через 15 секунд после предыдущего завершения |
| `/etc/pam.d/sshd` | Одна optional-строка обработчика открытия SSH-сессии |

На этапе входа выполняется только локальная запись с ограничением времени процесса. Отдельная служба находит текущий ClusterIP сервиса `telegrambot` через Kubernetes API и отправляет событие в уже поддерживаемом ботом формате Alertmanager. Публичный endpoint не создаётся; пересборка бота не требуется.

Перед подключением PAM-hook установщик проверяет unit-файлы и выполняет GET-пробу `/webhook` с ожидаемым HTTP 405. Проба не отправляет сообщение в Telegram. Доступность Telegram и доставку нужно проверить отдельным тестом. Если probe не проходит, установка hook прекращается с ошибкой.

PAM-файл сохраняется в резервную копию перед первым подключением hook. Повторный запуск оставляет одну строку, распознаёт ранее установленный ручной hook и не очищает очередь. После перезагрузки таймер запускает отправку снова. Все события открытия SSH-сессий учитываются, включая терминал, команды автодеплоя и SFTP; ошибки аутентификации и закрытия сессий в эти уведомления не входят. Первое установочное подключение, открытое до добавления hook, задним числом не уведомляется.

После успешного ответа бота событие удаляется из очереди. При недоступности k3s или бота оно остаётся до следующей попытки. При сетевой неопределённости возможен повтор; ID события позволяет его распознать. При заполнении очереди новые события пропускаются с записью ошибки. Уведомления не заменяют системный аудит SSH.

Чтобы отключить уведомления через следующий Deploy, задай `distro_ssh_alerts_enabled: false`. Установщик уберёт только свою PAM-строку и остановит таймер/службу, сохранив очередь и настройку входа по ключам.

### Проверка на VPS после Deploy

~~~bash
sudo /usr/sbin/sshd -t
sudo /usr/sbin/sshd -T | grep -E '^(pubkeyauthentication|passwordauthentication|kbdinteractiveauthentication|authenticationmethods|permitrootlogin) '
sudo systemctl list-timers distro-ssh-alert.timer --all
sudo journalctl -u distro-ssh-alert.service -n 40 --no-pager
sudo journalctl -t distro-ssh-alert -n 40 --no-pager
~~~

Проверка доставки тестового события (она отправляет уведомление в существующий Telegram-чат):

~~~bash
sudo /usr/bin/python3 -I /usr/local/sbin/distro-ssh-alert.py test
sudo systemctl start distro-ssh-alert.service
~~~

Затем проверь новый SSH-вход, сохраняя исходную сессию открытой до успешного подключения. Штатный Deploy проверяет доступность внутреннего обработчика, но не заявляет успешной доставку в Telegram.

### Локальные проверки

~~~bash
bash scripts/check.sh --only checker
bash scripts/check.sh --only ansible
~~~

В checker входят shell-синтаксис установщика, изолированные тесты worker и проверка установки на временной файловой системе. Они проверяют повторное применение, сохранение очереди, отключение, отказ до изменения PAM при ошибке probe и порядок задач Ansible. Эти проверки не выполняют реальный SSH reload и не отправляют уведомления в Telegram.

## Иерархия Ansible

Первичная установка, обновление VPS и локальная проверка используют разные playbook. Схема показывает основные группы задач; подробный порядок задан в `tasks/main.yml` и `tasks/update.yml` роли `distro`.

```mermaid
flowchart TD
    CHECKS["GitHub Actions: Checks"] -->|успешные проверки и подходящий commit в main| DEPLOY["ansible/deploy.yml"]
    DEPLOY --> UPDATE["tasks/update.yml"]
    UPDATE --> UPREFLIGHT["Preflight, проверка SSH-ключа и существующих credentials"]
    UPREFLIGHT --> UIMAGES["Сборка образов и обновление credentials"]
    UIMAGES --> UAPP["Проверка PostgreSQL, приложение и мониторинг"]
    UAPP --> UVERIFY["Защита Grafana, SSH, backup timers и health-check"]

    SITE["ansible/site.yml"] --> MAIN["Роль distro: tasks/main.yml"]
    MAIN --> SPREFLIGHT["Preflight, firewall, Fail2ban и проверка SSH-ключа"]
    SPREFLIGHT --> SBOOT["Установка k3s и Helm"]
    SBOOT --> SAPP["Образы, credentials и приложение с готовым PostgreSQL"]
    SAPP --> SVERIFY["Мониторинг, SSH, backup timers и health-check"]

    VALIDATE["ansible/validate.yml"] --> TEMPLATES["Локальные проверки и рендер шаблонов без подключения к VPS"]
    HARDEN["ansible/harden.yml"] --> FAIL2BAN["Отдельная настройка Fail2ban"]
```

Подготовка пустой PostgreSQL выполняется отдельными playbook, не вызываемыми из обычного application-deploy. Update-only Deploy сохраняет существующие данные и не выполняет миграции схемы автоматически.

## Навигация по Ansible

| Файл или каталог | Назначение |
| --- | --- |
| [site.yml](../../ansible/site.yml) | Первичная установка через роль `distro` и её `tasks/main.yml` |
| [deploy.yml](../../ansible/deploy.yml) | Update-only путь через `tasks/update.yml` для управляемого VPS |
| [validate.yml](../../ansible/validate.yml) | Локальный рендер шаблонов в трёх fixture-режимах |
| [harden.yml](../../ansible/harden.yml) | Отдельная настройка Fail2ban |
| [defaults/main.yml](../../ansible/roles/distro/defaults/main.yml) | Значения параметров по умолчанию |
| [tasks/](../../ansible/roles/distro/tasks/) | Preflight, SSH, firewall, bootstrap, образы, credentials, приложение, мониторинг и итоговые проверки |
| [templates/](../../ansible/roles/distro/templates/) | Шаблоны ресурсов Kubernetes и конфигураций |
| [files/schema.sql](../../ansible/roles/distro/files/schema.sql) | Историческая схема MySQL |
| [pgdb.sql](../../pgdb.sql) | Прикладная схема PostgreSQL |
| [postgres.yml](../../ansible/postgres.yml) | Явная подготовка PostgreSQL |
| [postgres-start.yml](../../ansible/postgres-start.yml) | Контролируемый старт/возобновление PostgreSQL |
| [postgres-backup.yml](../../ansible/roles/distro/tasks/postgres-backup.yml) | Хостовая автоматизация PostgreSQL backup |

Проверки безопасности CI включают Semgrep, Trivy, Gitleaks и проверки инфраструктуры. Конфигурации Kyverno/Falco подготовлены отдельно от деплоя приложения: [статус и ограничения](08-security-scanning.md).
