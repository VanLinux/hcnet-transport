/* SPDX-License-Identifier: GPL-3.0-only */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>

enum { PATH_CAPACITY = 4096 };

static int startup_error(void)
{
    MessageBoxW(NULL,
                L"No se pudo iniciar HCNet Transport. Ejecuta el instalador para reparar la instalación.",
                L"HCNet Transport", MB_OK | MB_ICONERROR);
    return 1;
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, LPWSTR arguments, int show)
{
    wchar_t folder[PATH_CAPACITY];
    wchar_t python[PATH_CAPACITY];
    wchar_t command[2 * PATH_CAPACITY + 32];
    STARTUPINFOW startup = {0};
    PROCESS_INFORMATION child;

    DWORD length = GetModuleFileNameW(NULL, folder, PATH_CAPACITY);
    if (length == 0 || length >= PATH_CAPACITY)
        return startup_error();
    wchar_t *separator = wcsrchr(folder, L'\\');
    if (!separator)
        return startup_error();
    *separator = L'\0';

    wchar_t updating[PATH_CAPACITY];
    if (swprintf(updating, PATH_CAPACITY, L"%ls\\.hcnet-update", folder) < 0)
        return startup_error();
    if (GetFileAttributesW(updating) != INVALID_FILE_ATTRIBUTES) {
        MessageBoxW(NULL, L"Hay una actualización pendiente. Vuelve a ejecutar el instalador.",
                    L"HCNet Transport", MB_OK | MB_ICONWARNING);
        return 1;
    }

    if (swprintf(python, PATH_CAPACITY, L"%ls\\runtime\\pythonw.exe", folder) < 0
        || swprintf(command, sizeof(command) / sizeof(command[0]),
                   L"\"%ls\" -B \"%ls\\runtime\\iniciar_hcnet.pyw\"", python, folder) < 0)
        return startup_error();

    startup.cb = sizeof(startup);
    if (!CreateProcessW(python, command, NULL, NULL, FALSE, 0, NULL, NULL, &startup, &child))
        return startup_error();
    CloseHandle(child.hThread);
    CloseHandle(child.hProcess);
    return 0;
}
