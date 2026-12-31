<?php

class Database
{
    private static ?Database $instance = null;
    private PDO $connection;

    private function __construct()
    {
        if ((getenv('DB_DRIVER') ?: 'pgsql') !== 'pgsql') {
            throw new RuntimeException('Unsupported database driver');
        }
        $port = getenv('DB_PORT') ?: '5432';
        $dsn = sprintf('pgsql:host=%s;port=%s;dbname=%s', DB_HOST, $port, DB_NAME);

        try {
            $this->connection = new PDO(
                $dsn,
                DB_USER,
                DB_PASS,
                [
                    PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
                    PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
                    PDO::ATTR_EMULATE_PREPARES => false,
                    PDO::ATTR_STRINGIFY_FETCHES => false,
                ]
            );
        } catch (PDOException $exception) {
            error_log('Database connection failed');

            throw new RuntimeException(
                'Database connection unavailable'
            );
        }
    }

    public static function getInstance(): Database
    {
        if (self::$instance === null) {
            self::$instance = new self();
        }

        return self::$instance;
    }

    public function getConnection(): PDO
    {
        return $this->connection;
    }

    public function prepare(string $sql): PDOStatement
    {
        return $this->connection->prepare($sql);
    }

    public function getDriver(): string
    {
        return $this->connection->getAttribute(
            PDO::ATTR_DRIVER_NAME
        );
    }

    public function getLastInsertId(): string|false
    {
        return $this->connection->lastInsertId();
    }
}