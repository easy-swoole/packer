<?php
namespace PackerRuntime;

final class Bundle
{
    private const ROOT = 'app://bundle';
    private const PREFIX = self::ROOT . '/';
    private const STREAM_OPEN_FOR_INCLUDE = 0x80; // php_streams.h

    public $context;
    public static array $files;
    public static array $directories;
    private ?string $contents = null; // In-memory source supplied by the build-time compiler.
    private int $offset = 0;
    private int $size = 0;
    private int $position = 0;
    private array $children = [];

    private static function path(string $uri): ?string
    {
        if ($uri === self::ROOT) {
            return '';
        }
        if (!str_starts_with($uri, self::PREFIX)) {
            return null;
        }
        $parts = [];
        foreach (explode('/', substr($uri, strlen(self::PREFIX))) as $part) {
            if (!isset(self::$directories[implode('/', $parts)])) {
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
        $path = self::path($uri);
        if ($path === null || !(isset(self::$files[$path]) || isset(self::$directories[$path]))) {
            return false;
        }
        return $path === '' ? self::ROOT : self::PREFIX . $path;
    }

    public function stream_open($uri, $mode, $options, &$openedPath): bool
    {
        $path = self::path($uri);
        if ($path === null || !in_array($mode, ['r', 'rb', 'rt', 're', 'rbe', 'reb', 'rte', 'ret'], true)
            || !isset(self::$files[$path])) {
            return false;
        }
        $view = self::$files[$path];
        if (is_int($view)) {
            // Zend pre-opens require_once to identify the file. This stream never contains source.
            if (!($options & self::STREAM_OPEN_FOR_INCLUDE)) {
                return false;
            }
        } elseif (is_string($view)) {
            $this->contents = $view;
            $this->size = strlen($view);
        } else {
            [$this->offset, $this->size] = $view;
        }
        $openedPath = self::PREFIX . $path;
        return true;
    }

    public function stream_read($count): string
    {
        $count = min($count, $this->size - $this->position);
        if ($count <= 0) {
            return '';
        }
        $data = $this->contents === null
            ? \PackerRuntime\resource_read($this->offset + $this->position, $count)
            : substr($this->contents, $this->position, $count);
        $this->position += strlen($data);
        return $data;
    }

    public function stream_eof(): bool { return $this->position >= $this->size; }
    public function stream_tell(): int { return $this->position; }
    public function stream_set_option($option, $arg1, $arg2): bool { return false; }

    public function stream_seek($offset, $whence): bool
    {
        $pos = match ($whence) {
            SEEK_SET => $offset,
            SEEK_CUR => $this->position + $offset,
            SEEK_END => $this->size + $offset,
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
        return ['dev' => 0, 'ino' => 0, 'mode' => $mode, 'nlink' => 1, 'uid' => 0,
            'gid' => 0, 'rdev' => 0, 'size' => $size, 'atime' => 0, 'mtime' => 0,
            'ctime' => 0, 'blksize' => -1, 'blocks' => -1];
    }

    public function stream_stat(): array
    {
        return self::statResult(0100444, $this->size);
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
        $view = self::$files[$path];
        $size = is_array($view) ? $view[1] : (is_int($view) ? $view : strlen($view));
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
