# Copyright (c) 2026 Jan Hofmann (https://github.com/noloops)
# SPDX-License-Identifier: BSL-1.0

"""Tests of check_svd.py. Run from the repository root: python -m unittest discover tools"""

import unittest
import xml.etree.ElementTree as ET

from check_svd import check


def field(name, offset, width, access="read-write"):
    access_element = f"<access>{access}</access>" if access else ""
    return f"<field><name>{name}</name><bitOffset>{offset}</bitOffset><bitWidth>{width}</bitWidth>{access_element}</field>"


def register(name, offset, *fields, extra=""):
    return (f"<register><name>{name}</name><addressOffset>0x{offset:X}</addressOffset>{extra}"
            f"<fields>{''.join(fields)}</fields></register>")


def peripheral(name, *registers, derived_from=None):
    attribute = f' derivedFrom="{derived_from}"' if derived_from else ""
    body = f"<registers>{''.join(registers)}</registers>" if registers else ""
    return f"<peripheral{attribute}><name>{name}</name><baseAddress>0x40000000</baseAddress>{body}</peripheral>"


def run(*peripherals, selection=()):
    device = ET.fromstring(f"<device><name>T</name><size>32</size><peripherals>{''.join(peripherals)}"
                           f"</peripherals></device>")
    return check(device, selection)


CR = register("CR", 0, field("EN", 0, 1))


class Names(unittest.TestCase):
    def test_clean_file(self):
        self.assertEqual(run(peripheral("SPI1", CR), peripheral("SPI2", derived_from="SPI1")), [])

    def test_instance_without_number(self):
        self.assertEqual(run(peripheral("SPI", CR), peripheral("SPI2", derived_from="SPI")),
                         ["instance-number SPI: no number, but derived instances have one: SPI2"])

    def test_instance_without_number_by_rcc(self):
        rcc = peripheral("RCC", register("APB1ENR", 0, field("LPUART1EN", 0, 1), field("CRCEN", 1, 1)))
        result = run(rcc, peripheral("LPUART", CR), peripheral("CRC", register("DR", 0, field("DR", 0, 32))))
        self.assertEqual(result, ["instance-number LPUART: no number, but RCC has LPUART1EN"])

    def test_secure_aliases_named_differently(self):
        result = run(peripheral("A", CR), peripheral("A_S", derived_from="A"),
                     peripheral("B", register("X", 0, field("Y", 1, 1))), peripheral("SEC_B", derived_from="B"))
        self.assertEqual(result, ["secure-name device: most secure aliases are named X_S, but these SEC_X: SEC_B"])

    def test_register_prefix(self):
        result = run(peripheral("TIM6", register("TIM6_CR", 0, field("EN", 0, 1)), register("SR", 4, field("F", 0, 1))))
        self.assertEqual(result, ["register-prefix TIM6: 1 of 2 register names start with the peripheral name, "
                                  "e.g. TIM6_CR"])


class Layout(unittest.TestCase):
    def test_same_layout_with_prefixed_register_names(self):
        result = run(peripheral("TIM6", register("TIM6_CR", 0, field("EN", 0, 1))),
                     peripheral("TIM7", register("TIM7_CR", 0, field("EN", 0, 1))))
        self.assertIn("same-layout TIM6/TIM7: identical registers and fields, but not derived from each other", result)

    def test_different_field_width_is_not_the_same_layout(self):
        result = run(peripheral("TIM2", register("ARR", 0, field("ARR", 0, 32))),
                     peripheral("TIM3", register("ARR", 0, field("ARR", 0, 16))))
        self.assertEqual(result, [])


def described(name, offset, description):
    return (f"<field><name>{name}</name><description>{description}</description><bitOffset>{offset}</bitOffset>"
            f"<bitWidth>1</bitWidth><access>read-write</access></field>")


class Fields(unittest.TestCase):
    def test_split_field(self):
        result = run(peripheral("P1", register("CR3", 0, described("WUS0", 20, "wake-up"), described("WUS1", 21, "wake-up"))))
        self.assertEqual(result, ["field-split P1.CR3.WUS0: WUS0, WUS1: perhaps one field WUS[1:0]"])

    def test_separate_bits_are_no_split_field(self):
        not_next_to_each_other = register("CR1", 0, described("M0", 12, "word length"), described("M1", 28, "word length"))
        other_description = register("CR2", 4, described("A0", 0, "first"), described("A1", 1, "second"))
        one_bit_per_pin = register("ODR", 8, *(described(f"OD{i}", i, "output data") for i in range(5)))
        self.assertEqual(run(peripheral("P1", not_next_to_each_other, other_description, one_bit_per_pin)), [])

    def test_overlap(self):
        result = run(peripheral("P1", register("CR", 0, field("A", 0, 2), field("B", 1, 1))))
        self.assertEqual(result, ["field-overlap P1.CR.B: bit 1 also in A"])

    def test_outside(self):
        result = run(peripheral("P1", register("CR", 0, field("A", 30, 4))))
        self.assertEqual(result, ["field-outside P1.CR.A: bits 33:30 beyond the register size of 32 bits"])

    def test_access_inherited_from_register(self):
        result = run(peripheral("P1", register("CR", 0, field("A", 0, 1, access=None), extra="<access>read-only</access>")))
        self.assertEqual(result, [])

    def test_no_access(self):
        result = run(peripheral("P1", register("CR", 0, field("A", 0, 1, access=None))))
        self.assertEqual(result, ["field-access P1.CR.A: no access type"])


class Registers(unittest.TestCase):
    def test_overlap(self):
        result = run(peripheral("P1", register("A", 0, field("X", 0, 1)), register("B", 0, field("Y", 0, 1))))
        self.assertEqual(result, ["register-overlap P1@0x0: A, B not marked as alternates"])

    def test_alternate_with_another_name(self):
        alternate = "<alternateRegister>EXTICR1</alternateRegister>"
        result = run(peripheral("P1", register("EXTICR1", 0x60, field("X", 0, 1)),
                                register("EXTICR4", 0x60, field("Y", 0, 1), extra=alternate)))
        self.assertEqual(result, ["alternate-register P1.EXTICR4: alternate of EXTICR1 with another name: perhaps a "
                                  "register at a wrong offset"])

    def test_alternate_of_a_register_of_another_peripheral(self):
        alternate = "<alternateRegister>TZSC_CR</alternateRegister>"
        result = run(peripheral("P1", register("TZIC_IER1", 0, field("X", 0, 1), extra=alternate)))
        self.assertEqual(result, ["alternate-register P1.TZIC_IER1: alternate of TZSC_CR, which is not a register "
                                  "of P1"])

    def test_alternate_is_no_overlap(self):
        alternate = "<alternateRegister>CR1</alternateRegister>"
        result = run(peripheral("P1", register("CR1", 0, field("X", 0, 1)),
                                register("CR1_ALTERNATE1", 0, field("Y", 0, 1), extra=alternate)))
        self.assertEqual(result, [])


class Selection(unittest.TestCase):
    def test_only_selected(self):
        result = run(peripheral("SPI", CR), peripheral("SPI2", derived_from="SPI"), peripheral("P1", register(
            "CR", 0, field("A", 0, 2), field("B", 1, 1))), selection=["P1"])
        self.assertEqual(result, ["field-overlap P1.CR.B: bit 1 also in A"])

    def test_unknown_peripheral(self):
        with self.assertRaises(SystemExit):
            run(peripheral("P1", CR), selection=["P2"])


if __name__ == "__main__":
    unittest.main()
