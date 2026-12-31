# Мониторинг и оповещения

## Компоненты наблюдаемости

| Компонент | Что делает |
| --- | --- |
| Prometheus | Собирает метрики и вычисляет правила оповещений |
| Grafana | Показывает метрики Prometheus в дашбордах |
| Alertmanager | Группирует, маршрутизирует и отправляет сработавшие алерты |
| kube-state-metrics | Экспортирует состояние объектов Kubernetes |
| Node Exporter | Экспортирует показатели узла |
| cAdvisor | Даёт метрики контейнеров через интеграцию кластера |
| Nginx Exporter | Отдаёт метрики веб-сервера |
| Blackbox Exporter | Проверяет HTTP-доступность сайта и TechSupport |

Prometheus собирает данные из экспортёров и выполняет проверки доступности. Grafana читает Prometheus как источник данных; она не собирает метрики самостоятельно.

Основные Kubernetes-компоненты мониторинга устанавливаются через Helm chart kube-prometheus-stack. Дополнительные экспортёры и правила проекта описаны отдельно в k3s/monitoring/ и шаблонах Ansible.

> [!NOTE]
> В текущем стеке отсутствует MySQL Exporter; Deploy удаляет его старые ресурсы (ServiceMonitor, Secret и Probe `mysql-tcp`), если они остались в кластере. PostgreSQL exporter пока не установлен: проверка БД выполняется через PHP PDO в Ansible и `scripts/health.py`. Это smoke-проверка подключения и таблиц, а не постоянный сбор внутренних метрик PostgreSQL.

## Поток алерта

~~~mermaid
flowchart LR
    Prometheus -->|scrape request| Exporters
    Exporters -->|metrics response| Prometheus
    Exporters -->|probe| Workloads
    Grafana -->|query metrics| Prometheus
    Prometheus -->|сработавшее правило| Alertmanager["Alertmanager"]
    Alertmanager -->|внутренний webhook| Bot["Telegram bot"]
    Bot -->|HTTPS| Telegram["Telegram Bot API"]

    Admin["Администратор"] --> Cloudflare["Cloudflare"]
    Cloudflare --> Traefik["Traefik"]
    Traefik --> ForwardAuth["PHP ForwardAuth"]
    ForwardAuth --> Session["PHP проверяет сессию в Redis"]
    Session -->|разрешение| Grafana
~~~

1. Prometheus собирает метрики и вычисляет правило.
2. При выполнении условия Prometheus передаёт событие Alertmanager.
3. Alertmanager применяет маршрутизацию и вызывает внутренний webhook Telegram bot.
4. Telegram bot формирует русское сообщение и отправляет его через Telegram Bot API.

Бот также отправляет сообщение **«Бот запущен!»** при старте процесса. Это сигнал о старте конкретного процесса, а не отдельная проверка доставки каждого будущего алерта.

PHP передаёт боту отдельное событие после успешного входа администратора. Это событие сначала записывается в журнал приложения, затем отправляется в Telegram.

## Доступ к Grafana

Графический интерфейс Grafana закрыт несколькими слоями:

- Cloudflare proxy и список допустимых источников;
- Traefik middleware с PHP ForwardAuth;
- проверка действующей сессии администратора сайта;
- отдельная авторизация внутри Grafana.

Поэтому ссылка на Grafana не делает её публично доступной сама по себе. Ошибка доступа может возникнуть на Cloudflare-фильтре, ForwardAuth, маршрутизации Ingress или при входе в самой Grafana.

## Защита и логи

Traefik access log настраивается так, чтобы дать Fail2ban данные о неуспешных входах в Grafana, не сохраняя все заголовки подряд. Fail2ban использует Cloudflare API для блокировки источников, нарушающих правило. Хостовая защита также включает firewall и Fail2ban для SSH.

Фактические адресные диапазоны Cloudflare и секреты API хранятся в настройках окружения и в Wiki не публикуются.

Ansible меняет отдельный Pod только при изменении его образа или Pod template. Для Blackbox Exporter в Pod template включён fingerprint его ConfigMap: изменение probe-настроек запускает его rollout, неизменная конфигурация не трогает Pod.

## Дашборды Grafana

| Экспортер или сервис | ID дашборда |
| --- | ---: |
| Node Exporter | 1860 |
| cAdvisor | 14282 |
| Nginx Exporter | 12708 |
| Blackbox Exporter | 13659 |
| Alertmanager | 13895 |
| Prometheus | 3662 |
| K3s cluster monitoring | 15282 |

## Правила и проверка Go-бота

Правила приложения находятся в [k3s/monitoring/distro-space-alerts.yaml](../../k3s/monitoring/distro-space-alerts.yaml), маршрутизация — в [k3s/monitoring/alertmanager-config.yml](../../k3s/monitoring/alertmanager-config.yml), Go-код бота — в [Alerts/TelegramAlertBot.go](../../Alerts/TelegramAlertBot.go).

Алерты и сообщения о восстановлении отправляются на русском. Сейчас действует четыре правила приложения:

| Правило | Условие |
| --- | --- |
| `SiteDown` | HTTP probe `distro-http` не проходит 1 минуту |
| `MonitoringTargetDown` | Цель Nginx/Blackbox недоступна 2 минуты |
| `ContainerDown` | Контейнер приложения (кроме Telegram) не готов 5 минут |
| `ContainerRestarting` | Более двух перезапусков за 10 минут, условие сохраняется 2 минуты |

`MySQLDown` удалён. Исторический дашборд MySQL (ID 7362) и старые временные ряды могут сохраняться в Grafana/Prometheus; они не являются действующими целями. Для проверки HTTP-проб используй `probe_success{job="distro-http"}`: ожидаются две цели со значением 1. Текущий health-check проверяет общий вектор `probe_success`, поэтому некорректная дополнительная probe тоже может вызвать отказ. См. [эксплуатацию](07-operations.md#prometheus-сообщает-targetdown).

Локальные Go-тесты:

~~~bash
cd Alerts
GOPROXY=off GOSUMDB=off go test ./...
~~~

Постоянные уведомления об открытии SSH-сессий на VPS используют того же бота. Их установка, очередь и проверка доставки описаны в [разделе SSH](06-build-and-deploy.md#ssh-на-vps).
