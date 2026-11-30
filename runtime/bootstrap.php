<?php
namespace PackerRuntime;

final class Bundle
{
    public $context;
    public static array $files;
    public static array $directories;
    private string $contents = '';
    private int $position = 0;
    private array $children = [];

    private static function path(string $uri, bool $checkParents = false): ?string
    {
        if ($uri === 'app://bundle') {
            return '';
        }
        if (!str_starts_with($uri, 'app://bundle/')) {
            return null;
        }
        $parts = [];
        foreach (explode('/', substr($uri, 13)) as $part) {
            if ($checkParents && !isset(self::$directories[implode('/', $parts)])) {
                return null;
            }
            if ($part === '' || $part === '.') {
                continue;
            }
            if ($part === '..') {
                if (!$parts) {
                    return null;
                }
                array_pop($parts);
            } else {
                $parts[] = $part;
            }
        }
        return implode('/', $parts);
    }

    public static function realpath(string $uri): string|false
    {
        $path = self::path($uri, true);
        if ($path === null || !(isset(self::$files[$path]) || isset(self::$directories[$path]))) {
            return false;
        }
        return $path === '' ? 'app://bundle' : 'app://bundle/' . $path;
    }

    public function stream_open($uri, $mode, $options, &$openedPath): bool
    {
        $path = self::path($uri);
        if ($path === null || !in_array($mode, ['r', 'rb', 'rt'], true)
            || !isset(self::$files[$path])) {
            return false;
        }
        $view = self::$files[$path];
        if (is_int($view)) {
            // Zend pre-opens require_once to identify the file. This stream never contains source.
            if (!($options & 0x80)) { // STREAM_OPEN_FOR_INCLUDE in php_streams.h
                return false;
            }
            $this->contents = '';
        } else {
            $this->contents = base64_decode($view);
        }
        $openedPath = 'app://bundle/' . $path;
        return true;
    }

    public function stream_read($count): string
    {
        $data = substr($this->contents, $this->position, $count);
        $this->position += strlen($data);
        return $data;
    }

    public function stream_eof(): bool { return $this->position >= strlen($this->contents); }
    public function stream_tell(): int { return $this->position; }
    public function stream_set_option($option, $arg1, $arg2): bool { return false; }

    public function stream_seek($offset, $whence): bool
    {
        $pos = match ($whence) {
            SEEK_SET => $offset,
            SEEK_CUR => $this->position + $offset,
            SEEK_END => strlen($this->contents) + $offset,
            default => -1,
        };
        if ($pos < 0) {
            return false;
        }
        $this->position = $pos;
        return true;
    }

    private static function statResult(int $mode, int $size): array
    {
        return [0, 0, $mode, 1, 0, 0, 0, $size, 0, 0, 0, -1, -1,
            'mode' => $mode, 'size' => $size];
    }

    public function stream_stat(): array
    {
        return self::statResult(0100444, strlen($this->contents));
    }

    public function url_stat($uri, $flags): array|false
    {
        $path = self::path($uri);
        if ($path === null) {
            return false;
        }
        if (isset(self::$directories[$path])) {
            return self::statResult(0040555, 0);
        }
        if (!isset(self::$files[$path])) {
            return false;
        }
        $encoded = self::$files[$path];
        if (is_int($encoded)) {
            return self::statResult(0100444, $encoded);
        }
        $size = intdiv(strlen($encoded), 4) * 3;
        $size -= str_ends_with($encoded, '==') ? 2 : (int)str_ends_with($encoded, '=');
        return self::statResult(0100444, $size);
    }

    public function dir_opendir($uri, $options): bool
    {
        $path = self::path($uri);
        if ($path === null || !isset(self::$directories[$path])) {
            return false;
        }
        $this->children = self::$directories[$path];
        return true;
    }

    public function dir_readdir(): string|false { return $this->children[$this->position++] ?? false; }
    public function dir_rewinddir(): bool { $this->position = 0; return true; }
    public function dir_closedir(): bool { return true; }
}
