<?php
// Query-boundary and pagination tests with synthetic rows; no application database.

class HistoryStatement {
    public array $bound = [];

    public function __construct(public string $sql) {}

    public function execute(?array $values = null) {
        $this->bound = $values ?? [];
        return true;
    }

    public function fetchAll($mode = PDO::FETCH_ASSOC) {
        return Database::$rows;
    }
}

class Database {
    public static array $rows = [];
    public static HistoryStatement $statement;
    public static string $driver = 'pgsql';

    public static function getInstance() {
        return new self();
    }

    public function prepare($sql) {
        return self::$statement = new HistoryStatement($sql);
    }

    public function getDriver(): string {
        return self::$driver;
    }
}

set_include_path(
    __DIR__ . '/../src/controlls/php/classes'
    . PATH_SEPARATOR
    . get_include_path()
);

require 'ChatBot.php';

function expect($value, $message) {
    if (!$value) throw new RuntimeException($message);
}

foreach (['pgsql'] as $driver) {
    Database::$driver = $driver;
    Database::$rows = [];

    $bot = new ChatBot();

    foreach (range(100, 50) as $id) {
        Database::$rows[] = [
            'id' => $id,
            'message' => '&lt;script&gt;test&lt;/script&gt;',
            'bot_response' => '<img src=x onerror=alert(1)>',
            'created_at' => '2026-01-01'
        ];
    }

    $page = $bot->getHistoryPage(7, 101);

    $sql = preg_replace(
        '/\s+/',
        ' ',
        trim(Database::$statement->sql)
    );

    $cutoff = "CURRENT_TIMESTAMP - INTERVAL '30 days'";

    expect(
        Database::$statement->bound === [7, 101],
        'Owner/cursor not bound'
    );

    expect(
        str_contains(
            $sql,
            "WHERE user_id = ? AND created_at >= {$cutoff}"
        ),
        'Owner/age filter missing'
    );

    expect(
        str_contains($sql, 'AND id < ?'),
        'Cursor filter missing'
    );

    expect(
        str_ends_with($sql, 'ORDER BY id DESC LIMIT 51'),
        'Unbounded query'
    );

    expect(
        count($page['messages']) === 50
        && $page['next_before'] === 51,
        'Pagination boundary wrong'
    );

    expect(
        $page['messages'][0]['id'] === 51
        && $page['messages'][49]['id'] === 100,
        'Chronology wrong'
    );

    expect(
        $page['messages'][0]['message'] === '<script>test</script>',
        'Legacy decoding wrong'
    );

    Database::$rows = [];

    $page = $bot->getHistoryPage(8);

    expect(
        Database::$statement->bound === [8],
        'Account switch not scoped'
    );

    expect(
        $page === ['messages' => [], 'next_before' => null],
        'Empty history wrong'
    );

    echo "PASS {$driver}: history query scope, boundaries, chronology, legacy text and empty history\n";
}