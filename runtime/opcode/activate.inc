#include "main/packer_internal.h"

/* Included in ZendAccelerator.c for the request setup shared with file-cache hits. */
zend_op_array *packer_activate_script(zend_persistent_script *script)
{
    zend_hash_add_empty_element(&EG(included_files), script->script.filename);
    replay_warnings(script->num_warnings, script->warnings);
    if (script->ping_auto_globals_mask & ~ZCG(auto_globals_mask)) {
        zend_accel_set_auto_globals(script->ping_auto_globals_mask & ~ZCG(auto_globals_mask));
    }
    return zend_accel_load_script(script, 1);
}

/* Only reuse an image this request authenticated. OPcache's usage lock pins SHM. */
zend_op_array *packer_cached_opcodes(zend_string *uri, const void *verified)
{
    if (!verified || file_cache_only || !ZCG(accelerator_enabled) ||
        accelerator_shm_read_lock() != SUCCESS) {
        return NULL;
    }
    zend_persistent_script *script = zend_accel_hash_find(&ZCSG(hash), uri);
    zend_op_array *result = NULL;
    if (script == verified && !script->corrupted) {
        result = packer_activate_script(script);
    }
    accelerator_shm_read_unlock();
    return result;
}
