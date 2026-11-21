# Copyright (c) 2026 Jan Hofmann (https://github.com/noloops)
# SPDX-License-Identifier: BSL-1.0

"""Lists suspicious places in an SVD file, as a starting point for patches. Changes nothing.

Usage (from the repository root):
    python tools/check_svd.py <file.svd> [PERIPHERAL ...]

Without peripherals, all are checked. Secure aliases (derived peripherals named X_S or SEC_X) are left out, they
have the registers of X. Checks:

    instance-number    a peripheral without a number although instances derived from it have one (e.g. SPI with
                       SPI2, SPI3), or the enable bits in RCC give it a number (e.g. LPUART with LPUART1EN)
    secure-name        secure aliases named differently (X_S and SEC_X in the same file)
    same-layout        peripherals with identical registers and fields that are not derived from each other
    register-prefix    register names that start with the peripheral name (e.g. TIM6_ARR)
    field-split        2 to 4 single bits NAME0, NAME1, ... next to each other with the same description: perhaps
                       one field NAME[n:0] of the reference manual (e.g. WUS0, WUS1 for WUS[1:0]); only a hint,
                       e.g. two interrupt lines can be right as single bits. Longer rows are not reported: they are
                       one bit per pin, line or channel (GPIO, EXTI), as in the reference manual.
    field-overlap      fields of a register that share bits
    field-outside      a field beyond the size of its register
    field-access       a field without access type (none given on the field, register, peripheral or device)
    register-overlap   registers at the same offset that are not marked as alternates of each other
    alternate-register an alternate of a register that is not in the peripheral or has another offset, or with
                       another name (e.g. EXTICR4 as alternate of EXTICR1: probably a register at a wrong offset;
                       CR1_ALTERNATE1 of CR1 and CCMR1_Output of CCMR1_Input are fine)

The output is one line per finding: <check> <place>: <text>, sorted, so two runs can be compared with diff.
"""

import collections
import re
import sys
import xml.etree.ElementTree as ET


def number(text):
    text = text.strip().lower()
    return int(text, 16) if text.startswith("0x") else int(text)


def is_secure_alias(peripheral):
    name = peripheral.findtext("name")
    return peripheral.get("derivedFrom") is not None and (name.endswith("_S") or name.startswith("SEC_"))


def strip_prefix(name, peripheral_name):
    for prefix in (peripheral_name + "_", re.sub(r"\d+$", "", peripheral_name) + "_"):
        if name.startswith(prefix):
            return name[len(prefix):]
    return name


def stem(register_name):
    """The part before the first _, e.g. CR1 for CR1_ALTERNATE1, CCMR1 for CCMR1_Output."""
    return register_name.split("_")[0]


def inherited(element, parents, key):
    """The value of key on element, else on the nearest parent that has it."""
    for e in (element, *parents):
        value = e.findtext(key)
        if value is not None:
            return value.strip()
    return None


def layout(peripheral, name):
    """Registers and fields of a peripheral without names that depend on the instance."""
    registers = []
    for register in peripheral.findall("registers/register"):
        fields = sorted((f.findtext("name"), f.findtext("bitOffset"), f.findtext("bitWidth"), f.findtext("access"))
                        for f in register.findall("fields/field"))
        registers.append((strip_prefix(register.findtext("name"), name), number(register.findtext("addressOffset")),
                          register.findtext("resetValue"), tuple(fields)))
    return tuple(sorted(registers))


def rcc_enable_names(peripherals):
    """Names of the enable bits in the ENR registers of RCC without the EN, e.g. LPUART1 for LPUART1EN."""
    rcc = next((p for p in peripherals if p.findtext("name") == "RCC"), None)
    if rcc is None:
        return set()
    names = set()
    for register in rcc.findall("registers/register"):
        if register.findtext("name").endswith("ENR"):
            for field in register.findall("fields/field"):
                if field.findtext("name").endswith("EN"):
                    names.add(field.findtext("name")[:-2])
    return names


def split_fields(register):
    """Groups of single bits NAME0, NAME1, ... at consecutive bits with the same description."""
    bits = []
    for field in register.findall("fields/field"):
        match = re.fullmatch(r"(.*?)(\d+)", field.findtext("name"))
        if match and field.findtext("bitWidth").strip() == "1":
            bits.append((match.group(1), int(match.group(2)), number(field.findtext("bitOffset")),
                         " ".join((field.findtext("description") or "").split())))
    groups = []
    for base, index, offset, description in sorted(bits, key=lambda b: b[2]):
        if groups and groups[-1][0] == base and groups[-1][3] == description and groups[-1][1] + 1 == index \
                and groups[-1][2] + 1 == offset:
            groups[-1][1], groups[-1][2] = index, offset
            groups[-1][4].append(f"{base}{index}")
        else:
            groups.append([base, index, offset, description, [f"{base}{index}"]])
    return [(g[0], g[4]) for g in groups if 2 <= len(g[4]) <= 4]


def check(device, selection=()):
    findings = []

    def report(kind, place, text):
        findings.append(f"{kind} {place}: {text}")

    peripherals = device.find("peripherals").findall("peripheral")
    secure = [p for p in peripherals if is_secure_alias(p)]
    if any(p.findtext("name").endswith("_S") for p in secure) and any(p.findtext("name").startswith("SEC_")
                                                                       for p in secure):
        other = sorted(p.findtext("name") for p in secure if p.findtext("name").startswith("SEC_"))
        report("secure-name", "device", f"most secure aliases are named X_S, but these SEC_X: {', '.join(other)}")

    instances = [p for p in peripherals if not is_secure_alias(p)]
    if selection:
        unknown = set(selection) - {p.findtext("name") for p in instances}
        if unknown:
            raise SystemExit(f"error: not in the file: {', '.join(sorted(unknown))}")
        instances = [p for p in instances if p.findtext("name") in selection]

    by_name = {p.findtext("name"): p for p in peripherals}
    enabled = rcc_enable_names(peripherals)

    for peripheral in instances:
        name = peripheral.findtext("name")
        derived = [p.findtext("name") for p in peripherals
                   if p.get("derivedFrom") == name and not is_secure_alias(p)]
        if not re.search(r"\d$", name):
            reasons = []
            if any(re.search(r"\d$", d) for d in derived):
                reasons.append(f"derived instances have one: {', '.join(derived)}")
            numbered = sorted(e for e in enabled if re.fullmatch(re.escape(name) + r"\d+", e))
            if numbered and name not in enabled:
                reasons.append(f"RCC has {', '.join(n + 'EN' for n in numbered)}")
            if reasons:
                report("instance-number", name, f"no number, but {'; '.join(reasons)}")

        base = by_name.get(peripheral.get("derivedFrom"), peripheral)
        parents_of_peripheral = (base, device)
        registers = base.findall("registers/register")
        if peripheral is not base:
            continue  # the registers are checked at the base peripheral

        prefixed = [r.findtext("name") for r in registers if strip_prefix(r.findtext("name"), name) != r.findtext("name")]
        if prefixed:
            report("register-prefix", name, f"{len(prefixed)} of {len(registers)} register names start with the "
                                            f"peripheral name, e.g. {prefixed[0]}")

        offsets = collections.defaultdict(list)
        for register in registers:
            register_name = register.findtext("name")
            place = f"{name}.{register_name}"
            alternate = register.findtext("alternateRegister") or register.findtext("alternateGroup")
            offsets[number(register.findtext("addressOffset"))].append((register_name, alternate))
            for base_name, names in split_fields(register):
                report("field-split", f"{place}.{names[0]}", f"{', '.join(names)}: perhaps one field "
                                                            f"{base_name}[{len(names) - 1}:0]")
            size = number(inherited(register, parents_of_peripheral, "size") or "32")
            used = {}
            for field in register.findall("fields/field"):
                field_name = field.findtext("name")
                offset, width = number(field.findtext("bitOffset")), number(field.findtext("bitWidth"))
                if offset + width > size:
                    report("field-outside", f"{place}.{field_name}", f"bits {offset + width - 1}:{offset} beyond the "
                                                                     f"register size of {size} bits")
                for bit in range(offset, offset + width):
                    if bit in used:
                        report("field-overlap", f"{place}.{field_name}", f"bit {bit} also in {used[bit]}")
                        break
                    used[bit] = field_name
                if inherited(field, (register, *parents_of_peripheral), "access") is None:
                    report("field-access", f"{place}.{field_name}", "no access type")
        for offset, entries in sorted(offsets.items()):
            if len(entries) > 1 and sum(1 for _, alternate in entries if alternate is None) > 1:
                names = ", ".join(n for n, _ in entries)
                report("register-overlap", f"{name}@0x{offset:X}", f"{names} not marked as alternates")
        register_names = {r.findtext("name"): number(r.findtext("addressOffset")) for r in registers}
        for register in registers:
            alternate = register.findtext("alternateRegister")
            if alternate is None:
                continue
            register_name = register.findtext("name")
            place = f"{name}.{register_name}"
            if alternate not in register_names:
                report("alternate-register", place, f"alternate of {alternate}, which is not a register of {name}")
            elif register_names[alternate] != number(register.findtext("addressOffset")):
                report("alternate-register", place, f"alternate of {alternate}, which has another offset")
            elif stem(strip_prefix(register_name, name)) != stem(strip_prefix(alternate, name)):
                report("alternate-register", place, f"alternate of {alternate} with another name: perhaps a "
                                                    f"register at a wrong offset")

    groups = collections.defaultdict(list)
    for peripheral in instances:
        if peripheral.get("derivedFrom") is None and peripheral.find("registers") is not None:
            groups[layout(peripheral, peripheral.findtext("name"))].append(peripheral.findtext("name"))
    for names in groups.values():
        if len(names) > 1:
            report("same-layout", "/".join(names), "identical registers and fields, but not derived from each other")

    return sorted(findings)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    parser = ET.XMLParser(target=ET.TreeBuilder())
    device = ET.parse(sys.argv[1], parser).getroot()
    for finding in check(device, sys.argv[2:]):
        print(finding)
    return 0


if __name__ == "__main__":
    sys.exit(main())
