<?php
declare(strict_types=1);
namespace Probe;

use Attribute;

#[Attribute]
final class Route {
    public function __construct(public string $path) {}
}

trait Amount {
    public function calculate(int $value): int {
        $multiply = static fn(int $n): int => $n * 7;
        return $multiply($value);
    }
}

/** Public API. */
#[Route('/order')]
final class Order {
    use Amount;
    public string $label {
        get => 'property-hook-secret-a4c92';
    }

    #[Route('/price')]
    public function price(int $quantity = 2): int {
        $expected = 'body-secret-c99d3';
        return require __DIR__ . '/../../inspect.php';
    }
}
