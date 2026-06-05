<?php
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');

$path = __DIR__ . '/../db.json';
if (!is_readable($path)) {
    http_response_code(500);
    echo json_encode(['error' => 'db not readable']);
    exit;
}

echo file_get_contents($path);
