"""Apply packer hooks to a private php-src working tree."""
from __future__ import annotations

from pathlib import Path
import re
import shutil
import subprocess

from opcode_map import randomize_opcode_tables
from targets import ROOT


def prepare_opcode_sources(work: Path) -> None:
    main = work / "main/main.c"
    source = main.read_text()
    anchor = "\tphp_ini_register_extensions();"
    if source.count(anchor) != 1:
        raise ValueError("unsupported PHP module startup")
    main.write_text(source.replace(anchor, "\textern zend_extension zend_extension_entry;\n"
                                   "\tzend_register_extension(&zend_extension_entry, NULL);\n" + anchor))
    accelerator = work / "ext/opcache/ZendAccelerator.c"
    source = accelerator.read_text()
    anchor = 'zend_string_starts_with_literal(filename, "phar://");'
    if source.count(anchor) != 1:
        raise ValueError("unsupported OPcache stream policy")
    # Only the pack-time CLI enables filesystem caching for app:// scripts.
    stream_check = '(file_cache_only && zend_string_starts_with_literal(filename, "app://bundle/")) ||'
    accelerator.write_text(source.replace(anchor, stream_check + "\n\t       " + anchor)
                           + (ROOT / "runtime/opcode/activate.inc").read_text())
    subprocess.run(["patch", "-p1", "-i", ROOT / "runtime/opcode/file-cache.patch"], cwd=work, check=True)
    with (work / "ext/opcache/zend_file_cache.c").open("a") as target:
        target.write((ROOT / "runtime/opcode/restore.inc").read_text())


def patch_php(work: Path, opcode: bool, opcode_seed: str | None = None) -> None:
    shutil.copyfile(ROOT / "runtime/packer_internal.h", work / "main/packer_internal.h")
    if opcode_seed:
        randomize_opcode_tables(work, opcode_seed)
    if opcode:
        prepare_opcode_sources(work)

    cli = work / "sapi/cli/php_cli.c"
    code, count = re.subn(r"(?m)^int main\((int argc, char \*argv\[\])\)",
                          r"int packer_php_main(\1)", cli.read_text())
    if count != 1:
        raise ValueError("unsupported php-src CLI entry signature")
    anchor = "static const zend_function_entry additional_functions[] = {"
    if code.count(anchor) != 1:
        raise ValueError("unsupported php-src CLI functions table")
    cli.write_text(code.replace(anchor, (ROOT / "runtime/resources.inc").read_text() + "\n" + anchor
                                + '\n    ZEND_NS_NAMED_FE("PackerRuntime", resource_read, '
                                'ZEND_FN(packer_resource_read), arginfo_packer_resource_read)'))

    standard = work / "ext/standard/file.c"
    source = standard.read_text()
    realpath = re.search(r"(?ms)^PHP_FUNCTION\(realpath\)\s*\{.*?^}", source)
    anchor = "\tif (VCWD_REALPATH(filename, resolved_path_buff))"
    if not realpath or realpath[0].count(anchor) != 1:
        raise ValueError("unsupported php-src realpath implementation")
    hook = (ROOT / "runtime/realpath.inc").read_text()
    patched = realpath[0].replace(anchor, hook + anchor)
    standard.write_text(source[:realpath.start()] + patched + source[realpath.end():])
