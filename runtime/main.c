#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern const char packer_bootstrap[];
extern int packer_php_main(int argc, char **argv);

#ifdef PACKER_RESOURCES
extern const char packer_resources[], packer_resources_end[];
extern void packer_set_resources(const char *, size_t);
#endif

#ifdef PACKER_PROTECTED
extern void packer_install_protection(void);
#endif

int main(int argc, char **argv)
{
    char *empty_argv[] = { "app", NULL };
    if (argc <= 0 || !argv || !argv[0]) {
        argc = 1;
        argv = empty_argv;
    }
#ifdef PACKER_RESOURCES
    packer_set_resources(packer_resources, (uintptr_t)packer_resources_end - (uintptr_t)packer_resources);
#endif
    /* The extra argv[0] after -- preserves the invoked name inside PHP. */
    char *options[] = {
        "-n",
#ifdef PACKER_OPCODE
        "-dopcache.enable_cli=1", PACKER_CACHE_FILES, PACKER_CACHE_MEMORY,
#endif
        "-r", (char *)packer_bootstrap, "--"
    };
    const int option_count = (int)(sizeof(options) / sizeof(options[0]));
    char **args = calloc((size_t)argc + option_count + 2, sizeof(*args));
    if (!args) {
        perror("packer");
        return 1;
    }
    args[0] = argv[0];
    memcpy(args + 1, options, sizeof(options));
    memcpy(args + 1 + option_count, argv, (size_t)argc * sizeof(*argv));
#ifdef PACKER_PROTECTED
    packer_install_protection();
#endif
    int status = packer_php_main(argc + 1 + option_count, args);
    free(args);
    return status;
}
