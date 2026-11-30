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
    char **args = calloc((size_t)argc + 6, sizeof(*args));
    if (!args) {
        perror("packer");
        return 1;
    }
    args[0] = argv[0];
    args[1] = "-n";
    args[2] = "-r";
    args[3] = (char *)packer_bootstrap;
    args[4] = "--";
    memcpy(args + 5, argv, (size_t)argc * sizeof(*argv));
#ifdef PACKER_PROTECTED
    packer_install_protection();
#endif
    int status = packer_php_main(argc + 5, args);
    free(args);
    return status;
}
