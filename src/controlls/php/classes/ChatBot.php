<?php
//   1. Класс чат-бота с базой знаний

require_once 'BaseModel.php';
require_once 'KnowledgeBase.php';

class ChatBot extends BaseModel {
    protected $table = 'chat_messages';

    public function processMessage($user_id, $user_message) {
        $user = (new User())->getById($user_id);
        $user_name = $user ? $user['name'] : 'Пользователь';

        // Защита от XSS
        $user_message = htmlspecialchars($user_message, ENT_QUOTES, 'UTF-8');

        // Поиск ответа в базе знаний
        $bot_response = $this->findAnswer($user_message);

        // Сохранение диалога
        $this->create([
            'user_id' => $user_id,
            'message' => $user_message,
            'bot_response' => $bot_response
        ]);

        // Chat content is stored once in chat_messages;
        // the admin journal reads it there.

        return [
            'success' => true,
            'bot_response' => $bot_response,
            'user_name' => $user_name
        ];
    }

    private function findAnswer($user_message) {
        $message_lower = mb_strtolower($user_message);

        // Получаем все правила из базы знаний
        $kb = new KnowledgeBase();
        $rules = $kb->getAll();

        foreach ($rules as $rule) {
            $keywords = explode(',', $rule['keywords']);

            foreach ($keywords as $keyword) {
                $keyword = trim($keyword);

                if (strpos($message_lower, $keyword) !== false) {
                    return $rule['answer_text'];
                }
            }
        }

        // Если ответ не найден - формируем список возможных тем
        $topics = [];

        foreach ($rules as $rule) {
            $topics[] = $rule['keywords'];
        }

        $topics_list = implode(', ', array_slice($topics, 0, 5));

        return "Извините, я не смог распознать ваш запрос. Вот что я умею: "
            . $topics_list
            . ". Пожалуйста, переформулируйте вопрос.";
    }

    public function getHistoryPage(int $userId, int $before = 0): array {
        $dateCondition = "CURRENT_TIMESTAMP - INTERVAL '30 days'";

        $sql = "SELECT id, message, bot_response, created_at
                FROM chat_messages
                WHERE user_id = ?
                AND created_at >= {$dateCondition}";

        $params = [$userId];

        if ($before > 0) {
            $sql .= " AND id < ?";
            $params[] = $before;
        }

        $sql .= " ORDER BY id DESC LIMIT 51";

        $stmt = $this->db->prepare($sql);
        $stmt->execute($params);

        $rows = $stmt->fetchAll(PDO::FETCH_ASSOC);

        $hasMore = count($rows) > 50;

        if ($hasMore) {
            array_pop($rows);
        }

        $next = $hasMore
            ? (int)$rows[count($rows) - 1]['id']
            : null;

        foreach ($rows as &$row) {
            // Legacy messages were escaped before storage;
            // render decoded text only.
            $row['message'] = htmlspecialchars_decode(
                $row['message'],
                ENT_QUOTES
            );
        }

        unset($row);

        return [
            'messages' => array_reverse($rows),
            'next_before' => $next
        ];
    }

    public function getUserDialogs($user_id) {
        $sql = "SELECT * FROM {$this->table}
                WHERE user_id = ?
                ORDER BY created_at DESC";

        $stmt = $this->db->prepare($sql);
        $stmt->execute([$user_id]);

        return $stmt->fetchAll(PDO::FETCH_ASSOC);
    }

    // Статистика диалогов по дням (для дашборда)
    public function getDialogsByDay($days = 7) {
        $days = (int)$days;

        $dateCondition = "CURRENT_TIMESTAMP - (CAST(? AS INTEGER) * INTERVAL '1 day')";

        $sql = "SELECT DATE(created_at) as date, COUNT(*) as count
                FROM {$this->table}
                WHERE created_at >= {$dateCondition}
                GROUP BY DATE(created_at)
                ORDER BY date ASC";

        $stmt = $this->db->prepare($sql);
        $stmt->bindValue(1, $days, PDO::PARAM_INT);
        $stmt->execute();

        return $stmt->fetchAll(PDO::FETCH_ASSOC);
    }
}