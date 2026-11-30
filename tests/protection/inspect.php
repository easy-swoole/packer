<?php
// A plain file included inside a protected method inherits its variables and $this.
check($expected === 'body-secret-' . 'c99d3');
$ref = new ReflectionMethod($this, 'price');
check($ref->getParameters()[0]->getDefaultValue() === 2);
check($ref->getAttributes()[0]->newInstance()->path === '/price');
check(!str_contains(file_get_contents($ref->getFileName()), $expected));
return $this->calculate($quantity);
