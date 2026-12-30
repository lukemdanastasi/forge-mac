// Offline stand-in. Never interprets arguments, contacts a service or starts a child.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(int argc, char **argv) {
    const char *prefix = getenv("WINEPREFIX");
    if (!prefix || getenv("FORGE_SECRET") || getenv("CX_APPLEGPTK_LIBD3DSHARED_PATH")) return 41;
    const char *overrides = getenv("WINEDLLOVERRIDES");
    const char *metal3 = getenv("D3DM_MTL4");
    if (strstr(prefix, "metal3-test") && argc > 1 && !strstr(argv[1], "Setup.exe")) {
        if (!metal3 || strcmp(metal3, "0")) return 48;
    } else if (metal3) return 49;
    if (strstr(prefix, "nvapi-off") && argc > 1 && !strstr(argv[1], "Setup.exe")) {
        if (!overrides || strcmp(overrides, "nvapi64,nvngx=")) return 46;
    } else if (overrides) return 47;
    const char *compat = getenv("WINE_SIMULATE_WRITECOPY");
    if (argc >= 2 && ((strstr(prefix, "compat-test") && strstr(argv[1], "Launcher.exe")) ||
                      (strstr(prefix, "compat-setup") && strstr(argv[1], "Setup.exe")))) {
        if (!compat || strcmp(compat, "1")) return 44;
    } else if (compat) return 45;
    char path[4096], cwd[4096];
    snprintf(path, sizeof path, "%s/.forge-home", prefix);
    if (!getenv("HOME") || strcmp(getenv("HOME"), path)) return 43;
    snprintf(path, sizeof path, "%s/fixture", prefix);
    FILE *file = fopen(path, "w");
    if (!file || !getcwd(cwd, sizeof cwd)) return 42;
    fprintf(file, "%s\n%s\n", prefix, cwd);
    for (int i = 1; i < argc; ++i) fprintf(file, "%s\n", argv[i]);
    fclose(file);
    if (strstr(prefix, "wait-child")) sleep(20);
    fprintf(stderr, "private-stderr");
    puts("private-stdout");
    if (strstr(prefix, "fail-child")) return 23;
    if (argc == 5) puts("Windows");
    const char *large = getenv("FORGE_PRESENT_1440P");
    if (large && (strcmp(large, "1") || argc != 2 || !strstr(argv[1], "forge-present.exe"))) return 50;
    const char *mode = getenv("FORGE_PRESENT_MODE");
    if (mode && (argc != 2 || !strstr(argv[1], "forge-present.exe"))) return 51;
    const char *memory = getenv("FORGE_QUERY_MEMORY");
    if (memory && (strcmp(memory, "1") || !mode)) return 53;
    if (argc == 2 && strstr(argv[1], "forge-present.exe")) {
        if (!mode || strlen(mode) != 1 || mode[0] < '0' || mode[0] > '3') return 52;
        if (strstr(prefix, "window-fiber-error")) { puts("FIBER 0x00000003"); return 1; }
        if (strstr(prefix, "window-fiber-mismatch")) { puts("FIBER 0x00000008"); return 1; }
        puts(large && !strstr(prefix, "window-small") ? "WIDTH 0x00000A00" : "WIDTH 0x00000280");
        puts("CHAIN 0x00000000");
        if (memory && !strstr(prefix, "mem-omitted")) {
            puts("LOCAL 0x00000000");
            if (strstr(prefix, "mem-error")) { puts("NONLC 0x80004001"); return 1; }
            puts(strstr(prefix, "mem-bad-hr") ? "NONLC 0x80004005" : "NONLC 0x00000000");
            puts(strstr(prefix, "mem-invalid") ? "BDGET 0x00000004" :
                 strstr(prefix, "mem-zero") ? "BDGET 0x00000000" : "BDGET 0x00000001");
        }
        if (strstr(prefix, "window-error")) {
            puts("PRESN 0x887A0005");
            return 1;
        }
        if (strstr(prefix, "window-short")) return 0;
        if (strstr(prefix, "window-private")) { puts("FENCE private-path"); return 1; }
        puts("FIRST 0x00000000\nCOUNT 0x000002D0");
        if (!strstr(prefix, "window-old")) {
            printf("SCHED 0x0000000%c\n", strstr(prefix, "window-wrong") ? '0' : mode[0]);
        }
        if (strstr(prefix, "window-hang")) return 1;
    }
    if (argc == 2 && strstr(argv[1], "forge-d3d12.exe")) {
        if (strstr(prefix, "gpu-error")) {
            puts("D3D12 0x80004005");
            return 12;
        }
        puts("D3D12 0x00000000");
        if (strstr(prefix, "gpu-old")) return 0;
        for (int i = 0; i < 2; i++) {
            printf("COUNT 0x%08X\n", i ? 8192 : 16);
            puts("OCCLU 0x00000000\nSTAMP 0x00000000");
            puts(i && strstr(prefix, "gpu-stats") ? "STATS 0x80004005" : "STATS 0x00000000");
            if (strstr(prefix, "gpu-short")) return 0;
            puts("STRMO 0x80004001\nCOPYT 0x80070057");
        }
    }
    return 0;
}
