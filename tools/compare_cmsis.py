# Copyright (c) 2026 Jan Hofmann (https://github.com/noloops)
# SPDX-License-Identifier: BSL-1.0

"""Compares an SVD file with the CMSIS device header of the vendor and lists the differences. Changes nothing.

Usage (from the repository root):
    python tools/compare_cmsis.py [--names] <file.svd> <device header.h> [PERIPHERAL ...]

The header is read with regular expressions, not with a C compiler; this works because the CMSIS device headers
of ST are generated and regular:

    #define USART1_BASE_NS   (APB2PERIPH_BASE_NS + 0x3800UL)        base addresses (evaluated)
    #define USART1_NS        ((USART_TypeDef *) USART1_BASE_NS)     instances and their type
    typedef struct { __IO uint32_t CR1; ... } USART_TypeDef;        register offsets (computed from the members)
    #define USART_CR3_WUS_Pos (20U), USART_CR3_WUS_Msk (0x3UL << ...) position and width of the fields

Differences (one line per finding: <kind> <place>: <text>, sorted, so two runs can be compared with diff):

    base-address       an instance has another base address in the header (also the secure alias X_S)
    register-offset    a register has another offset in the header
    field-position     a field has another position or width in the header
    field-narrower     a field is narrower in the SVD file than in the header; mostly right, the header uses one
                       type for instances with different widths (TIM_TypeDef: CNT is 16 bits in TIM3, 32 in TIM2)
                       and gives the widest. Not reported: a header mask that is not contiguous, when it combines
                       a field that the SVD file splits (e.g. TIM SMCR.SMS[3] at bit 16)
    instance-name      an instance has another name in the header at the same base address (e.g. GTZC1_TZSC and
                       GTZC_TZSC1); instances are paired by name, else by base address
    only-svd / only-header
                       an instance, register or field exists on one side only; mostly different names (the
                       header combines the FIFO variants of a register, or names fields differently), sometimes
                       a missing element. Instances only in the header are listed without the channels of DMA
                       controllers. Registers and fields are only counted per peripheral (names ...); --names
                       lists them.
    tool               the offset computed from the members of a struct does not match the "Address offset"
                       comment of the header: the comparison of that struct cannot be trusted

Only a difference shows an error (on one of the two sides; the reference manual decides). Where both agree, both
can still be wrong: the SVD file and the header come from the same vendor.
"""

import ast
import collections
import re
import sys
import xml.etree.ElementTree as ET

TYPE_SIZES = {"uint8_t": 1, "uint16_t": 2, "uint32_t": 4, "uint64_t": 8}


# --- Header ---

class Header:
    def __init__(self, text):
        self.findings = []
        self.macros = {}
        for match in re.finditer(r"^[ \t]*#define[ \t]+(\w+)[ \t]+(.*?)[ \t]*(?:/\*.*)?$", text, flags=re.M):
            if not match.group(2).endswith("\\"):
                self.macros[match.group(1)] = match.group(2)
        self._values = {}
        self.structs = self._parse_structs(text)
        self.instances = {}
        for name, expression in self.macros.items():
            match = re.fullmatch(r"\(\(\s*(\w+)_TypeDef\s*\*\s*\)\s*(\w+)\s*\)", expression)
            if match:
                self.instances[name] = (match.group(1), self.value(match.group(2)))

    def _parse_structs(self, text):
        structs = {}
        # [^{}]: one struct without nested braces, so a match never runs into the next struct
        for match in re.finditer(r"typedef\s+struct\s*\{([^{}]*)\}\s*(\w+?)_TypeDef\s*;", text):
            body, type_name = match.group(1), match.group(2)
            members, offset, comment_base = [], 0, None
            for line in body.splitlines():
                member = re.match(r"\s*(?:__IO|__I|__O|__IM|__OM|__IOM|const|volatile|\s)*\s*(uint\d+_t)\s+(\w+)"
                                  r"\s*(?:\[\s*(\w+)\s*\])?\s*;", line)
                if not member:
                    continue
                size = TYPE_SIZES[member.group(1)]
                count = self.value(member.group(3)) if member.group(3) else 1
                offset = (offset + size - 1) // size * size
                # Some comments count from the start of the whole controller (e.g. "ADC base + 0x300"): compare
                # relative to the first commented member.
                comment = re.search(r"Address offset:\s*(?:[A-Za-z0-9 ]*\+\s*)?(0x[0-9A-Fa-f]+)", line)
                if comment and "*" in line[comment.end():].split("*/")[0]:
                    comment = None  # a formula like 0x24 + 0x30 * (x - 1)
                if comment and not member.group(2).startswith("RESERVED"):
                    commented = int(comment.group(1), 16)
                    if comment_base is None:
                        comment_base = commented - offset
                    elif commented - comment_base != offset:
                        self.findings.append(f"tool {type_name}.{member.group(2)}: computed offset 0x{offset:X}, "
                                             f"comment says {comment.group(1)} (relative 0x{commented - comment_base:X})")
                members.append((member.group(2), offset, count, size))
                offset += size * count
            structs[type_name] = members
        self.aliases = {}
        for alias in re.finditer(r"typedef\s+(\w+?)_TypeDef\s+(\w+?)_TypeDef\s*;", text):  # e.g. OCTOSPI for XSPI
            if alias.group(1) in structs:
                structs[alias.group(2)] = structs[alias.group(1)]
                self.aliases[alias.group(2)] = alias.group(1)
        return structs

    def field_prefixes(self, type_name, register_name):
        """Prefixes of the field macros of a register, e.g. USART_CR3_; for an alias type also the original."""
        names = [type_name] + ([self.aliases[type_name]] if type_name in self.aliases else [])
        return [f"{name}_{register_name}_" for name in names]

    def value(self, name_or_expression, depth=0):
        """The integer value of a macro or expression, or None if it is not a constant."""
        if name_or_expression in self._values:
            return self._values[name_or_expression]
        if depth > 50:
            return None
        expression = self.macros.get(name_or_expression, name_or_expression)
        expression = re.sub(r"\(\s*u?int\d+_t\s*\)", "", expression)
        expression = re.sub(r"\b(0[xX][0-9A-Fa-f]+|\d+)[uUlL]+\b", r"\1", expression)

        def replace(match):
            value = self.value(match.group(0), depth + 1) if match.group(0) in self.macros else None
            if value is None:
                raise ValueError(match.group(0))
            return str(value)

        try:
            expression = re.sub(r"\b[A-Za-z_]\w*\b", replace, expression)
            result = _evaluate(ast.parse(expression, mode="eval").body)
        except (ValueError, SyntaxError, TypeError, ZeroDivisionError):
            result = None
        if name_or_expression in self.macros:
            self._values[name_or_expression] = result
        return result


_OPERATORS = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b,
              ast.LShift: lambda a, b: a << b, ast.RShift: lambda a, b: a >> b, ast.BitOr: lambda a, b: a | b,
              ast.BitAnd: lambda a, b: a & b}


def _evaluate(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPERATORS:
        return _OPERATORS[type(node.op)](_evaluate(node.left), _evaluate(node.right))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Invert):
        return ~_evaluate(node.operand) & 0xFFFFFFFF
    raise ValueError("not a constant expression")


# --- SVD ---

def _number(text):
    text = text.strip().lower()
    return int(text, 16) if text.startswith("0x") else int(text)


def _is_secure(name):
    return name.endswith("_S")


def _strip(register_name, peripheral):
    """Register name without the peripheral name, e.g. USART_CR1 -> CR1, GPIOA_MODER -> MODER."""
    name = peripheral.findtext("name")
    prefixes = [name, re.sub(r"\d+$", "", name), (peripheral.findtext("groupName") or "").strip()]
    for prefix in sorted({p for p in prefixes if p}, key=len, reverse=True):
        if register_name.startswith(prefix + "_"):
            return register_name[len(prefix) + 1:]
    return register_name


def _width(mask):
    if mask is None or mask == 0:
        return None, None
    low = (mask & -mask).bit_length() - 1
    width = (mask >> low).bit_length()
    contiguous = (mask >> low) == (1 << width) - 1
    return low, width if contiguous else None


# --- Comparison ---

def _pair_instances(peripherals, header):
    """Maps SVD instance names to header instance names (without _NS/_S): by name, else by base address."""
    header_ns = {name[:-3]: value for name, value in header.instances.items() if name.endswith("_NS")}
    pairs, by_address = {}, collections.defaultdict(list)
    for name, (_, base) in header_ns.items():
        by_address[base].append(name)
    non_secure = [p for p in peripherals if not _is_secure(p.findtext("name"))]
    for peripheral in non_secure:
        if peripheral.findtext("name") in header_ns:
            pairs[peripheral.findtext("name")] = peripheral.findtext("name")
    used = set(pairs.values())
    for peripheral in non_secure:
        name = peripheral.findtext("name")
        if name in pairs:
            continue
        candidates = [c for c in by_address.get(_number(peripheral.findtext("baseAddress")), []) if c not in used]
        if len(candidates) == 1:
            pairs[name] = candidates[0]
            used.add(candidates[0])
    return pairs, header_ns


def compare(device, header, selection=(), names=False):
    findings = list(header.findings)
    name_counts = collections.Counter()

    def report(kind, place, text):
        if kind.startswith("only-") and "." in place and not names:
            name_counts[(place.split(".")[0], kind)] += 1
        else:
            findings.append(f"{kind} {place}: {text}")

    peripherals = device.find("peripherals").findall("peripheral")
    by_name = {p.findtext("name"): p for p in peripherals}
    if selection:
        unknown = set(selection) - set(by_name)
        if unknown:
            raise SystemExit(f"error: not in the SVD file: {', '.join(sorted(unknown))}")

    def selected(name):
        return not selection or name in selection or name.removesuffix("_S") in selection

    pairs, header_ns = _pair_instances(peripherals, header)

    # Instances and base addresses
    for peripheral in peripherals:
        name = peripheral.findtext("name")
        if not selected(name):
            continue
        base_name = name.removesuffix("_S") if _is_secure(name) else name
        header_name = pairs.get(base_name)
        if header_name is None:
            if not _is_secure(name):
                report("only-svd", name, "instance not in the header")
            continue
        if header_name != base_name and not _is_secure(name):
            report("instance-name", name, f"header {header_name} at the same base address")
        key = header_name + ("_S" if _is_secure(name) else "_NS")
        if key not in header.instances:
            continue
        header_base = header.instances[key][1]
        svd_base = _number(peripheral.findtext("baseAddress"))
        if header_base is not None and header_base != svd_base:
            report("base-address", name, f"SVD 0x{svd_base:08X}, header 0x{header_base:08X}")
    if not selection:
        for header_name in sorted(set(header_ns) - set(pairs.values())):
            if not re.search(r"_Channel\d+$", header_name):
                report("only-header", header_name, "instance not in the SVD file")

    # Registers and fields, once per base peripheral (derived ones have the same registers)
    for peripheral in peripherals:
        name = peripheral.findtext("name")
        if peripheral.get("derivedFrom") is not None or not selected(name) or name not in pairs:
            continue
        type_name = header.instances[f"{pairs[name]}_NS"][0]
        members = header.structs.get(type_name)
        if members is None:
            report("tool", type_name, "struct not found in the header")
            continue
        header_registers = {m[0]: m for m in members if not m[0].startswith("RESERVED")}
        matched = set()
        registers = peripheral.findall("registers/register")
        for register in registers:
            # The header has one member for a register and its alternates (e.g. CR1 and CR1_ALTERNATE1): an
            # alternate is only compared if its name is a member or an element of an array of the header.
            alternate = register.findtext("alternateRegister") or register.findtext("alternateGroup")
            register_name = _strip(register.findtext("name"), peripheral)
            place = f"{name}.{register_name}"
            offset = _number(register.findtext("addressOffset"))
            member = header_registers.get(register_name)
            if member is None:
                element = _array_element(header_registers, register_name, registers, peripheral)
                if element is None:
                    if not alternate:
                        report("only-svd", place, f"register (offset 0x{offset:X}) not in {type_name}_TypeDef")
                    continue
                member, expected = element
                matched.add(member[0])
                if expected is not None and expected != offset:
                    report("register-offset", place, f"SVD 0x{offset:X}, header 0x{expected:X} ({member[0]}[...])")
                continue
            matched.add(member[0])
            if member[1] != offset:
                report("register-offset", place, f"SVD 0x{offset:X}, header 0x{member[1]:X}")
            if not alternate:
                _compare_fields(header, register, type_name, register_name, place, report)
        for member_name in sorted(set(header_registers) - matched):
            report("only-header", f"{name}.{member_name}", f"register (offset 0x{header_registers[member_name][1]:X}) "
                                                          f"not in the SVD file")
    for (peripheral_name, kind), count in sorted(name_counts.items()):
        side = "SVD file" if kind == "only-svd" else "header"
        findings.append(f"names {peripheral_name}: {count} registers or fields only in the {side} ({kind}, "
                        f"--names lists them)")
    return sorted(findings)


def _array_element(header_registers, register_name, registers, peripheral):
    """(member, expected offset) if register_name is an element of an array of the header, e.g. EXTICR4 of
    EXTICR[4] or AFRH of AFR[2]; the expected offset is None if the index cannot be read from the name."""
    for member in header_registers.values():
        array, base, count, size = member[0], member[1], member[2], member[3]
        if count < 2 or not register_name.startswith(array):
            continue
        suffix = register_name[len(array):]
        if suffix in ("L", "H") and count == 2:
            return member, base + size * (0 if suffix == "L" else 1)
        if suffix.isdigit():
            # Numbered from 1 (EXTICR1..4) or from 0: the lowest number of the SVD registers decides.
            numbers = [int(n) for n in (_strip(r.findtext("name"), peripheral)[len(array):] for r in registers
                                        if _strip(r.findtext("name"), peripheral).startswith(array))
                       if n.isdigit()]
            first = min(numbers) if numbers else 0
            index = int(suffix) - first
            return member, base + size * index if 0 <= index < count else None
        return member, None
    return None


def _compare_fields(header, register, type_name, register_name, place, report):
    prefixes = header.field_prefixes(type_name, register_name)
    header_fields = {}  # name -> (position, mask)
    for prefix in prefixes:
        for macro in header.macros:
            if macro.startswith(prefix) and macro.endswith("_Pos"):
                field_name = macro[len(prefix):-len("_Pos")]
                header_fields.setdefault(field_name, (header.value(macro), header.value(f"{prefix}{field_name}_Msk")))
    svd_fields = {f.findtext("name"): f for f in register.findall("fields/field")}
    for field_name, field in svd_fields.items():
        svd_offset, svd_width = _number(field.findtext("bitOffset")), _number(field.findtext("bitWidth"))
        svd_mask = ((1 << svd_width) - 1) << svd_offset
        if field_name not in header_fields or header_fields[field_name][0] is None:
            # Not reported: bits that a combined field of the header covers, e.g. SMS_3 in SMS[3:0]
            if not any(m is not None and m & svd_mask == svd_mask and _width(m)[1] is None
                       for _, m in header_fields.values()):
                report("only-svd", f"{place}.{field_name}", "field not in the header")
            continue
        position, mask = header_fields[field_name]
        low, width = _width(mask)
        if (position, width) == (svd_offset, svd_width) and low == position:
            continue
        if mask is not None and width is None and low == position and mask & svd_mask == svd_mask \
                and (mask & ~svd_mask) >> (svd_offset + svd_width) != 0:
            continue  # the header combines a field that is split in the SVD file and the RM, e.g. SMS[3] at bit 16
        if low == position and width is not None and width > svd_width:
            report("field-narrower", f"{place}.{field_name}", f"SVD width {svd_width}, header {width} (the header "
                                                              f"type may be shared by instances with fewer bits)")
            continue
        header_text = f"bit {position}, width {width}" if low == position else f"_Pos {position}, _Msk from bit {low}"
        report("field-position", f"{place}.{field_name}", f"SVD bit {svd_offset}, width {svd_width}; "
                                                          f"header {header_text}")
    for field_name in sorted(set(header_fields) - set(svd_fields)):
        report("only-header", f"{place}.{field_name}", "field not in the SVD file")


def main():
    arguments = [a for a in sys.argv[1:] if a != "--names"]
    if len(arguments) < 2:
        print(__doc__)
        return 2
    device = ET.parse(arguments[0]).getroot()
    with open(arguments[1], encoding="utf-8", errors="replace") as f:
        header = Header(_strip_comments_keep_lines(f.read()))
    for finding in compare(device, header, arguments[2:], names="--names" in sys.argv):
        print(finding)
    return 0


def _strip_comments_keep_lines(text):
    """Keeps the comments at the end of a line ("Address offset") and the #define lines, drops block comments."""
    return re.sub(r"/\*\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S)


if __name__ == "__main__":
    sys.exit(main())
