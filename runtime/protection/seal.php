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
    if (!extension_loaded('openssl') || !function_exists('openssl_encrypt')) {
        throw new RuntimeException('protected packaging requires the host PHP CLI with OpenSSL and openssl_encrypt enabled');
    }
    if ($argc === 2 && $argv[1] === '--check') {
        exit(0);
    }
    $request = json_decode(stream_get_contents(STDIN), true, flags: JSON_THROW_ON_ERROR);
    $key = random_bytes(32);
    $records = [];
    $opcode = $request['opcode'] ?? null;
    $files = $request['files'] ?? null;
    if (!is_bool($opcode) || !is_array($files) || !array_is_list($files)) {
        throw new RuntimeException('invalid protection request');
    }
    if ($argc !== 2 || !($sealed = fopen($argv[1] . '/ciphertext', 'xb'))) {
        throw new RuntimeException('cannot create ciphertext file');
    }
    foreach ($files as $index => $record) {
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
        $iv = pack('N3', 0, 0, $index);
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
        $prefix = $iv . $tag;
        if (fwrite($sealed, $prefix) !== strlen($prefix) || fwrite($sealed, $cipher) !== strlen($cipher)) {
            throw new RuntimeException('cannot write ciphertext');
        }
        $size = strlen($prefix) + strlen($cipher);
        unset($data, $cipher);
        $view = strlen($source);
        if ($mode === 'DECLARATIONS') {
            $view = "$index.view";
            $declarations = renderDeclarations($source);
            if (file_put_contents($argv[1] . '/' . $view, $declarations) !== strlen($declarations)) {
                throw new RuntimeException('cannot write declarations');
            }
            unset($declarations);
        }
        unset($source);
        $records[] = [
            'name' => $name, 'mode' => $mode, 'uri' => $uri, 'aad_header' => bin2hex($header),
            'size' => $size, 'view' => $view,
        ];
    }
    if (!fclose($sealed)) {
        throw new RuntimeException('cannot finish ciphertext file');
    }
    unset($name);
    echo json_encode(['key' => bin2hex($key), 'files' => $records, 'opcode' => $opcode], JSON_THROW_ON_ERROR);
} catch (Throwable $error) {
    fwrite(STDERR, 'packer: ' . ($name ?? 'protection') . ': ' . $error->getMessage() . PHP_EOL);
    exit(1);
}
