<?php
// Run with php -n: synthetic database only, never connect to the application DB.
if (class_exists('PDO', false)) throw new RuntimeException('Run this test with php -n');
foreach (['DB_HOST', 'DB_USER', 'DB_PASS', 'DB_NAME'] as $name) putenv($name . '=fixture');
$driver = $argv[1] ?? 'pgsql';
if (!in_array($driver, ['pgsql'], true)) throw new RuntimeException('Unsupported test driver');
putenv('DB_DRIVER=' . $driver);
putenv('DB_PORT');
class RetentionStatement {
    private int $affected = 0;
    public static array $calls = [];
    public function __construct(private string $kind) {}
    public function rowCount(): int { return $this->affected; }
    public function execute(array $params) {
        if ($params !== ['synthetic-cutoff']) throw new RuntimeException('Cutoff not bound');
        self::$calls[$this->kind] = (self::$calls[$this->kind] ?? 0) + 1;
        $this->affected = self::$calls[$this->kind] === 1 ? 1000 : ($this->kind === 'messages' ? 7 : 3);
    }
}
// Conditional declaration prevents the guard above from seeing the mock class.
if (!class_exists('PDO', false)) {
    class PDO {
        public const ATTR_ERRMODE = 3, ERRMODE_EXCEPTION = 2, ATTR_EMULATE_PREPARES = 20, ATTR_TIMEOUT = 2;
        private string $driver;
        public function __construct($dsn, $user, $password, $options) {
            $this->driver = getenv('DB_DRIVER');
            $expected = 'pgsql:host=fixture;port=5432;dbname=fixture;connect_timeout=5';
            if ($dsn !== $expected || $user !== 'fixture' || $password !== 'fixture') throw new RuntimeException('Unexpected connection settings');
        }
        public function exec($sql) {
            $expected = "SET lock_timeout = '15s'";
            if ($sql !== $expected) throw new RuntimeException('Unexpected session settings');
            return 0;
        }
        public function query($sql) {
            $expected = "SELECT CURRENT_TIMESTAMP - INTERVAL '30 days'";
            if ($sql !== $expected) throw new RuntimeException('Unexpected cutoff SQL');
            return new class { public function fetchColumn() { return 'synthetic-cutoff'; } };
        }
        public function prepare($sql) {
            $queries = [
                'DELETE FROM chat_messages WHERE id IN (SELECT id FROM chat_messages WHERE created_at < ? ORDER BY id LIMIT 1000)' => 'messages',
                "DELETE FROM logs WHERE id IN (SELECT id FROM logs WHERE action IN ('login', 'chat_message') AND created_at < ? ORDER BY id LIMIT 1000)" => 'logs',
            ];
            if (!isset($queries[$sql])) throw new RuntimeException('Deletion scope changed');
            return new RetentionStatement($queries[$sql]);
        }
    }
}
ob_start();
require __DIR__ . '/../src/maintenance/purge_chat_history.php';
$output = ob_get_clean();
if (RetentionStatement::$calls !== ['messages' => 2, 'logs' => 2] || !str_contains($output, 'messages=1007; logs=1003')) throw new RuntimeException('Batch loop failed');
echo "PASS {$driver}: chat/login scope, legacy chat logs, shared 30-day cutoff and batched deletion\n";