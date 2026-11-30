<?php
/** Worker regression controller. */
final class Controller
{
    public static function value(): int
    {
        return (require __DIR__ . '/value.php') + 2;
    }
}
