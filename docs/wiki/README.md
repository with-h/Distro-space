# Distro-space — техническая wiki

Distro-space — учебный и эксплуатационный проект: сайт о Linux-дистрибутивах, раздел поддержки и инфраструктура на одноузловом k3s. Эта wiki описывает актуальную PostgreSQL-only архитектуру после рефакторинга. Исторический перенос данных описан отдельно.

## Архитектура

```mermaid
flowchart TD
    Browser["Браузер"] --> CF["Cloudflare"] --> Traefik["Traefik / k3s"]
    Traefik --> Nginx["Nginx: статика и FastCGI"]
    Nginx --> PHP["PHP-FPM"]
    PHP --> PG[("PostgreSQL 17: прикладные данные")]
    PHP --> Redis[("Redis: сессии и CSRF")]
    PHP --> Bot["Go Telegram bot"]
    Prom["Prometheus + exporters"] --> AM["Alertmanager"] --> Bot
    Prom --> Grafana["Grafana"]
    Bot --> Telegram["Telegram API"]
    Git["GitHub Actions: Checks + Security"] --> Ansible["Ansible: site / deploy"]
    Ansible --> Registry["Buildah / GHCR"]
    Registry --> Nginx
    Registry --> PHP
    Ansible --> PG
```

Публичный веб-трафик идёт через Cloudflare, Traefik и Nginx. PHP получает доступ к PostgreSQL через PDO pgsql, а состояние сессии хранит в Redis. База и Redis не публикуются наружу. Default-deny в `distro-space` ограничивает ingress/egress; разрешены только потоки, определённые NetworkPolicy. На одном узле постоянный том не заменяет независимую резервную копию.

## Разделы wiki

| Раздел | Содержание |
| --- | --- |
| [01 — Frontend](01-frontend.md) | HTML, CSS, JavaScript, авторизация и запросы |
| [02 — Входящий трафик](02-edge-and-routing.md) | Cloudflare, Traefik, Nginx, Grafana ForwardAuth |
| [03 — Приложение и данные](03-application-and-data.md) | PHP, PostgreSQL, Redis, CSRF, таблицы и retention |
| [04 — Kubernetes](04-kubernetes.md) | Deployments, StatefulSets, Services, PVC, NetworkPolicy |
| [05 — Мониторинг](05-monitoring.md) | Prometheus, Grafana, exporters, Alertmanager, Telegram |
| [06 — Сборка и Deploy](06-build-and-deploy.md) | GitHub Actions, Buildah, GHCR, Ansible, SSH |
| [07 — Эксплуатация](07-operations.md) | Диагностика, бэкапы, восстановление и runtime-проверки |
| [08 — Безопасность](08-security-scanning.md) | CI security-gate, runtime-ограничения и границы проверок |
| [09 — План обновления k3s](09-k3s-upgrade-plan.md) | Отдельный план обслуживания и runtime-защиты |
| [10 — История проекта](10-project-history.md) | Развитие приложения и инфраструктуры |
| [История миграции](migration.md) | Исторический отчёт о переходе MySQL → PostgreSQL |
| [Рефакторинг](../refactoring.md) | Изменения структуры, защита данных, воспроизводимость и приёмка |

## Где находится исходный код

| Каталог | Назначение |
| --- | --- |
| [`public/`](../../public/) | Статические страницы и ассеты |
| [`src/`](../../src/) | PHP-контроллеры, классы, импорт/экспорт, обслуживание |
| [`Alerts/`](../../Alerts/) | Go-бот |
| [`Docker/`](../../Docker/) | Единственные рецепты сборки PHP, Nginx, Redis и Telegram bot |
| [`config/`](../../config/) | Runtime-конфигурации Nginx и PHP; отдельные конфигурации наблюдаемости |
| [`k3s/base/`](../../k3s/base/) | Основное приложение и политики |
| [`k3s/postgres/`](../../k3s/postgres/) | PostgreSQL, StorageClass, Service, StatefulSet и начальная схема |
| [`k3s/monitoring/`](../../k3s/monitoring/) | Дополнительные ресурсы мониторинга |
| [`ansible/`](../../ansible/) | Provisioning и Deploy, шаблоны, эксплуатационные задачи |
| [`scripts/`](../../scripts/) | Build context, тесты, security, health и сетевой аудит |
| [`security/`](../../security/) | Политики и конфигурации инструментов |
| [`.github/workflows/`](../../.github/workflows/) | CI/CD и публичный uptime |

## С чего начать

- Разработка: изменять исходники в отдельной ветке, проверять `git diff`, запускать доступные локальные проверки, отправлять ветку в GitHub для Checks и Security.
- Новый сервер: подготовить отдельный Ubuntu VPS, SSH и внешний Vault; использовать `ansible/site.yml` по [инструкции](06-build-and-deploy.md). Этот путь включает инициализацию PostgreSQL при отсутствии существующего хранилища.
- Работающий сервер: `ansible/deploy.yml` использует существующую PostgreSQL; merge в `main` запускает штатный CI/CD при изменениях вне README/docs. Не применять исходный PostgreSQL StatefulSet напрямую.
- Инцидент: сначала читать состояние кластера, проверять данные и резервные копии; не удалять PVC и не ослаблять сетевые правила ради диагностики.

Исторические команды в отчёте о миграции не предназначены для повторного запуска. Актуальная эксплуатация описана в разделах 03–08.

[Вернуться к README проекта](../../README.md)
