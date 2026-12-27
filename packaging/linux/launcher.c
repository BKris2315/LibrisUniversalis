// Start the private interpreter relative to the executable, independent of cwd.
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(int argc, char **argv) {
    char *root = realpath("/proc/self/exe", NULL);
    if (!root) { perror("Libris executable"); return 1; }
    *strrchr(root, '/') = 0;
    char *runtime, *script, *lib;
    if (asprintf(&runtime, "%s/_internal/bin/python", root) < 0 ||
        asprintf(&script, "%s/_internal/desktop.py", root) < 0 ||
        asprintf(&lib, "%s/_internal/lib", root) < 0) return 1;
    const char *old = getenv("LD_LIBRARY_PATH");
    if (setenv("LIBRIS_SAVED_LD_PATH", old ? old : "", 1) ||
        setenv("LD_LIBRARY_PATH", lib, 1)) return 1;

    char **args = calloc(argc + 4, sizeof(*args));
    if (!args) return 1;
    args[0] = runtime;
    args[1] = "-I";
    args[2] = "-B";
    args[3] = script;
    for (int i = 1; i < argc; ++i) args[i + 3] = argv[i];
    execv(runtime, args);
    perror(runtime);
    return 1;
}
