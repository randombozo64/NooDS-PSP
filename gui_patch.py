#!/usr/bin/env python3
"""Install the DS-inspired PSP front end into the fetched NooDS-PSP source."""
from pathlib import Path
import re
import sys

root = Path(sys.argv[1])
main_path = root / "psp/main.cpp"
gui_path = root / "psp/GUI.cpp"
gui_header = root / "psp/GUI.h"
settings_path = root / "settings.cpp"

main = main_path.read_text()
if '#include "../settings.h"' not in main:
    main = main.replace('#include "../core.h"', '#include "../core.h"\n#include "../settings.h"')

chooser = r'''void ROM_CHOOSER()
{
    SceCtrlData pad, oldPad;
    memset(&oldPad, 0, sizeof(oldPad));
    ClearFileList(&filelist);
    GetFileList(filelist, "ROMS");
    selpos = 0;

    while (1) {
        int page = (selpos / 6) + 1;
        DrawROMList(&filelist, page, selpos % 6);
        sceCtrlPeekBufferPositive(&pad, 1);
        if (pad.Buttons != oldPad.Buttons) {
            if (pad.Buttons & PSP_CTRL_HOME) {
                rom_filename[0] = 0;
                return;
            }
            if (pad.Buttons & PSP_CTRL_CROSS) {
                if (filelist.cnt > 0 && selpos >= 0 && selpos < filelist.cnt) {
                    snprintf(rom_filename, sizeof(rom_filename), "ROMS/%s", filelist.fname[selpos].name);
                    return;
                }
            }
            if (pad.Buttons & PSP_CTRL_CIRCLE) {
                rom_filename[0] = 0;
                return;
            }
            if (pad.Buttons & PSP_CTRL_LEFT) {
                if (selpos > 0) --selpos;
            }
            if (pad.Buttons & PSP_CTRL_RIGHT) {
                if (selpos + 1 < filelist.cnt) ++selpos;
            }
            if (pad.Buttons & PSP_CTRL_UP) {
                if (selpos >= 3) selpos -= 3;
            }
            if (pad.Buttons & PSP_CTRL_DOWN) {
                if (selpos + 3 < filelist.cnt) selpos += 3;
                else if (filelist.cnt > 0) selpos = filelist.cnt - 1;
            }
            if (pad.Buttons & PSP_CTRL_LTRIGGER) {
                if (selpos >= 6) selpos -= 6;
                else selpos = 0;
            }
            if (pad.Buttons & PSP_CTRL_RTRIGGER) {
                if (selpos + 6 < filelist.cnt) selpos += 6;
                else if (filelist.cnt > 0) selpos = filelist.cnt - 1;
            }
        }
        oldPad = pad;
        sceKernelDelayThread(16000);
    }
}'''

main, n = re.subn(r'void ROM_CHOOSER\(\)\s*\{.*?\n\}', chooser, main, count=1, flags=re.S)
if n != 1:
    raise SystemExit("Could not replace ROM_CHOOSER")

new_main = r'''int main() {
  pspDebugScreenInitEx((void*)(0x44000000), PSP_DISPLAY_PIXEL_FORMAT_5551, 1);
  scePowerSetClockFrequency(333, 333, 166);

  std::vector<Setting> platformSettings =
  {
      Setting("screenFilter",   &screenFilter, false),
      Setting("showFpsCounter", &showFpsCounter, false)
  };
  Settings::add(platformSettings);
  Settings::load();

  psp_render = new Draw();
  GUI_Init();

  while (1) {
      int choice = MainMenu();
      if (choice == 2) break;
      if (choice == 1) {
          SettingsMenu();
          continue;
      }

      rom_filename[0] = 0;
      ROM_CHOOSER();
      if (rom_filename[0] != 0) break;
  }

  if (rom_filename[0] == 0) {
      sceKernelExitGame();
      return 0;
  }

  WriteLog("ROM chooser returned");
  FILE *romCheck = fopen(rom_filename, "rb");
  if (!romCheck) {
      WriteLog("ROM file could not be opened");
      sceKernelExitGame();
      return 0;
  }
  fclose(romCheck);
  WriteLog("ROM file opened successfully");

  core = new Core(rom_filename);
  WriteLog("Core constructor completed");
  pspDebugScreenClear();
  running = true;
  runCore(nullptr);
  return 0;
}'''
main, n = re.subn(r'int main\(\)\s*\{.*?\n\}\s*$', new_main, main, count=1, flags=re.S)
if n != 1:
    raise SystemExit("Could not replace main()")
main_path.write_text(main)

gui = r'''#include <pspdebug.h>
#include <pspctrl.h>
#include <pspkernel.h>
#include <cstdio>
#include <cstring>
#include "../settings.h"
#include "GUI.h"

extern int screenFilter;
extern int showFpsCounter;

static const unsigned int C_BG = 0xFF101B2B;
static const unsigned int C_WHITE = 0xFFF2F6FC;
static const unsigned int C_CYAN = 0xFFFFD36E;
static const unsigned int C_BLUE = 0xFFFF8738;
static const unsigned int C_MUTED = 0xFF9BAFC5;
static const unsigned int C_PANEL = 0xFF263B55;

static void line(int y, const char *s, unsigned int color)
{
    pspDebugScreenSetXY(1, y);
    pspDebugScreenSetTextColor(color);
    pspDebugScreenPrintf("%s", s);
}

static void waitRelease()
{
    SceCtrlData p;
    do {
        sceCtrlReadBufferPositive(&p, 1);
        sceKernelDelayThread(16000);
    } while (p.Buttons);
}

static void drawFrame(const char *title, const char *subtitle)
{
    pspDebugScreenSetBackColor(C_BG);
    pspDebugScreenSetTextColor(C_WHITE);
    pspDebugScreenClear();
    line(0, "============================================================", C_CYAN);
    line(1, "  N O O D S     //     N I N T E N D O   D S", C_WHITE);
    line(2, "  PSP EDITION                                      DUAL SCREEN", C_MUTED);
    line(3, "============================================================", C_CYAN);
    line(5, title, C_CYAN);
    line(6, subtitle, C_MUTED);
}

void GUI_Init()
{
    pspDebugScreenSetBackColor(C_BG);
    pspDebugScreenSetTextColor(C_WHITE);
    pspDebugScreenClear();
}

int MainMenu()
{
    const char *items[] = { "GAME LIBRARY", "SYSTEM SETTINGS", "POWER OFF" };
    int selected = 0;
    SceCtrlData pad, oldPad;
    memset(&oldPad, 0, sizeof(oldPad));

    while (1) {
        drawFrame("  HOME MENU", "  Choose what you want to do");
        line(9,  "+----------------------------------------------------------+", C_BLUE);
        line(10, "|                    TOP SCREEN                             |", C_BLUE);
        line(11, "|          NOODS - NINTENDO DS EMULATOR                     |", C_WHITE);
        line(12, "+----------------------------------------------------------+", C_BLUE);
        line(14, "  BOTTOM SCREEN  //  TOUCH MENU", C_CYAN);
        for (int i = 0; i < 3; ++i) {
            char row[80];
            snprintf(row, sizeof(row), "  %s  %s", i == selected ? ">" : " ", items[i]);
            line(16 + i * 2, row, i == selected ? C_CYAN : C_WHITE);
        }
        line(24, "------------------------------------------------------------", C_MUTED);
        line(26, "  D-PAD  MOVE       X  SELECT       O  BACK", C_WHITE);
        line(28, "  Tip: Put your .NDS files in the /ROMS folder.", C_MUTED);

        sceCtrlPeekBufferPositive(&pad, 1);
        if (pad.Buttons != oldPad.Buttons) {
            if (pad.Buttons & PSP_CTRL_UP) selected = (selected + 2) % 3;
            if (pad.Buttons & PSP_CTRL_DOWN) selected = (selected + 1) % 3;
            if (pad.Buttons & PSP_CTRL_CROSS) {
                waitRelease();
                return selected;
            }
            if (pad.Buttons & PSP_CTRL_CIRCLE) return 2;
        }
        oldPad = pad;
        sceKernelDelayThread(16000);
    }
}

void SettingsMenu()
{
    const char *names[] = {
        "Direct boot", "FPS limiter", "Threaded 2D",
        "Threaded 3D", "Screen filter", "FPS counter"
    };
    int selected = 0;
    SceCtrlData pad, oldPad;
    memset(&oldPad, 0, sizeof(oldPad));

    while (1) {
        int values[] = {
            Settings::getDirectBoot(), Settings::getFpsLimiter(),
            Settings::getThreaded2D(), Settings::getThreaded3D(),
            screenFilter, showFpsCounter
        };
        drawFrame("  SYSTEM SETTINGS", "  Changes are saved to noods.ini on the Memory Stick");
        line(9, "  OPTION                         VALUE", C_BLUE);
        line(10, "  --------------------------------------------------------", C_MUTED);
        for (int i = 0; i < 6; ++i) {
            char row[80];
            snprintf(row, sizeof(row), "  %s %-27s %s",
                     i == selected ? ">" : " ", names[i],
                     values[i] ? "[ ON  ]" : "[ OFF ]");
            line(12 + i * 2, row, i == selected ? C_CYAN : C_WHITE);
        }
        line(26, "  LEFT / RIGHT / X  CHANGE VALUE", C_WHITE);
        line(28, "  O  BACK  (settings are saved automatically)", C_MUTED);

        sceCtrlPeekBufferPositive(&pad, 1);
        if (pad.Buttons != oldPad.Buttons) {
            if (pad.Buttons & PSP_CTRL_UP) selected = (selected + 5) % 6;
            if (pad.Buttons & PSP_CTRL_DOWN) selected = (selected + 1) % 6;
            if (pad.Buttons & (PSP_CTRL_LEFT | PSP_CTRL_RIGHT | PSP_CTRL_CROSS)) {
                int v = values[selected] ? 0 : 1;
                switch (selected) {
                    case 0: Settings::setDirectBoot(v); break;
                    case 1: Settings::setFpsLimiter(v); break;
                    case 2: Settings::setThreaded2D(v); break;
                    case 3: Settings::setThreaded3D(v); break;
                    case 4: screenFilter = v; break;
                    case 5: showFpsCounter = v; break;
                }
                Settings::save();
                waitRelease();
            }
            if (pad.Buttons & PSP_CTRL_CIRCLE) {
                waitRelease();
                return;
            }
        }
        oldPad = pad;
        sceKernelDelayThread(16000);
    }
}

void DrawROMList(const f_list *files, int page, int pos)
{
    drawFrame("  GAME LIBRARY", "  Select a Nintendo DS cartridge");
    char path[80];
    snprintf(path, sizeof(path), "  MEMORY STICK: /ROMS                 PAGE %d", page);
    line(8, path, C_MUTED);
    line(10, "  +--------------------------------------------------------+", C_BLUE);
    line(11, "  |  DS GAME CARDS                                         |", C_BLUE);

    int start = (page - 1) * 6;
    for (int i = 0; i < 6; ++i) {
        int idx = start + i;
        char row[100];
        if (idx < files->cnt) {
            snprintf(row, sizeof(row), "  |  %s %02d  %-42.42s |",
                     i == pos ? ">" : " ", idx + 1, files->fname[idx].name);
            line(13 + i * 2, row, i == pos ? C_CYAN : C_WHITE);
        } else {
            line(13 + i * 2, "  |       -- EMPTY CARTRIDGE SLOT --                       |", C_MUTED);
        }
    }
    line(25, "  +--------------------------------------------------------+", C_BLUE);
    if (files->cnt == 0) {
        line(27, "  No .NDS files found. Copy games into ms0:/ROMS/", C_CYAN);
    } else {
        char status[80];
        snprintf(status, sizeof(status), "  %d GAME(S) FOUND     SELECTED SLOT: %d", files->cnt, start + pos + 1);
        line(27, status, C_MUTED);
    }
    line(29, "  X  INSERT CARTRIDGE     O  BACK     L/R  PAGE", C_WHITE);
}
'''
# Avoid the debug-screen clear/redraw flash that caused the menu's CRT-like flicker.
gui = gui.replace('pspDebugScreenPrintf("%s", s);',
                  'pspDebugScreenPrintf("%-58.58s", s);')
gui = gui.replace('    pspDebugScreenClear();\n    line(0,',
                  '    line(0,')
gui_path.write_text(gui)

header = gui_header.read_text()
if "int MainMenu();" not in header:
    header = header.replace("void GUI_Init();", "void GUI_Init();\nint MainMenu();\nvoid SettingsMenu();")
gui_header.write_text(header)

# The upstream file-list helper must never write past its fixed 256-entry array.
h = gui_header.read_text()
h = h.replace('if(getExtId(ent->d_name)!= EXT_UNKNOWN){', 'if(filelist.cnt < 256 && getExtId(ent->d_name)!= EXT_UNKNOWN){')
gui_header.write_text(h)

# Persist integer settings instead of writing a literal zero for every option.
settings = settings_path.read_text()
old = 'std::string value = settings[i].isString ? *(std::string*)settings[i].value : "0"; // TODO implement this'
new = 'std::string value = settings[i].isString ? *(std::string*)settings[i].value : std::to_string(*(int*)settings[i].value);'
if old in settings:
    settings = settings.replace(old, new, 1)
else:
    raise SystemExit("Could not patch integer settings persistence")
settings_path.write_text(settings)

print("Installed DS-inspired home menu, ROM library, settings screen, and safe ROM list.")
