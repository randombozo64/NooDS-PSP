#!/usr/bin/env python3
"""Patch NooDS-PSP's DS cartridge backup SPI and save-file handling."""
from pathlib import Path
import re
import sys

root = Path(sys.argv[1])
cpp_path = root / "cartridge.cpp"
h_path = root / "cartridge.h"

cpp = cpp_path.read_text()
header = h_path.read_text()

# The added ROM-header detector uses memcmp in the public cartridge header.
if "#include <cstring>" not in header:
    header = "#include <cstring>\n" + header

# Track the write-enable latch and deep-power-down state independently for ARM7/ARM9.
if "flashWriteEnable[2]" not in header:
    marker = "uint8_t auxCommand[2] = {};"
    if marker not in header:
        raise SystemExit("Could not find cartridge AUX SPI state")
    header = header.replace(
        marker,
        marker + "\n        bool flashWriteEnable[2] = {};\n        bool flashPowerDown[2] = {};",
        1
    )

# New Super Mario Bros. regional ROMs use an 8 KiB EEPROM save.
if "isNewSuperMarioBros()" not in header:
    getter = "int getNdsSaveSize() { return ndsSaveSize; }"
    if getter not in header:
        raise SystemExit("Could not find public NDS save-size getter")
    header = header.replace(
        getter,
        getter + "\n        const char *getNdsGameTitle() const { return (const char*)RomHeader; }\n        const char *getNdsGameCode() const { return (const char*)&RomHeader[0x0C]; }\n        bool isNewSuperMarioBros() const { return (RomHeader[0x0C] == 'A' && RomHeader[0x0D] == '2' && RomHeader[0x0E] == 'D') || memcmp(RomHeader, \"NEW SUPER\", 9) == 0; }",
        1
    )

# Add bounded EEPROM transaction diagnostics to the PSP log.
if "EEPROM-DIAG" not in cpp:
    include_marker = '#include "settings.h"'
    if include_marker not in cpp:
        raise SystemExit("Could not find cartridge.cpp include block")
    cpp = cpp.replace(include_marker, include_marker + '\n#include <cstdio>\nextern void WriteLog(const char *msg);\nstatic unsigned int eepromDiagTransactions = 0; // EEPROM-DIAG', 1)

# Reset the serial transaction counter when software releases chip select.
old_cnt = """    mask &= 0xE043;
    auxSpiCnt[cpu] = (auxSpiCnt[cpu] & ~mask) | (value & mask);"""
new_cnt = """    mask &= 0xE043;
    uint16_t oldValue = auxSpiCnt[cpu];
    auxSpiCnt[cpu] = (auxSpiCnt[cpu] & ~mask) | (value & mask);
    if ((oldValue & BIT(6)) && !(auxSpiCnt[cpu] & BIT(6))) {
        if (ndsSaveSize == 0x2000 && eepromDiagTransactions < 500) {
            char diag[128];
            snprintf(diag, sizeof(diag),
                "EEPROM-DIAG END tx=%u cpu=%u cmd=0x%02X bytes=%d addr=0x%04X WEL=%u",
                ++eepromDiagTransactions, cpu ? 1 : 0, auxCommand[cpu],
                auxWriteCount[cpu], (unsigned int)auxAddress[cpu],
                flashWriteEnable[cpu] ? 1 : 0);
            WriteLog(diag);
        }
        if (auxCommand[cpu] == 0x02 || auxCommand[cpu] == 0x0A ||
            auxCommand[cpu] == 0xD8 || auxCommand[cpu] == 0x20 ||
            auxCommand[cpu] == 0xDB)
            flashWriteEnable[cpu] = false;
        auxWriteCount[cpu] = 0;
    }"""
if old_cnt not in cpp:
    raise SystemExit("Could not patch AUXSPICNT chip-select handling")
cpp = cpp.replace(old_cnt, new_cnt, 1)

# Make the save-resize helper safe and functional, including first-time allocation.
resize_impl = """void Cartridge::resizeSave(int newSize, uint8_t **save, int *saveSize, bool *saveDirty)
{
    if (newSize < 0) return;
    if (newSize == *saveSize && (newSize == 0 || *save != nullptr)) return;

    uint8_t *newSave = (newSize > 0) ? new uint8_t[newSize] : nullptr;
    if (newSize > 0) {
        memset(newSave, 0xFF, newSize * sizeof(uint8_t));
        if (*save && *saveSize > 0) {
            int copySize = (*saveSize < newSize) ? *saveSize : newSize;
            memcpy(newSave, *save, copySize * sizeof(uint8_t));
        }
    }

    if (*save) delete[] *save;
    *save = newSave;
    *saveSize = newSize;
    if (saveDirty) *saveDirty = true;
}"""
cpp, count = re.subn(
    r"void Cartridge::resizeSave\(int newSize, uint8_t \*\*save, int \*saveSize, bool \*saveDirty\)\s*\{.*?\n\}",
    resize_impl, cpp, count=1, flags=re.S
)
if count != 1:
    raise SystemExit("Could not replace empty resizeSave()")

# Implement serial EEPROM write-enable/status behavior. Real SPI EEPROMs require
# WREN (0x06) before WRITE (0x02), expose WEL in status bit 1, and clear WEL
# after the write transaction completes.
eeprom_read_marker = "                    case 0x03: // Read from memory\n                    {"
eeprom_read_replacement = """                    case 0x05: // Read EEPROM status register (WIP=0, WEL=bit 1)
                    {
                        // EEPROM operations are synchronous here, so WIP stays clear.
                        // Preserve WEL across chip-select transactions until WRITE completes.
                        auxSpiData[cpu] = flashWriteEnable[cpu] ? 0x02 : 0x00;
                        break;
                    }

""" + eeprom_read_marker
if eeprom_read_marker not in cpp:
    raise SystemExit("Could not find 8KB EEPROM read-command handler")
cpp = cpp.replace(eeprom_read_marker, eeprom_read_replacement, 1)
# The 8 KiB DS EEPROM is a 32-byte-page device. EEPROM page writes wrap
# within the addressed page; the upstream byte-linear increment breaks
# games that erase/initialize save data by writing full pages.
old_eeprom_write = """                            if (auxAddress[cpu] < ndsSaveSize)
                            {
                                ndsSave[auxAddress[cpu]] = value;
                                ndsSaveDirty = true;
                            }

                            auxAddress[cpu]++;
                            auxSpiData[cpu] = 0;"""
new_eeprom_write = """                            if (flashWriteEnable[cpu] && auxAddress[cpu] < ndsSaveSize)
                            {
                                ndsSave[auxAddress[cpu]] = value;
                                ndsSaveDirty = true;
                            }

                            if (ndsSaveSize == 0x2000) {
                                // 8 KiB EEPROM page size is 32 bytes; wrap within this page.
                                auxAddress[cpu] = (auxAddress[cpu] & ~0x1Fu) | ((auxAddress[cpu] + 1) & 0x1Fu);
                            } else {
                                auxAddress[cpu]++;
                            }
                            auxSpiData[cpu] = 0;"""
if old_eeprom_write not in cpp:
    raise SystemExit("Could not find 8KB EEPROM byte-write handler")
cpp = cpp.replace(old_eeprom_write, new_eeprom_write, 1)

# Also accept the DS EEPROM page-write opcode (0x0A) as a write command.
# Some titles/libraries use it instead of the 0x02 page-program opcode.
old_eeprom_page_write = """                    case 0x02: // Write to memory
                    {"""
new_eeprom_page_write = """                    case 0x02: // Write to memory
                    case 0x0A: // EEPROM page write
                    {"""
if old_eeprom_page_write not in cpp:
    raise SystemExit("Could not find EEPROM command switch")
cpp = cpp.replace(old_eeprom_page_write, new_eeprom_page_write, 1)

# Add SPI flash control/erase support while preserving the existing EEPROM handlers.
flash_start = cpp.find("            case 0x40000: case 0x80000: case 0x100000: case 0x800000:")
flash_end_match = re.search(
    r'\n            default:\s*\{\s*printf\("Write to AUX SPI with unknown save size',
    cpp[flash_start:]
) if flash_start >= 0 else None
if flash_start < 0 or not flash_end_match:
    raise SystemExit("Could not find NDS flash command switch boundary")
flash_end = flash_start + flash_end_match.start()

flash_case = """            case 0x40000: case 0x80000: case 0x100000: case 0x800000: // FLASH 256KB, 512KB, 1024KB, 8192KB
            {
                switch (auxCommand[cpu])
                {
                    case 0x03: // Read data bytes
                    {
                        if (auxWriteCount[cpu] < 4) {
                            auxAddress[cpu] |= value << ((3 - auxWriteCount[cpu]) * 8);
                            auxSpiData[cpu] = 0;
                        } else {
                            auxSpiData[cpu] = (auxAddress[cpu] < (uint32_t)ndsSaveSize) ? ndsSave[auxAddress[cpu]] : 0xFF;
                            auxAddress[cpu]++;
                        }
                        break;
                    }

                    case 0x0A: // Page program
                    {
                        if (auxWriteCount[cpu] < 4) {
                            auxAddress[cpu] |= value << ((3 - auxWriteCount[cpu]) * 8);
                            auxSpiData[cpu] = 0;
                        } else {
                            if (flashWriteEnable[cpu] && auxAddress[cpu] < (uint32_t)ndsSaveSize) {
                                ndsSave[auxAddress[cpu]] &= value;
                                ndsSaveDirty = true;
                            }
                            // Serial flash page-program wraps within the current 256-byte page.
                            auxAddress[cpu] = (auxAddress[cpu] & ~0xFFu) | ((auxAddress[cpu] + 1) & 0xFFu);
                            auxSpiData[cpu] = 0;
                        }
                        break;
                    }

                    case 0x05: // Read status register: WIP is clear for synchronous operations; bit 1 is WEL
                        auxSpiData[cpu] = flashWriteEnable[cpu] ? 0x02 : 0x00;
                        break;

                    case 0xD8: case 0x20: // Sector erase (4 KiB)
                    {
                        if (auxWriteCount[cpu] < 4) {
                            auxAddress[cpu] |= value << ((3 - auxWriteCount[cpu]) * 8);
                            auxSpiData[cpu] = 0;
                            if (auxWriteCount[cpu] == 3 && flashWriteEnable[cpu]) {
                                uint32_t base = auxAddress[cpu] & ~0xFFFu;
                                if (base < (uint32_t)ndsSaveSize) {
                                    uint32_t bytes = (uint32_t)ndsSaveSize - base;
                                    if (bytes > 0x1000) bytes = 0x1000;
                                    memset(&ndsSave[base], 0xFF, bytes);
                                    ndsSaveDirty = true;
                                }
                                flashWriteEnable[cpu] = false;
                            }
                        }
                        break;
                    }

                    case 0xDB: // 256-byte page erase (supported by some backup chips)
                    {
                        if (auxWriteCount[cpu] < 4) {
                            auxAddress[cpu] |= value << ((3 - auxWriteCount[cpu]) * 8);
                            auxSpiData[cpu] = 0;
                            if (auxWriteCount[cpu] == 3 && flashWriteEnable[cpu]) {
                                uint32_t base = auxAddress[cpu] & ~0xFFu;
                                if (base < (uint32_t)ndsSaveSize) {
                                    uint32_t bytes = (uint32_t)ndsSaveSize - base;
                                    if (bytes > 0x100) bytes = 0x100;
                                    memset(&ndsSave[base], 0xFF, bytes);
                                    ndsSaveDirty = true;
                                }
                                flashWriteEnable[cpu] = false;
                            }
                        }
                        break;
                    }

                    case 0x08: // IR-related
                        auxSpiData[cpu] = (RomHeader[0xC] == 'I') ? 0xAA : 0;
                        break;

                    case 0x9F: // JEDEC ID (generic Macronix-compatible response)
                        auxSpiData[cpu] = (auxWriteCount[cpu] == 1) ? 0xC2 :
                                          (auxWriteCount[cpu] == 2) ? 0x20 : 0x13;
                        break;

                    default:
                        printf("Write to AUX SPI with unknown FLASH command: 0x%X\\n", auxCommand[cpu]);
                        auxSpiData[cpu] = 0;
                        break;
                }
                break;
            }"""
cpp = cpp[:flash_start] + flash_case + cpp[flash_end:]

# Handle single-byte commands at the command-byte boundary (CS must be asserted).
old_cmd = """        auxCommand[cpu] = value;
        auxAddress[cpu] = 0;
        auxSpiData[cpu] = 0;"""
new_cmd = """        auxCommand[cpu] = value;
        auxAddress[cpu] = 0;
        auxSpiData[cpu] = 0;

        // Log every command byte for the 8 KiB EEPROM, especially WREN/WRDI
        // and erase opcodes. This records the WEL state before the command acts.
        if (ndsSaveSize == 0x2000 && eepromDiagTransactions < 500) {
            char diag[128];
            snprintf(diag, sizeof(diag),
                "EEPROM-DIAG CMD cpu=%u cmd=0x%02X WEL-before=%u",
                cpu ? 1 : 0, value, flashWriteEnable[cpu] ? 1 : 0);
            WriteLog(diag);
        }

        // Compatibility path for titles that sample AUXSPIDATA immediately
        // after RDSR (0x05), without clocking a separate dummy byte.
        // Keep the normal dummy-byte response in the EEPROM command switch too.
        if (!flashPowerDown[cpu] && value == 0x05)
            auxSpiData[cpu] = flashWriteEnable[cpu] ? 0x02 : 0x00;

        if (!flashPowerDown[cpu]) {
            if (value == 0x06) flashWriteEnable[cpu] = true;       // Write enable
            else if (value == 0x04) flashWriteEnable[cpu] = false; // Write disable
            else if (value == 0xB9) flashPowerDown[cpu] = true;    // Deep power down
            else if (value == 0xAB) flashPowerDown[cpu] = false;   // Release power down
            else if ((value == 0xC7 || value == 0x60) && flashWriteEnable[cpu]) {
                if (ndsSave && ndsSaveSize > 0) {
                    memset(ndsSave, 0xFF, ndsSaveSize * sizeof(uint8_t));
                    ndsSaveDirty = true;
                }
                flashWriteEnable[cpu] = false;
            }
        }"""
if old_cmd not in cpp:
    raise SystemExit("Could not patch AUX SPI command-byte handling")
cpp = cpp.replace(old_cmd, new_cmd, 1)

# Ignore SPI traffic while the emulated backup chip is in deep power-down, except release.
old_guard = """    if (ndsSaveSize == 0) return;

    if (auxWriteCount[cpu] == 0)"""
new_guard = """    if (ndsSaveSize == 0) return;
    if (flashPowerDown[cpu] && value != 0xAB) return;

    if (auxWriteCount[cpu] == 0)"""
if old_guard not in cpp:
    raise SystemExit("Could not patch AUX SPI power-down guard")
cpp = cpp.replace(old_guard, new_guard, 1)

# Select the known 8 KiB EEPROM profile for New Super Mario Bros. after its header is loaded.
main_path = root / "psp/main.cpp"
main = main_path.read_text()
core_marker = 'core = new Core(rom_filename);'
core_replacement = core_marker + "\n  char headerInfo[96];\n  snprintf(headerInfo, sizeof(headerInfo), \"NDS title: %.12s / game code: %.4s\", core->cartridge.getNdsGameTitle(), core->cartridge.getNdsGameCode());\n  WriteLog(headerInfo);\n  if (core->cartridge.isNewSuperMarioBros()) {\n      memory = 2;\n      WriteLog(\"Detected New Super Mario Bros: using 8KB EEPROM save\");\n  } else {\n      WriteLog(\"NSMB auto-detection did not match; keeping configured save size\");\n  }"
if core_marker not in main:
    raise SystemExit("Could not add New Super Mario Bros save-type detection")
main = main.replace(core_marker, core_replacement, 1)

cpp_path.write_text(cpp)
h_path.write_text(header)
main_path.write_text(main)
print("Patched DS flash commands, save resizing, shutdown persistence, and New Super Mario Bros 8KB EEPROM detection.")
