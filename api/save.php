<?php
header('Content-Type: application/json; charset=utf-8');

$path = __DIR__ . '/../db.json';
$data = file_get_contents('php://input');

if ($data === false || $data === '') {
    http_response_code(400);
    echo json_encode(['ok' => false, 'error' => 'empty body']);
    exit;
}

$decoded = json_decode($data, true);
if (!is_array($decoded)) {
    http_response_code(400);
    echo json_encode(['ok' => false, 'error' => 'invalid json']);
    exit;
}

if (!isset($decoded['athletes']) || !is_array($decoded['athletes'])) {
    $decoded['athletes'] = [];
}
if (!array_key_exists('winner', $decoded)) {
    $decoded['winner'] = null;
}
if (!isset($decoded['challenges']) || !is_array($decoded['challenges'])) {
    $decoded['challenges'] = [];
}
if (!isset($decoded['wheel']) || !is_array($decoded['wheel'])) {
    $decoded['wheel'] = ['spinId' => 0, 'index' => null, 'result' => null];
}
if (!isset($decoded['wheel']['spinId'])) {
    $decoded['wheel']['spinId'] = 0;
}
$written = file_put_contents($path, json_encode($decoded, JSON_UNESCAPED_UNICODE | JSON_PRETTY_PRINT), LOCK_EX);
if ($written === false) {
    http_response_code(500);
    echo json_encode(['ok' => false, 'error' => 'write failed']);
    exit;
}

echo json_encode(['ok' => true]);
