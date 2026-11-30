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
