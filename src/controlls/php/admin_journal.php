<?php
declare(strict_types=1);

require_once __DIR__ . '/config.php';

header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');
header('X-Content-Type-Options: nosniff');

function journalReply(int $status, array $data): void {
    http_response_code($status);
    echo json_encode($data, JSON_INVALID_UTF8_SUBSTITUTE | JSON_HEX_TAG | JSON_HEX_APOS | JSON_HEX_AMP | JSON_HEX_QUOT);
    exit;
}

// Check permissions before looking up any user or message.
if (!isset($_SESSION['user_id'])) journalReply(401, ['error' => 'Требуется вход администратора']);
if (($_SESSION['user_role'] ?? '') !== 'admin') journalReply(403, ['error' => 'Доступ запрещён']);
if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'GET') {
    header('Allow: GET');
    journalReply(405, ['error' => 'Method not allowed']);
}

function journalInteger(string $name, bool $required = false): int {
    $value = $_GET[$name] ?? ($required ? '' : '0');
    if (!is_string($value) || !ctype_digit($value) || strlen($value) > 10
        || (float)$value > 2147483647 || ($required && (int)$value < 1)) {
        journalReply(400, ['error' => 'Некорректный параметр: ' . $name]);
    }
    return (int)$value;
}

function journalPage(array $rows, string $cursorColumn, string $key): array {
    $more = count($rows) > 25;
    if ($more) array_pop($rows);
    return [$key => $rows, 'next_before' => $more ? (int)$rows[count($rows) - 1][$cursorColumn] : null];
}

function journalLogins(Database $db, int $before): array {
    $cutoff = "CURRENT_TIMESTAMP - INTERVAL '30 days'";

    $sql = "SELECT l.id, l.user_id, u.name AS user_name, l.created_at
            FROM logs l LEFT JOIN users u ON u.id = l.user_id
            WHERE l.action = 'login' AND l.created_at >= {$cutoff}";

    if ($before > 0) $sql .= ' AND l.id < ?';
    $sql .= ' ORDER BY l.id DESC LIMIT 26';

    $stmt = $db->prepare($sql);
    if ($before > 0) $stmt->bindValue(1, $before, PDO::PARAM_INT);
    $stmt->execute();

    return journalPage($stmt->fetchAll(PDO::FETCH_ASSOC), 'id', 'logins');
}

function journalChats(Database $db, int $before): array {
    $cutoff = "CURRENT_TIMESTAMP - INTERVAL '30 days'";

    // Apply the cursor after grouping, so older messages do not repeat a chat.
    $sql = "SELECT m.id AS last_id, m.user_id, u.name AS user_name,
                   m.message AS last_message, m.created_at AS last_activity
            FROM (SELECT user_id, MAX(id) AS last_id FROM chat_messages
                  WHERE created_at >= {$cutoff}
                  GROUP BY user_id) latest
            JOIN chat_messages m ON m.id = latest.last_id
            JOIN users u ON u.id = m.user_id";

    if ($before > 0) $sql .= ' WHERE latest.last_id < ?';
    $sql .= ' ORDER BY latest.last_id DESC LIMIT 26';

    $stmt = $db->prepare($sql);
    if ($before > 0) $stmt->bindValue(1, $before, PDO::PARAM_INT);
    $stmt->execute();

    $rows = $stmt->fetchAll(PDO::FETCH_ASSOC);

    foreach ($rows as &$row) {
        $row['last_message'] = htmlspecialchars_decode($row['last_message'], ENT_QUOTES);
    }

    unset($row);

    return journalPage($rows, 'last_id', 'chats');
}

function journalChat(Database $db, int $userId, int $before): ?array {
    $stmt = $db->prepare('SELECT id, name FROM users WHERE id = ? LIMIT 1');
    $stmt->bindValue(1, $userId, PDO::PARAM_INT);
    $stmt->execute();

    $user = $stmt->fetch(PDO::FETCH_ASSOC);

    if (!$user) return null;

    // Reuse the existing history query, including its 30-day age filter.
    return ['user' => ['id' => (int)$user['id'], 'name' => $user['name']]]
        + (new ChatBot())->getHistoryPage($userId, $before);
}

$mode = $_GET['mode'] ?? '';

if (!is_string($mode) || !in_array($mode, ['logins', 'chats', 'messages'], true)) {
    journalReply(400, ['error' => 'Неизвестный раздел журнала']);
}

$before = journalInteger('before');
$userId = $mode === 'messages' ? journalInteger('user_id', true) : 0;

updateSessionActivity();
persistSession();

try {
    $db = Database::getInstance();

    if ($mode === 'logins') journalReply(200, journalLogins($db, $before));
    if ($mode === 'chats') journalReply(200, journalChats($db, $before));

    $chat = journalChat($db, $userId, $before);

    if ($chat === null) journalReply(404, ['error' => 'Пользователь не найден']);

    journalReply(200, $chat);
} catch (Throwable $error) {
    error_log('Admin journal query failed');
    journalReply(500, ['error' => 'Журнал временно недоступен']);
}