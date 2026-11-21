# Copyright (c) 2026 Jan Hofmann (https://github.com/noloops)
# SPDX-License-Identifier: BSL-1.0

"""Tests of patch_svd.py. Run from the repository root: python -m unittest discover tools"""

import pathlib
import tempfile
import unittest

import patch_svd
from patch_svd import PatchError, apply

SVD = """<?xml version="1.0" encoding="utf-8" standalone="no"?>
<!-- license of the vendor -->
<device schemaVersion="1.1"
xmlns:xs="http://www.w3.org/2001/XMLSchema-instance">
  <name>TEST</name>
  <peripherals>
    <peripheral>
      <name>UART</name>
      <baseAddress>0x40001000</baseAddress>
      <registers>
        <register>
          <name>CR</name>
          <addressOffset>0x0</addressOffset>
          <fields>
            <field>
              <name>EN</name>
              <bitOffset>0</bitOffset>
              <bitWidth>1</bitWidth>
            </field>
          </fields>
        </register>
      </registers>
    </peripheral>
    <peripheral derivedFrom="UART">
      <name>UART2</name>
      <baseAddress>0x40002000</baseAddress>
    </peripheral>
  </peripherals>
</device>
"""

NOTE = "note"


def patched(patch):
    return apply(SVD, {"_svd": "x.svd", **patch}, NOTE)


class Unchanged(unittest.TestCase):
    def test_empty_patch_changes_only_the_note(self):
        expected = SVD.replace("<device", f"<!-- {NOTE} -->\n<device", 1)
        self.assertEqual(patched({}), expected)

    def test_vendor_file_of_the_h533(self):
        vendor = patch_svd.ROOT / "vendor/st/stm32h5/V2.0/STM32H5_svd_V2.0/STM32H533.svd"
        text = vendor.read_bytes().decode("utf-8")
        expected = text.replace("<device", f"<!-- {NOTE} -->\n<device", 1)
        self.assertEqual(apply(text, {"_svd": "x"}, NOTE), expected)


class Peripherals(unittest.TestCase):
    def test_rename_also_renames_derived_from(self):
        result = patched({"_modify": {"UART": {"name": "UART1"}}})
        self.assertIn("<name>UART1</name>", result)
        self.assertIn('<peripheral derivedFrom="UART1">', result)
        self.assertNotIn('derivedFrom="UART"', result)

    def test_number_is_written_as_hex(self):
        result = patched({"_modify": {"UART2": {"baseAddress": 0x40003000}}})
        self.assertIn("<baseAddress>0x40003000</baseAddress>", result)

    def test_missing_element_is_added(self):
        result = patched({"_modify": {"UART": {"groupName": "UART"}}})
        self.assertIn("<groupName>UART</groupName>", result)

    def test_unknown_peripheral(self):
        with self.assertRaisesRegex(PatchError, "peripheral 'SPI': not found"):
            patched({"_modify": {"SPI": {"name": "SPI1"}}})

    def test_key_that_cannot_be_modified(self):
        with self.assertRaisesRegex(PatchError, "'size' cannot be modified"):
            patched({"_modify": {"UART": {"size": 32}}})

    def test_unsupported_command(self):
        with self.assertRaisesRegex(PatchError, "'_delete' is not supported"):
            patched({"_delete": ["UART"]})


class RegistersAndFields(unittest.TestCase):
    def test_modify_register(self):
        result = patched({"UART": {"_modify": {"CR": {"resetValue": 0x10}}}})
        self.assertIn("<resetValue>0x10</resetValue>", result)

    def test_modify_field(self):
        result = patched({"UART": {"CR": {"_modify": {"EN": {"name": "UE", "access": "read-write"}}}}})
        self.assertIn("<name>UE</name>", result)
        self.assertIn("<access>read-write</access>", result)

    def test_merge_two_fields_with_delete_and_modify(self):
        svd = SVD.replace("</fields>", "<field><name>EN1</name><bitOffset>1</bitOffset><bitWidth>1</bitWidth>"
                                       "</field></fields>")
        result = apply(svd, {"_svd": "x", "UART": {"CR": {"_delete": ["EN1"],
                                                          "_modify": {"EN": {"name": "EN", "bitWidth": 2}}}}}, NOTE)
        self.assertNotIn("EN1", result)
        self.assertIn("<bitWidth>2</bitWidth>", result)

    def test_add_field_sorted_by_bit_offset_with_the_same_indentation(self):
        svd = SVD.replace("</fields>", "<field><name>TE</name><bitOffset>3</bitOffset><bitWidth>1</bitWidth>"
                                       "</field></fields>")
        result = apply(svd, {"_svd": "x", "UART": {"CR": {"_add": {"RE": {"bitOffset": 2, "bitWidth": 1,
                                                                           "access": "read-write"}}}}}, NOTE)
        self.assertLess(result.index("<name>EN</name>"), result.index("<name>RE</name>"))
        self.assertLess(result.index("<name>RE</name>"), result.index("<name>TE</name>"))
        self.assertIn("<field>\n              <name>RE</name>\n              <bitOffset>2</bitOffset>\n"
                      "              <bitWidth>1</bitWidth>\n              <access>read-write</access>\n"
                      "            </field>", result)

    def test_add_field_at_the_end(self):
        result = patched({"UART": {"CR": {"_add": {"TE": {"bitOffset": 3, "bitWidth": 1}}}}})
        self.assertIn("<name>TE</name>\n              <bitOffset>3</bitOffset>\n              <bitWidth>1</bitWidth>\n"
                      "            </field>\n          </fields>", result)
        self.assertIn("<bitWidth>1</bitWidth>\n            </field>\n            <field>", result)

    def test_add_existing_field(self):
        with self.assertRaisesRegex(PatchError, "field 'EN' exists already"):
            patched({"UART": {"CR": {"_add": {"EN": {"bitOffset": 0, "bitWidth": 1}}}}})

    def test_add_needs_position_and_width(self):
        with self.assertRaisesRegex(PatchError, "_add needs bitWidth"):
            patched({"UART": {"CR": {"_add": {"TE": {"bitOffset": 3}}}}})

    def test_null_removes_an_element(self):
        svd = SVD.replace("<addressOffset>0x0</addressOffset>",
                          "<addressOffset>0x0</addressOffset>\n          <alternateRegister>SR</alternateRegister>")
        result = apply(svd, {"_svd": "x", "UART": {"_modify": {"CR": {"addressOffset": 0xC,
                                                                      "alternateRegister": None}}}}, NOTE)
        self.assertNotIn("alternateRegister", result)
        self.assertIn("<addressOffset>0xC</addressOffset>", result)

    def test_null_for_a_missing_element(self):
        with self.assertRaisesRegex(PatchError, "'alternateRegister' to remove does not exist"):
            patched({"UART": {"_modify": {"CR": {"alternateRegister": None}}}})

    def test_delete_last_field_keeps_the_indentation(self):
        svd = SVD.replace("</fields>", "<field><name>EN1</name><bitOffset>1</bitOffset><bitWidth>1</bitWidth>"
                                       "</field></fields>")
        result = apply(svd, {"_svd": "x", "UART": {"CR": {"_delete": ["EN1"]}}}, NOTE)
        self.assertIn("</field>\n          </fields>", apply(SVD, {"_svd": "x"}, NOTE))
        self.assertNotIn("EN1", result)

    def test_delete_unknown_field(self):
        with self.assertRaisesRegex(PatchError, "field 'TE': not found"):
            patched({"UART": {"CR": {"_delete": ["TE"]}}})

    def test_delete_needs_a_list(self):
        with self.assertRaisesRegex(PatchError, "_delete expects a list"):
            patched({"UART": {"CR": {"_delete": "EN"}}})

    def test_peripheral_block_uses_the_name_before_renaming(self):
        result = patched({"_modify": {"UART": {"name": "UART1"}}, "UART": {"_modify": {"CR": {"name": "CR1"}}}})
        self.assertIn("<name>CR1</name>", result)

    def test_derived_peripheral_cannot_be_patched(self):
        with self.assertRaisesRegex(PatchError, "derived from UART"):
            patched({"UART2": {"_modify": {"CR": {"name": "CR1"}}}})

    def test_unknown_register(self):
        with self.assertRaisesRegex(PatchError, "register 'SR': not found"):
            patched({"UART": {"_modify": {"SR": {"name": "ISR"}}}})

    def test_unknown_field(self):
        with self.assertRaisesRegex(PatchError, "field 'TE': not found"):
            patched({"UART": {"CR": {"_modify": {"TE": {"bitOffset": 3}}}}})


class Loading(unittest.TestCase):
    def test_key_given_twice(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "patch.yaml"
            path.write_text("_svd: x.svd\n_modify:\n  UART: {name: A}\n  UART: {name: B}\n", encoding="utf-8")
            with self.assertRaisesRegex(PatchError, "key 'UART' given twice"):
                patch_svd.load_patch(path)


if __name__ == "__main__":
    unittest.main()
