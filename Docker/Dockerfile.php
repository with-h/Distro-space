FROM docker.io/library/php:8.2.36-fpm-alpine3.24 AS extensions
RUN apk add --no-cache --virtual .build-deps $PHPIZE_DEPS oniguruma-dev postgresql-dev \
 && docker-php-ext-install -j2 pdo_pgsql mbstring
RUN curl -fsSL --connect-timeout 10 --max-time 120 https://pecl.php.net/get/redis-6.3.0.tgz -o /tmp/redis-source.tgz \
 && echo "0d5141f634bd1db6c1ddcda053d25ecf2c4fc1c395430d534fd3f8d51dd7f0b5  /tmp/redis-source.tgz" | sha256sum -c - \
 && pecl install /tmp/redis-source.tgz \
 && docker-php-ext-enable redis

FROM docker.io/library/php:8.2.36-fpm-alpine3.24
RUN apk upgrade --no-cache \
 && apk add --no-cache oniguruma libpq postgresql17-client
COPY --from=extensions /usr/local/lib/php/extensions/ /usr/local/lib/php/extensions/
COPY --from=extensions /usr/local/etc/php/conf.d/ /usr/local/etc/php/conf.d/
WORKDIR /var/www/localhost
COPY src/ ./src/
COPY config.php ./src/controlls/php/config.php
COPY php-runtime.ini /usr/local/etc/php/conf.d/distro-runtime.ini
RUN find /var/www/localhost -type d -exec chmod 0755 '{}' + \
 && find /var/www/localhost -type f -exec chmod 0644 '{}' +
USER 82:82