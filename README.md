<div align="center">

# Distro-space

**Проект для практики Linux-администрирования, Kubernetes, мониторинга и автоматизации развёртывания.**

<a href="https://www.docker.com/"><img src="https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white" alt="Docker"></a>
<a href="https://kubernetes.io/"><img src="https://img.shields.io/badge/Kubernetes-326CE5?style=for-the-badge&logo=kubernetes&logoColor=white" alt="Kubernetes"></a>
<a href="https://go.dev/"><img src="https://img.shields.io/badge/Go-00ADD8?style=for-the-badge&logo=go&logoColor=white" alt="Go"></a>
<a href="https://www.postgresql.org/"><img src="https://img.shields.io/badge/PostgreSQL-4169E1?style=for-the-badge&logo=postgresql&logoColor=white" alt="PostgreSQL"></a>
<a href="https://ubuntu.com/"><img src="https://img.shields.io/badge/Ubuntu-E95420?style=for-the-badge&logo=ubuntu&logoColor=white" alt="Ubuntu"></a>

<a href="https://www.php.net/"><img src="https://img.shields.io/badge/PHP-777BB4?style=for-the-badge&logo=php&logoColor=white" alt="PHP"></a>
<a href="https://developer.mozilla.org/en-US/docs/Web/HTML"><img src="https://img.shields.io/badge/HTML5-E34F26?style=for-the-badge&logo=html5&logoColor=white" alt="HTML5"></a>
<a href="https://developer.mozilla.org/en-US/docs/Web/CSS"><img src="https://img.shields.io/badge/CSS3-1572B6?style=for-the-badge&logo=css3&logoColor=white" alt="CSS3"></a>
<a href="https://developer.mozilla.org/en-US/docs/Web/JavaScript"><img src="https://img.shields.io/badge/JavaScript-F7DF1E?style=for-the-badge&logo=javascript&logoColor=black" alt="JavaScript"></a>
<a href="https://grafana.com/"><img src="https://img.shields.io/badge/Grafana-F46800?style=for-the-badge&logo=grafana&logoColor=white" alt="Grafana"></a>
<a href="https://prometheus.io/"><img src="https://img.shields.io/badge/Prometheus-E6522C?style=for-the-badge&logo=prometheus&logoColor=white" alt="Prometheus"></a>

[![License: MIT](https://img.shields.io/badge/License-MIT-lightgrey?style=flat-square)](LICENSE)

</div>


<summary>📑 Содержание</summary>

- [О проекте](#о-проекте)  
- [Доступность сайта](#доступность-сайта)  
- [Окружение и ограничения](#окружение-и-ограничения)  
- [Текущий стек](#текущий-стек)  
- [Структура репозитория](#структура-репозитория)  
- [Планы](#планы)  
- [Документация](#документация)  
- [Лицензия](#лицензия)  


## О проекте

> [!NOTE]
> Distro-space — сайт о Linux-дистрибутивах с разделом поддержки и собственной инфраструктурой. Я развиваю его, чтобы на практике изучать Linux-администрирование, автоматизацию и DevOps.
>
> **Посмотреть наглядно:** [distro-space.xyz](https://distro-space.xyz)
>
> [Устройство проекта → Wiki](docs/wiki/README.md)

## Доступность сайта

<div align="center">
  <a href="https://distro-space.xyz/">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/with-h/Distro-space/uptime-data/status-dark.svg">
      <img src="https://raw.githubusercontent.com/with-h/Distro-space/uptime-data/status-light.svg" alt="Distro-space — доступность сайта и время ответа" width="920">
    </picture>
  </a>
</div>

Публичный HTTPS-мониторинг через Cloudflare: проверка главной страницы каждые 5 минут (по расписанию GitHub Actions), история за 90 дней и среднее время ответа за последние 24 часа.
Аптайм рассчитывается по результатам достоверных проверок, а не по непрерывному времени; пропуски и блокировки мониторинга не считаются успешными проверками. Покрытие показывает долю достоверных измерений за 90 дней.
[История измерений](https://github.com/with-h/Distro-space/blob/uptime-data/history.json) · [Workflow мониторинга](.github/workflows/uptime.yml)

## Окружение и ограничения

Базовое окружение проекта — VPS со следующими параметрами:

| Ресурс | Параметры |
| --- | --- |
| ОС | Ubuntu 22.04 или новее |
| Оперативная память | 4 ГБ RAM |
| Процессор | 2 vCPU |
| Дисковое пространство | 30 ГБ |

Ресурсы сервера ограничены, поэтому при расширении стека учитывается дополнительная нагрузка на память, процессор и диск.

## Текущий стек

| Задача | Инструменты |
| --- | --- |
| Интерфейс | HTML, CSS, JavaScript |
| Приложение | PHP-FPM, Go |
| Данные и сессии | PostgreSQL 17, Redis |
| Входящий трафик | Cloudflare, Traefik, Nginx |
| Оркестрация | k3s |
| Автоматизация | Ansible, GitHub Actions |
| Сборка и хранение образов | Buildah, GHCR |
| Мониторинг | Prometheus, Grafana, экспортёры метрик |
| Оповещения | Alertmanager, Telegram-бот |
| Проверки безопасности | Semgrep, Trivy, Gitleaks, ansible-lint, kubeconform, Kyverno CLI |

> [!CAUTION]
> **Стек находится в развитии.** Следующие инструменты пока не входят в действующее окружение:
>
> - **Terraform** — планируется к изучению и внедрению; подходящий сценарий применения в проекте пока не определён.
> - **Loki** — сохранён как конфигурация для возможного будущего внедрения; в действующий стек не входит.
>
> Состав стека будет дополняться по мере развития проекта.

PostgreSQL — единственная прикладная СУБД; Redis хранит сессии. Docker Compose не используется. k3s работает с containerd, а Ansible собирает образы через Buildah на VPS. `site.yml` предназначен для первичной установки, `deploy.yml` — для обновления без повторной инициализации PostgreSQL.

Подробнее о компонентах и их взаимодействии → [обзор wiki](docs/wiki/README.md)

## Структура репозитория

```mermaid
flowchart LR
    ROOT["Distro-space/"]
    ROOT --> PUBLIC["public/ — интерфейс"]
    PUBLIC --> SITE["Distro-space/ · TechSupport/"]
    ROOT --> SRC["src/ — PHP-приложение"]
    SRC --> PHP["controlls/php/ — обработчики и классы"]
    SRC --> DATA["import/ · exports/ · maintenance/"]
    ROOT --> ALERTS["Alerts/ — Go-бот"]
    ROOT --> ANSIBLE["ansible/ — развёртывание"]
    ROOT --> K3S["k3s/ — Kubernetes"]
    K3S --> PG["postgres/ — StatefulSet и начальная схема"]
    ROOT --> DOCKER["Docker/ — сборка образов"]
    ROOT --> SCRIPTS["scripts/ — проверки"]
    ROOT --> SECURITY["security/ — сканеры и политики"]
    ROOT --> CI[".github/ — GitHub Actions"]
    ROOT --> DOCS["docs/ — wiki и отчёт о рефакторинге"]
    ROOT --> CONFIG["config/ — runtime PHP, Nginx и мониторинг"]
```

Подробнее о структуре и назначении компонентов → [README](docs/wiki/README.md)

## Планы

- ✅ **Миграция БД — MySQL → PostgreSQL 17** — [История миграции](docs/wiki/10-project-history.md) · [Миграция БД](docs/wiki/migration.md)
- **Работа с инцидентами** — развивать диагностику, разбор причин сбоев и восстановление.
- **Безопасность и наблюдаемость** — улучшать защиту, мониторинг и качество оповещений.
- **Поддержка проекта** — обновлять зависимости, исправлять ошибки и поддерживать документацию.
- **Оптимизация** — снижать потребление ресурсов и улучшать работу приложения и инфраструктуры.
- ✅ **Рефакторинг структуры** — единая PostgreSQL-архитектура, централизованные Dockerfile, разделение первичной установки и обновления — [технический отчёт](docs/refactoring.md).
- **Воспроизводимость** — проверять чистую установку, повторный запуск и восстановление данных на отдельном стенде.

## Документация

> [!WARNING]
> Инструкции по настройке, развёртыванию и эксплуатации находятся в wiki.
>
> - [Обзор проекта](docs/wiki/README.md)
> - [Frontend](docs/wiki/01-frontend.md)
> - [Входящий трафик и маршрутизация](docs/wiki/02-edge-and-routing.md)
> - [PHP и данные](docs/wiki/03-application-and-data.md)
> - [Kubernetes](docs/wiki/04-kubernetes.md)
> - [Мониторинг и оповещения](docs/wiki/05-monitoring.md)
> - [Сборка и развёртывание](docs/wiki/06-build-and-deploy.md)
> - [Эксплуатация и разбор ошибок](docs/wiki/07-operations.md)
> - [Безопасность](docs/wiki/08-security-scanning.md)
> - [План обновления k3s](docs/wiki/09-k3s-upgrade-plan.md)
> - [История развития проекта](docs/wiki/10-project-history.md)
> - [История миграции MySQL → PostgreSQL](docs/wiki/migration.md)
> - [Рефакторинг структуры и воспроизводимость](docs/wiki/refactoring.md)

## Лицензия

Проект распространяется под лицензией [MIT](LICENSE) — With.