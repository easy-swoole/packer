"""Permute PHP's generated Zend VM opcode tables without invoking php."""
from __future__ import annotations

import hashlib
from pathlib import Path
import random
import re

# PHP relies on fixed or contiguous slot ranges for these opcode families.
# Each tuple is an inclusive (first_opcode, last_opcode) range whose internal
# offsets (including any unused hole slots such as 45 between JMPNZ and JMPZ_EX)
# must remain invariant when the block is relocated.
PINNED_OPCODES: dict[str, int] = {
    "ZEND_NOP": 0,
}

CONTIGUOUS_RANGES: tuple[tuple[str, str], ...] = (
    # Zend/zend_compile.h (ZEND_ADD..ZEND_POW) & Zend/zend_execute.c (zend_binary_ops[opcode - ZEND_ADD])
    ("ZEND_ADD", "ZEND_POW"),
    # Zend/zend_compile.c:774 & Optimizer/block_pass.c:1568 (POST_INC/DEC -= 2 -> PRE_INC/DEC)
    ("ZEND_PRE_INC", "ZEND_POST_DEC"),
    ("ZEND_PRE_INC_STATIC_PROP", "ZEND_POST_DEC_STATIC_PROP"),
    # Optimizer/pass3.c:175 & Optimizer/block_pass.c:1357,1578 (JMPZ_EX/JMPNZ_EX - 3 -> JMPZ/JMPNZ)
    ("ZEND_JMPZ", "ZEND_JMPNZ_EX"),
    # Zend/zend_compile.c:2250-2272 & Optimizer/optimize_func_calls.c:255,271 (FETCH_* += k * 3)
    ("ZEND_FETCH_R", "ZEND_FETCH_OBJ_UNSET"),
    # Zend/zend_execute.h:500-501 (opline->opcode >= ZEND_EXT_STMT && <= ZEND_TICKS)
    ("ZEND_EXT_STMT", "ZEND_TICKS"),
    # Zend/zend_compile.c:774 & Optimizer/block_pass.c:1568 (POST_*_OBJ -= 2 -> PRE_*_OBJ)
    ("ZEND_PRE_INC_OBJ", "ZEND_POST_DEC_OBJ"),
    # Zend/zend_compile.c:2250-2272 (FETCH_STATIC_PROP_* += k * 1)
    ("ZEND_FETCH_STATIC_PROP_R", "ZEND_FETCH_STATIC_PROP_UNSET"),
    # Zend/zend_frameless_function.h & Zend/zend_compile.c (ZEND_FRAMELESS_ICALL_0 + num_args)
    ("ZEND_FRAMELESS_ICALL_0", "ZEND_FRAMELESS_ICALL_3"),
)

_DEFINE_RE = re.compile(r"^(#define\s+(ZEND_[A-Z0-9_]+)\s+)(\d+)(\s*)$", re.MULTILINE)


def _parse_c_array(source: str, pattern: str, label: str) -> tuple[re.Match[str], list[str]]:
    matches = list(re.finditer(pattern, source, re.DOTALL))
    if len(matches) != 1:
        raise ValueError(f"unsupported {label} definition (found {len(matches)} matches)")
    match = matches[0]
    body = match.group(2)
    items = [entry.strip() for entry in body.split(",") if entry.strip()]
    return match, items


def build_opcode_permutation(opcodes: dict[str, int], last_opcode: int, seed: str) -> dict[int, int]:
    """Return a bijection old_id -> new_id over 0..last_opcode preserving Zend constraints."""
    if not seed:
        raise ValueError("opcode seed must be non-empty")
    if last_opcode <= 0 or last_opcode > 255:
        raise ValueError(f"unsupported ZEND_VM_LAST_OPCODE: {last_opcode}")

    for name, required in PINNED_OPCODES.items():
        if opcodes.get(name) != required:
            raise ValueError(f"expected {name} == {required}, got {opcodes.get(name)!r}")

    pinned_ids = set(PINNED_OPCODES.values())
    grouped_ids: set[int] = set()
    blocks: list[list[int]] = []

    for first_name, last_name in CONTIGUOUS_RANGES:
        if first_name not in opcodes or last_name not in opcodes:
            raise ValueError(f"missing expected opcode range {first_name}..{last_name}")
        start, end = opcodes[first_name], opcodes[last_name]
        if end < start:
            raise ValueError(f"invalid opcode range order: {first_name} ({start})..{last_name} ({end})")
        ids = list(range(start, end + 1))
        if grouped_ids.intersection(ids) or pinned_ids.intersection(ids):
            raise ValueError(f"overlapping opcode constraint range: {first_name}..{last_name}")
        grouped_ids.update(ids)
        blocks.append(ids)

    for slot in range(last_opcode + 1):
        if slot in pinned_ids or slot in grouped_ids:
            continue
        blocks.append([slot])

    rng = random.Random(hashlib.sha256(seed.encode("utf-8")).digest())
    rng.shuffle(blocks)

    mapping: dict[int, int] = {slot: slot for slot in pinned_ids}
    cursor = 0
    for block in blocks:
        while cursor in pinned_ids:
            cursor += 1
        # Pinned slots are only at 0 today, but guard against crossing any future pinned slot.
        if any((cursor + offset) in pinned_ids for offset in range(len(block))):
            raise ValueError("cannot place contiguous opcode block around pinned slot")
        for offset, old_id in enumerate(block):
            mapping[old_id] = cursor + offset
        cursor += len(block)

    if len(mapping) != last_opcode + 1 or set(mapping.values()) != set(range(last_opcode + 1)):
        raise ValueError("generated opcode mapping is not a valid bijection")
    for first_name, last_name in CONTIGUOUS_RANGES:
        start, end = opcodes[first_name], opcodes[last_name]
        mapped = [mapping[slot] for slot in range(start, end + 1)]
        if mapped != list(range(mapped[0], mapped[0] + len(mapped))):
            raise ValueError(f"contiguous constraint violated for {first_name}..{last_name}")
    if all(k == v for k, v in mapping.items()):
        raise ValueError("opcode permutation degenerated to identity; choose a different seed")
    return mapping


def _rewrite_opcodes_header(path: Path, seed: str) -> tuple[dict[int, int], int]:
    source = path.read_text()
    opcodes: dict[str, int] = {}
    last_opcode: int | None = None
    for match in _DEFINE_RE.finditer(source):
        name, value = match.group(2), int(match.group(3))
        if name == "ZEND_VM_LAST_OPCODE":
            last_opcode = value
        elif not name.startswith("ZEND_VM_"):
            opcodes[name] = value

    if last_opcode is None:
        raise ValueError("missing ZEND_VM_LAST_OPCODE in zend_vm_opcodes.h")

    mapping = build_opcode_permutation(opcodes, last_opcode, seed)

    def replace_define(match: re.Match[str]) -> str:
        prefix, name, value_str, suffix = match.groups()
        if name == "ZEND_VM_LAST_OPCODE" or name not in opcodes:
            return match.group(0)
        new_id = mapping[int(value_str)]
        # Preserve column alignment when possible.
        width = len(prefix) + len(value_str)
        pad = max(1, width - len(f"#define {name}") - len(str(new_id)))
        return f"#define {name}{' ' * pad}{new_id}{suffix}"

    path.write_text(_DEFINE_RE.sub(replace_define, source))
    return mapping, last_opcode


def _rewrite_opcodes_c(path: Path, mapping: dict[int, int], last_opcode: int) -> None:
    source = path.read_text()
    expected = last_opcode + 1

    names_match, names = _parse_c_array(
        source,
        r"(static const char \*zend_vm_opcodes_names\[\d+\]\s*=\s*\{)(.*?)(\};)",
        "zend_vm_opcodes_names",
    )
    if len(names) != expected:
        raise ValueError(f"expected {expected} opcode names, found {len(names)}")
    new_names = [""] * expected
    for old_id, entry in enumerate(names):
        new_names[mapping[old_id]] = entry
    names_replacement = names_match.group(1) + "\n\t" + ",\n\t".join(new_names) + ",\n" + names_match.group(3)
    source = source[:names_match.start()] + names_replacement + source[names_match.end():]

    flags_match, flags = _parse_c_array(
        source,
        r"(static uint32_t zend_vm_opcodes_flags\[\d+\]\s*=\s*\{)(.*?)(\};)",
        "zend_vm_opcodes_flags",
    )
    if len(flags) != expected:
        raise ValueError(f"expected {expected} opcode flags, found {len(flags)}")
    new_flags = [""] * expected
    for old_id, entry in enumerate(flags):
        new_flags[mapping[old_id]] = entry
    flags_replacement = flags_match.group(1) + "\n\t" + ",\n\t".join(new_flags) + ",\n" + flags_match.group(3)
    source = source[:flags_match.start()] + flags_replacement + source[flags_match.end():]

    # After shuffling, the last slot can hold any instruction and a longer name
    # (e.g. ZEND_ADD_ARRAY_ELEMENT) may precede its prefix (ZEND_ADD).
    limit = "(sizeof(zend_vm_opcodes_names) / sizeof(zend_vm_opcodes_names[0])) - 1"
    compare = "opcode_name && strncmp(opcode_name, name, length) == 0"
    if source.count(limit) != 1 or source.count(compare) != 1:
        raise ValueError("unsupported zend_get_opcode_id implementation")
    source = source.replace(limit, "sizeof(zend_vm_opcodes_names) / sizeof(zend_vm_opcodes_names[0])")
    source = source.replace(compare, "opcode_name && strlen(opcode_name) == length && memcmp(opcode_name, name, length) == 0")
    path.write_text(source)


def _rewrite_vm_execute_h(path: Path, mapping: dict[int, int], last_opcode: int) -> None:
    source = path.read_text()
    specs_match, specs = _parse_c_array(
        source,
        r"(static const uint32_t specs\[\]\s*=\s*\{)(.*?)(\};)",
        "zend_vm_execute.h specs[]",
    )
    if len(specs) != 256:
        raise ValueError(f"expected 256 specs[] entries, found {len(specs)}")
    new_specs = list(specs)
    for old_id in range(last_opcode + 1):
        new_specs[mapping[old_id]] = specs[old_id]
    replacement = specs_match.group(1) + "\n\t\t" + ",\n\t\t".join(new_specs) + ",\n\t" + specs_match.group(3)
    path.write_text(source[:specs_match.start()] + replacement + source[specs_match.end():])


def randomize_opcode_tables(work: Path, seed: str) -> dict[int, int]:
    """Randomize Zend VM opcode numbers in-place inside a private php-src working copy."""
    zend = work / "Zend"
    mapping, last_opcode = _rewrite_opcodes_header(zend / "zend_vm_opcodes.h", seed)
    _rewrite_opcodes_c(zend / "zend_vm_opcodes.c", mapping, last_opcode)
    _rewrite_vm_execute_h(zend / "zend_vm_execute.h", mapping, last_opcode)
    # Use the effective mapping in canonical stock-opcode order. Both the pack-time
    # compiler and embedded loader use Zend's system ID to validate OPcache images.
    digest = hashlib.sha256(bytes(mapping[slot] for slot in range(last_opcode + 1))).hexdigest()
    system_id = zend / "zend_system_id.c"
    source = system_id.read_text()
    anchor = "\tPHP_MD5Init(&context);"
    if source.count(anchor) != 1:
        raise ValueError("unsupported zend_startup_system_id implementation")
    entropy = f'\n\tzend_add_system_entropy("packer", "opcode_map_v1", "{digest}", {len(digest)});'
    system_id.write_text(source.replace(anchor, anchor + entropy))
    return mapping
