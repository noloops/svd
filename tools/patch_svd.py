# Copyright (c) 2026 Jan Hofmann (https://github.com/noloops)
# SPDX-License-Identifier: BSL-1.0

"""Applies the patches in patches/ to the SVD files in vendor/ and writes the corrected files to out/.

Usage (from the repository root, with the packages of requirements.txt):
    python tools/patch_svd.py           writes out/
    python tools/patch_svd.py --check   only compares with out/; exit code 1 if out/ is not up to date

patches/<vendor>/<family>/<device>.yaml gives out/<vendor>/<family>/<file name of the vendor file>.

Supported part of the svdtools format (exact names, no wildcards):

    _svd: <vendor file, relative to the patch file>
    _modify:                    peripherals of the device
      <PERIPHERAL>: {name, description, groupName, baseAddress}
    <PERIPHERAL>:
      _modify:                  registers of the peripheral
        <REGISTER>: {name, description, addressOffset, size, access, resetValue, resetMask, alternateRegister}
      <REGISTER>:
        _modify:                fields of the register
          <FIELD>: {name, description, bitOffset, bitWidth, access}
        _delete: [<FIELD>, ...] fields of the register
        _add:                   fields of the register, sorted in by bitOffset
          <FIELD>: {bitOffset, bitWidth, description, access}   (description and access: optional, else
                                                                  inherited from the register)
        Order: _delete, then _modify, then _add.

A value null removes the element (e.g. alternateRegister: null). Anything else is an error, as is a name that does
not exist. A renamed peripheral is also renamed in the
derivedFrom of the peripherals derived from it.

Only the elements named in a patch change. The text before the root element (ST's license comment) and the start
tag of the root element are copied unchanged from the vendor file, so the diff between vendor/ and out/ shows only
the patches.
"""

import argparse
import pathlib
import sys
import xml.etree.ElementTree as ET

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
PATCHES = ROOT / "patches"
OUT = ROOT / "out"

PERIPHERAL_KEYS = {"name", "description", "groupName", "baseAddress"}
REGISTER_KEYS = {"name", "description", "addressOffset", "size", "access", "resetValue", "resetMask",
                 "alternateRegister"}
FIELD_KEYS = {"name", "description", "bitOffset", "bitWidth", "access"}
HEX_KEYS = {"baseAddress", "addressOffset", "resetValue", "resetMask"}


class PatchError(Exception):
    pass


class _UniqueKeyLoader(yaml.SafeLoader):
    """A YAML loader that rejects a key given twice (PyYAML would silently keep the last one)."""


def _construct_unique_mapping(loader, node, deep=False):
    keys = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in keys:
            raise PatchError(f"line {key_node.start_mark.line + 1}: key '{key}' given twice")
        keys.add(key)
    return loader.construct_mapping(node, deep=deep)


_UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping)


def load_patch(path):
    with open(path, encoding="utf-8") as f:
        patch = yaml.load(f, Loader=_UniqueKeyLoader)
    if not isinstance(patch, dict) or "_svd" not in patch:
        raise PatchError(f"{path}: no _svd")
    return patch


def _text(value, key):
    if isinstance(value, bool):
        raise PatchError(f"{key}: a bool is not a valid value")
    if isinstance(value, int):
        return f"0x{value:X}" if key in HEX_KEYS else str(value)
    if isinstance(value, str):
        return value
    raise PatchError(f"{key}: value must be a number or a string, not {type(value).__name__}")


def _child_named(parent, tag, name, what):
    matches = [e for e in parent.findall(tag) if e.findtext("name") == name]
    if len(matches) != 1:
        raise PatchError(f"{what} '{name}': {'not found' if not matches else 'found more than once'}")
    return matches[0]


def _set(element, key, value):
    child = element.find(key)
    if child is None:
        child = ET.SubElement(element, key)  # appended at the end; the SVD schema allows any order
    child.text = _text(value, key)


def _remove(parent, child):
    """Removes child; keeps the indentation of the closing tag of parent when child is the last element."""
    children = list(parent)
    index = children.index(child)
    if index == len(children) - 1 and index > 0:
        children[index - 1].tail = child.tail
    parent.remove(child)


def _modify(element, changes, allowed, what):
    if not isinstance(changes, dict):
        raise PatchError(f"{what}: expected a mapping")
    for key, value in changes.items():
        if key not in allowed:
            raise PatchError(f"{what}: '{key}' cannot be modified (allowed: {', '.join(sorted(allowed))})")
        if value is None:  # null in YAML: remove the element
            child = element.find(key)
            if child is None:
                raise PatchError(f"{what}: '{key}' to remove does not exist")
            _remove(element, child)
        else:
            _set(element, key, value)


def _modify_peripherals(peripherals, changes):
    for name, attributes in changes.items():
        peripheral = _child_named(peripherals, "peripheral", name, "peripheral")
        _modify(peripheral, attributes, PERIPHERAL_KEYS, f"peripheral {name}")
        new_name = attributes.get("name")
        if new_name is not None:
            for other in peripherals.findall("peripheral"):
                if other.get("derivedFrom") == name:
                    other.set("derivedFrom", new_name)


def _add_field(fields, name, attributes, what):
    """Adds a field, sorted by bitOffset. The new field is a copy of a neighbour, so the indentation matches."""
    if not isinstance(attributes, dict):
        raise PatchError(f"{what}: expected a mapping")
    if any(f.findtext("name") == name for f in fields.findall("field")):
        raise PatchError(f"{what}: field '{name}' exists already")
    missing = {"bitOffset", "bitWidth"} - set(attributes)
    if missing:
        raise PatchError(f"{what}: _add needs {', '.join(sorted(missing))}")
    unknown = set(attributes) - (FIELD_KEYS - {"name"})
    if unknown:
        raise PatchError(f"{what}: '{sorted(unknown)[0]}' cannot be given (allowed: access, bitOffset, bitWidth, "
                         f"description)")
    existing = fields.findall("field")
    if not existing:
        raise PatchError(f"{what}: _add needs at least one field in the register to copy the format from")
    template = existing[0]
    inner = template.text if len(template) else None  # line break and indentation of the elements in a field
    closing = template[-1].tail if len(template) else None  # before </field>
    field = ET.Element("field")
    field.text = inner
    values = {"name": name, **attributes}
    for key in ("name", "description", "bitOffset", "bitWidth", "access"):
        if key in values:
            child = ET.SubElement(field, key)
            child.text = _text(values[key], key)
            child.tail = inner
    field[-1].tail = closing
    between = fields.text  # line break and indentation before a field
    offset = _int(attributes["bitOffset"], f"{what}.{name}.bitOffset")
    position = next((i for i, f in enumerate(list(fields)) if f.tag == "field"
                     and _int(f.findtext("bitOffset"), what) > offset), len(fields))
    if position == len(fields):  # appended: the new field gets the indentation of </fields>
        field.tail, fields[-1].tail = fields[-1].tail, between
    else:
        field.tail = between
    fields.insert(position, field)


def _int(value, what):
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    try:
        text = str(value).strip().lower()
        return int(text, 16) if text.startswith("0x") else int(text)
    except ValueError:
        raise PatchError(f"{what}: '{value}' is not a number") from None


def _patch_register(register, patch, what):
    fields = register.find("fields")
    for key in patch:
        if key in ("_modify", "_delete", "_add") and fields is None:
            raise PatchError(f"{what}: has no fields")
    if "_delete" in patch:
        names = patch["_delete"]
        if not isinstance(names, list):
            raise PatchError(f"{what}: _delete expects a list of fields")
        for name in names:
            _remove(fields, _child_named(fields, "field", name, f"{what}: field"))
    for name, attributes in patch.get("_modify", {}).items():
        field = _child_named(fields, "field", name, f"{what}: field")
        _modify(field, attributes, FIELD_KEYS, f"{what}.{name}")
    # Last, so a new field is sorted in among the final positions.
    for name, attributes in patch.get("_add", {}).items():
        _add_field(fields, name, attributes, f"{what}: _add {name}")
    for key in patch:
        if key in ("_delete", "_modify", "_add"):
            continue
        if key.startswith("_"):
            raise PatchError(f"{what}: '{key}' is not supported")
        raise PatchError(f"{what}: '{key}': only _delete, _modify and _add are supported in a register")


def _patch_peripheral(peripheral, patch, what):
    if peripheral.get("derivedFrom") is not None:
        raise PatchError(f"{what}: derived from {peripheral.get('derivedFrom')}; patch that peripheral instead")
    registers = peripheral.find("registers")
    if registers is None:
        raise PatchError(f"{what}: has no registers")
    for key, value in patch.items():
        if key == "_modify":
            for name, attributes in value.items():
                register = _child_named(registers, "register", name, f"{what}: register")
                _modify(register, attributes, REGISTER_KEYS, f"{what}.{name}")
        elif key.startswith("_"):
            raise PatchError(f"{what}: '{key}' is not supported")
        else:
            register = _child_named(registers, "register", key, f"{what}: register")
            _patch_register(register, value, f"{what}.{key}")


def apply(svd_text, patch, note):
    """Returns svd_text with patch applied; note is written as a comment before the root element."""
    device_start = svd_text.find("<device")
    device_end = svd_text.find(">", device_start) + 1
    device_close = svd_text.rfind("</device>")
    if device_start < 0 or device_end <= 0 or device_close < 0:
        raise PatchError("no <device> element")

    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
    device = ET.fromstring(svd_text, parser)
    peripherals = device.find("peripherals")

    # Peripheral blocks refer to the names before the renaming in _modify, as in svdtools.
    for key, value in patch.items():
        if key == "_svd" or key == "_modify":
            continue
        if key.startswith("_"):
            raise PatchError(f"'{key}' is not supported")
        peripheral = _child_named(peripherals, "peripheral", key, "peripheral")
        _patch_peripheral(peripheral, value, key)
    if "_modify" in patch:
        _modify_peripherals(peripherals, patch["_modify"])

    body = ET.tostring(device, encoding="unicode")
    body = body[body.find(">") + 1:]  # the start tag is taken from the vendor file
    return (svd_text[:device_start] + f"<!-- {note} -->\n" + svd_text[device_start:device_end] + body
            + svd_text[device_close + len("</device>"):])


def build(patch_path):
    """Returns (output path, content) for one patch file."""
    patch = load_patch(patch_path)
    vendor_path = (patch_path.parent / patch["_svd"]).resolve()
    relative = patch_path.relative_to(PATCHES).parent
    note = (f"Generated by tools/patch_svd.py from {vendor_path.relative_to(ROOT).as_posix()} and "
            f"{patch_path.relative_to(ROOT).as_posix()}. Do not edit.")
    svd_text = vendor_path.read_bytes().decode("utf-8")
    try:
        content = apply(svd_text, patch, note)
    except PatchError as e:
        raise PatchError(f"{patch_path.relative_to(ROOT).as_posix()}: {e}") from None
    return OUT / relative / vendor_path.name, content.encode("utf-8")


def main():
    arguments = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    arguments.add_argument("--check", action="store_true", help="only check that out/ is up to date")
    check = arguments.parse_args().check

    expected = {}
    try:
        for patch_path in sorted(PATCHES.rglob("*.yaml")):
            path, content = build(patch_path)
            expected[path] = content
    except PatchError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    stale = [p for p, c in expected.items() if not p.exists() or p.read_bytes() != c]
    extra = [p for p in OUT.rglob("*.svd") if p not in expected] if OUT.exists() else []

    if check:
        for path in stale:
            print(f"not up to date: {path.relative_to(ROOT).as_posix()}", file=sys.stderr)
        for path in extra:
            print(f"without a patch file: {path.relative_to(ROOT).as_posix()}", file=sys.stderr)
        return 1 if stale or extra else 0

    for path in stale:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(expected[path])
        print(f"written: {path.relative_to(ROOT).as_posix()}")
    for path in extra:
        path.unlink()
        print(f"removed: {path.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
