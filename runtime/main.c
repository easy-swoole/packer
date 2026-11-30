#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern const char packer_bootstrap[];
extern int packer_php_main(int argc, char **argv);

#ifdef PACKER_PROTECTED
extern void packer_install_protection(void);
#endif

int main(int argc, char **argv)
{
    /* The extra argv[0] after -- preserves the invoked name inside PHP. */
    char *options[] = {
        "-n",
#ifdef PACKER_OPCODE
        "-dopcache.enable_cli=1",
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
