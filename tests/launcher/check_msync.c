/* Optional observation of the one local player prefix's Wine MSync registration.
 * No enumeration, account data, Wine messages or writes to the prefix. */
#include <limits.h>
#include <mach/mach.h>
#include <servers/bootstrap.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

int main(int argc, char **argv)
{
    (void)argv;
    static const char prefix[] = ".local/Forge Library/prefixes/battlenet";
    char resolved[PATH_MAX], expected[PATH_MAX], root[PATH_MAX], name[28];
    struct stat info;
    int length;

    if (argc != 1 || !getcwd(root, sizeof(root)) || !realpath(prefix, resolved))
        return 2;
    length = snprintf(expected, sizeof(expected), "%s/%s", root, prefix);
    if (length <= 0 || (size_t)length >= sizeof(expected) || strcmp(resolved, expected) ||
        lstat(prefix, &info) || !S_ISDIR(info.st_mode) || info.st_uid != getuid())
        return 2;

    /* Matches the 64-bit macOS server in Wine 11.0, server/msync.c. */
    length = snprintf(name, sizeof(name), "wine-%lx-msync", (unsigned long)info.st_ino);
    if (length <= 0 || (size_t)length >= sizeof(name))
        return 2;
    mach_port_t service = MACH_PORT_NULL;
    kern_return_t result = bootstrap_look_up(bootstrap_port, name, &service);
    if (result == BOOTSTRAP_UNKNOWN_SERVICE) {
        puts("No MSync registration visible for the local player library.");
        return 0;
    }
    if (result != KERN_SUCCESS || !MACH_PORT_VALID(service) ||
        mach_port_deallocate(mach_task_self(), service) != KERN_SUCCESS) {
        fputs("MSync registration could not be checked.\n", stderr);
        return 1;
    }
    puts("MSync registered for the local player library.");
    return 0;
}
