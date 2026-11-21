# Copyright (c) 2026 Jan Hofmann (https://github.com/noloops)
# SPDX-License-Identifier: BSL-1.0

"""Tests of compare_cmsis.py. Run from the repository root: python -m unittest discover tools"""

import unittest
import xml.etree.ElementTree as ET

from compare_cmsis import Header, compare

HEADER = """
#define PERIPH_BASE_NS      (0x40000000UL)
#define PERIPH_BASE_S       (0x50000000UL)
#define APB_BASE_NS         (PERIPH_BASE_NS + 0x00010000UL)
#define APB_BASE_S          (PERIPH_BASE_S + 0x00010000UL)
#define UART1_BASE_NS       (APB_BASE_NS + 0x3800UL)
#define UART1_BASE_S        (APB_BASE_S + 0x3800UL)
#define TZSC1_BASE_NS       (APB_BASE_NS + 0x4000UL)

typedef struct
{
  __IO uint32_t CR1;         /*!< Control register 1,    Address offset: 0x00 */
  __IO uint32_t CR2;         /*!< Control register 2,    Address offset: 0x04 */
       uint32_t RESERVED[2]; /*!< Reserved,              Address offset: 0x08-0x0C */
  __IO uint32_t AFR[2];      /*!< Alternate function,    Address offset: 0x10-0x14 */
} UART_TypeDef;

typedef struct
{
  __IO uint32_t CR;          /*!< TZSC control register, Address offset: 0x00 */
} TZSC_TypeDef;

typedef UART_TypeDef SERIAL_TypeDef;

#define UART1_NS            ((SERIAL_TypeDef *) UART1_BASE_NS)
#define UART1_S             ((SERIAL_TypeDef *) UART1_BASE_S)
#define TZSC1_NS            ((TZSC_TypeDef *) TZSC1_BASE_NS)

#define UART_CR1_UE_Pos     (0U)
#define UART_CR1_UE_Msk     (0x1UL << UART_CR1_UE_Pos)
#define UART_CR1_M_Pos      (12U)
#define UART_CR1_M_Msk      (0x3UL << UART_CR1_M_Pos)
#define UART_CR2_SMS_Pos    (0U)
#define UART_CR2_SMS_Msk    (0x10007UL << UART_CR2_SMS_Pos)
#define UART_CR2_CNT_Pos    (4U)
#define UART_CR2_CNT_Msk    (0xFFFFUL << UART_CR2_CNT_Pos)
#define UART_CR2_EXTRA_Pos  (31U)
#define UART_CR2_EXTRA_Msk  (0x1UL << UART_CR2_EXTRA_Pos)
"""


def field(name, offset, width):
    return f"<field><name>{name}</name><bitOffset>{offset}</bitOffset><bitWidth>{width}</bitWidth></field>"


def register(name, offset, *fields):
    return (f"<register><name>{name}</name><addressOffset>0x{offset:X}</addressOffset>"
            f"<fields>{''.join(fields)}</fields></register>")


GOOD_REGISTERS = (register("UART_CR1", 0, field("UE", 0, 1), field("M", 12, 2)),
                  register("UART_CR2", 4, field("SMS", 0, 3), field("SMS_3", 16, 1), field("CNT", 4, 16),
                           field("EXTRA", 31, 1)),
                  register("UART_AFRL", 0x10), register("UART_AFRH", 0x14))


def svd(uart_base=0x40013800, registers=GOOD_REGISTERS, tzsc_name="TZSC1", tzsc_base=0x40014000):
    uart = (f"<peripheral><name>UART1</name><groupName>UART</groupName><baseAddress>0x{uart_base:X}</baseAddress>"
            f"<registers>{''.join(registers)}</registers></peripheral>")
    secure = (f'<peripheral derivedFrom="UART1"><name>UART1_S</name><baseAddress>0x{uart_base + 0x10000000:X}'
              f"</baseAddress></peripheral>")
    tzsc = (f"<peripheral><name>{tzsc_name}</name><baseAddress>0x{tzsc_base:X}</baseAddress>"
            f"<registers>{register(tzsc_name + '_CR', 0)}</registers></peripheral>")
    return ET.fromstring(f"<device><peripherals>{uart}{secure}{tzsc}</peripherals></device>")


def run(device, **arguments):
    return compare(device, Header(HEADER), **arguments)


class HeaderParsing(unittest.TestCase):
    def test_macro_chain(self):
        self.assertEqual(Header(HEADER).value("UART1_BASE_NS"), 0x40013800)

    def test_struct_offsets_with_reserved_and_arrays(self):
        members = {m[0]: m for m in Header(HEADER).structs["UART"]}
        self.assertEqual(members["CR2"][1], 0x04)
        self.assertEqual(members["AFR"][1:3], (0x10, 2))

    def test_type_alias(self):
        self.assertIn("SERIAL", Header(HEADER).structs)

    def test_offset_comment_that_does_not_match(self):
        header = Header(HEADER.replace("Address offset: 0x04 */", "Address offset: 0x08 */"))
        self.assertEqual(header.findings, ["tool UART.CR2: computed offset 0x4, comment says 0x08 (relative 0x8)"])


class Comparison(unittest.TestCase):
    def test_agreeing_files(self):
        self.assertEqual(run(svd()), [])

    def test_base_address(self):
        result = run(svd(uart_base=0x40013C00))
        self.assertIn("base-address UART1: SVD 0x40013C00, header 0x40013800", result)
        self.assertIn("base-address UART1_S: SVD 0x50013C00, header 0x50013800", result)

    def test_instance_with_another_name_is_paired_by_address(self):
        self.assertEqual(run(svd(tzsc_name="GTZC1_TZSC")),
                         ["instance-name GTZC1_TZSC: header TZSC1 at the same base address"])

    def test_instance_at_another_address_and_name(self):
        result = run(svd(tzsc_name="GTZC1_TZSC", tzsc_base=0x40018000))
        self.assertEqual(result, ["only-header TZSC1: instance not in the SVD file",
                                  "only-svd GTZC1_TZSC: instance not in the header"])

    def test_register_offset(self):
        registers = (register("UART_CR1", 0, field("UE", 0, 1), field("M", 12, 2)),
                     register("UART_CR2", 8, field("SMS", 0, 3), field("CNT", 4, 16), field("EXTRA", 31, 1)),
                     *GOOD_REGISTERS[2:])
        self.assertIn("register-offset UART1.CR2: SVD 0x8, header 0x4", run(svd(registers=registers)))

    def test_array_element_at_a_wrong_offset_also_as_alternate(self):
        registers = (*GOOD_REGISTERS[:2], register("UART_AFRL", 0x10),
                     ET.tostring(ET.fromstring("<register><name>UART_AFRH</name><addressOffset>0x10</addressOffset>"
                                               "<alternateRegister>UART_AFRL</alternateRegister></register>"),
                                 encoding="unicode"))
        self.assertEqual(run(svd(registers=registers)),
                         ["register-offset UART1.AFRH: SVD 0x10, header 0x14 (AFR[...])"])

    def test_field_position(self):
        registers = (register("UART_CR1", 0, field("UE", 0, 1), field("M", 11, 2)), *GOOD_REGISTERS[1:])
        self.assertEqual(run(svd(registers=registers)),
                         ["field-position UART1.CR1.M: SVD bit 11, width 2; header bit 12, width 2"])

    def test_field_narrower(self):
        registers = (GOOD_REGISTERS[0], register("UART_CR2", 4, field("SMS", 0, 3), field("CNT", 4, 8),
                                                 field("EXTRA", 31, 1)), *GOOD_REGISTERS[2:])
        result = run(svd(registers=registers))
        self.assertEqual(len(result), 1)
        self.assertTrue(result[0].startswith("field-narrower UART1.CR2.CNT: SVD width 8, header 16"))

    def test_names_are_counted_or_listed(self):
        registers = (register("UART_CR1", 0, field("UE", 0, 1), field("M", 12, 2), field("NEW", 5, 1)),
                     *GOOD_REGISTERS[1:])
        self.assertEqual(run(svd(registers=registers)),
                         ["names UART1: 1 registers or fields only in the SVD file (only-svd, --names lists them)"])
        self.assertEqual(run(svd(registers=registers), names=True),
                         ["only-svd UART1.CR1.NEW: field not in the header"])


if __name__ == "__main__":
    unittest.main()
