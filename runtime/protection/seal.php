<?php
declare(strict_types=1);

use PhpParser\Comment\Doc;
use PhpParser\Node;
use PhpParser\Node\Expr;
use PhpParser\Node\Stmt;
use PhpParser\NodeTraverser;
use PhpParser\NodeVisitorAbstract;
use PhpParser\ParserFactory;
use PhpParser\PrettyPrinter\Standard;

const GCM_TAG_LENGTH = 16;

// Only project declarations are public. Never pretty-print an arbitrary top-level statement.
function declarations(array $stmts): array
{
    $result = [];
    foreach ($stmts as $stmt) {
        if ($stmt instanceof Stmt\Namespace_) {
            $stmt->stmts = declarations($stmt->stmts);
        } elseif ($stmt instanceof Stmt\Declare_) {
            if ($stmt->stmts !== null) {
                $stmt->stmts = declarations($stmt->stmts);
            }
        } elseif (!$stmt instanceof Stmt\ClassLike && !$stmt instanceof Stmt\Function_
            && !$stmt instanceof Stmt\Use_ && !$stmt instanceof Stmt\GroupUse
            && !$stmt instanceof Stmt\Const_) {
            continue;
        }
        $result[] = $stmt;
    }
    return $result;
}

function renderDeclarations(string $source): string
{
    static $parser, $printer, $traverser;
    if ($parser === null) {
        $autoload = __DIR__ . '/vendor/autoload.php';
        if (!is_file($autoload)) {
            throw new RuntimeException('install the declaration parser: composer install -d ' . __DIR__);
        }
        require $autoload;
        $parser = (new ParserFactory())->createForNewestSupportedVersion();
        $printer = new Standard();
        $traverser = new NodeTraverser(new class extends NodeVisitorAbstract {
            public function enterNode(Node $node)
            {
                $node->setAttribute('comments', array_values(array_filter(
                    $node->getComments(), static fn($comment) => $comment instanceof Doc
                )));
                if ($node instanceof Stmt\ClassMethod || $node instanceof Stmt\Function_) {
                    if ($node->stmts !== null) {
                        $node->stmts = [];
                    }
                } elseif ($node instanceof Node\PropertyHook && $node->body !== null) {
                    $node->body = [];
                } elseif ($node instanceof Expr\Closure || $node instanceof Expr\ArrowFunction
                    || ($node instanceof Stmt\Class_ && $node->isAnonymous())) {
                    throw new RuntimeException('executable expression in declaration metadata; use PRIVATE for this file');
                }
                return null;
            }
        });
    }
    return $printer->prettyPrintFile($traverser->traverse(declarations($parser->parse($source) ?? [])));
}

try {
    $request = json_decode(stream_get_contents(STDIN), true, flags: JSON_THROW_ON_ERROR);
    $key = random_bytes(32);
    $records = [];
    $opcode = $request['opcode'] ?? null;
    $files = $request['files'] ?? null;
    if (!is_bool($opcode) || !is_array($files) || !array_is_list($files)) {
        throw new RuntimeException('invalid protection request');
    }
    foreach ($files as $record) {
        unset($name);
        if (!is_array($record) || !is_string($record['name'] ?? null) || !is_string($record['path'] ?? null) ||
            !in_array($record['mode'] ?? null, ['PRIVATE', 'DECLARATIONS'], true)) {
            throw new RuntimeException('invalid protection record');
        }
        ['name' => $name, 'path' => $path, 'mode' => $mode] = $record;
        if (array_key_exists('image', $record) !== $opcode || array_key_exists('digest', $record) !== $opcode ||
            ($opcode && (!is_string($record['image']) || !is_string($record['digest'])))) {
            throw new RuntimeException('opcode records require both image and digest');
        }
        $source = file_get_contents($path);
        if ($source === false) {
            throw new RuntimeException("cannot read $path");
        }
        if ($opcode && hash('sha256', $source) !== $record['digest']) {
            throw new RuntimeException("source changed during opcode compilation: $name");
        }
        // A fresh key per package and a distinct 96-bit counter per entry.
        $iv = pack('N3', 0, 0, count($records));
        $uri = 'app://bundle/' . $name;
        // Authenticate the record format, payload kind, access mode and full bundle URI.
        $header = pack('C3', 1, (int) $opcode, (int) ($mode === 'DECLARATIONS'));
        $aad = $header . $uri;
        $data = $opcode ? file_get_contents($record['image']) : $source;
        if ($data === false || ($opcode && !str_starts_with($data, "OPCACHE\0"))) {
            throw new RuntimeException("invalid opcode image for $name");
        }
        if (strlen($data) > 0x7fffffff) {
            throw new RuntimeException("unsupported protected file size");
        }
        $cipher = openssl_encrypt($data, 'aes-256-gcm', $key, OPENSSL_RAW_DATA, $iv, $tag, $aad, GCM_TAG_LENGTH);
        if ($cipher === false || strlen($tag) !== GCM_TAG_LENGTH) {
            throw new RuntimeException("encryption failed for $name");
        }
        $records[] = [
            'name' => $name, 'mode' => $mode, 'uri' => $uri, 'aad_header' => bin2hex($header),
            'sealed' => base64_encode($iv . $tag . $cipher),
            'view' => $mode === 'PRIVATE' ? strlen($source) : base64_encode(renderDeclarations($source)),
        ];
    }
    unset($name);
    echo json_encode(['key' => bin2hex($key), 'files' => $records, 'opcode' => $opcode], JSON_THROW_ON_ERROR);
} catch (Throwable $error) {
    fwrite(STDERR, 'packer: ' . ($name ?? 'protection') . ': ' . $error->getMessage() . PHP_EOL);
    exit(1);
}
