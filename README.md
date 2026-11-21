# svd

SVD files of the microcontrollers we use, unchanged as delivered by the vendor, and our corrections to them. The
corrected SVD files are the input of the code generators of the register access layers.

## Structure

```
vendor/<vendor>/<family>/<version>/   SVD files of the vendor, unchanged (stored byte for byte, see .gitattributes)
vendor/<vendor>/<family>/SOURCE.md    where they come from: URL, date, hashes, license
vendor/st/<family>/cmsis-device-<family>/<version>/
                                      CMSIS device headers of ST, unchanged, as a second source (with SOURCE.md)
patches/<vendor>/<family>/<device>.yaml
                                      corrections, one file per device (format of svdtools / stm32-rs)
out/<vendor>/<family>/<vendor file name>
                                      corrected SVD files, generated, checked in
tools/patch_svd.py                    applies the patches (the supported format is described at its top)
tools/check_svd.py                    lists suspicious places in an SVD file (the checks are described at its top)
tools/compare_cmsis.py                lists the differences between an SVD file and the CMSIS device header
```

## Usage

Python 3.11 or newer; once:

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

Then, from the repository root:

```
.venv\Scripts\python tools/patch_svd.py            # writes out/
.venv\Scripts\python tools/patch_svd.py --check    # exit code 1 if out/ is not up to date
.venv\Scripts\python tools/check_svd.py out/st/stm32h5/STM32H533.svd [USART1 ...]
                                                   # suspicious places, as a starting point for patches
.venv\Scripts\python tools/compare_cmsis.py out/st/stm32h5/STM32H533.svd ^
    vendor/st/stm32h5/cmsis-device-h5/v1.7.0/stm32h533xx.h [--names] [USART1 ...]
                                                   # differences to the header of ST
.venv\Scripts\python -m unittest discover tools    # tests of the tools
```

After changing a patch file, run the tool and commit the patch file together with `out/`. The diff of `out/` against
the vendor file shows exactly what the patches change:

```
git diff --no-index vendor/st/stm32h5/V2.0/STM32H5_svd_V2.0/STM32H533.svd out/st/stm32h5/STM32H533.svd
```

`tools/patch_svd.py` supports only a small part of the svdtools format, with exact names (no wildcards); anything
else is an error. Entries taken over from stm32-rs must be written without wildcards. Further commands are added
when a patch needs them.

## Rules

- `vendor/` is never edited. A new version of the vendor replaces the old one in one commit, so the diff shows what
  the vendor changed; the version is in the tag.
- Every patch entry gives a reference (reference manual or errata sheet, with revision and section). An entry
  without one is marked `TODO verify`.
- Clear errors are corrected in the whole file, not only in the peripherals that are used: e.g. instances without
  their number, fields split into single bits, wrong positions, widths or access types. First the peripherals that
  the projects use (gnd: GPIO, I2C, USART, TIM, EXTI, CRC, RCC, FLASH, PWR, ICACHE).
- What is only a matter of form is left as the vendor wrote it, the generators handle it: register names with the
  peripheral name as prefix (`USART_CR1`), identical peripherals that are described twice instead of derived.
- `tools/check_svd.py` and `tools/compare_cmsis.py` find candidates; each one is checked against the reference
  manual before it becomes a patch. Where the header is wrong and the SVD file right, the patch file says so
  ("Checked and not changed"), so the difference is not looked at again.
- Findings of other projects (e.g. stm32-rs) are only taken over after checking them against the reference manual;
  the entry names their origin.

## Devices

| Vendor | Family | Version | Patched devices |
|---|---|---|---|
| ST | STM32H5 | V2.0 | STM32H533 |
