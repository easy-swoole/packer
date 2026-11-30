#ifndef PACKER_INTERNAL_H
#define PACKER_INTERNAL_H

#include <stddef.h>

/* These entry points are shared only between objects in the same executable. */
#pragma GCC visibility push(hidden)

int packer_php_main(int argc, char **argv);
void packer_set_resources(const char *data, size_t size);
void packer_install_protection(void);

/* Forward declarations keep the launcher independent of PHP and OPcache headers. */
struct _zend_op_array;
struct _zend_string;
struct _zend_persistent_script;
struct _zend_op_array *packer_activate_script(struct _zend_persistent_script *script);
struct _zend_op_array *packer_cached_opcodes(struct _zend_string *uri, const void *verified);
struct _zend_op_array *packer_restore_opcodes(struct _zend_string *uri, const unsigned char *image,
                                              size_t length, void **verified);

#pragma GCC visibility pop

#endif
