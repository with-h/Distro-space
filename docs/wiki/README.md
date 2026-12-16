# PostgreSQL: инфраструктура и жизненный цикл

> [!IMPORTANT]
> С 12 декабря 2026 года PostgreSQL 17 — единственная рабочая СУБД Distro-space. Этот каталог сохранил название `migration-postgres`, поскольку инфраструктура создавалась отдельно во время переноса MySQL → PostgreSQL. История переноса: [migration.md](../../docs/wiki/migration.md).

## Состав

| Ресурс | Назначение |
| --- | --- |
| `postgres.yaml` | StorageClass, Service, StatefulSet и отдельная изолирующая NetworkPolicy |
| `schema.sql` | Начальная PostgreSQL-схема, идентичная корневому `pgdb.sql` |
| `kustomization.yaml` | Рендер ресурсов и ConfigMap начальной схемы |

StatefulSet `postgres` использует официальный образ PostgreSQL 17.12 Bookworm, закреплённый digest. Service `postgres` доступен внутри namespace `distro-space` на 5432. Рабочий PVC `postgres-data-postgres-0` (5 GiB) использует StorageClass `local-path-postgres` с reclaimPolicy Retain. Политика сохранения PVC при масштабировании и удалении StatefulSet установлена в Retain. Это не заменяет резервные копии.

## Подготовительный манифест и работающий экземпляр

Исходный StatefulSet имеет `replicas: 0` как предохранитель для **первичной подготовки**, а в production PostgreSQL работает в одной реплике. Ansible `postgres.yml` создаёт подготовительные ресурсы только при явном разрешении и отказывается перезаписывать существующее хранилище. Отдельный `postgres-start.yml` проверяет ресурсы, защиту PVC, Secret, версию схемы и роли перед подтверждением запуска; режимы `start` и `resume` задаются явно. При ошибке этот подготовительный сценарий может остановить экземпляр.

> [!CAUTION]
> Не запускай эти процедуры и не применяй исходный Kustomization поверх работающего production PostgreSQL без отдельного плана обслуживания. Повторный обычный application Deploy только проверяет, что PostgreSQL уже готов, а не повторяет его первичную инициализацию. Подготовительные сообщения playbook о том, что MySQL остаётся primary, относятся к исходному сценарию миграции.

## Секреты и права

| Secret | Назначение |
| --- | --- |
| `postgres-secret` | POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB для PostgreSQL |
| `postgres-app-secret` | DB_USER и DB_PASS для PHP |

Имя рабочей БД — `chatbot_support`; PHP подключается как `distro_app` через PDO pgsql. Отдельные роли `distro_pg_admin` и `distro_repl` использовались для администрирования и переноса. Пароли передаются через Ansible Vault/GitHub Secrets, а не хранятся в Git. Изменение Secret само по себе не изменяет пароль существующей SQL-роли.

Входящий доступ от PHP разрешён политикой `allow-postgres-from-php` основного overlay; NetworkPolicy действуют совместно. Публичный порт базы отсутствует.

## Проверки без изменения кластера

На VM из корня репозитория:

```bash
kubectl kustomize k3s/migration-postgres
cmp pgdb.sql k3s/migration-postgres/schema.sql
bash scripts/check.sh --only postgres
```

При отсутствии локального Docker/образа PostgreSQL integration check пропускается; в GitHub Actions он обязателен. Инициализация `schema.sql` выполняется только для пустого pgdata. Изменение SQL-файла не изменяет существующую схему.

На VPS — команды просмотра:

```bash
sudo k3s kubectl -n distro-space get sts postgres
sudo k3s kubectl -n distro-space get pvc postgres-data-postgres-0
sudo k3s kubectl -n distro-space get svc postgres
sudo k3s kubectl get storageclass local-path-postgres
```

Не удаляй PVC для повторной инициализации PostgreSQL. Для резервного копирования и восстановления см. [эксплуатацию](../../docs/wiki/07-operations.md#резервное-копирование-postgresql); для основного Deploy — [сборку и развёртывание](../../docs/wiki/06-build-and-deploy.md).
