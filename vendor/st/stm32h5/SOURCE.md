# STM32H5 SVD files of ST

| | |
|---|---|
| Version | V2.0 (folder `V2.0/`, ST's subfolder `STM32H5_svd_V2.0`) |
| Download | https://www.st.com/resource/en/svd/stm32h5-svd.zip (the URL always gives the newest version) |
| Downloaded | 2026-11-20 |
| SHA-256 of the ZIP | `e36eb1f2086abf06b3764c77504f2119edcee21538882c5c1610a605ccc5e0d1` |
| License | Apache-2.0 (header of each .svd file) |

`V2.0/` is the content of the ZIP, unchanged. Corrections are in `patches/st/stm32h5/`.

## Files

| File | SHA-256 |
|---|---|
| STM32H503.svd | `03c540da26b046624bee7798592bbf574b76081e30b150544ee57e224f8b0954` |
| STM32H523.svd | `56fa1401ef6f46fb79121d21fbdd7f4a2c97ea417147b19431220e39b85630c0` |
| STM32H533.svd | `c0afe57f1970e11bf7566f23e2a4ff8d0a0170c7926adecb1c0cbdc56ec5dd67` |
| STM32H562.svd | `11e4cf87f9fa963a4c1fc3dc023d347d06910e50799d9ae1051c564ab6b092c1` |
| STM32H563.svd | `660c263a6f4dd818d39faecb35e6eb55cd4c56ff1451462953285c4a18b31c82` |
| STM32H573.svd | `8c410af2e2fe744cafb48d03dda5961cf0c7c6da1f345489489a5bc5fdc0ac7c` |
| STM32H5E4.svd | `c6747766aed2c34ab0700d1005d27744fc13a2203dd5b13a0c1d662fc363e537` |
| STM32H5E5.svd | `95659db6bfb990be20edbb3f7dd50a3102e2eaf1e2daaeb5a766dc49bd3aa244` |
| STM32H5F4.svd | `ad19a6f00a0caaa6799d1e84a7895f388c8ae6b7daa1670cc7b6c9963dddfe83` |
| STM32H5F5.svd | `a4b510c89113aa393b7b15afcb90835ae20e5fae83086cf274b5e4b13ba2f30a` |

## Relation to stm32-rs

stm32-rs (commit `a70ec047`, 2026-09-16) patches ST's V1.9. The six devices in both versions (H503, H523, H533, H562,
H563, H573) are byte for byte identical in V1.9 and V2.0; V2.0 only adds H5E4, H5E5, H5F4 and H5F5 (release notes:
"Adding support to STM32H5 devices (4M)"). Findings of stm32-rs for these six devices therefore refer to the same
files as ours.
