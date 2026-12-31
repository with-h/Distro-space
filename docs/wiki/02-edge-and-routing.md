# Входящий трафик: Cloudflare, Traefik, Ingress и Nginx

## Цепочка запроса

~~~mermaid
flowchart LR
    Client["Клиент"] --> Cloudflare["Cloudflare"]
    Cloudflare --> Traefik["Traefik"]
    Traefik --> Ingress["Kubernetes Ingress"]
    Ingress --> NginxService["Service Nginx"]
    NginxService --> Nginx["Nginx Pod"]
    Nginx -->|Статика| Response["Ответ клиенту"]
    Nginx -->|PHP-запрос| PHP["PHP-FPM"]
    PHP --> PG[("PostgreSQL 17")]
    PHP --> Redis[("Redis: PHP-сессии")]
~~~

Внешний запрос проходит несколько независимых слоёв:

1. **Cloudflare** — публичный прокси перед сервером. Он предоставляет внешний HTTPS и используется для фильтрации доступа к Grafana и применения блокировок.
2. **Traefik** — ingress-контроллер, установленный вместе с k3s. Он получает входящий трафик узла и читает Kubernetes Ingress-ресурсы.
3. **Ingress** — правило маршрутизации: направляет веб-запрос к Service приложения.
4. **Service Nginx** — стабильная точка доступа к готовым Nginx-подам.
5. **Nginx** — отдаёт HTML, CSS, JavaScript и изображения, а PHP-запросы передаёт PHP-FPM.

Service отделяет клиентов от конкретных Pod IP: Kubernetes может заменить Pod, а имя Service и селектор продолжают находить актуальные экземпляры.

## Что означает TLS в этой схеме

В репозитории основной Ingress приложения направляет запрос к Nginx, но не содержит собственного блока TLS-сертификата. В коде проекта также не найдено автоматическое управление сертификатом для этого Ingress через cert-manager или ACME.

Публичный HTTPS проходит через Cloudflare. Режим TLS между Cloudflare и сервером, а также источник и срок действия origin-сертификата нельзя вывести только из основного Ingress-манифеста: эти настройки относятся к внешнему окружению. Wiki не приписывает выпуск сертификата Traefik или Kubernetes без подтверждения соответствующей конфигурацией.

## Как Nginx разделяет работу

Nginx находится внутри приложения и не заменяет Ingress:

- Traefik выбирает сервис и путь на уровне кластера;
- Nginx обслуживает статические файлы;
- Nginx передаёт PHP-скрипты PHP-FPM;
- PHP-FPM выполняет приложение и возвращает результат Nginx;
- Nginx отправляет ответ обратно через Ingress.

PostgreSQL, Redis и Telegram bot не публикуются наружу как веб-страницы. К ним обращаются внутренние компоненты по Kubernetes Services и разрешённым правилам сети. PHP использует PDO pgsql и подключается к сервису `postgres`.

## Grafana — отдельный маршрут с дополнительной защитой

~~~mermaid
flowchart LR
    Client["Администратор"] --> Cloudflare["Cloudflare"]
    Cloudflare --> Traefik["Traefik"]
    Traefik --> Middleware["Фильтр источника"]
    Middleware --> ForwardAuth["PHP ForwardAuth"]
    ForwardAuth --> Session["Проверка роли и сессии в Redis"]
    Session -->|Доступ разрешён| GrafanaLogin["Отдельный вход Grafana"]
    Session -->|Отказ| Denied["Запрос отклонён"]
~~~

Путь Grafana проходит через Traefik и ограничен middleware. Перед интерфейсом проверяются допустимый источник запроса и PHP ForwardAuth. ForwardAuth спрашивает PHP, есть ли действующая сессия администратора сайта. После этой проверки остаётся отдельный вход внутри Grafana.

Cloudflare-фильтр и вход в Grafana решают разные задачи: первый ограничивает сетевой доступ, второй требует учётную запись Grafana. Наличие ссылки на Grafana в админ-панели само по себе не заменяет эти проверки.

## Где искать настройки

- Ingress приложения: k3s/base/ingress.yaml;
- Service и Deployment Nginx: k3s/base/nginx-service.yaml, k3s/base/nginx-deployment.yaml;
- конфигурация Nginx: [config/nginx/nginx-site.conf](../../config/nginx/nginx-site.conf) и [config/nginx/nginx-main.conf](../../config/nginx/nginx-main.conf);
- настройки доступа Grafana и Traefik: k3s/monitoring/ и ansible/roles/distro/templates/.

При разборе ошибки важно определить слой. Ответ от Cloudflare ещё не доказывает, что запрос дошёл до Traefik; существующий Ingress не доказывает, что у Service есть готовые Pod; готовый Nginx не доказывает, что PHP-FPM или база доступны.
