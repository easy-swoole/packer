#include "main/packer_internal.h"

/* Linked applications expose only the read-only public resource section here. */
static const char *packer_resource_data;
static size_t packer_resource_size;

void packer_set_resources(const char *data, size_t size)
{
    packer_resource_data = data;
    packer_resource_size = size;
}

ZEND_BEGIN_ARG_WITH_RETURN_TYPE_INFO_EX(arginfo_packer_resource_read, 0, 2, IS_STRING, 0)
    ZEND_ARG_TYPE_INFO(0, offset, IS_LONG, 0)
    ZEND_ARG_TYPE_INFO(0, length, IS_LONG, 0)
ZEND_END_ARG_INFO()

PHP_FUNCTION(packer_resource_read)
{
    zend_long offset, length;
    ZEND_PARSE_PARAMETERS_START(2, 2)
        Z_PARAM_LONG(offset)
        Z_PARAM_LONG(length)
    ZEND_PARSE_PARAMETERS_END();
    if (!packer_resource_data || offset < 0 || length < 0 ||
        (size_t)offset > packer_resource_size || (size_t)length > packer_resource_size - (size_t)offset) {
        zend_value_error("Invalid embedded resource range");
        RETURN_THROWS();
    }
    RETURN_STRINGL(packer_resource_data + offset, length);
}
