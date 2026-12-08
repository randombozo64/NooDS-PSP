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

# The cartridge has one shared serial backup chip. Its in-flight command,
# address, byte count, write-enable latch, and power-down state are global.
old_spi_state = """        uint8_t auxCommand[2] = {};
        uint32_t auxAddress[2] = {};
        int auxWriteCount[2] = {};"""
new_spi_state = """        uint8_t auxCommand[2] = {};
        uint32_t auxAddress[2] = {};
        int auxWriteCount[2] = {};
        bool flashWriteEnable = false;
        uint8_t flashStatusRegister = 0;
        bool flashPowerDown = false;"""
if old_spi_state in header:
    header = header.replace(old_spi_state, new_spi_state, 1)
elif "uint8_t auxCommand = {};" not in header:
    raise SystemExit("Could not find cartridge AUX SPI state")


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
    cpp = cpp.replace(include_marker, include_marker + '\n#include <cstdio>\nextern void WriteLog(const char *msg);\nstatic unsigned int eepromDiagTransactions = 0; // EEPROM-DIAG\nstatic unsigned int eepromDiagWriteBytes = 0;\nstatic unsigned int eepromDiagReadBytes = 0;', 1)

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
                "EEPROM-DIAG END tx=%u cpu=%u cmd=0x%02X bytes=%d addr=0x%04X WEL=%u RX=0x%02X",
                ++eepromDiagTransactions, cpu ? 1 : 0, auxCommand[cpu],
                auxWriteCount[cpu], (unsigned int)auxAddress[cpu],
                flashWriteEnable ? 1 : 0, auxSpiData[cpu]);
            WriteLog(diag);
        }
        // DeSmuME-PSP's BackupDevice keeps the EEPROM WEL latch set until
        // an explicit WRDI (0x04) or hardware reset. NSMB polls status after
        // every write, so preserve that behavior for this 8KB EEPROM.
        if (!isNewSuperMarioBros() &&
            ((auxCommand[cpu] == 0x02 && auxWriteCount[cpu] > ((ndsSaveSize == 0x20000) ? 4 : 3)) ||
             (auxCommand[cpu] == 0x0A && auxWriteCount[cpu] > 4) ||
             ((auxCommand[cpu] == 0xD8 || auxCommand[cpu] == 0x20 || auxCommand[cpu] == 0xDB) &&
              auxWriteCount[cpu] >= 4)))
            flashWriteEnable = false;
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

# Log non-command bytes clocked during 8 KiB EEPROM transactions.
payload_diag = """    else
    {
        switch (ndsSaveSize)"""
payload_diag_new = """    else
    {
        if (ndsSaveSize == 0x2000 && eepromDiagTransactions < 500) {
            char diag[112];
            snprintf(diag, sizeof(diag),
                "EEPROM-DIAG TXBYTE cpu=%u cmd=0x%02X index=%d value=0x%02X",
                cpu ? 1 : 0, auxCommand[cpu], auxWriteCount[cpu], value);
            WriteLog(diag);
        }
        switch (ndsSaveSize)"""
if "EEPROM-DIAG TXBYTE" not in cpp:
    if payload_diag not in cpp:
        raise SystemExit("Could not find SPI payload-byte location for diagnostics")
    cpp = cpp.replace(payload_diag, payload_diag_new, 1)

# Implement serial EEPROM write-enable/status behavior. Real SPI EEPROMs require
# WREN (0x06) before WRITE (0x02), expose WEL in status bit 1, and clear WEL
# after the write transaction completes.
eeprom_read_marker = "                    case 0x03: // Read from memory\n                    {"
# EEPROM address pins wrap over the physical save size on regular EEPROMs.
old_eeprom_read = """                            auxSpiData[cpu] = (auxAddress[cpu] < ndsSaveSize) ? ndsSave[auxAddress[cpu]] : 0;"""
new_eeprom_read = """                            auxSpiData[cpu] = ndsSave[auxAddress[cpu] & (ndsSaveSize - 1)];
                            eepromDiagReadBytes++;"""
if old_eeprom_read not in cpp:
    raise SystemExit("Could not find EEPROM byte-read handler")
cpp = cpp.replace(old_eeprom_read, new_eeprom_read, 1)

eeprom_read_replacement = """                    case 0x01: // Write status register
                    {
                        // Match the DS EEPROM status-register behavior: update once,
                        // preserve WIP, set BP/SRWD, and clear WEL after status write.
                        if (auxWriteCount[cpu] == 1) {
                            // DeSmuME-PSP models EEPROM protection bits and
                            // leaves WEL set until an explicit write-disable.
                            flashStatusRegister = value & 0xFC;
                            if (!isNewSuperMarioBros()) flashWriteEnable = false;
                        }
                        auxSpiData[cpu] = value; // DeSmuME-PSP echoes the transmitted status byte
                        break;
                    }

                    case 0x05: // Read EEPROM status register (WEL=bit 1; WIP stays clear)
                    {
                        // The DS EEPROM model completes writes synchronously.
                        auxSpiData[cpu] = flashStatusRegister | (flashWriteEnable ? 0x02 : 0x00);
                        break;
                    }

""" + eeprom_read_marker
if eeprom_read_marker not in cpp:
    raise SystemExit("Could not find 8KB EEPROM read-command handler")
cpp = cpp.replace(eeprom_read_marker, eeprom_read_replacement, 1)

# DeSmuME-PSP returns 0xFF while the two EEPROM address bytes are clocked.
# The older NooDS path returned zero for both address bytes.
old_eeprom_address_bytes = """                        if (auxWriteCount[cpu] < ((ndsSaveSize == 0x20000) ? 4 : 3))
                        {
                            // On writes 2-3, set the 2 byte address to read from (not EEPROM 128KB)
                            // EEPROM 128KB uses a 3 byte address, so it's set on writes 2-4
                            auxAddress[cpu] |= value << ((((ndsSaveSize == 0x20000) ? 3 : 2) - auxWriteCount[cpu]) * 8);
                            auxSpiData[cpu] = 0;
                        }"""
new_eeprom_address_bytes = old_eeprom_address_bytes.replace("auxSpiData[cpu] = 0;", "auxSpiData[cpu] = 0xFF;")
if cpp.count(old_eeprom_address_bytes) != 1:
    raise SystemExit("Could not find EEPROM read-address bytes")
cpp = cpp.replace(old_eeprom_address_bytes, new_eeprom_address_bytes, 1)

old_eeprom_write_address = """                        if (auxWriteCount[cpu] < ((ndsSaveSize == 0x20000) ? 4 : 3))
                        {
                            // On writes 2-3, set the 2 byte address to write to (not EEPROM 128KB)
                            // EEPROM 128KB uses a 3 byte address, so it's set on writes 2-4
                            auxAddress[cpu] |= value << ((((ndsSaveSize == 0x20000) ? 3 : 2) - auxWriteCount[cpu]) * 8);
                            auxSpiData[cpu] = 0;
                        }"""
new_eeprom_write_address = old_eeprom_write_address.replace("auxSpiData[cpu] = 0;", "auxSpiData[cpu] = 0xFF;")
if cpp.count(old_eeprom_write_address) != 1:
    raise SystemExit("Could not find EEPROM write-address bytes")
cpp = cpp.replace(old_eeprom_write_address, new_eeprom_write_address, 1)
# Match the DS EEPROM address behaviour used by current melonDS: addresses
# wrap across the whole EEPROM, and normal EEPROM data transfers increment
# linearly (not within-page wrap).
old_eeprom_write = """                            if (auxAddress[cpu] < ndsSaveSize)
                            {
                                ndsSave[auxAddress[cpu]] = value;
                                ndsSaveDirty = true;
                            }

                            auxAddress[cpu]++;
                            auxSpiData[cpu] = 0;"""
new_eeprom_write = """                            // NSMB's save driver writes immediately after its WREN sequence, but
                            // this PSP port's CS/status timing can lose the WEL edge.
                            // Keep WEL visible to RDSR, but do not let that timing quirk
                            // silently discard NSMB EEPROM data bytes.
                            if (flashWriteEnable || isNewSuperMarioBros())
                            {
                                ndsSave[auxAddress[cpu] & (ndsSaveSize - 1)] = value;
                                ndsSaveDirty = true;
                                eepromDiagWriteBytes++;
                            }

                            auxAddress[cpu] = (auxAddress[cpu] + 1) & (ndsSaveSize - 1);
                            auxSpiData[cpu] = value;"""
if old_eeprom_write not in cpp:
    raise SystemExit("Could not find 8KB EEPROM byte-write handler")
cpp = cpp.replace(old_eeprom_write, new_eeprom_write, 1)

# Write a compact diagnostic text file beside the .sav on normal HOME exit.
diag_anchor = "    // Update the GBA save file if necessary"
diag_block = """    // EEPROM-DIAG-FILE
    if (ndsSaveSize == 0x2000 && ndsSave) {
        FILE *diagFile = fopen((ndsSaveName + ".diag.txt").c_str(), "w");
        if (diagFile) {
            unsigned int nonFf = 0;
            unsigned int signatures = 0;
            for (int i = 0; i < ndsSaveSize; i++) {
                if (ndsSave[i] != 0xFF) nonFf++;
                if (i + 7 <= ndsSaveSize && memcmp(&ndsSave[i], "Mario2d", 7) == 0)
                    signatures++;
            }
            fprintf(diagFile,
                "size=%d write_bytes=%u read_bytes=%u non_ff_bytes=%u Mario2d_signatures=%u WEL=%u\\n",
                ndsSaveSize, eepromDiagWriteBytes, eepromDiagReadBytes,
                nonFf, signatures, flashWriteEnable ? 1 : 0);
            fclose(diagFile);
        }
    }

"""
if "EEPROM-DIAG-FILE" not in cpp:
    if diag_anchor not in cpp:
        raise SystemExit("Could not find writeSave() location for diagnostic file")
    cpp = cpp.replace(diag_anchor, diag_block + diag_anchor, 1)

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
                            if (flashWriteEnable && auxAddress[cpu] < (uint32_t)ndsSaveSize) {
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
                        auxSpiData[cpu] = flashWriteEnable ? 0x02 : 0x00;
                        break;

                    case 0xD8: case 0x20: // Sector erase (4 KiB)
                    {
                        if (auxWriteCount[cpu] < 4) {
                            auxAddress[cpu] |= value << ((3 - auxWriteCount[cpu]) * 8);
                            auxSpiData[cpu] = 0;
                            if (auxWriteCount[cpu] == 3 && flashWriteEnable) {
                                uint32_t base = auxAddress[cpu] & ~0xFFFu;
                                if (base < (uint32_t)ndsSaveSize) {
                                    uint32_t bytes = (uint32_t)ndsSaveSize - base;
                                    if (bytes > 0x1000) bytes = 0x1000;
                                    memset(&ndsSave[base], 0xFF, bytes);
                                    ndsSaveDirty = true;
                                }
                                flashWriteEnable = false;
                            }
                        }
                        break;
                    }

                    case 0xDB: // 256-byte page erase (supported by some backup chips)
                    {
                        if (auxWriteCount[cpu] < 4) {
                            auxAddress[cpu] |= value << ((3 - auxWriteCount[cpu]) * 8);
                            auxSpiData[cpu] = 0;
                            if (auxWriteCount[cpu] == 3 && flashWriteEnable) {
                                uint32_t base = auxAddress[cpu] & ~0xFFu;
                                if (base < (uint32_t)ndsSaveSize) {
                                    uint32_t bytes = (uint32_t)ndsSaveSize - base;
                                    if (bytes > 0x100) bytes = 0x100;
                                    memset(&ndsSave[base], 0xFF, bytes);
                                    ndsSaveDirty = true;
                                }
                                flashWriteEnable = false;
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
        // Match the DS cartridge SPI response: WREN/WRDI return zero;
        // ordinary commands (READ/WRITE/RDSR/WRSR) return 0xFF on opcode.
        uint8_t commandReply = 0xFF;
        // New Super Mario Bros. issues isolated one-byte RDSR (0x05) probes.
        // The first byte normally clocks out 0xFF, with status on a later byte,
        // but this title polls the first-byte result and otherwise sees WIP=1
        // forever. Return the current ready/WEL bits for this title's probe.
        if (value == 0x05 && isNewSuperMarioBros()) {
            commandReply = flashStatusRegister | (flashWriteEnable ? 0x02 : 0x00);
        }
        auxSpiData[cpu] = commandReply;

        // Log every command byte for the 8 KiB EEPROM, especially WREN/WRDI
        // and erase opcodes. This records the WEL state before the command acts.
        if (ndsSaveSize == 0x2000 && eepromDiagTransactions < 500) {
            char diag[128];
            snprintf(diag, sizeof(diag),
                "EEPROM-DIAG CMD cpu=%u cmd=0x%02X reply=0x%02X WEL-before=%u",
                cpu ? 1 : 0, value, commandReply, flashWriteEnable ? 1 : 0);
            WriteLog(diag);
        }

        const bool isFlashSave = ndsSaveSize >= 0x40000;
        // Release-from-deep-power-down must be accepted while the flash is asleep.
        // EEPROM saves do not implement the flash power-down or chip-erase opcodes.
        if (isFlashSave && flashPowerDown && value == 0xAB) {
            flashPowerDown = false;
        } else if (!flashPowerDown) {
            if (value == 0x06) flashWriteEnable = true;       // Write enable
            else if (value == 0x04) flashWriteEnable = false; // Write disable
            else if (isFlashSave && value == 0xB9) flashPowerDown = true; // Deep power down
            else if (isFlashSave && (value == 0xC7 || value == 0x60) && flashWriteEnable) {
                if (ndsSave && ndsSaveSize > 0) {
                    memset(ndsSave, 0xFF, ndsSaveSize * sizeof(uint8_t));
                    ndsSaveDirty = true;
                }
                flashWriteEnable = false;
            }
        }"""
if old_cmd not in cpp:
    raise SystemExit("Could not patch AUX SPI command-byte handling")
cpp = cpp.replace(old_cmd, new_cmd, 1)

# Ignore SPI traffic while the emulated backup chip is in deep power-down, except release.
old_guard = """    if (ndsSaveSize == 0) return;

    if (auxWriteCount[cpu] == 0)"""
new_guard = """    if (ndsSaveSize == 0) return;
    if (flashPowerDown && ndsSaveSize >= 0x40000 && value != 0xAB) return;

    if (auxWriteCount[cpu] == 0)"""
if old_guard not in cpp:
    raise SystemExit("Could not patch AUX SPI power-down guard")
cpp = cpp.replace(old_guard, new_guard, 1)

# Instrument the actual values the game reads from AUXSPIDATA/AUXSPICNT.
memory_path = root / "memory.cpp"
memory = memory_path.read_text()
if "EEPROM-DIAG RXREAD" not in memory:
    include_marker = "#include <cstring>"
    if include_marker not in memory:
        raise SystemExit("Could not find memory.cpp include block")
    memory = memory.replace(
        include_marker,
        include_marker + '\n#include <cstdio>\nextern void WriteLog(const char *msg);\nstatic unsigned int eepromDiagRxReads = 0;\nstatic unsigned int eepromDiagCntReads = 0;',
        1
    )
    rx0 = "data = core->cartridge.readAuxSpiData(0);"
    rx1 = "data = core->cartridge.readAuxSpiData(1);"
    rx0_new = rx0 + """
                if (core->cartridge.getNdsSaveSize() == 0x2000 && (core->cartridge.readAuxSpiCnt(0) & (1 << 6)) && eepromDiagRxReads < 5000) {
                    char diag[96];
                    snprintf(diag, sizeof(diag), "EEPROM-DIAG RXREAD cpu=0 value=0x%02X", (unsigned int)data);
                    WriteLog(diag); eepromDiagRxReads++;
                }"""
    rx1_new = rx1 + """
                if (core->cartridge.getNdsSaveSize() == 0x2000 && (core->cartridge.readAuxSpiCnt(1) & (1 << 6)) && eepromDiagRxReads < 5000) {
                    char diag[96];
                    snprintf(diag, sizeof(diag), "EEPROM-DIAG RXREAD cpu=1 value=0x%02X", (unsigned int)data);
                    WriteLog(diag); eepromDiagRxReads++;
                }"""
    if memory.count(rx0) != 1 or memory.count(rx1) != 1:
        raise SystemExit("Could not locate both AUXSPIDATA read cases")
    memory = memory.replace(rx0, rx0_new, 1).replace(rx1, rx1_new, 1)
    cnt0 = "data = core->cartridge.readAuxSpiCnt(0);"
    cnt1 = "data = core->cartridge.readAuxSpiCnt(1);"
    cnt0_new = cnt0 + """
                if (core->cartridge.getNdsSaveSize() == 0x2000 && eepromDiagCntReads < 500) {
                    char diag[96];
                    snprintf(diag, sizeof(diag), "EEPROM-DIAG CNTREAD cpu=0 value=0x%04X", (unsigned int)data);
                    WriteLog(diag); eepromDiagCntReads++;
                }"""
    cnt1_new = cnt1 + """
                if (core->cartridge.getNdsSaveSize() == 0x2000 && eepromDiagCntReads < 500) {
                    char diag[96];
                    snprintf(diag, sizeof(diag), "EEPROM-DIAG CNTREAD cpu=1 value=0x%04X", (unsigned int)data);
                    WriteLog(diag); eepromDiagCntReads++;
                }"""
    if memory.count(cnt0) != 1 or memory.count(cnt1) != 1:
        raise SystemExit("Could not locate both AUXSPICNT read cases")
    memory = memory.replace(cnt0, cnt0_new, 1).replace(cnt1, cnt1_new, 1)
memory_path.write_text(memory)

# Select the known 8 KiB EEPROM profile for New Super Mario Bros. after its header is loaded.
main_path = root / "psp/main.cpp"
main = main_path.read_text()
core_marker = 'core = new Core(rom_filename);'
core_replacement = core_marker + "\n  char headerInfo[96];\n  snprintf(headerInfo, sizeof(headerInfo), \"NDS title: %.12s / game code: %.4s\", core->cartridge.getNdsGameTitle(), core->cartridge.getNdsGameCode());\n  WriteLog(headerInfo);\n  if (core->cartridge.isNewSuperMarioBros()) {\n      memory = 2;\n      WriteLog(\"Detected New Super Mario Bros: using 8KB EEPROM save\");\n  } else if (memcmp(core->cartridge.getNdsGameCode(), \"ATRE\", 4) == 0) {\n      memory = 2;\n      WriteLog(\"Detected Tetris DS (ATRE): using 8KB EEPROM save\");\n  } else {\n      WriteLog(\"Known 8KB EEPROM title not detected; keeping configured save size\");\n  }"
if core_marker not in main:
    raise SystemExit("Could not add New Super Mario Bros save-type detection")
main = main.replace(core_marker, core_replacement, 1)

# Explicitly flush cartridge saves before the PSP exits. Core is heap-allocated
# and the HOME handler exits the process directly, so Cartridge::~Cartridge()
# cannot be relied on to call writeSave().
home_exit = """\tif(pad.Buttons & PSP_CTRL_HOME){
\t\tKILL_ME();"""
home_exit_new = """\tif(pad.Buttons & PSP_CTRL_HOME){
\t\tcore->cartridge.writeSave();
\t\tKILL_ME();"""
if home_exit in main:
    main = main.replace(home_exit, home_exit_new, 1)
elif "core->cartridge.writeSave();" not in main:
    raise SystemExit("Could not add explicit save flush to PSP HOME exit")


# Keep AUX SPI command/address/count state per CPU, matching upstream NooDS.

cpp_path.write_text(cpp)
h_path.write_text(header)
main_path.write_text(main)
print("Patched DS flash commands, save resizing, shutdown persistence, and New Super Mario Bros 8KB EEPROM detection.")
