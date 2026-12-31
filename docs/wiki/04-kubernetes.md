# Kubernetes и k3s

## Зачем здесь k3s

k3s — облегчённый дистрибутив Kubernetes для управления приложением на сервере. Kubernetes следит за желаемым состоянием: какие Pod должны работать, как их находить и что делать после сбоя процесса.

Текущая установка обслуживается одним выделенным сервером. Несколько реплик Nginx повышают устойчивость процесса веб-сервера, но не создают отказоустойчивость между узлами: отказ единственного сервера затронет весь кластер.

## Пространства имён

- distro-space — сайт, PHP, PostgreSQL, Redis и Telegram bot;
- monitoring — Prometheus, Grafana, Alertmanager и экспортёры;
- kube-system — системные компоненты k3s, включая Traefik и DNS.

Разделение namespace упрощает политику доступа и поиск ресурсов. Оно само по себе не является сетевым межсетевым экраном — это делают NetworkPolicy.

## Объекты приложения

| Объект | Задача в Distro-space |
| --- | --- |
| Deployment | Управляет заменяемыми Pod Nginx, PHP и Telegram bot |
| StatefulSet | Управляет PostgreSQL и Redis с устойчивой идентичностью и хранилищем |
| Service | Находит Pod по label и предоставляет стабильное внутреннее имя |
| Ingress | Описывает, куда направлять входящие веб-запросы |
| PersistentVolumeClaim | Запрашивает постоянное хранилище для PostgreSQL и Redis |
| NetworkPolicy | Ограничивает, какие Pod могут обмениваться трафиком |
| Kustomization | Собирает базовые YAML-ресурсы и подстановки образов |

В рабочем контуре две реплики Nginx, по одной PHP, PostgreSQL, Redis и включённого Telegram bot. Исходный отдельный манифест PostgreSQL имеет `replicas: 0` для безопасной подготовки; `site.yml` подготавливает и запускает одну реплику на чистой установке, а обычный Deploy не масштабирует PostgreSQL. Это не обеспечивает отказоустойчивость при отказе узла.

## Ресурсы приложения в k3s

Это ER-схема Kubernetes-ресурсов в namespace `distro-space`.

~~~mermaid
erDiagram
    NAMESPACE ||--o{ DEPLOYMENT : "содержит"
    NAMESPACE ||--o{ STATEFULSET : "содержит"
    NAMESPACE ||--o{ SERVICE : "содержит"
    NAMESPACE ||--o{ INGRESS : "содержит"
    NAMESPACE ||--o{ SECRET : "содержит"

    DEPLOYMENT ||--o{ REPLICASET : "управляет"
    REPLICASET ||--o{ POD : "создаёт"
    STATEFULSET ||--o{ POD : "управляет"
    POD ||--|{ CONTAINER : "содержит"
    CONTAINER }o--|| IMAGE : "запускает"

    SERVICE }o--o{ POD : "выбирает"
    INGRESS ||--|| SERVICE : "направляет к"
    STATEFULSET ||--o{ PVC : "создаёт запрос"
    POD }o--o{ PVC : "монтирует"
    POD }o--o{ SECRET : "использует"

    NAMESPACE {
        string name "distro-space"
    }
    DEPLOYMENT {
        string names "nginx, php, telegrambot"
        int nginxReplicas "2"
        int phpReplicas "1"
        int telegrambotReplicas "1"
    }
    STATEFULSET {
        string names "postgres, redis"
        int replicas "1 each"
    }
    POD {
        string names "nginx, php, telegrambot, postgres-0, redis-0"
    }
    CONTAINER {
        string names "nginx, php-fpm, telegrambot, postgres, redis"
    }
    SERVICE {
        string names "nginx, php, postgres, redis, telegrambot"
        string type "ClusterIP"
    }
    INGRESS {
        string name "distro-space"
        string class "traefik"
        string backend "nginx"
        string host "задаётся при развёртывании"
    }
    SECRET {
        string names "postgres-secret, postgres-app-secret, redis-secret, telegrambot-secret"
    }
    PVC {
        string names "postgres-data-postgres-0, redis-data-redis-0"
        string size "5Gi PostgreSQL, 1Gi Redis"
        string storageClass "local-path-postgres, local-path"
    }
    IMAGE {
        string release "локальный тег или src-<content fingerprint>"
    }
~~~

В локальных манифестах и на VPS могут использоваться разные имена образов: локальная VM используется для разработки и offline-проверок, наличие локальных образов не обязательно, а Deploy собирает и публикует для VPS образы с тегом на основе fingerprint исходников.

## Как применяются манифесты

В [k3s/base/kustomization.yaml](../../k3s/base/kustomization.yaml) перечислены ресурсы приложения. Ansible формирует runtime Kustomization и подставляет целевые образы. PostgreSQL имеет отдельный lifecycle в [k3s/postgres](../../k3s/postgres/): обычный Deploy проверяет хранилище и готовность существующего StatefulSet, но не применяет его исходный манифест с нулём реплик.

> [!WARNING]
> Не применяй `k3s/postgres` напрямую поверх production: подготовительный StatefulSet имеет `replicas: 0`. Ansible проверяет отсутствие активных legacy-подов и удаляет только известные старые разрешения миграции. Остатки объектов и томов проверяются отдельно; отсутствие YAML в Git не означает автоматическое удаление объекта из Kubernetes.

Образы для VPS получают content fingerprint: если изменились только публичные страницы, выбирается Nginx-образ; если изменился PHP-код — PHP-образ; если изменился код Go-бота или его сборочные файлы — образ бота. Изменение одного компонента не должно менять fingerprint другого.

## Сеть внутри кластера

~~~mermaid
flowchart LR
    subgraph App["Namespace приложения"]
        Nginx["Nginx"]
        PHP["PHP"]
        DB[("PostgreSQL 17")]
        Redis[("Redis")]
        Bot["Telegram bot"]
        DNS["DNS-запросы приложений"]
        Deny["default-deny"]
        DBPVC[("PVC PostgreSQL")]
        RedisPVC[("PVC Redis")]
        Nginx --> PHP
        PHP --> DB
        PHP --> Redis
        PHP --> Bot
        Bot --> PublicHTTPS
        DB --- DBPVC
        Redis --- RedisPVC
        Deny -. "остальные входящие и исходящие связи запрещены" .-> Nginx
        Deny -.-> PHP
        Deny -.-> DB
        Deny -.-> Redis
        Deny -.-> Bot
    end
    CoreDNS["CoreDNS в kube-system"]
    DNS -. "DNS-запросы для Pod" .-> CoreDNS
    PublicHTTPS["Публичный HTTPS"]
    Traefik["Traefik"] --> Nginx
    NginxExporter["Nginx Exporter"] --> Nginx
    Blackbox --> Nginx
    Alertmanager["Alertmanager"] -->|webhook| Bot
~~~

## Сетевые ограничения приложения

NetworkPolicy в `distro-space` по умолчанию закрывают входящий и исходящий трафик подов. В таблице перечислены разрешённые связи внутри кластера; DNS разрешён всем подам, а для Telegram bot отдельно открыт исходящий HTTPS.

| Источник | Назначение | Тип связи |
| --- | --- | --- |
| kube-system / Traefik | distro-space / Nginx | Входящий веб-трафик |
| monitoring / Nginx Exporter | distro-space / Nginx | Сбор метрик |
| monitoring / Blackbox Exporter | distro-space / Nginx | Проверка доступности |
| distro-space / Nginx | distro-space / PHP-FPM | Обработка PHP-запросов |
| distro-space / PHP-FPM | distro-space / PostgreSQL | Работа с данными (5432) |
| distro-space / PHP-FPM | distro-space / Redis | Серверные сессии |
| monitoring / Alertmanager | distro-space / Telegram bot | Webhook алертов |
| distro-space / PHP-FPM | distro-space / Telegram bot | События приложения |
| distro-space / все поды | CoreDNS в kube-system | Разрешение имён |

Telegram bot может отправлять HTTPS-запросы на публичные IPv4-адреса; локальные, частные и служебные диапазоны исключены. NetworkPolicy не фильтрует это соединение по доменному имени Telegram и не задаёт отдельные разрешения IPv6.

NetworkPolicy ограничивает трафик подов приложения, но не заменяет firewall узла и правила доступа к NodePort. Namespace `monitoring` и `kube-system` этими политиками не изолируются. Исходящая почта из PHP сейчас не настроена.

Файлы политик включены в [k3s/base/kustomization.yaml](../../k3s/base/kustomization.yaml). При первичной установке `postgres-provision.yml` применяет default-deny до создания PostgreSQL pod. Ansible затем применяет application overlay с актуальными разрешениями. Для диагностики используй чтение фактических политик, а не ручное применение:

~~~bash
kubectl -n distro-space get networkpolicy
~~~

> [!IMPORTANT]
> В application overlay семь политик: шесть разрешающих и `default-deny`. Разрешение PHP → PostgreSQL задаётся `allow-postgres-from-php`. Политика `postgres-isolate` из отдельного контура не отменяет разрешения другой подходящей NetworkPolicy: разрешения складываются. `retire-migration-network.yml` удаляет четыре известные устаревшие политики только после проверки остановки старых контуров. Ожидается восемь политик вместе с `postgres-isolate`. Default-deny не отменяет разрешения других политик и не распространяется автоматически на namespace monitoring. Проверяй фактические политики и трафик отдельно, не отключая изоляцию.

## Хранилище и перезапуски

PostgreSQL хранит данные на PVC `postgres-data-postgres-0` (5 GiB, StorageClass `local-path-postgres`, reclaimPolicy Retain). StatefulSet сохраняет PVC при удалении и масштабировании. Startup/readiness проверяют версию схемы. Не удаляй PVC при диагностике; Retain не заменяет резервные копии или репликацию между узлами.

Redis работает как StatefulSet с отдельным PVC `redis-data` и сохраняет изменения в AOF с `appendfsync everysec`. При отказе узла можно потерять до последней секунды записей; `local-path` привязан к узлу и не обеспечивает отказоустойчивую репликацию. Redis не публикуется наружу: NetworkPolicy разрешает входящие подключения только от PHP. Не удаляй PVC Redis при обычном обновлении приложения.

Мониторинг в новой установке по умолчанию использует временное хранилище, если отдельно не включена персистентность. Это означает, что история метрик и состояние Grafana не равны постоянной резервной копии.

Readiness-проба показывает, готов ли Pod принимать запросы; liveness-проба помогает Kubernetes перезапустить зависший процесс. Перезапуск Pod — восстановление процесса, а не устранение первопричины.

Для приложений Ansible отключает автоматическое монтирование токена ServiceAccount в шаблоне Pod. Приложение не должно обращаться к Kubernetes API напрямую без отдельной необходимости.
