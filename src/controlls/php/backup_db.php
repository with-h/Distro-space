<?php
require_once __DIR__ . '/config.php';
require_once __DIR__ . '/csrf.php';

$user = new User();
if (!$user->isLoggedIn() || !$user->isAdmin()) {
    http_response_code(403);
    exit('Доступ запрещён');
}
if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    http_response_code(405);
    header('Allow: POST');
    exit;
}
requireCsrfToken();
updateSessionActivity();
persistSession();
ini_set('display_errors', '0');


$filepath = null;
$file = null;
try {
    $filepath = tempnam(sys_get_temp_dir(), 'support-backup-');
    if ($filepath === false) throw new RuntimeException('Cannot create temporary backup');
    if (!chmod($filepath, 0600)) throw new RuntimeException('Cannot protect backup');
    register_shutdown_function(static function () use ($filepath) {
        if (is_file($filepath)) unlink($filepath);
    });
    $file = fopen($filepath, 'wb');
    if ($file === false) throw new RuntimeException('Cannot open backup');
    if ((getenv('DB_DRIVER') ?: 'pgsql') !== 'pgsql') throw new RuntimeException('Unsupported database driver');
    fclose($file);
    $file = null;
    $command = [
        '/usr/bin/pg_dump', '--no-password', '--format=plain',
        '--no-owner', '--no-privileges', '--table=public.users', '--table=public.support_requests',
        '--table=public.chat_messages', '--table=public.bot_knowledge_base',
        '--table=public.logs', '--table=public.schema_version',
        '--host=' . DB_HOST,
        '--port=' . (getenv('DB_PORT') ?: '5432'),
        '--username=' . DB_USER,
        '--dbname=' . DB_NAME,
        '--file=' . $filepath,
    ];
    $environment = ['PGPASSWORD' => DB_PASS, 'PGCONNECT_TIMEOUT' => '5', 'PATH' => '/usr/bin:/bin'];
    $process = proc_open($command, [0 => ['file', '/dev/null', 'r'], 1 => ['file', '/dev/null', 'w'], 2 => ['file', '/dev/null', 'w']], $pipes, null, $environment);
    if (!is_resource($process) || proc_close($process) !== 0) {
        throw new RuntimeException('PostgreSQL backup failed');
    }
    clearstatcache(true, $filepath);
    $size = filesize($filepath);
    if ($size === false || $size === 0) throw new RuntimeException('Empty backup');
    header('Content-Type: application/sql; charset=utf-8');
    header('Content-Disposition: attachment; filename="backup_' . date('Y-m-d_H-i-s') . '.sql"');
    header('Cache-Control: no-store');
    header('X-Content-Type-Options: nosniff');
    header('Content-Length: ' . $size);
    readfile($filepath);
} catch (Throwable $e) {
    error_log('Database backup failed');
    if (!headers_sent()) {
        http_response_code(500);
        header('Content-Type: text/plain; charset=utf-8');
        echo 'Не удалось создать резервную копию. Подробности записаны в журнал PHP.';
    }
} finally {
    if (is_resource($file)) fclose($file);
    if ($filepath && is_file($filepath)) unlink($filepath);
}